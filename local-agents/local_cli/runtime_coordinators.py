"""Restore role-defined worker lists before dispatch, including in live daemons."""

from local_cli.cursor_team import CursorCoordinatorProvider as BaseCursor
from local_cli.model_options import AgyCoordinatorProvider as BaseAgy
from local_cli.qoder_team import QoderCoordinatorProvider as BaseQoder
from local_cli.role_state import coordinator_workers


class SavedRoleCoordinator:
    async def _stream_chat(self, messages, **kwargs):
        workers = coordinator_workers(
            messages, self.config.extra or {}, None, context=self._coordinator_context
        )
        if workers is not None:
            if self.config.extra is None:
                self.config.extra = {}
            self.config.extra["coordinator_workers"] = workers
        async for chunk in super()._stream_chat(messages, **kwargs):
            yield chunk


class QoderCoordinatorProvider(SavedRoleCoordinator, BaseQoder):
    """Qoder coordination with session-persisted role assignments."""


class CursorCoordinatorProvider(SavedRoleCoordinator, BaseCursor):
    """Cursor coordination with session-persisted role assignments."""


class AgyCoordinatorProvider(SavedRoleCoordinator, BaseAgy):
    """agy coordination with session-persisted role assignments."""
