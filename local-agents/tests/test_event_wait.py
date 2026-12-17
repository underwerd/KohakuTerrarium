import asyncio
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kohakuterrarium import Terrarium
from kohakuterrarium.llm.base import LLMConfig, ToolSchema
from kohakuterrarium.llm.profiles.resolve import get_preset
from kohakuterrarium.terrarium.creature.host import build_creature

from local_cli.qoder import QoderCLIProvider
from local_cli.event_api import refresh_event_wait
from local_cli.runtime_roles import RoleBusyError
from local_cli.runtime_coordinators import QoderCoordinatorProvider as LegacyQoder
from local_cli.event_wait import local_wait
from local_cli.event_runtime import (
    AgyCoordinatorProvider,
    CursorCoordinatorProvider,
    QoderCoordinatorProvider,
)

SEND = ToolSchema("group_send", "Assign work", {"type": "object"})
STATUS = ToolSchema("group_status", "Read status", {"type": "object"})


def tool_round(name, value, call_id="send-1", arguments=None):
    return [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": json.dumps(
                            arguments or {"to": "deepseek", "message": "Inspect files"}
                        ),
                    },
                },
            ],
        },
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(value)},
    ]


ACK = {"delivered": True, "to": "worker-123", "message_id": "direct-123"}
SNAPSHOT = {
    "graph_id": "group-1",
    "creatures": [{"creature_id": "worker-123", "status": "busy"}],
    "channels": [],
    "output_edges": [],
}


class EventWaitTests(unittest.IsolatedAsyncioTestCase):
    async def test_receipts_wait_locally_and_real_events_and_errors_reach_all_models(
        self,
    ):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "fake-cli"
            script = """import json,pathlib,sys
sys.stdin.read()
path=pathlib.Path('model-calls')
path.write_text(path.read_text(encoding="utf-8")+'1' if path.exists() else '1')
answer=json.dumps({'answer':'MODEL_CALLED','tool_calls':[]})
if '--input-format' in sys.argv:
    result={'event':'result','result':{'status':'SUCCESS','response':answer,'usage':{'input_tokens':7,'output_tokens':3}}}
else:
    result={'type':'result','subtype':'success','result':answer,'usage':{'input_tokens':7,'output_tokens':3}}
print(json.dumps(result))
"""
            executable.write_text(f"#!{sys.executable}\n" + script, encoding="utf-8")
            executable.chmod(0o755)
            calls = Path(directory) / "model-calls"
            for provider_type in [
                QoderCoordinatorProvider,
                CursorCoordinatorProvider,
                AgyCoordinatorProvider,
            ]:
                with self.subTest(provider=provider_type.__name__):
                    provider = provider_type(
                        LLMConfig(
                            "test-model",
                            extra={
                                "cli_executable": str(executable),
                                "cli_cwd": directory,
                                "coordinator_workers": ["deepseek", "reviewer"],
                            },
                        )
                    )
                    history = [
                        {"role": "user", "content": "Inspect files"}
                    ] + tool_round("group_send", ACK)
                    before = calls.read_text(encoding="utf-8") if calls.exists() else ""
                    result = await provider.chat_complete(history, tools=[SEND, STATUS])
                    self.assertIn("调度器", result.content)
                    self.assertEqual(
                        calls.read_text(encoding="utf-8") if calls.exists() else "",
                        before,
                    )
                    self.assertEqual(provider.last_tool_calls, [])
                    self.assertEqual(provider.last_usage["total_tokens"], 0)
                    batch = tool_round("group_send", ACK)
                    second_send = tool_round(
                        "group_send",
                        {
                            "delivered": True,
                            "to": "worker-456",
                            "message_id": "direct-456",
                        },
                        "send-2",
                        {"to": "reviewer", "message": "Review the result"},
                    )
                    batch[0]["tool_calls"].extend(second_send[0]["tool_calls"])
                    batch.append(second_send[1])
                    response = await provider.chat_complete(
                        history[:1] + batch, tools=[SEND, STATUS]
                    )
                    self.assertIn("reviewer", response.content)
                    self.assertEqual(
                        calls.read_text(encoding="utf-8") if calls.exists() else "",
                        before,
                    )

                    for suffix in [
                        [
                            {
                                "role": "user",
                                "content": "[from deepseek] Actual report: done",
                            }
                        ],
                        [{"role": "user", "content": "Change the task and continue"}],
                        [
                            {
                                "role": "user",
                                "content": "[from deepseek] Error: file was not readable",
                            }
                        ],
                    ]:
                        response = await provider.chat_complete(
                            history + suffix, tools=[SEND, STATUS]
                        )
                        self.assertEqual(response.content, "MODEL_CALLED")
                        self.assertEqual(provider.last_usage["total_tokens"], 10)
                    bad_rounds = [
                        tool_round(
                            "group_send", {"delivered": False, "error": "not running"}
                        ),
                        tool_round(
                            "group_send",
                            {
                                "delivered": 1,
                                "to": "worker-123",
                                "message_id": "direct-123",
                            },
                        ),
                        tool_round("group_send", {"delivered": True}),
                        tool_round("unknown_tool", ACK),
                    ]
                    failed_batch = json.loads(json.dumps(batch))
                    failed_batch[-1]["content"] = json.dumps(
                        {"error": "receiver stopped"}
                    )
                    bad_rounds.append(failed_batch)
                    # A status snapshot contains information beyond a send receipt.
                    mixed = tool_round("group_send", ACK)
                    status = tool_round("group_status", SNAPSHOT, "status-1")
                    mixed[0]["tool_calls"].extend(status[0]["tool_calls"])
                    mixed.append(status[1])
                    bad_rounds.append(mixed)
                    mismatch = tool_round("group_send", ACK)
                    mismatch[-1]["tool_call_id"] = "unmatched"
                    bad_rounds.append(mismatch)
                    for invalid_call in [None, {"id": "send-1", "function": None}]:
                        malformed = tool_round("group_send", ACK)
                        malformed[0]["tool_calls"] = [invalid_call]
                        bad_rounds.append(malformed)
                    malformed = tool_round("group_send", ACK)
                    malformed[-1]["content"] = [{"type": "text", "text": None}]
                    self.assertIsNone(local_wait(malformed, [SEND, STATUS]))
                    for bad in bad_rounds:
                        response = await provider.chat_complete(
                            history[:1] + bad, tools=[SEND, STATUS]
                        )
                        self.assertEqual(response.content, "MODEL_CALLED")
                    # A fresh user event between the call and receipt must not disappear.
                    interleaved = (
                        history[:-1]
                        + [{"role": "user", "content": "New urgent instruction"}]
                        + history[-1:]
                    )
                    self.assertEqual(
                        (
                            await provider.chat_complete(
                                interleaved, tools=[SEND, STATUS]
                            )
                        ).content,
                        "MODEL_CALLED",
                    )

                    first = tool_round(
                        "group_status", SNAPSHOT, "status-1", {"include_history": False}
                    )
                    second = tool_round(
                        "group_status", SNAPSHOT, "status-2", {"include_history": False}
                    )
                    before = calls.read_text(encoding="utf-8")
                    repeated = await provider.chat_complete(
                        history[:1] + first + second, tools=[SEND, STATUS]
                    )
                    self.assertIn("调度器", repeated.content)
                    self.assertEqual(calls.read_text(encoding="utf-8"), before)
                    self.assertEqual(provider.last_usage["total_tokens"], 0)
                    changed = tool_round(
                        "group_status",
                        {
                            **SNAPSHOT,
                            "creatures": [
                                {"creature_id": "worker-123", "status": "error"}
                            ],
                        },
                        "status-2",
                        {},
                    )
                    self.assertEqual(
                        (
                            await provider.chat_complete(
                                history[:1] + first + changed, tools=[SEND, STATUS]
                            )
                        ).content,
                        "MODEL_CALLED",
                    )
                    self.assertEqual(
                        (
                            await provider.chat_complete(
                                history[:1]
                                + first
                                + [{"role": "user", "content": "Status now?"}]
                                + second,
                                tools=[SEND, STATUS],
                            )
                        ).content,
                        "MODEL_CALLED",
                    )
                    await provider.close()

    async def test_dispatch_parks_without_model_calls_until_worker_report(self):
        with TemporaryDirectory() as directory:
            root_cli = Path(directory) / "root-cli"
            worker_cli = Path(directory) / "worker-cli"
            root_code = """import json,pathlib,sys
messages=json.loads(sys.stdin.read().split('\\n',1)[1])['messages']
counter=pathlib.Path('root-calls')
counter.write_text(counter.read_text(encoding="utf-8")+'1' if counter.exists() else '1')
reported=any(m['role']=='user' and 'REPORT_READY' in str(m.get('content','')) for m in messages)
dispatched=any(m.get('tool_calls') for m in messages)
if reported:
    decision={'answer':'EVENT_SUMMARY_OK REPORT_READY','tool_calls':[]}
elif dispatched:
    raise AssertionError('A dispatch receipt must not call the model')
else:
    decision={'answer':'','tool_calls':[{'name':'group_send','arguments':{'to':'deepseek','message':'Inspect and report'}}]}
print(json.dumps({'type':'result','subtype':'success','result':json.dumps(decision)}))
"""
            worker_code = """import json,pathlib,time
pathlib.Path('worker-started').write_text('1')
while not pathlib.Path('release-worker').exists():time.sleep(.01)
print(json.dumps({'type':'result','subtype':'success','result':'REPORT_READY: actual worker report'}))
"""
            for path, code in [(root_cli, root_code), (worker_cli, worker_code)]:
                path.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
                path.chmod(0o755)

            def builder(config, **kwargs):
                is_root = config.name == "root"
                profile = (
                    get_preset("qwen4-max", "qoder-coordinator")
                    if is_root
                    else get_preset("deepseek-v4.1-flash-max-1m", "qoder-cli")
                )
                profile.extra_body = {
                    **profile.extra_body,
                    "cli_executable": str(root_cli if is_root else worker_cli),
                    "cli_cwd": directory,
                }
                llm = (LegacyQoder if is_root else QoderCLIProvider).from_profile(
                    profile
                )
                return build_creature(config, llm=llm, io="headless", **kwargs)

            async with Terrarium(pwd=directory) as engine:
                await engine.apply_recipe(
                    "@local-cli/terrariums/qoder_duo",
                    creature_builder=builder,
                    session=False,
                )
                root = next(c for c in engine.list_creatures() if c.name == "root")
                worker = next(
                    c for c in engine.list_creatures() if c.name == "deepseek"
                )
                old = root.agent.llm
                history = root.agent.controller.conversation
                selector = root.agent.llm_identifier()
                wires = engine.list_output_wiring(worker)
                with self.assertRaises(KeyError):
                    await refresh_event_wait(engine, root.graph_id, "unknown-member")
                with self.assertRaises(ValueError):
                    await refresh_event_wait(engine, root.graph_id, worker.creature_id)
                async with root.agent._processing_lock:
                    with self.assertRaises(RoleBusyError):
                        await refresh_event_wait(
                            engine, root.graph_id, root.creature_id
                        )
                self.assertIs(root.agent.llm, old)
                # A working peer must not prevent refreshing the idle coordinator.
                async with worker.agent._processing_lock:
                    refreshed = await refresh_event_wait(
                        engine, root.graph_id, root.creature_id
                    )
                    self.assertTrue(worker.agent._processing_lock.locked())
                self.assertTrue(refreshed["changed"])
                self.assertIsInstance(root.agent.llm, QoderCoordinatorProvider)
                self.assertEqual(root.agent.llm_identifier(), selector)
                self.assertIs(root.agent.controller.conversation, history)
                self.assertEqual(root.agent.llm.executable, str(root_cli))
                self.assertEqual(engine.list_output_wiring(worker), wires)
                refreshed = await refresh_event_wait(
                    engine, root.graph_id, root.creature_id
                )
                self.assertFalse(refreshed["changed"])
                result = await root.run(
                    "Delegate an inspection and summarize its report", timeout=10
                )
                self.assertIn("调度器", result.text)
                for _ in range(100):
                    if Path(directory, "worker-started").exists():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(Path(directory, "worker-started").exists())
                self.assertEqual(
                    Path(directory, "root-calls").read_text(encoding="utf-8"), "1"
                )
                await asyncio.sleep(0.1)
                self.assertEqual(
                    Path(directory, "root-calls").read_text(encoding="utf-8"), "1"
                )
                Path(directory, "release-worker").touch()
                for _ in range(300):
                    if any(
                        "EVENT_SUMMARY_OK" in str(m.to_dict().get("content", ""))
                        for m in root.agent.controller.conversation.get_messages()
                    ):
                        break
                    await asyncio.sleep(0.01)
                else:
                    self.fail("The worker report did not wake the coordinator")
                self.assertEqual(
                    Path(directory, "root-calls").read_text(encoding="utf-8"), "11"
                )
