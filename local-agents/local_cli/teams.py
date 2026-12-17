"""Compile independently selected CLI models and team roles into recipes."""

import re
from pathlib import Path

import yaml

from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.llm.profiles.resolve import get_preset

TYPES = {
    "qoder": {
        "label": "Qoder CLI",
        "provider": "qoder-cli",
        "coordinator": "qoder-coordinator",
        "base": "qoder",
        "model": "qwen4-max",
    },
    "agy": {
        "label": "agy CLI",
        "provider": "agy-cli",
        "coordinator": "agy-coordinator",
        "base": "agy",
        "model": "gemini-4-argon-high",
    },
    "grok": {
        "label": "Cursor / Grok",
        "provider": "cursor-cli",
        "coordinator": "cursor-coordinator",
        "base": "grok",
        "model": "grok-4.7-high",
    },
    "codex": {
        "label": "Codex",
        "provider": "codex",
        "coordinator": "codex",
        "base": "codex",
        "model": "gpt-6.1-sol",
    },
}
ROLES = {
    "lead": "Lead the team: understand the goal, plan and assign scoped tasks to the configured workers, review their actual evidence, request corrections and report to the user. Each assignment must include workspace, allowed files, constraints, deliverables and checks. Wait for actual reports; dispatch receipts are not completion. Do not repeat a pending assignment. Delegate implementation to workers.",
    "executor": "Implement the assigned task within its file scope. Use your tools to investigate, change files and run relevant checks. Report changed paths, results, failures and unresolved questions. Never claim checks you did not run.",
    "reviewer": "Independently review the assigned changes. Report concrete defects with file paths, evidence, severity and suggested corrections. Run relevant checks when requested. Do not modify files unless the coordinator explicitly assigns a fix.",
    "researcher": "Investigate the assigned question and report findings with file paths, sources and evidence. Distinguish facts from hypotheses. Do not modify project files unless explicitly requested.",
    "custom": "Carry out the assigned role within the task's constraints. Report concrete evidence, completed work, checks and unresolved issues. Do not claim unperformed work.",
}
NAME = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z")
TEAM_ROOT = Path(__file__).resolve().parents[1] / "terrariums" / "teams"


def catalog():
    """Expose model options without credentials or arbitrary preset extras."""
    presets = get_all_presets()
    types = {}
    for key, info in TYPES.items():
        models = []
        for (provider, name), preset in presets.items():
            if provider != info["provider"]:
                continue
            models.append(
                {
                    "name": name,
                    "model": preset.get("model", name),
                    "variation_groups": {
                        group: {option: {} for option in options}
                        for group, options in preset.get("variation_groups", {}).items()
                    },
                    "reasoning_effort": preset.get("reasoning_effort", ""),
                    "max_context": preset.get("max_context"),
                }
            )
        types[key] = {**info, "models": sorted(models, key=lambda m: m["name"])}
    return types


def _name(value, label):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(
            f"{label} must start with a-z and use a-z, 0-9, _ or - (max 48)"
        )
    return value


def compile_team(spec):
    """Validate the complete team before generating any executable recipe."""
    if not isinstance(spec, dict):
        raise ValueError("Team must be an object")
    name = _name(spec.get("name"), "Team name")
    nodes = spec.get("nodes")
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 16:
        raise ValueError("A team requires 2 to 16 members")
    normalized = []
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Each member must be an object")
        node_name = _name(node.get("name"), "Member name")
        kind, role = node.get("type"), node.get("role")
        if (
            not isinstance(kind, str)
            or not isinstance(role, str)
            or kind not in TYPES
            or role not in ROLES
        ):
            raise ValueError("Unknown agent type or role")
        model = node.get("model")
        if not isinstance(model, str) or not model or any(c in model for c in "/@\n"):
            raise ValueError("Choose a model name from the agent type's catalog")
        variations = node.get("variations", {})
        if not isinstance(variations, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in variations.items()
        ):
            raise ValueError("Model parameters must be string selections")
        # Only choices published by this model are accepted, including fixed windows.
        source = get_all_presets().get((TYPES[kind]["provider"], model))
        if source is None:
            raise ValueError(f"Unknown {kind} model: {model}")
        groups = source.get("variation_groups", {})
        for group, option in variations.items():
            if group not in groups or option not in groups[group]:
                raise ValueError(
                    f"Unsupported {kind}/{model} parameter {group}={option}"
                )
        duties = node.get("instructions", "")
        if not isinstance(duties, str) or len(duties) > 10000:
            raise ValueError("Role instructions must be text (max 10000 characters)")
        normalized.append(
            dict(
                name=node_name,
                type=kind,
                role=role,
                model=model,
                variations=variations,
                instructions=duties,
            )
        )
    names = [n["name"] for n in normalized]
    if len(names) != len(set(names)):
        raise ValueError("Member names must be unique")
    leads = [n for n in normalized if n["role"] == "lead"]
    if len(leads) != 1 or leads[0]["name"] != "root":
        raise ValueError("Choose exactly one lead named root")
    workers = [n["name"] for n in normalized if n["role"] != "lead"]
    creatures, root = [], None
    for node in normalized:
        info = TYPES[node["type"]]
        lead = node["role"] == "lead"
        provider = info["coordinator"] if lead else info["provider"]
        selector = node["model"]
        if node["variations"]:
            selector += "@" + ",".join(
                f"{k}={v}" for k, v in sorted(node["variations"].items())
            )
        if get_preset(selector, provider) is None:
            raise ValueError(
                f"Unavailable role/model combination: {provider}/{selector}"
            )
        config = {
            "base_config": f"@local-cli/creatures/{info['base']}",
            "controller": {"llm": f"{provider}/{selector}"},
            "system_prompt": ROLES[node["role"]]
            + "\n"
            + node["instructions"]
            + "\nUse the user's language. Workers' completed reports are automatically routed to root.",
        }
        if lead:
            config["controller"].update(
                tool_format="native",
                include_tools_in_prompt=False,
                include_hints_in_prompt=False,
                extra_body={"coordinator_workers": workers},
            )
            root = config
        else:
            config["name"] = node["name"]
            config["output_wiring"] = [{"to": "root", "with_content": True}]
            creatures.append(config)
    return {
        "terrarium": {
            "name": name,
            "root": root,
            "creatures": creatures,
            "channels": {},
        },
        "local_cli_team": {"name": name, "nodes": normalized},
    }


def team_path(name, directory=TEAM_ROOT):
    """Confine generated recipes to the package's team directory."""
    name = _name(name, "Team name")
    directory = Path(directory).resolve()
    path = directory / name / "terrarium.yaml"
    if not path.resolve().is_relative_to(directory):
        raise ValueError("Team path escapes the recipe directory")
    return path


def save_team(spec, directory=TEAM_ROOT):
    """Save a new recipe without overwriting any existing configuration."""
    recipe = compile_team(spec)
    path = team_path(spec["name"], directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as output:
            yaml.safe_dump(recipe, output, allow_unicode=True, sort_keys=False)
    except FileExistsError:
        raise ValueError(
            "A team with this name already exists; choose a new name"
        ) from None
    return path
