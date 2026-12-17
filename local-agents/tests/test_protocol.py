import json
import unittest

from local_cli.protocol import decode_result, encode_messages


class ProtocolTests(unittest.TestCase):
    def test_cursor_qoder_and_agy_results(self):
        cursor = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "你好",
            "usage": {"inputTokens": 7, "outputTokens": 2},
        }
        self.assertEqual(
            decode_result(json.dumps(cursor)),
            ("你好", {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}),
        )
        qoder = dict(cursor, usage={"input_tokens": 10, "output_tokens": 3})
        self.assertEqual(decode_result(json.dumps(qoder))[1]["total_tokens"], 13)
        agy = "\n".join(
            json.dumps(item)
            for item in [
                {"event": "init"},
                {
                    "event": "result",
                    "result": {
                        "status": "SUCCESS",
                        "response": "AGY_OK",
                        "usage": {"input_tokens": 3, "output_tokens": 4},
                    },
                },
            ]
        )
        self.assertEqual(decode_result(agy)[0], "AGY_OK")

    def test_reject_failed_missing_or_empty_results(self):
        failures = [
            {"type": "result", "is_error": True, "result": "not logged in"},
            {"type": "result", "subtype": "error_max_turns", "result": "partial"},
            {
                "event": "result",
                "result": {"status": "ERROR", "error": "permission denied"},
            },
            {"event": "init"},
            {"type": "result", "result": ""},
        ]
        for result in failures:
            with self.subTest(result=result), self.assertRaises(RuntimeError):
                decode_result(json.dumps(result))
        with self.assertRaises(ValueError):
            decode_result("not json")

    def test_preserves_roles_history_unicode_and_untrusted_text(self):
        messages = [
            {"role": "system", "content": "Instructions"},
            {"role": "user", "content": "中文 $(touch sentinel) `id`"},
            {"role": "assistant", "content": "Previous answer"},
            {"role": "user", "content": [{"type": "text", "text": "Next"}]},
        ]
        payload = json.loads(encode_messages(messages).split("\n", 1)[1])
        self.assertEqual(payload["messages"][:3], messages[:3])
        self.assertEqual(payload["messages"][-1]["content"], "Next")

    def test_rejects_images_instead_of_silently_dropping_them(self):
        with self.assertRaisesRegex(ValueError, "text only"):
            encode_messages(
                [{"role": "user", "content": [{"type": "image_url", "image_url": {}}]}]
            )

    def test_preserves_native_tool_call_and_result_pair(self):
        messages = [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "group_send",
                            "arguments": '{"to":"codex","message":"Task"}',
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "content": "delivered",
                "tool_call_id": "call_1",
                "name": "group_send",
            },
        ]
        payload = json.loads(encode_messages(messages).split("\n", 1)[1])
        self.assertEqual(payload["messages"], messages)
