import asyncio
import unittest
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from kohakuterrarium import Terrarium
from kohakuterrarium.testing.llm import ScriptedLLM, ScriptEntry
from kohakuterrarium.studio.attach._event_stream import StreamOutput

from local_cli.member_names import rename_member
from local_cli.role_state import coordinator_workers, read_role
from local_cli.runtime_roles import RoleBusyError, graph_roles, update_role


class MemberNameTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_renames_preserve_roles_retarget_wires_and_reject_busy_or_duplicate(
        self,
    ):
        with TemporaryDirectory() as directory:
            async with Terrarium(pwd=directory) as engine:
                lead = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="chief",
                    io="headless",
                    session=False,
                )
                worker = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="worker",
                    graph=lead.graph_id,
                    io="headless",
                    session=False,
                )
                other = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="other",
                    io="headless",
                    session=False,
                )
                await update_role(
                    engine, lead.graph_id, lead.creature_id, "lead", "Plan and review"
                )
                await update_role(
                    engine,
                    lead.graph_id,
                    worker.creature_id,
                    "reviewer",
                    "Review tests/",
                )
                await engine.wire_output(
                    worker, {"to": "chief", "prompt": "Review result: {content}"}
                )
                await engine.connect(lead, worker, channel="tasks")
                original = graph_roles(engine, lead.graph_id)
                for bad in [
                    "",
                    " \n ",
                    "bad:name",
                    "bad\nname",
                    "x" * 129,
                    "chief",
                    "root",
                ]:
                    with self.subTest(name=bad), self.assertRaises(ValueError):
                        await rename_member(
                            engine, lead.graph_id, worker.creature_id, bad
                        )
                    self.assertEqual(graph_roles(engine, lead.graph_id), original)
                with self.assertRaises(KeyError):
                    await rename_member(engine, lead.graph_id, other.creature_id, "new")
                async with lead.agent._processing_lock:
                    with self.assertRaises(RoleBusyError):
                        await rename_member(
                            engine, lead.graph_id, worker.creature_id, "reviewer"
                        )
                cid = worker.creature_id
                history = worker.agent.controller.conversation
                model = worker.agent.llm
                await rename_member(engine, lead.graph_id, cid, " 测试审查者 ")
                self.assertEqual(worker.name, "测试审查者")
                self.assertEqual(worker.creature_id, cid)
                self.assertIs(worker.agent.controller.conversation, history)
                self.assertIs(worker.agent.llm, model)
                self.assertEqual(
                    read_role(worker.agent.config.system_prompt)["instructions"],
                    "Review tests/",
                )
                self.assertEqual(
                    coordinator_workers(
                        lead.agent.controller.conversation.get_messages(),
                        lead.agent.llm.config.extra,
                        [],
                    ),
                    ["测试审查者"],
                )
                trigger = next(
                    t
                    for t in worker.agent.trigger_manager._triggers.values()
                    if getattr(t, "channel_name", None) == "tasks"
                )
                self.assertEqual(trigger.subscriber_id, "测试审查者_tasks")
                self.assertIn(
                    "channel_测试审查者_tasks", worker.agent.trigger_manager._triggers
                )
                self.assertEqual(trigger.ignore_sender, "测试审查者")
                await rename_member(engine, lead.graph_id, lead.creature_id, "项目调度")
                self.assertEqual(
                    read_role(worker.agent.config.system_prompt)["reports_to"],
                    "项目调度",
                )
                wires = engine.list_output_wiring(worker)
                self.assertTrue(all(w["to"] == lead.creature_id for w in wires))
                self.assertIn("Review result: {content}", [w["prompt"] for w in wires])
                self.assertIn("测试审查者", lead.agent.get_system_prompt())
                self.assertEqual(other.name, "other")
                # A matching name in a different group is allowed.
                await rename_member(
                    engine, other.graph_id, other.creature_id, "测试审查者"
                )
                self.assertEqual(other.name, "测试审查者")
                self.assertEqual(
                    await rename_member(engine, lead.graph_id, cid, "测试审查者"),
                    graph_roles(engine, lead.graph_id),
                )

    async def test_history_tokens_search_and_saved_session_survive_renaming(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "names.kohakutr"
            llm = ScriptedLLM(
                [
                    ScriptEntry(
                        "Before rename: KEEP_CONTEXT_ALPHA",
                        usage={
                            "prompt_tokens": 7,
                            "completion_tokens": 3,
                            "total_tokens": 10,
                        },
                    ),
                    ScriptEntry(
                        "After rename: KEEP_CONTEXT_BETA",
                        usage={
                            "prompt_tokens": 4,
                            "completion_tokens": 2,
                            "total_tokens": 6,
                        },
                    ),
                ]
            )
            async with Terrarium(pwd=directory) as engine:
                worker = await engine.add_creature(
                    "@local-cli/creatures/qoder",
                    name="worker",
                    llm=llm,
                    io="headless",
                    session=path,
                )
                frames = asyncio.Queue()
                worker.agent.output_router.add_secondary(
                    StreamOutput("worker", frames, deque(), agent=worker.agent)
                )
                await worker.run("Please plan KEEP_CONTEXT_ALPHA")
                while not frames.empty():
                    frames.get_nowait()
                store = engine._session_stores[worker.graph_id]
                before = store.get_events("worker")
                before_usage = store.load_token_usage("worker")
                store.save_state("worker", scratchpad={"plan": "preserve this"})
                store.save_subagent(
                    "worker", "inspector", 0, {"job_id": "completed-job"}
                )
                store.save_state("occupied", turn_count=3)
                with self.assertRaises(ValueError):
                    await rename_member(
                        engine, worker.graph_id, worker.creature_id, "occupied"
                    )
                self.assertEqual(worker.name, "worker")
                self.assertEqual(store.get_events("worker"), before)
                await rename_member(
                    engine, worker.graph_id, worker.creature_id, "实现工程师"
                )
                self.assertEqual(llm.call_count, 1, "Renaming must not call a model")
                self.assertEqual(store.get_events("实现工程师"), before)
                self.assertEqual(store.get_events("worker"), [])
                self.assertEqual(store.load_token_usage("实现工程师"), before_usage)
                self.assertEqual(
                    store.load_scratchpad("实现工程师"), {"plan": "preserve this"}
                )
                self.assertEqual(
                    store.list_subagent_runs(parent="实现工程师")[0]["job_id"],
                    "completed-job",
                )
                hits = store.search("KEEP_CONTEXT_ALPHA")
                self.assertTrue(hits)
                self.assertTrue(all(h["meta"]["agent"] == "实现工程师" for h in hits))
                rollup_agents = [
                    row["agent"] for row in store.list_turn_rollups("实现工程师")
                ]
                await worker.run("Continue using KEEP_CONTEXT_ALPHA")
                self.assertEqual(llm.call_count, 2)
                self.assertIn("KEEP_CONTEXT_ALPHA", str(llm.call_log[-1]))
                live_sources = []
                while not frames.empty():
                    live_sources.append(frames.get_nowait()["source"])
                self.assertTrue(live_sources)
                self.assertEqual(
                    (set(rollup_agents), set(live_sources)),
                    ({"实现工程师"}, {"实现工程师"}),
                )
            restored = await Terrarium.resume(
                path, llm=ScriptedLLM(["RESUMED_CONTEXT_OK"])
            )
            try:
                worker = next(
                    c for c in restored.list_creatures() if c.name == "实现工程师"
                )
                self.assertEqual(worker.name, "实现工程师")
                content = str(
                    [
                        m.to_dict()
                        for m in worker.agent.controller.conversation.get_messages()
                    ]
                )
                self.assertIn("KEEP_CONTEXT_ALPHA", content)
                self.assertIn("KEEP_CONTEXT_BETA", content)
                await rename_member(
                    restored, worker.graph_id, worker.creature_id, "worker"
                )
                self.assertEqual(worker.name, "worker")
                self.assertIn(
                    "KEEP_CONTEXT_ALPHA",
                    str(restored._session_stores[worker.graph_id].get_events("worker")),
                )
            finally:
                await restored.shutdown()
