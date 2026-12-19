"""Expose Cursor, agy and Qoder as externally authenticated CLI backends."""

import asyncio
import json
import math
import shutil
from dataclasses import replace
from pathlib import Path

from kohakuterrarium.llm.base import BaseLLMProvider, ChatResponse, LLMConfig

from local_cli.process import run_cli
from local_cli.protocol import decode_result, encode_messages


class ExternalCLIProvider(BaseLLMProvider):
    """Run one independent CLI process per completion with explicit history."""

    executable_name = ""
    supports_native_tools = False

    def __init__(self, config: LLMConfig):
        super().__init__(config)
        options = config.extra or {}
        self.executable = str(options.get("cli_executable") or self.executable_name)
        self.cwd = Path(options.get("cli_cwd") or Path.cwd()).expanduser().resolve()
        self.timeout = float(options.get("cli_timeout", 900))
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("cli_timeout must be finite and greater than zero")
        self._inflight = set()
        self._coordinator_context = None

    @classmethod
    def from_profile(cls, profile):
        return cls(LLMConfig(model=profile.model, extra=dict(profile.extra_body)))

    @classmethod
    def doctor(cls) -> str:
        executable = shutil.which(cls.executable_name)
        if executable is None:
            raise FileNotFoundError(f"{cls.executable_name} is not on PATH")
        return f"{executable} (uses the CLI's existing login)"

    def _reset_fork_state(self) -> None:
        self._inflight = set()
        self._coordinator_context = None

    def with_model(self, name: str):
        clone = type(self)(replace(self.config, model=name))
        clone.cwd = self.cwd
        return clone

    def command(self) -> list[str]:
        return [
            self.executable,
            "--print",
            "--model",
            self.config.model,
            "--output-format",
            "json",
        ]

    def input_bytes(self, prompt: str) -> bytes:
        return prompt.encode("utf-8")

    async def _stream_chat(self, messages, *, tools=None, **kwargs):
        if tools:
            raise ValueError("CLI agents use their own tools; set tool_format: bracket")
        text, self._last_usage = await self._invoke(messages)
        yield text

    async def _invoke(self, messages, *, extra_args=(), output_instruction=None):
        task = asyncio.current_task()
        self._inflight.add(task)
        self._last_usage = {}
        try:
            prompt = (
                encode_messages(messages, output_instruction)
                if output_instruction is not None
                else encode_messages(messages)
            )
            stdout = await run_cli(
                self.command() + list(extra_args),
                self.input_bytes(prompt),
                self.cwd,
                self.timeout,
            )
            return decode_result(stdout)
        finally:
            self._inflight.discard(task)

    async def _complete_chat(self, messages, **kwargs):
        text = "".join([chunk async for chunk in self._stream_chat(messages, **kwargs)])
        return ChatResponse(text, "stop", self.last_usage, self.config.model)

    async def close(self) -> None:
        tasks = [task for task in self._inflight if task is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class CursorCLIProvider(ExternalCLIProvider):
    """Run Cursor Agent with a selected model and workspace trust."""

    executable_name = "cursor-agent"

    def command(self):
        command = super().command()
        if (self.config.extra or {}).get("cli_trust_workspace", True):
            command.append("--trust")
        return command


class AgyCLIProvider(ExternalCLIProvider):
    """Run agy with its NDJSON input and output protocol."""

    executable_name = "agy"

    def command(self):
        return [
            self.executable,
            "--model",
            self.config.model,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
            "--print=",
        ]

    def input_bytes(self, prompt):
        event = {"event": "user", "message": {"role": "user", "content": prompt}}
        return (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")


class QoderCLIProvider(ExternalCLIProvider):
    """Run Qoder CLI with a selected model."""

    executable_name = "qodercli"
