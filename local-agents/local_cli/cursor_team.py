"""Allow a Cursor model to coordinate Terrarium workers in read-only mode."""

import json

from local_cli.coordinator import DECISION_SCHEMA, parse_decision
from local_cli.model_options import CursorCLIProvider
from local_cli.role_state import coordinator_workers


class CursorCoordinatorProvider(CursorCLIProvider):
    """Expose validated host scheduling decisions from Cursor's ask mode."""

    supports_native_tools = True

    def command(self):
        return super().command() + ["--mode", "ask"]

    async def _stream_chat(self, messages, *, tools=None, **kwargs):
        self._last_tool_calls = []
        scheduling_tools = [
            tool
            for tool in (tools or [])
            if tool.name in {"group_send", "group_status"}
        ]
        if not scheduling_tools:
            async for chunk in super()._stream_chat(messages, **kwargs):
                yield chunk
            return
        workers = coordinator_workers(
            messages, self.config.extra or {}, [], context=self._coordinator_context
        )
        if (
            not isinstance(workers, list)
            or (not workers and self._coordinator_context is None)
            or any(not isinstance(worker, str) or not worker for worker in workers)
        ):
            raise ValueError("coordinator_workers must be a non-empty list of names")
        instruction = (
            "You coordinate workers through host scheduling calls. Return exactly "
            "one JSON object without Markdown fences, matching "
            + json.dumps(DECISION_SCHEMA)
            + ". The host executes these calls after your response. Do not "
            "impersonate tools or use your own tools to implement tasks. Workers: "
            + json.dumps(workers)
            + ". A group_send receipt confirms delivery, not completion. After "
            "dispatch wait for actual reports without duplicate assignments or "
            "repeated status polling. Waiting and final answers use tool_calls: []. "
            "Never claim completion without worker evidence. Host tool schemas: "
            + json.dumps([tool.to_api_format() for tool in scheduling_tools])
        )
        text, self._last_usage = await self._invoke(
            messages, output_instruction=instruction
        )
        workers = coordinator_workers(
            messages,
            self.config.extra or {},
            workers,
            context=self._coordinator_context,
        )
        answer, calls = parse_decision(text.strip(), scheduling_tools, workers)
        self._last_tool_calls = calls
        if answer:
            yield answer
