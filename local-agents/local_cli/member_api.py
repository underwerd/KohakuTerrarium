"""Group member name editing alongside the existing role and event-wait APIs."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from kohakuterrarium.api.ext import current_engine, require_user

from local_cli.event_api import router as event_router
from local_cli.member_names import rename_member
from local_cli.runtime_roles import RoleBusyError

router = APIRouter(dependencies=[Depends(require_user)])
router.include_router(event_router)


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)


@router.put("/roles/{group_id}/{creature_id}/name")
async def rename_group_member(
    group_id: str, creature_id: str, body: NameRequest, engine=Depends(current_engine)
):
    try:
        return await rename_member(engine, group_id, creature_id, body.name)
    except KeyError as error:
        raise HTTPException(404, "Agent is not a member of this group") from error
    except RoleBusyError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
