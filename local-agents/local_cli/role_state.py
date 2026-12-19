"""Persist role assignments in the declarative prompt, alongside session snapshots."""

import json
import re

from kohakuterrarium.terrarium.tools.context import compute_group, resolve_group_context

BLOCK = re.compile(r"(?m)^\[KT_TEAM_ROLE\]\n([^\n]+)\n\[/KT_TEAM_ROLE\]\n?")


def read_role(prompt):
    match = BLOCK.search(prompt or "")
    if match:
        try:
            value = json.loads(match[1])
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
    return {}


def role_prompt(prompt, assignment):
    base = BLOCK.sub("", prompt or "").rstrip()
    data = json.dumps(assignment, ensure_ascii=False)
    return f"{base}\n\n[KT_TEAM_ROLE]\n{data}\n[/KT_TEAM_ROLE]\n"


def coordinator_workers(messages, options, default, *, context=None):
    """Resolve live group members, or the configured roster for standalone providers."""
    if context is not None:
        group = resolve_group_context(context)
        return sorted(
            creature.name
            for creature in compute_group(group).values()
            if creature.creature_id != group.caller.creature_id
        )
    if "coordinator_workers" in options:
        return options["coordinator_workers"]
    for message in messages:
        data = message if isinstance(message, dict) else message.to_dict()
        if data.get("role") == "system" and isinstance(data.get("content"), str):
            saved = read_role(data["content"])
            if saved.get("role") == "lead" and "workers" in saved:
                return saved["workers"]
    return default
