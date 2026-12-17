import asyncio
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import jsonschema

from kohakuterrarium import Terrarium
from kohakuterrarium.core.config.load import load_agent_config
from kohakuterrarium.llm.base import LLMConfig, ToolSchema
from kohakuterrarium.terrarium.creature.host import build_creature
from kohakuterrarium.testing.llm import ScriptedLLM

from local_cli.coordinator import parse_decision
from local_cli.model_options import AgyCoordinatorProvider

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


def fake_cli(path, decision, suffix=""):
    code = (
        "import json,pathlib,sys\n"
        'schema=sys.argv[sys.argv.index("--json-schema")+1]\n'
        'assert json.loads(pathlib.Path(schema).read_text(encoding="utf-8"))["type"]=="object"\n'
        "sys.stdin.read()\n"
        f"decision={decision!r}\n"
        f"suffix={suffix!r}\n"
        'print(json.dumps({"event":"result","result":{"status":"SUCCESS","response":json.dumps(decision)+suffix}}))\n'
    )
    path.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
    path.chmod(0o755)


class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    async def test_structured_dispatch_and_atomic_rejection(self):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-agy"
            decision = {
                "answer": "",
                "tool_calls": [
                    {
                        "name": "group_send",
                        "arguments": {"to": "codex", "message": "Implement task"},
                    }
                ],
            }
            fake_cli(executable, decision)
            provider = AgyCoordinatorProvider(
                LLMConfig(
                    "gemini-4-argon-high",
                    extra={
                        "cli_executable": str(executable),
                        "cli_cwd": directory,
                    },
                )
            )
            result = await provider.chat_complete(
                [{"role": "user", "content": "Plan task"}], tools=[SEND]
            )
            self.assertEqual(result.content, "")
            self.assertEqual(len(provider.last_tool_calls), 1)
            call = provider.last_tool_calls[0]
            self.assertEqual(call.name, "group_send")
            self.assertEqual(call.parsed_arguments()["to"], "codex")
            self.assertTrue(call.id.startswith("argon_"))
            decision["tool_calls"].append(
                {"name": "bash", "arguments": {"command": "not allowed"}}
            )
            fake_cli(executable, decision)
            with self.assertRaisesRegex(ValueError, "unavailable tool"):
                await provider.chat_complete([], tools=[SEND])
            self.assertEqual(provider.last_tool_calls, [])
            await provider.close()

    async def test_bad_decision_arguments_or_worker_are_rejected(self):
        decisions = [
            {"answer": "ok"},
            {"answer": 7, "tool_calls": []},
            {
                "answer": "",
                "tool_calls": [{"name": "group_send", "arguments": {"to": "codex"}}],
            },
            {
                "answer": "",
                "tool_calls": [
                    {
                        "name": "group_send",
                        "arguments": {"to": "root", "message": "loop"},
                    }
                ],
            },
        ]
        for decision in decisions:
            with (
                self.subTest(decision=decision),
                self.assertRaises((ValueError, jsonschema.ValidationError)),
            ):
                parse_decision(json.dumps(decision), [SEND], ["codex", "qoder", "grok"])
        answer, calls = parse_decision(
            '{"answer":"Done","tool_calls":[]}', [SEND], ["codex"]
        )
        self.assertEqual((answer, calls), ("Done", []))

    async def test_extra_status_frames_and_repeated_dispatch_are_handled_atomically(
        self,
    ):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-agy"
            provider = AgyCoordinatorProvider(
                LLMConfig(
                    "gemini-4-neon-medium",
                    extra={"cli_executable": str(executable), "cli_cwd": directory},
                )
            )
            first = {"answer": "Checking " + "x" * 5921, "tool_calls": []}
            final = {"answer": "Status confirmed.", "tool_calls": []}
            dispatch = {
                "answer": "",
                "tool_calls": [
                    {
                        "name": "group_send",
                        "arguments": {"to": "codex", "message": "Review report"},
                    }
                ],
            }
            try:
                fake_cli(executable, first, "\n" + json.dumps(final))
                result = await provider.chat_complete([], tools=[SEND])
                self.assertEqual(result.content, final["answer"])
                self.assertEqual(provider.last_tool_calls, [])

                fake_cli(executable, final, "\nAdditional text.")
                result = await provider.chat_complete([], tools=[SEND])
                self.assertEqual(result.content, final["answer"])

                fake_cli(executable, dispatch, "\n" + json.dumps(dispatch))
                await provider.chat_complete([], tools=[SEND])
                self.assertEqual(len(provider.last_tool_calls), 1)

                fake_cli(executable, dispatch, "\n" + json.dumps(final))
                with self.assertRaisesRegex(ValueError, "conflicting decisions"):
                    await provider.chat_complete([], tools=[SEND])
                self.assertEqual(provider.last_tool_calls, [])

                fake_cli(executable, dispatch, "\nAdditional text.")
                with self.assertRaisesRegex(ValueError, "incomplete extra decision"):
                    await provider.chat_complete([], tools=[SEND])
                self.assertEqual(provider.last_tool_calls, [])
            finally:
                await provider.close()

    async def test_requested_model_bindings(self):
        expected = {
            "coordinator": "agy-coordinator/gemini-4-argon-high",
            "codex": "codex/gpt-6.1-sol",
            "qoder": "qoder-cli/qwen4-max-preview",
            "grok": "cursor-cli/grok-4.7-high",
        }
        for name, selector in expected.items():
            self.assertEqual(
                load_agent_config(f"@local-cli/creatures/{name}").llm_profile, selector
            )

    async def test_team_dispatch_worker_report_and_root_summary(self):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-agy"
            code = """import json,pathlib,sys
schema=sys.argv[sys.argv.index('--json-schema')+1]
assert pathlib.Path(schema).is_file()
prompt=json.loads(sys.stdin.read())['message']['content']
messages=json.loads(prompt.split('\\n',1)[1])['messages']
reported=any(m['role']=='user' and 'WORKER_DONE' in (m['content'] or '') for m in messages)
dispatched=any(m.get('tool_calls') for m in messages)
if reported:
    decision={'answer':'COORDINATION_OK WORKER_DONE','tool_calls':[]}
elif dispatched:
    decision={'answer':'Waiting for the assigned worker report.','tool_calls':[]}
else:
    decision={'answer':'','tool_calls':[{'name':'group_send','arguments':{'to':'codex','message':'Perform the assigned minimal check.'}}]}
print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':json.dumps(decision)}}))
"""
            executable.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
            executable.chmod(0o755)
            worker_models = {}

            def builder(config, **kwargs):
                if config.name == "root":
                    model = AgyCoordinatorProvider(
                        LLMConfig(
                            "gemini-4-argon-high",
                            extra={
                                "cli_executable": str(executable),
                                "cli_cwd": directory,
                            },
                        )
                    )
                else:
                    model = ScriptedLLM(["WORKER_DONE"])
                    worker_models[config.name] = model
                return build_creature(config, llm=model, io="headless", **kwargs)

            async with Terrarium(pwd=directory) as engine:
                await engine.apply_recipe(
                    "@local-cli/terrariums/cli_team",
                    creature_builder=builder,
                    session=False,
                )
                root = next(
                    member
                    for member in engine.list_creatures()
                    if member.name == "root"
                )
                await root.run(
                    "Delegate a minimal check to codex, then summarize the actual report.",
                    timeout=10,
                )
                for _ in range(300):
                    messages = [
                        message.to_dict()
                        for message in root.agent.controller.conversation.get_messages()
                    ]
                    if any(
                        m.get("role") == "assistant"
                        and "COORDINATION_OK" in str(m.get("content", ""))
                        for m in messages
                    ):
                        break
                    await asyncio.sleep(0.01)
                else:
                    self.fail(
                        "Coordinator did not receive and summarize the worker report"
                    )
                self.assertEqual(worker_models["codex"].call_count, 1)
                self.assertEqual(worker_models["qoder"].call_count, 0)
                self.assertEqual(worker_models["grok"].call_count, 0)
