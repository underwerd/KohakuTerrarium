"""Refresh idle coordinators onto the event-wait provider without stopping peers."""

from fastapi import APIRouter, Depends, HTTPException

from kohakuterrarium.api.ext import current_engine, require_user
from kohakuterrarium.llm.profiles.backend_registry import load_backend_class

from local_cli.event_runtime import EventWaitCoordinator
from local_cli.role_api import router as role_router
from local_cli.runtime_roles import RoleBusyError, members

router = APIRouter(dependencies=[Depends(require_user)])
router.include_router(role_router)


async def refresh_event_wait(engine, group_id, creature_id):
    group = members(engine, group_id)
    targets = [c for c in group if c.creature_id == creature_id]
    if len(targets) != 1:
        raise KeyError("Agent is not a member of this group")
    agent = targets[0].agent
    selector = agent.llm_identifier()
    if selector.partition("/")[0] not in {
        "qoder-coordinator",
        "agy-coordinator",
        "cursor-coordinator",
    }:
        raise ValueError("Only local CLI coordinators support event waiting")
    lock = agent._processing_lock
    if lock.locked() or agent.executor.get_pending_count():
        raise RoleBusyError(
            "Coordinator is busy. Retry after its current turn finishes."
        )
    async with lock:
        changed = not isinstance(agent.llm, EventWaitCoordinator)
        if changed:
            backend = load_backend_class(selector.partition("/")[0])
            if not issubclass(backend, EventWaitCoordinator):
                raise ValueError("Event-wait backend is not installed")
            previous = agent.llm
            agent.switch_model(selector)
            agent.llm.config.extra.update(previous.config.extra or {})
            agent.llm.cwd = previous.cwd
            agent.llm.executable = previous.executable
            agent.llm.timeout = previous.timeout
    return {"changed": changed, "model": selector, "event_wait": True}


@router.post("/roles/{group_id}/{creature_id}/event-wait")
async def enable_event_wait(
    group_id: str, creature_id: str, engine=Depends(current_engine)
):
    try:
        return await refresh_event_wait(engine, group_id, creature_id)
    except KeyError as error:
        raise HTTPException(404, "Agent is not a member of this group") from error
    except RoleBusyError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
