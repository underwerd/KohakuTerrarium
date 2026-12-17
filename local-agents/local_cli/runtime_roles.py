"""Edit roles within one live graph, preserving conversations and unrelated groups."""

from contextlib import AsyncExitStack
from copy import deepcopy

from kohakuterrarium.core.config.serde import pack_agent_config
from kohakuterrarium.llm.profiles.resolve import get_preset

from local_cli.role_state import read_role, role_prompt
from local_cli.teams import ROLES, TYPES

COORDINATORS = {v["provider"]: v["coordinator"] for v in TYPES.values()}
WORKERS = {value: key for key, value in COORDINATORS.items()}


class RoleBusyError(RuntimeError):
    """A running turn must finish before its role can be changed."""


def members(engine, graph_id):
    graph = engine.get_graph(graph_id)
    return [engine.get_creature(cid) for cid in sorted(graph.creature_ids)]


def assignment(creature):
    agent = creature.agent
    data = read_role(agent.config.system_prompt)
    selector = agent.llm_identifier()
    provider = selector.partition("/")[0]
    inferred = (
        "lead"
        if provider in {"qoder-coordinator", "agy-coordinator", "cursor-coordinator"}
        else "custom"
    )
    return {
        "id": creature.creature_id,
        "name": creature.name,
        "role": data.get("role", inferred),
        "instructions": data.get("instructions", ""),
        "reports_to": data.get("reports_to", ""),
        "model": selector,
    }


def graph_roles(engine, graph_id):
    return {
        "group_id": graph_id,
        "members": [assignment(c) for c in members(engine, graph_id)],
    }


def _selector(creature, lead, has_workers):
    current = creature.agent.llm_identifier()
    provider, slash, model = current.partition("/")
    if not slash or provider not in (set(COORDINATORS) | set(WORKERS)):
        return current
    base = WORKERS.get(provider, provider)
    target = COORDINATORS[base] if lead and has_workers else base
    if target == provider:
        return current
    if get_preset(model, target) is None:
        raise ValueError(f"Model does not support this role: {target}/{model}")
    return f"{target}/{model}"


async def update_role(engine, graph_id, creature_id, role, instructions):
    if not isinstance(role, str) or role not in ROLES:
        raise ValueError("Unknown team role")
    if not isinstance(instructions, str) or len(instructions) > 10000:
        raise ValueError("Role instructions must be text, up to 10000 characters")
    group = members(engine, graph_id)
    targets = [c for c in group if creature_id in {c.creature_id, c.name}]
    if len(targets) != 1:
        raise KeyError("Agent is not a member of this group")
    target = targets[0]
    drafts = {c.creature_id: assignment(c) for c in group}
    previous_leads = {
        c.creature_id for c in group if drafts[c.creature_id]["role"] == "lead"
    }
    drafts[target.creature_id].update(role=role, instructions=instructions)
    if role == "lead":
        for cid, item in drafts.items():
            if cid != target.creature_id and item["role"] == "lead":
                item["role"] = "executor"
    leads = [c for c in group if drafts[c.creature_id]["role"] == "lead"]
    if len(leads) > 1:
        raise ValueError("Select one lead for this group")
    lead = leads[0] if leads else None
    selectors = {c.creature_id: _selector(c, c is lead, len(group) > 1) for c in group}
    for c in group:
        lock = getattr(c.agent, "_processing_lock", None)
        jobs = getattr(c.agent, "executor", None)
        if (lock and lock.locked()) or (jobs and jobs.get_pending_count()):
            raise RoleBusyError(
                "A group member is busy. Wait for the current work to finish, then retry."
            )

    # Hold the same turn locks the runtime uses, so no turn starts half-way
    # through changing a coordinator and its report wiring.
    async with AsyncExitStack() as stack:
        for c in group:
            lock = getattr(c.agent, "_processing_lock", None)
            if lock is not None:
                await stack.enter_async_context(lock)
        original = {
            c.creature_id: deepcopy(read_role(c.agent.config.system_prompt))
            for c in group
        }
        for c in group:
            agent = c.agent
            meta = drafts[c.creature_id]
            old = original[c.creature_id]
            provider = agent.llm_identifier().partition("/")[0]
            base_format = old.get("base_tool_format", agent.config.tool_format)
            if "base_tool_format" not in old and provider in {
                "qoder-coordinator",
                "agy-coordinator",
                "cursor-coordinator",
            }:
                base_format = "bracket"
            desired = selectors[c.creature_id]
            if desired != agent.llm_identifier():
                agent.switch_model(desired)
            agent.config.llm_profile = desired
            agent.config.tool_format = "native" if c is lead else base_format
            agent.controller.config.tool_format = agent.config.tool_format
            meta["base_tool_format"] = base_format
            meta["guidance"] = ROLES[meta["role"]]
            meta["reports_to"] = lead.name if lead is not None and c is not lead else ""
            if c is lead and desired.partition("/")[0].endswith("-coordinator"):
                workers = [other.name for other in group if other is not lead]
                meta["workers"] = workers
                agent.config.extra_body["coordinator_workers"] = workers
                agent.llm.config.extra["coordinator_workers"] = workers
            else:
                agent.config.extra_body.pop("coordinator_workers", None)
            agent.config.system_prompt = role_prompt(agent.config.system_prompt, meta)
            agent.refresh_system_prompt()
            c.config_snapshot = pack_agent_config(agent.config)
        if lead is not None and not lead.is_privileged:
            await engine.assign_root(lead)
        for c in group:
            meta = drafts[c.creature_id]
            old = original[c.creature_id]
            # Report edges in older recipes have no role metadata. Redirect
            # those defaults too, and never leave a new lead reporting to its
            # own worker, which would form an automatic-output cycle.
            old_targets = {
                name
                for other in group
                if other.creature_id in previous_leads and other is not lead
                for name in (other.name, other.creature_id)
            }
            peers = {
                name
                for other in group
                if other is not c
                for name in (other.name, other.creature_id)
            }
            for edge in engine.list_output_wiring(c):
                if (
                    edge["with_content"]
                    and not edge.get("prompt")
                    and (
                        edge["to"] in old_targets or (c is lead and edge["to"] in peers)
                    )
                ):
                    await engine.unwire_output(c, edge["id"])
            old_wire = old.get("report_wire")
            old_to = old.get("reports_to", "")
            if old_wire and old_to != meta["reports_to"]:
                await engine.unwire_output(c, old_wire)
            if lead is not None and c is not lead:
                existing = [
                    e
                    for e in engine.list_output_wiring(c)
                    if e["to"] in {lead.name, lead.creature_id} and e["with_content"]
                ]
                if existing:
                    if old_wire == existing[0]["id"]:
                        meta["report_wire"] = old_wire
                else:
                    meta["report_wire"] = await engine.wire_output(
                        c, {"to": lead.creature_id, "with_content": True}
                    )
            c.agent.config.system_prompt = role_prompt(
                c.agent.config.system_prompt, meta
            )
            c.agent.refresh_system_prompt()
            c.config_snapshot = pack_agent_config(c.agent.config)
        await engine.checkpoint_graph(graph_id)
    return graph_roles(engine, graph_id)
