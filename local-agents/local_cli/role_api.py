"""Authenticated endpoints backing the integrated chat/graph role editor."""

import asyncio
import uuid
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from kohakuterrarium.api.ext import current_engine, require_admin, require_user
from kohakuterrarium.core.config.load import load_agent_config

from local_cli.role_state import role_prompt
from local_cli.runtime_roles import RoleBusyError, graph_roles, update_role
from local_cli.teams import ROLES, TEAM_ROOT, catalog, compile_team

router = APIRouter(dependencies=[Depends(require_user)])


class RoleRequest(BaseModel):
    role: str
    instructions: str = Field(default="", max_length=10000)


class PrepareRequest(BaseModel):
    team: dict | None = None
    config_path: str = ""
    role: str = "custom"
    instructions: str = Field(default="", max_length=10000)


@router.get("/roles/catalog")
async def role_catalog():
    return {"types": await asyncio.to_thread(catalog), "roles": list(ROLES)}


@router.get("/roles/{group_id}")
async def get_roles(group_id: str, engine=Depends(current_engine)):
    try:
        return graph_roles(engine, group_id)
    except KeyError as error:
        raise HTTPException(404, "Group is not available on this host") from error


@router.put("/roles/{group_id}/{creature_id}")
async def put_role(
    group_id: str, creature_id: str, body: RoleRequest, engine=Depends(current_engine)
):
    try:
        return await update_role(
            engine, group_id, creature_id, body.role, body.instructions
        )
    except KeyError as error:
        raise HTTPException(404, "Agent is not a member of this group") from error
    except RoleBusyError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


def prepare_config(body):
    name = "team_" + uuid.uuid4().hex[:12]
    if body.team is not None:
        spec = {**body.team, "name": name}
        recipe = compile_team(spec)
        configs = {c["name"]: c for c in recipe["terrarium"]["creatures"]}
        configs["root"] = recipe["terrarium"]["root"]
        for node in spec["nodes"]:
            config = configs[node["name"]]
            config["system_prompt"] = role_prompt(
                "Use the user's language. Workers' completed reports return to the lead.",
                {
                    "role": node["role"],
                    "instructions": node.get("instructions", ""),
                    "guidance": ROLES[node["role"]],
                    "reports_to": "" if node["role"] == "lead" else "root",
                    "workers": (
                        [n["name"] for n in spec["nodes"] if n["role"] != "lead"]
                        if node["role"] == "lead"
                        else []
                    ),
                },
            )
        path = TEAM_ROOT / name / "terrarium.yaml"
        reference = f"@local-cli/terrariums/teams/{name}"
    else:
        if body.role not in ROLES:
            raise ValueError("Unknown team role")
        load_agent_config(
            body.config_path
        )  # Validate before publishing a generated config.
        recipe = {
            "base_config": body.config_path,
            "system_prompt": role_prompt(
                "",
                {
                    "role": body.role,
                    "instructions": body.instructions,
                    "guidance": ROLES[body.role],
                },
            ),
        }
        path = (
            Path(__file__).resolve().parents[1]
            / "creatures"
            / "teams"
            / name
            / "config.yaml"
        )
        reference = f"@local-cli/creatures/teams/{name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        yaml.safe_dump(recipe, output, allow_unicode=True, sort_keys=False)
    return {"config_path": reference}


@router.post("/roles/prepare", dependencies=[Depends(require_admin)])
async def prepare(body: PrepareRequest):
    try:
        return await asyncio.to_thread(prepare_config, body)
    except (ValueError, FileNotFoundError) as error:
        raise HTTPException(400, str(error)) from error
