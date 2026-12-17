import asyncio
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kohakuterrarium import Terrarium
from kohakuterrarium.core.config.load import load_agent_config
from kohakuterrarium.llm.base import LLMConfig, ToolSchema
from kohakuterrarium.llm.profiles.resolve import get_preset
from kohakuterrarium.terrarium.creature.host import build_creature

from local_cli.qoder import QoderCLIProvider
from local_cli.qoder_team import QoderCoordinatorProvider
from local_cli.cursor_team import CursorCoordinatorProvider

SEND = ToolSchema(
    "group_send",
    "Send a task",
    {
        "type": "object",
        "properties": {"to": {"type": "string"}, "message": {"type": "string"}},
        "required": ["to", "message"],
        "additionalProperties": False,
    },
)


def fake_qoder(path, decision):
    code = (
        "import json,sys\n"
        "assert sys.argv[sys.argv.index('--tools')+1]==''\n"
        "assert '--strict-mcp-config' in sys.argv\n"
        "assert json.loads(sys.argv[sys.argv.index('--mcp-config')+1])=={'mcpServers':{}}\n"
        "sys.stdin.read()\n"
        f"decision={decision!r}\n"
        "print(json.dumps({'type':'result','subtype':'success','result':json.dumps(decision)}))\n"
    )
    path.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
    path.chmod(0o755)


class QoderTeamTests(unittest.IsolatedAsyncioTestCase):
    async def test_cursor_coordinator_uses_read_only_mode_and_validates_dispatch(self):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-cursor"
            code = """import json,sys
assert sys.argv[sys.argv.index('--mode')+1]=='ask'
assert '--force' not in sys.argv
assert '--yolo' not in sys.argv
payload=sys.stdin.read()
assert 'Host tool schemas' in payload
decision={'answer':'Assigning implementation.','tool_calls':[{'name':'group_send','arguments':{'to':'deepseek','message':'Inspect code'}}]}
print(json.dumps({'type':'result','subtype':'success','result':json.dumps(decision)}))
"""
            executable.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
            executable.chmod(0o755)
            provider = CursorCoordinatorProvider(
                LLMConfig(
                    "grok-4.7-high",
                    extra={
                        "cli_executable": str(executable),
                        "cli_cwd": directory,
                        "coordinator_workers": ["deepseek"],
                    },
                )
            )
            result = await provider.chat_complete([], tools=[SEND])
            self.assertIn("Assigning", result.content)
            self.assertEqual(provider.last_tool_calls[0].name, "group_send")
            provider.config.extra["coordinator_workers"] = ["someone_else"]
            with self.assertRaisesRegex(ValueError, "unknown worker"):
                await provider.chat_complete([], tools=[SEND])
            self.assertEqual(provider.last_tool_calls, [])
            await provider.close()

    async def test_native_dispatch_and_atomic_validation(self):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-qwen"
            decision = {
                "answer": "",
                "tool_calls": [
                    {
                        "name": "group_send",
                        "arguments": {"to": "deepseek", "message": "Inspect code"},
                    }
                ],
            }
            fake_qoder(executable, decision)
            provider = QoderCoordinatorProvider(
                LLMConfig(
                    "Qwen4-Max",
                    extra={"cli_executable": str(executable), "cli_cwd": directory},
                )
            )
            response = await provider.chat_complete([], tools=[SEND])
            self.assertEqual(response.content, "")
            self.assertEqual(
                provider.last_tool_calls[0].parsed_arguments()["to"], "deepseek"
            )
            for invalid in [
                {"name": "group_send", "arguments": {"to": "root", "message": "loop"}},
                {"name": "bash", "arguments": {"command": "unexpected"}},
            ]:
                with self.subTest(invalid=invalid):
                    fake_qoder(
                        executable,
                        {
                            "answer": "",
                            "tool_calls": decision["tool_calls"] + [invalid],
                        },
                    )
                    with self.assertRaises(ValueError):
                        await provider.chat_complete([], tools=[SEND])
                    self.assertEqual(provider.last_tool_calls, [])
            await provider.close()

    async def test_recipe_dispatch_report_and_summary(self):
        with TemporaryDirectory() as directory:
            root_cli = Path(directory) / "fake-qwen"
            worker_cli = Path(directory) / "fake-deepseek"
            root_code = """import json,sys
assert sys.argv[sys.argv.index('--model')+1]=='Qwen4-Max'
assert sys.argv[sys.argv.index('--reasoning-effort')+1]=='xhigh'
assert sys.argv[sys.argv.index('--context-window')+1]=='1000000'
assert sys.argv[sys.argv.index('--tools')+1]==''
messages=json.loads(sys.stdin.read().split('\\n',1)[1])['messages']
reported=any(m['role']=='user' and 'DEEPSEEK_DONE' in (m.get('content') or '') for m in messages)
dispatched=any(m.get('tool_calls') for m in messages)
if reported:
    decision={'answer':'QWEN_REVIEWED DEEPSEEK_DONE','tool_calls':[]}
elif dispatched:
    decision={'answer':'Waiting for the DeepSeek report.','tool_calls':[]}
else:
    decision={'answer':'','tool_calls':[{'name':'group_send','arguments':{'to':'deepseek','message':'Inspect the assigned source file and report findings.'}}]}
print(json.dumps({'type':'result','subtype':'success','result':json.dumps(decision)}))
"""
            worker_code = """import json,pathlib,sys
assert sys.argv[sys.argv.index('--model')+1]=='DeepSeek-Flash'
assert sys.argv[sys.argv.index('--reasoning-effort')+1]=='max'
assert sys.argv[sys.argv.index('--context-window')+1]=='1000000'
assert '--tools' not in sys.argv
payload=sys.stdin.read()
assert 'Inspect the assigned source file' in payload
marker=pathlib.Path('worker-calls')
marker.write_text(marker.read_text()+'1' if marker.exists() else '1')
print(json.dumps({'type':'result','subtype':'success','result':'DEEPSEEK_DONE: inspected the assigned source file.'}))
"""
            for executable, code in [(root_cli, root_code), (worker_cli, worker_code)]:
                executable.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
                executable.chmod(0o755)

            def builder(config, **kwargs):
                is_root = config.name == "root"
                selector = (
                    "qwen4-max@reasoning=xhigh,context=1m"
                    if is_root
                    else "deepseek-v4.1-flash-max-1m"
                )
                profile = get_preset(
                    selector, "qoder-coordinator" if is_root else "qoder-cli"
                )
                profile.extra_body = {
                    **profile.extra_body,
                    "cli_executable": str(root_cli if is_root else worker_cli),
                    "cli_cwd": directory,
                }
                provider = (
                    QoderCoordinatorProvider if is_root else QoderCLIProvider
                ).from_profile(profile)
                return build_creature(config, llm=provider, io="headless", **kwargs)

            config = load_agent_config("@local-cli/creatures/qwen4-lead")
            self.assertEqual(config.tool_format, "native")
            async with Terrarium(pwd=directory) as engine:
                await engine.apply_recipe(
                    "@local-cli/terrariums/qoder_duo",
                    creature_builder=builder,
                    session=False,
                )
                self.assertEqual(
                    {c.name for c in engine.list_creatures()}, {"root", "deepseek"}
                )
                root = next(c for c in engine.list_creatures() if c.name == "root")
                await root.run(
                    "Delegate an inspection to DeepSeek and review its report.",
                    timeout=10,
                )
                for _ in range(500):
                    messages = root.agent.controller.conversation.get_messages()
                    if any(
                        "QWEN_REVIEWED" in str(m.to_dict().get("content", ""))
                        for m in messages
                    ):
                        break
                    await asyncio.sleep(0.01)
                else:
                    self.fail("Qwen did not receive and review the DeepSeek report")
                self.assertEqual((Path(directory) / "worker-calls").read_text(), "1")
