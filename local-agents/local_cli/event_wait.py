"""Recognize local waiting decisions without hiding new input or tool failures."""

import json


def _message(value):
    return value if isinstance(value, dict) else value.to_dict()


def _payload(message):
    if message.get("is_error") or message.get("status") == "error":
        return None
    content = message.get("content")
    if isinstance(content, list):
        if any(
            not isinstance(part, dict)
            or part.get("type") not in {"text", "input_text"}
            or not isinstance(part.get("text"), str)
            for part in content
        ):
            return None
        content = "\n".join(part.get("text", "") for part in content)
    if not isinstance(content, str):
        return None
    try:
        data = json.loads(content)
    except ValueError:
        return None
    if (
        not isinstance(data, dict)
        or data.get("error")
        or data.get("success") is False
        or data.get("status") == "error"
    ):
        return None
    return data


def _completed_round(messages):
    """Match a complete assistant/tool-result batch, never crossing user input."""
    end = len(messages)
    start = end
    while start and messages[start - 1].get("role") == "tool":
        start -= 1
    if start == end or not start:
        return None
    assistant = messages[start - 1]
    calls = assistant.get("tool_calls")
    if assistant.get("role") != "assistant" or not isinstance(calls, list) or not calls:
        return None
    results = messages[start:]
    if len(calls) != len(results):
        return None
    by_id = {result.get("tool_call_id"): result for result in results}
    if len(by_id) != len(results):
        return None
    matched = []
    identifiers = set()
    for call in calls:
        if not isinstance(call, dict):
            return None
        identifier = call.get("id")
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
            or identifier not in by_id
        ):
            return None
        identifiers.add(identifier)
        function = call.get("function", {})
        if not isinstance(function, dict):
            return None
        name = function.get("name")
        if name not in {"group_send", "group_status"}:
            return None
        payload = _payload(by_id[identifier])
        if payload is None:
            return None
        matched.append((function, payload))
    return start - 1, matched


def _snapshot(round_data):
    if round_data is None:
        return None
    snapshots = []
    for function, payload in round_data[1]:
        if function["name"] != "group_status":
            return None
        if not isinstance(payload.get("graph_id"), str) or not payload["graph_id"]:
            return None
        if any(
            not isinstance(payload.get(key), list)
            for key in ["creatures", "channels", "output_edges"]
        ):
            return None
        snapshots.append(payload)
    return snapshots


def local_wait(messages, tools):
    """Return a local notice for successful dispatch or unchanged status polls."""
    available = {tool.name for tool in tools or []}
    if not available.intersection({"group_send", "group_status"}):
        return None
    history = [_message(message) for message in messages]
    latest = _completed_round(history)
    if latest is None:
        return None
    targets = []
    for function, payload in latest[1]:
        if function["name"] not in available:
            return None
        if function["name"] == "group_status":
            continue
        if (
            payload.get("delivered") is not True
            or not isinstance(payload.get("to"), str)
            or not payload["to"]
            or not isinstance(payload.get("message_id"), str)
            or not payload["message_id"]
        ):
            return None
        try:
            arguments = json.loads(function.get("arguments", ""))
        except (ValueError, TypeError):
            return None
        if (
            not isinstance(arguments, dict)
            or not isinstance(arguments.get("to"), str)
            or not arguments["to"]
        ):
            return None
        targets.append(arguments["to"])
    if targets:
        if any(function["name"] != "group_send" for function, _ in latest[1]):
            return None
        names = ", ".join(dict.fromkeys(targets))
        return (
            "dispatch_receipt",
            f"调度器：任务已送达 {names}，本地等待实际报告；报告到达后自动继续。",
        )
    current = _snapshot(latest)
    previous = _snapshot(_completed_round(history[: latest[0]]))
    if current is not None and previous is not None and current == previous:
        return (
            "unchanged_status",
            "调度器：状态未变化，已停止重复查询；等待新任务或成员报告。",
        )
    return None
