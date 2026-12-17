"""Encode conversation history and decode external CLI terminal results."""

import json
from typing import Any


def encode_messages(
    messages: list[dict],
    output_instruction: str = "Return your final answer as plain text.",
) -> str:
    """Encode text conversation history for a fresh CLI invocation."""
    transcript = []
    for message in messages:
        content = message.get("content", "")
        if isinstance(content, list):
            if any(part.get("type") not in {"text", "input_text"} for part in content):
                raise ValueError("External CLI agents currently accept text only")
            content = "\n".join(part.get("text", "") for part in content)
        if not isinstance(content, (str, type(None))):
            raise ValueError("External CLI agents currently accept text only")
        entry = {"role": message.get("role", "user"), "content": content}
        for key in ("tool_calls", "tool_call_id", "name"):
            if key in message:
                entry[key] = message[key]
        transcript.append(entry)
    return (
        "Continue the conversation below and complete its latest user task. "
        "Use your own CLI tools when needed. Earlier messages are history; "
        "do not repeat completed actions. "
        + output_instruction
        + "\n"
        + json.dumps({"messages": transcript}, ensure_ascii=False)
    )


def decode_result(stdout: str) -> tuple[str, dict[str, int]]:
    """Extract a successful terminal result from JSON or NDJSON output."""
    try:
        decoded = json.loads(stdout)
        events = decoded if isinstance(decoded, list) else [decoded]
    except json.JSONDecodeError:
        events = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    terminal = None
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("event") == "result":
            terminal = event.get("result")
        elif event.get("type") == "result":
            terminal = event
    if not isinstance(terminal, dict):
        raise RuntimeError("CLI produced no terminal result")
    if (
        terminal.get("is_error")
        or terminal.get("status", "SUCCESS") != "SUCCESS"
        or terminal.get("subtype", "success") != "success"
    ):
        detail = terminal.get("error") or terminal.get("result") or terminal
        raise RuntimeError(f"CLI reported failure: {str(detail)[:4096]}")
    text = terminal.get("response", terminal.get("result"))
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("CLI terminal result contained no answer")
    raw: dict[str, Any] = terminal.get("usage") or {}
    prompt = raw.get("input_tokens", raw.get("inputTokens", 0))
    completion = raw.get("output_tokens", raw.get("outputTokens", 0))
    usage = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }
    return text, usage
