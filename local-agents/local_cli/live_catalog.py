"""Discover account-visible models and publish them as host-local presets."""

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic

import yaml
from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.packages import packages_dir

COMMANDS = {
    "agy": ("agy", "models"),
    "qoder": ("qodercli", "--list-models"),
    "cursor": ("cursor-agent", "models"),
}
PROVIDERS = {
    "agy": ("agy-cli", "agy-coordinator"),
    "qoder": ("qoder-cli", "qoder-coordinator"),
    "cursor": ("cursor-cli", "cursor-coordinator"),
}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\Z")
GROK_ID = re.compile(r"(?:cursor-)?grok-[0-9][\w.-]*\Z")
PACKAGE = "local-cli-discovered-models"
LOCK = Lock()
FRESH_SECONDS = 90
LAST_CHECK = {}


def parse_models(cli, stdout):
    """Extract model IDs from the native CLI catalogue formats."""
    rows = []
    lines = stdout.splitlines()
    if cli == "qoder":
        header = next(
            (index for index, line in enumerate(lines) if line.strip() == "MODEL"), None
        )
        lines = [] if header is None else lines[header + 1 :]
    for line in lines:
        if cli == "agy":
            candidate, separator, _ = line.strip().partition("\t")
        elif cli == "cursor":
            candidate, separator, _ = line.strip().partition(" - ")
            if not GROK_ID.fullmatch(candidate):
                continue
        else:
            candidate, separator = line.strip(), True
        if separator and MODEL_ID.fullmatch(candidate):
            rows.append(candidate)
    return list(dict.fromkeys(rows))


def _discover(cli):
    try:
        result = subprocess.run(
            COMMANDS[cli],
            cwd=Path.home(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            timeout=42 if cli == "qoder" else 15,
            check=True,
        )
        return parse_models(cli, result.stdout)
    except (OSError, subprocess.SubprocessError):
        return []


def _key(cli, model):
    return model.removeprefix("cursor-").lower() if cli == "cursor" else model.lower()


def _preset(cli, provider, model):
    preset = {"name": _key(cli, model), "model": model, "provider": provider}
    if cli == "agy":
        # The controller needs a local budget. The CLI still sets its actual window.
        preset["max_context"] = 128000
    return preset


def _publish(path, available):
    existing = (
        (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        if path.exists()
        else {}
    )
    if existing and existing.get("name") != PACKAGE:
        raise ValueError("Discovered model package path is already in use")
    old_rows = existing.get("llm_presets", [])
    generated = {(row["provider"], row["name"]): row for row in old_rows}
    presets = get_all_presets()
    added = 0
    for cli, models in available.items():
        for provider in PROVIDERS[cli]:
            configured = {
                _key(cli, preset.get("model", name))
                for (kind, name), preset in presets.items()
                if kind == provider and (kind, name) not in generated
            }
            for model in models:
                name = _key(cli, model)
                if model.lower() in configured or name in configured:
                    continue
                key = (provider, name)
                if key in presets and key not in generated:
                    continue
                added += key not in generated
                generated[key] = _preset(cli, provider, model)
    rows = [generated[key] for key in sorted(generated)]
    if rows == old_rows:
        return False, added

    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as output:
        temporary = Path(output.name)
        try:
            yaml.safe_dump(
                {"name": PACKAGE, "version": "1.0.0", "llm_presets": rows},
                output,
                sort_keys=False,
            )
            output.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return True, added


def sync_models(force=False):
    """Refresh once per host and preserve saved selectors across CLI outages."""
    path = packages_dir() / PACKAGE / "kohaku.yaml"
    with LOCK:
        previous = LAST_CHECK.get(path)
        if previous and monotonic() - previous[0] < (3 if force else FRESH_SECONDS):
            return {**previous[1], "changed": False, "added": 0}
        with ThreadPoolExecutor(max_workers=len(COMMANDS)) as pool:
            available = dict(zip(COMMANDS, pool.map(_discover, COMMANDS)))
        changed, added = _publish(path, available)
        report = {
            "changed": changed,
            "added": added,
            "failed": [cli for cli, models in available.items() if not models],
        }
        LAST_CHECK[path] = monotonic(), report
        return report
