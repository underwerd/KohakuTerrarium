import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from kohakuterrarium import Terrarium
from kohakuterrarium.llm.base import ToolSchema

from local_cli.role_state import coordinator_workers, read_role
from local_cli.member_names import rename_member
from local_cli.runtime_roles import RoleBusyError, graph_roles, update_role


class RuntimeRoleTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_roles_busy_rejection_leader_replacement_and_wires(self):
        with TemporaryDirectory() as directory:
            async with Terrarium(pwd=directory) as engine:
                first = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="chief",
                    io="headless",
                    session=False,
                )
                worker = await engine.add_creature(
                    "@local-cli/creatures/qoder-deepseek",
                    name="worker",
                    graph=first.graph_id,
                    io="headless",
                    session=False,
                )
                other = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="other",
                    io="headless",
                    session=False,
                )
                # A recipe/user may already have wired reports before role editing.
                await engine.wire_output(
                    worker, {"to": first.creature_id, "with_content": True}
                )
                before = graph_roles(engine, first.graph_id)
                with self.assertRaises(KeyError):
                    await update_role(
                        engine,
                        first.graph_id,
                        other.creature_id,
                        "reviewer",
                        "wrong group",
                    )
                self.assertEqual(before, graph_roles(engine, first.graph_id))
                with self.assertRaises(ValueError):
                    await update_role(
                        engine, first.graph_id, worker.creature_id, [], "invalid role"
                    )
                async with worker.agent._processing_lock:
                    with self.assertRaises(RoleBusyError):
                        await update_role(
                            engine,
                            first.graph_id,
                            first.creature_id,
                            "lead",
                            "Plan changes",
                        )
                self.assertEqual(before, graph_roles(engine, first.graph_id))
                base = first.agent.config.system_prompt
                await update_role(
                    engine, first.graph_id, first.creature_id, "lead", "Plan changes"
                )
                self.assertTrue(
                    first.agent.llm_identifier().startswith("qoder-coordinator/")
                )
                self.assertEqual(
                    first.agent.llm.config.extra["coordinator_workers"], ["worker"]
                )
                self.assertIn(base, first.agent.config.system_prompt)
                self.assertEqual(first.agent.controller.config.tool_format, "native")
                self.assertEqual(
                    engine.list_output_wiring(worker)[0]["to"], first.creature_id
                )
                send = ToolSchema(
                    "group_send",
                    "Send a task",
                    {
                        "type": "object",
                        "properties": {
                            "to": {"type": "string"},
                            "message": {"type": "string"},
                        },
                        "required": ["to", "message"],
                    },
                )
                original_model = first.agent.llm_identifier()
                await first.start()
                for model in (
                    "qoder-coordinator/qwen4-max",
                    "agy-coordinator/gemini-4-argon-high",
                    "cursor-coordinator/grok-4.7-high",
                ):
                    with self.subTest(model=model):
                        newcomer = await engine.add_creature(
                            "@local-cli/creatures/qoder",
                            name="codex-2",
                            graph=first.graph_id,
                            io="headless",
                            session=False,
                        )
                        first.agent.switch_model(model)
                        provider = first.agent.llm
                        provider.config.extra["coordinator_workers"] = [
                            "worker",
                            "other",
                        ]
                        messages = await first.agent.plugins.run_pre_hooks(
                            "pre_llm_call",
                            first.agent.controller.conversation.get_messages(),
                            tools=[send],
                        )
                        decision = json.dumps(
                            {
                                "answer": "",
                                "tool_calls": [
                                    {
                                        "name": "group_send",
                                        "arguments": {
                                            "to": "codex-2",
                                            "message": "Offline check",
                                        },
                                    }
                                ],
                            }
                        )
                        with patch.object(
                            provider, "_invoke", AsyncMock(return_value=(decision, {}))
                        ) as invoke:
                            await provider.chat_complete(messages, tools=[send])
                            self.assertIn(
                                '"codex-2"',
                                invoke.call_args.kwargs["output_instruction"],
                            )
                        self.assertEqual(
                            provider.last_tool_calls[0].parsed_arguments()["to"],
                            "codex-2",
                        )
                        for target in ("other", "missing", "chief"):
                            invalid = json.loads(decision)
                            invalid["tool_calls"].append(
                                {
                                    "name": "group_send",
                                    "arguments": {"to": target, "message": "Reject"},
                                }
                            )
                            with (
                                patch.object(
                                    provider,
                                    "_invoke",
                                    AsyncMock(return_value=(json.dumps(invalid), {})),
                                ),
                                self.assertRaisesRegex(ValueError, "unknown worker"),
                            ):
                                await provider.chat_complete(messages, tools=[send])
                            self.assertEqual(provider.last_tool_calls, [])

                        async def add_during_response(*args, **kwargs):
                            await engine.add_creature(
                                "@local-cli/creatures/qoder",
                                name="late-worker",
                                graph=first.graph_id,
                                io="headless",
                                session=False,
                            )
                            return decision.replace("codex-2", "late-worker"), {}

                        with patch.object(
                            provider,
                            "_invoke",
                            AsyncMock(side_effect=add_during_response),
                        ):
                            await provider.chat_complete(messages, tools=[send])
                        self.assertEqual(
                            provider.last_tool_calls[0].parsed_arguments()["to"],
                            "late-worker",
                        )

                        async def rename_during_response(*args, **kwargs):
                            await rename_member(
                                engine,
                                first.graph_id,
                                newcomer.creature_id,
                                "codex-new",
                            )
                            return decision.replace("codex-2", "codex-new"), {}

                        with patch.object(
                            provider,
                            "_invoke",
                            AsyncMock(side_effect=rename_during_response),
                        ):
                            await provider.chat_complete(messages, tools=[send])
                        self.assertEqual(
                            provider.last_tool_calls[0].parsed_arguments()["to"],
                            "codex-new",
                        )
                        with (
                            patch.object(
                                provider,
                                "_invoke",
                                AsyncMock(return_value=(decision, {})),
                            ),
                            self.assertRaisesRegex(ValueError, "unknown worker"),
                        ):
                            await provider.chat_complete(messages, tools=[send])
                        self.assertEqual(provider.last_tool_calls, [])
                        late = next(
                            c
                            for c in engine.list_creatures()
                            if c.name == "late-worker"
                        )

                        async def remove_during_response(*args, **kwargs):
                            await engine.remove_creature(late.creature_id, split=False)
                            return decision.replace("codex-2", "late-worker"), {}

                        with (
                            patch.object(
                                provider,
                                "_invoke",
                                AsyncMock(side_effect=remove_during_response),
                            ),
                            self.assertRaisesRegex(ValueError, "unknown worker"),
                        ):
                            await provider.chat_complete(messages, tools=[send])
                        self.assertEqual(provider.last_tool_calls, [])
                        await engine.remove_creature(newcomer.creature_id, split=False)
                first.agent.switch_model(original_model)
                await update_role(
                    engine,
                    first.graph_id,
                    worker.creature_id,
                    "reviewer",
                    "Only review tests/.",
                )
                self.assertEqual(len(engine.list_output_wiring(worker)), 1)
                self.assertIn("Only review tests/.", worker.agent.get_system_prompt())
                self.assertEqual(
                    graph_roles(engine, other.graph_id)["members"][0]["role"], "custom"
                )
                self.assertEqual(engine.list_output_wiring(other), [])
                await update_role(
                    engine,
                    first.graph_id,
                    worker.creature_id,
                    "lead",
                    "New coordinator",
                )
                roles = graph_roles(engine, first.graph_id)["members"]
                self.assertEqual(
                    [r["name"] for r in roles if r["role"] == "lead"], ["worker"]
                )
                self.assertTrue(first.agent.llm_identifier().startswith("qoder-cli/"))
                self.assertTrue(
                    worker.agent.llm_identifier().startswith("qoder-coordinator/")
                )
                self.assertEqual(engine.list_output_wiring(worker), [])
                self.assertEqual(
                    engine.list_output_wiring(first)[0]["to"], worker.creature_id
                )
                self.assertEqual(
                    read_role(first.agent.config.system_prompt)["role"], "executor"
                )

    async def test_roles_and_model_parameters_survive_saved_session(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "roles.kohakutr"
            async with Terrarium(pwd=directory) as engine:
                first = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="chief",
                    io="headless",
                    session=path,
                    llm="qoder-cli/qwen4-max@reasoning=xhigh,context=400k",
                )
                worker = await engine.add_creature(
                    "@local-cli/creatures/qoder-deepseek",
                    name="worker",
                    graph=first.graph_id,
                    io="headless",
                )
                await update_role(
                    engine,
                    first.graph_id,
                    first.creature_id,
                    "lead",
                    "Coordinate this group",
                )
                await update_role(
                    engine,
                    first.graph_id,
                    worker.creature_id,
                    "reviewer",
                    "Review src/ only",
                )
                await rename_member(
                    engine, first.graph_id, first.creature_id, "项目调度"
                )
                await rename_member(
                    engine, first.graph_id, worker.creature_id, "测试审查者"
                )
                saved = graph_roles(engine, first.graph_id)
            restored = await Terrarium.resume(path)
            try:
                group = restored.list_graphs()[0]
                actual = graph_roles(restored, group.graph_id)
                self.assertEqual(actual["members"], saved["members"])
                leader = next(
                    c for c in restored.list_creatures() if c.name == "项目调度"
                )
                self.assertIn("context=400k", leader.agent.llm_identifier())
                self.assertIn("reasoning=xhigh", leader.agent.llm_identifier())
                self.assertEqual(
                    coordinator_workers(
                        leader.agent.controller.conversation.get_messages(),
                        leader.agent.llm.config.extra,
                        [],
                    ),
                    ["测试审查者"],
                )
                self.assertEqual(leader.agent.controller.config.tool_format, "native")
            finally:
                await restored.shutdown()
