"""Manage the native working-directory permission rules used by CLI workers."""

import asyncio
import json
import os
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from kohakuterrarium.api._io_executor import run_in_io_executor
from kohakuterrarium.api.ext import current_service, require_admin, require_user
from kohakuterrarium.api.schemas import CreatureAdd
from kohakuterrarium.errors import InvalidRequestError, NotFoundError
from kohakuterrarium.studio._runtime import host_engine_or_none
from kohakuterrarium.studio.sessions import lifecycle
from kohakuterrarium.studio.sessions.registry import session_pwd
from kohakuterrarium.terrarium.config import CreatureConfig

from local_cli.codex_catalog import sync_codex_models
from local_cli.live_catalog import sync_models
from local_cli.member_api import router as member_router

router = APIRouter()
router.include_router(member_router)
WEB_TOOLS = ("WebSearch", "WebFetch")
SETTINGS_FILES = {"qoder": ".qoder/settings.local.json", "cursor": ".cursor/cli.json"}
RULE_KEYS = {"qoder": ("allow", "ask", "deny"), "cursor": ("allow", "deny")}
_LOCK = threading.Lock()
CLIName = Literal["qoder", "cursor"]
Rule = Annotated[str, Field(strict=True, min_length=1, max_length=4096)]
RuleList = Annotated[list[Rule], Field(max_length=500)]


class RulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow: RuleList | None = None
    ask: RuleList | None = None
    deny: RuleList | None = None


class AccessRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    cli: CLIName = "qoder"
    edit: StrictBool | None = None
    web: StrictBool | None = None
    rules: RulePatch | None = None
    expected_rules: RulePatch | None = None


class WorkspaceCreatureRequest(CreatureAdd):
    pwd: str = Field(min_length=1, max_length=4096)


@router.post("/models/refresh", dependencies=[Depends(require_user)])
async def refresh_local_models(force: bool = False):
    cli, codex = await asyncio.gather(
        run_in_io_executor(sync_models, force),
        run_in_io_executor(sync_codex_models),
    )
    return {
        "changed": cli["changed"] or codex["changed"],
        "added": cli["added"] + codex["added"],
        "failed": cli["failed"] + codex["failed"],
    }


def _settings(path):
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read valid CLI settings from {path.name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


def _object(settings, key):
    value = settings.setdefault(key, {})
    if not isinstance(value, dict):
        raise ValueError(f"CLI settings field {key} must be a JSON object")
    return value


def _array(settings, key):
    value = settings.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"CLI settings field {key} must be a JSON array")
    return value


def _trusted(workspace):
    qoder_dir = Path(os.environ.get("QODER_CONFIG_DIR") or Path.home() / ".qoder")
    user = _settings(qoder_dir.expanduser() / "settings.json")
    if _object(_object(user, "security"), "folderTrust").get("enabled") is False:
        return True
    for directory in _array(_object(user, "permissions"), "trustDirectories"):
        if isinstance(directory, str) and directory:
            candidate = Path(directory).expanduser()
            if candidate.is_absolute() and candidate.resolve() in (
                workspace,
                *workspace.parents,
            ):
                return True
    return False


def _write_settings(path, settings):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".settings-", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(settings, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _workspace_directory(path):
    workspace = Path(path.strip()).expanduser()
    if not workspace.is_absolute() or not workspace.is_dir():
        raise ValueError("Choose an existing absolute working directory on this host")
    return workspace.resolve()


class AccessConflict(ValueError):
    """Two editors tried to change the same permission list."""


def workspace_access(
    path, *, cli="qoder", edit=None, web=None, rules=None, expected_rules=None
):
    """Patch the specified native fields without replacing unrelated settings."""
    workspace = _workspace_directory(path)
    local = workspace / SETTINGS_FILES[cli]
    rule_keys = RULE_KEYS[cli]
    rules = rules or {}
    if set(rules) - set(rule_keys) or (
        cli != "qoder" and (edit is not None or web is not None)
    ):
        raise ValueError("This CLI does not support the requested permission fields")
    if any(
        not rule.strip() or any(ord(char) < 32 for char in rule)
        for values in rules.values()
        for rule in values
    ):
        raise ValueError("Enter one non-empty CLI permission rule per line")
    with _LOCK:
        if local.parent.is_symlink() or local.is_symlink():
            raise ValueError("CLI local settings must be inside the working directory")
        trusted = cli != "qoder" or _trusted(workspace)
        saved = _settings(local)
        permissions = _object(saved, "permissions")
        general = _object(saved, "general") if cli == "qoder" else {}
        current_rules = {key: _array(permissions, key) for key in rule_keys}
        if any(
            not isinstance(rule, str)
            for values in current_rules.values()
            for rule in values
        ):
            raise ValueError("CLI permission lists must contain rule strings")
        if edit is not None or web is not None or rules:
            if not trusted:
                raise ValueError(
                    "Trust this directory in Qoder before saving workspace permissions"
                )
            if any(
                current_rules.get(key) != original
                for key, original in (expected_rules or {}).items()
            ):
                raise AccessConflict("Permission rules changed. Reload before saving.")
            current_rules.update(rules)
            permissions.update(rules)
            if edit is not None:
                general["defaultPermissionMode"] = "accept_edits" if edit else "default"
            if web is not None:
                allowed = [
                    rule for rule in current_rules["allow"] if rule not in WEB_TOOLS
                ]
                if web:
                    allowed.extend(WEB_TOOLS)
                permissions["allow"] = allowed
                current_rules["allow"] = allowed
            _write_settings(local, saved)
    return {
        "path": str(workspace),
        "cli": cli,
        "settings_file": SETTINGS_FILES[cli],
        "trusted": trusted,
        "edit": general.get("defaultPermissionMode") in ("accept_edits", "acceptEdits"),
        "web": cli == "qoder"
        and all(tool in current_rules["allow"] for tool in WEB_TOOLS),
        "rules": current_rules,
    }


@router.get("/workspace-access", dependencies=[Depends(require_admin)])
async def get_workspace_access(
    path: str = Query(min_length=1, max_length=4096), cli: CLIName = "qoder"
):
    try:
        return await asyncio.to_thread(workspace_access, path, cli=cli)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/workspace-access", dependencies=[Depends(require_admin)])
async def set_workspace_access(body: AccessRequest):
    try:
        return await asyncio.to_thread(
            workspace_access,
            body.path,
            cli=body.cli,
            edit=body.edit,
            web=body.web,
            rules=body.rules.model_dump(exclude_none=True) if body.rules else None,
            expected_rules=(
                body.expected_rules.model_dump(exclude_none=True)
                if body.expected_rules
                else None
            ),
        )
    except AccessConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


async def start_in_workspace(service, session_id, config, path):
    """Set the selected directory before the member can start or run triggers."""
    engine = host_engine_or_none(service)
    if engine is not None:
        path = str(_workspace_directory(path))
    elif not path:
        raise ValueError("Choose a working directory on the execution host")
    creature_id = await lifecycle.add_creature(
        service, session_id, config, is_privileged=True, start=False
    )
    try:
        await service.set_working_dir(creature_id, path)
        await service.start_creature(creature_id)
    except BaseException:
        if engine is not None:
            await engine.remove_creature(creature_id, split=False)
        else:
            await service.remove_creature(creature_id)
        raise
    return creature_id


@router.post(
    "/workspace-access/{session_id}/creatures", dependencies=[Depends(require_user)]
)
async def add_workspace_creature(
    session_id: str, body: WorkspaceCreatureRequest, service=Depends(current_service)
):
    try:
        if body.config_path:
            data = {"base_config": body.config_path}
        else:
            data = yaml.safe_load(body.config_yaml)
            if not isinstance(data, dict) or "channels" in data:
                raise ValueError("Use a creature YAML mapping without recipe channels")
        config = CreatureConfig(
            name=body.name,
            config_data={**data, "name": body.name},
            base_dir=Path(session_pwd(service, session_id) or Path.cwd()),
            listen_channels=body.listen_channels,
            send_channels=body.send_channels,
        )
        cid = await start_in_workspace(service, session_id, config, body.pwd.strip())
    except (NotFoundError, KeyError) as exc:
        raise HTTPException(404, str(exc)) from exc
    except (InvalidRequestError, ValueError, TypeError, OSError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"creature_id": cid, "status": "running"}
