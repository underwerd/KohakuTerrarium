"""Translate agy Argon planning decisions into Terrarium native tool calls."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from local_cli.decision import DECISION_SCHEMA as DECISION_SCHEMA
from local_cli.decision import parse_decision as parse_decision
from local_cli.provider import AgyCLIProvider
from local_cli.role_state import coordinator_workers


class AgyCoordinatorProvider(AgyCLIProvider):
    """Use agy's structured output to call the host's group scheduling tools."""

    supports_native_tools = True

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
            ["codex", "qoder", "grok"],
            context=self._coordinator_context,
        )
        instruction = (
            "Act as the team's coordinator, not an implementation worker. "
            "Return only a JSON decision with answer (string) and tool_calls (array). "
            "Each call has name and arguments. The host executes these calls after "
            "your response, and supplies their results in the next conversation. "
            "Do not use agy's own tools to implement tasks or impersonate host tools. "
            "Dispatch execution work with group_send to these workers: "
            + json.dumps(workers)
            + ". Group sends are asynchronous: a delivery receipt is not a worker's "
            "completed report. After dispatch, wait for reports; do not repeatedly "
            "send the same task or poll status. Summarize once the assigned workers "
            "have actually reported. For a final answer, use tool_calls: []. "
            "Available host tools and argument schemas: "
            + json.dumps([tool.to_api_format() for tool in scheduling_tools])
        )
        with TemporaryDirectory(prefix="kt-argon-schema-") as directory:
            schema_path = Path(directory) / "decision.json"
            schema_path.write_text(json.dumps(DECISION_SCHEMA), encoding="utf-8")
            text, self._last_usage = await self._invoke(
                messages,
                extra_args=("--json-schema", str(schema_path)),
                output_instruction=instruction,
            )
        workers = coordinator_workers(
            messages,
            self.config.extra or {},
            workers,
            context=self._coordinator_context,
        )
        answer, calls = parse_decision(text, scheduling_tools, workers)
        self._last_tool_calls = calls
        if answer:
            yield answer
