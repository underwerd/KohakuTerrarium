"""Publish model presets from the Codex CLI cache for the same OAuth account."""

import base64
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from kohakuterrarium.llm.codex.auth import CodexTokens, codex_cli_token_path
from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.packages import packages_dir

from local_cli.live_catalog import MODEL_ID

PACKAGE = "local-cli-codex-models"
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
_LOCK = Lock()


def _token_identity(tokens):
    if tokens and tokens.account_id:
        try:
            payload = tokens.access_token.split(".")[1]
            claims = json.loads(
                base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
            )
            subject = claims.get("sub") if isinstance(claims, dict) else None
            if isinstance(subject, str) and subject:
                return tokens.account_id, subject
        except (IndexError, ValueError):
            pass
    return None


def _read_catalog(current, cli_path):
    identity = _token_identity(current)
    if identity is None or identity != _token_identity(CodexTokens.load(cli_path)):
        return None
    try:
        document = json.loads(
            cli_path.with_name("models_cache.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    models = document.get("models") if isinstance(document, dict) else None
    return models if isinstance(models, list) else None


def codex_presets(models):
    """Convert visible Responses-capable model rows into Codex presets."""
    for row in models:
        if (
            not isinstance(row, dict)
            or row.get("visibility") != "list"
            or row.get("supported_in_api") is not True
        ):
            continue
        model = row.get("slug")
        if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
            continue
        preset = {
            "name": model,
            "model": model,
            "provider": "codex",
            "extra_body": {"websocket_mode": True},
        }
        context = row.get("context_window")
        if type(context) is int and context > 0:
            preset["max_context"] = context
        available = row.get("supported_reasoning_levels")
        if isinstance(available, list):
            advertised = [
                item.get("effort") for item in available if isinstance(item, dict)
            ]
            options = {
                effort: {"reasoning_effort": effort}
                for effort in EFFORTS
                if effort in advertised
            }
            if options:
                default = row.get("default_reasoning_level")
                preset["reasoning_effort"] = (
                    default
                    if isinstance(default, str) and default in options
                    else next(iter(options))
                )
                preset["variation_groups"] = {"reasoning": options}
        yield preset


def _publish_codex(models):
    path = packages_dir() / PACKAGE / "kohaku.yaml"
    with _LOCK:
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(old, dict) or (old and old.get("name") != PACKAGE):
            raise ValueError("Codex model catalogue path is already in use")
        previous = {row["name"]: row for row in old.get("llm_presets", [])}
        configured = get_all_presets()
        entries = dict(previous)
        for row in codex_presets(models):
            name = row["name"]
            if ("codex", name) not in configured or name in previous:
                entries[name] = row
        if entries == previous:
            return False, 0
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            try:
                json.dump(
                    {
                        "name": PACKAGE,
                        "version": "1.0.0",
                        "llm_presets": [entries[name] for name in sorted(entries)],
                    },
                    output,
                    indent=2,
                )
                output.flush()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return True, len(entries) - len(previous)


def sync_codex_models():
    current = CodexTokens.load()
    if current is None:
        return {"changed": False, "added": 0, "failed": []}
    models = _read_catalog(current, codex_cli_token_path())
    if not models:
        return {"changed": False, "added": 0, "failed": ["codex"]}
    try:
        changed, added = _publish_codex(models)
    except (OSError, ValueError):
        return {"changed": False, "added": 0, "failed": ["codex"]}
    return {"changed": changed, "added": added, "failed": []}
