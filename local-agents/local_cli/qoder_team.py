"""Let a Qoder coordinator dispatch native Terrarium tasks to its workers."""

import json

from local_cli.coordinator import DECISION_SCHEMA, parse_decision
from local_cli.qoder import QoderCLIProvider
from local_cli.role_state import coordinator_workers


class QoderCoordinatorProvider(QoderCLIProvider):
    """Validate Qoder planning decisions before exposing host scheduling calls."""

    supports_native_tools = True

    def command(self):
        return super().command() + [
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--tools",
            "",
        ]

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
            messages,
            self.config.extra or {},
            ["deepseek"],
            context=self._coordinator_context,
        )
        if (
            not isinstance(workers, list)
            or (not workers and self._coordinator_context is None)
            or any(not isinstance(worker, str) or not worker for worker in workers)
        ):
            raise ValueError("coordinator_workers must be a non-empty list of names")
        instruction = (
            "Act as the team's coordinator. Return exactly one JSON object matching "
            + json.dumps(DECISION_SCHEMA)
            + ". The host executes tool_calls after your response and supplies their "
            "results in later messages. Delegate execution to these workers: "
            + json.dumps(workers)
            + ". A group_send receipt only acknowledges delivery, not completion. "
            "After dispatch, wait for the actual worker report without duplicate "
            "dispatches or repeated status polling. An idle/waiting decision or final "
            "answer has tool_calls: []. Never claim completion before worker evidence. "
            "Your own CLI tools are disabled. Available host scheduling tools: "
            + json.dumps([tool.to_api_format() for tool in scheduling_tools])
        )
        text, self._last_usage = await self._invoke(
            messages,
            output_instruction=instruction,
            extra_args=(
                "--append-system-prompt",
                "You coordinate through host-supplied scheduling tools. Your final "
                "response must be a single JSON object with answer and tool_calls, "
                "without Markdown fences or text outside that object.",
            ),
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
