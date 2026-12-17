"""End dispatch acknowledgement turns locally; real events wake the model."""

from local_cli.runtime_coordinators import AgyCoordinatorProvider as BaseAgy
from local_cli.runtime_coordinators import CursorCoordinatorProvider as BaseCursor
from local_cli.runtime_coordinators import QoderCoordinatorProvider as BaseQoder
from local_cli.event_wait import local_wait


class EventWaitCoordinator:
    async def _invoke(self, messages, *, extra_args=(), output_instruction=None):
        if output_instruction is not None:
            output_instruction += (
                " Successful dispatch receipts end the current turn locally; "
                "actual reports wake you again. Submit all ready independent "
                "assignments together within the tool-call limit. Repeated "
                "unchanged status queries also end the turn locally."
            )
        return await super()._invoke(
            messages, extra_args=extra_args, output_instruction=output_instruction
        )

    async def _stream_chat(self, messages, *, tools=None, **kwargs):
        self._last_tool_calls = []
        self._last_usage = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        self._last_wait_reason = None
        decision = local_wait(messages, tools)
        if decision is not None:
            self._last_wait_reason, text = decision
            yield text
            return
        async for chunk in super()._stream_chat(messages, tools=tools, **kwargs):
            yield chunk


class QoderCoordinatorProvider(EventWaitCoordinator, BaseQoder):
    """Qoder coordination using event-driven local waits."""


class CursorCoordinatorProvider(EventWaitCoordinator, BaseCursor):
    """Cursor coordination using event-driven local waits."""


class AgyCoordinatorProvider(EventWaitCoordinator, BaseAgy):
    """agy coordination using event-driven local waits."""
