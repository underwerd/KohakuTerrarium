"""Rename one idle group member and keep its team references coherent."""

import asyncio
from contextlib import AsyncExitStack

from kohakuterrarium.core.config.serde import pack_agent_config
from kohakuterrarium.terrarium.creature.host import apply_creature_name
from kohakuterrarium.terrarium.events import EngineEvent, EventKind
from kohakuterrarium.terrarium.graph.identity import ensure_graph_name_available
from kohakuterrarium.terrarium.wiring.wiring import output_edge_id

from local_cli.name_history import rename_namespace
from local_cli.role_state import read_role, role_prompt
from local_cli.runtime_roles import RoleBusyError, graph_roles, members


async def rename_member(engine, group_id, creature_id, name):
    # An accepted store operation survives request cancellation; retain turn locks too.
    return await asyncio.shield(_rename_member(engine, group_id, creature_id, name))


async def _rename_member(engine, group_id, creature_id, name):
    if not isinstance(name, str):
        raise ValueError("Name must be text")
    name = name.strip()
    if not name or len(name) > 128 or any(ord(ch) < 32 or ch == ":" for ch in name):
        raise ValueError("Use 1–128 characters without colons or control characters")
    group = members(engine, group_id)
    target = next((c for c in group if c.creature_id == creature_id), None)
    if target is None:
        raise KeyError("Agent is not a member of this group")
    if name == "root" and not target.is_privileged:
        raise ValueError("The name root is reserved for the group lead")
    ensure_graph_name_available(
        engine._topology,
        engine._creatures,
        graph_id=group_id,
        name=name,
        exclude_id=creature_id,
    )
    if target.name == name:
        await engine.checkpoint_graph(group_id)
        return graph_roles(engine, group_id)
    if any(
        c.agent._processing_lock.locked() or c.agent.executor.get_pending_count()
        for c in group
    ):
        raise RoleBusyError(
            "A group member is busy. Wait for its current work to finish, then retry."
        )
    async with AsyncExitStack() as stack:
        for creature in group:
            await stack.enter_async_context(creature.agent._processing_lock)
        old = target.name
        store = engine._session_stores.get(group_id)
        if store is not None:
            await store.run(rename_namespace, store, old, name)
        apply_creature_name(target, name)
        for output in target.agent.output_router._secondary_outputs:
            if (
                getattr(output, "_agent", None) is target.agent
                and getattr(output, "_src", None) == old
            ):
                output._src = name
        for creature in group:
            agent = creature.agent
            meta = read_role(agent.config.system_prompt)
            if meta.get("reports_to") == old:
                meta["reports_to"] = name
            for options in (
                meta,
                agent.config.extra_body,
                getattr(getattr(agent.llm, "config", None), "extra", {}),
            ):
                key = "workers" if options is meta else "coordinator_workers"
                if isinstance(options.get(key), list):
                    options[key] = [
                        name if worker == old else worker for worker in options[key]
                    ]
            if agent.llm_identifier().partition("/")[0].endswith("-coordinator"):
                workers = agent.config.extra_body.get(
                    "coordinator_workers",
                    meta.get("workers", [c.name for c in group if c is not creature]),
                )
                agent.config.extra_body["coordinator_workers"] = workers
                agent.llm.config.extra["coordinator_workers"] = workers
                meta.update(role="lead", workers=workers)
            for edge in agent.config.output_wiring:
                if edge.to == old:
                    previous = output_edge_id(edge)
                    edge.to = creature_id
                    if meta.get("report_wire") == previous:
                        meta["report_wire"] = output_edge_id(edge)
            manager = agent.trigger_manager
            for trigger_id, trigger in list(manager._triggers.items()):
                if getattr(trigger, "filter_sender", None) == old:
                    trigger.filter_sender = name
                if creature is target:
                    if getattr(trigger, "ignore_sender", None) == old:
                        trigger.ignore_sender = name
                    subscriber = getattr(trigger, "subscriber_id", None)
                    if isinstance(subscriber, str) and (
                        subscriber == old or subscriber.startswith(old + "_")
                    ):
                        trigger.subscriber_id = name + subscriber[len(old) :]
                        subscription = getattr(trigger, "_subscription", None)
                        if subscription is not None:
                            subscription.unsubscribe()
                            channel = trigger._registry.get_or_create(
                                trigger.channel_name
                            )
                            trigger._subscription = channel.subscribe(
                                trigger.subscriber_id
                            )
                    if trigger_id.startswith("channel_" + old + "_"):
                        new_id = "channel_" + name + trigger_id[len("channel_" + old) :]
                        manager._triggers[new_id] = manager._triggers.pop(trigger_id)
                        if trigger_id in manager._tasks:
                            manager._tasks[new_id] = manager._tasks.pop(trigger_id)
            if meta:
                agent.config.system_prompt = role_prompt(
                    agent.config.system_prompt, meta
                )
            agent.refresh_system_prompt()
            creature.config_snapshot = pack_agent_config(agent.config)
        for creature in group:
            await engine._runtime_prompt.refresh_creature(creature)
        await engine.checkpoint_graph(group_id)
        engine._emit(
            EngineEvent(
                kind=EventKind.TOPOLOGY_CHANGED,
                graph_id=group_id,
                payload={"affected": [c.creature_id for c in group]},
            )
        )
    return graph_roles(engine, group_id)
