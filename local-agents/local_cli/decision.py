"""Validate CLI coordinator replies and resolve native scheduling calls."""

import json
import re
import uuid

import jsonschema

from kohakuterrarium.llm.base import NativeToolCall

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "tool_calls": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["name", "arguments"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer", "tool_calls"],
    "additionalProperties": False,
}
_JSON_GAP = re.compile(r"[ \t\r\n]*")


def _decode_decision(text):
    """Read repeated status frames without executing ambiguous dispatches."""
    text = text.strip()
    decoder = json.JSONDecoder()
    try:
        decision, end = decoder.raw_decode(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Coordinator returned an incomplete JSON decision") from exc
    jsonschema.validate(decision, DECISION_SCHEMA)
    while (offset := _JSON_GAP.match(text, end).end()) < len(text):
        try:
            extra, end = decoder.raw_decode(text, offset)
        except json.JSONDecodeError as exc:
            if not decision["tool_calls"] and text[offset] not in "{[":
                return decision
            raise ValueError(
                "Coordinator returned an incomplete extra decision"
            ) from exc
        jsonschema.validate(extra, DECISION_SCHEMA)
        if decision["tool_calls"] or extra["tool_calls"]:
            if decision != extra:
                raise ValueError(
                    "Coordinator returned conflicting decisions. No tasks were dispatched."
                )
        elif extra["answer"]:
            decision = extra
    return decision


def parse_decision(text, tools, workers):
    """Validate a complete decision before exposing any executable tool calls."""
    decision = _decode_decision(text)
    allowed = {tool.name: tool for tool in tools}
    calls = []
    for call in decision["tool_calls"]:
        name, arguments = call["name"], call["arguments"]
        if name not in allowed:
            raise ValueError(f"Coordinator requested unavailable tool {name!r}")
        jsonschema.validate(arguments, allowed[name].parameters)
        if name == "group_send" and arguments.get("to") not in workers:
            raise ValueError(
                f"Coordinator requested unknown worker {arguments.get('to')!r}"
            )
        calls.append(
            NativeToolCall(
                id=f"argon_{uuid.uuid4().hex}",
                name=name,
                arguments=json.dumps(arguments, ensure_ascii=False),
            )
        )
    return decision["answer"], calls
