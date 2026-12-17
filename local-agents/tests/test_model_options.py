import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kohakuterrarium.llm.profiles.types import LLMProfile

from local_cli.model_options import (
    AgyCLIProvider,
    AgyCoordinatorProvider,
    CursorCLIProvider,
    agy_model,
    cursor_model,
)


class SelectableTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_switch_preserves_context_and_speed(self):
        profile = LLMProfile(
            name="grok-options",
            model="grok-4.7-high",
            reasoning_effort="low",
            extra_body={"cli_context": "500k", "cli_fast": True},
        )
        provider = CursorCLIProvider.from_profile(profile)
        switched = provider.with_model("grok-4.7-medium")
        self.assertEqual(
            switched.command()[switched.command().index("--model") + 1],
            "grok-4.7[context=500k,reasoning_effort=medium,fast=true]",
        )
        with self.assertRaises(ValueError):
            provider.with_model("cursor-grok-4.6-high")

    async def test_selected_options_reach_cli_and_survive_fork(self):
        cases = [
            (
                AgyCLIProvider,
                "gemini-4-hydrogen-xhigh",
                "low",
                {},
                "gemini-4-hydrogen-low",
            ),
            (
                AgyCoordinatorProvider,
                "gemini-4-argon-high",
                "medium",
                {},
                "gemini-4-argon-medium",
            ),
            (
                CursorCLIProvider,
                "grok-4.7-high-fast",
                "low",
                {"cli_context": "500k", "cli_fast": False},
                "grok-4.7[context=500k,reasoning_effort=low,fast=false]",
            ),
            (
                CursorCLIProvider,
                "cursor-grok-4.6-high",
                "xhigh",
                {"cli_fast": True},
                "grok-4.6[effort=xhigh,fast=true]",
            ),
        ]
        with TemporaryDirectory() as directory:
            script = Path(directory) / "fake cli"
            script.write_text(
                f"#!{sys.executable}\n"
                "import json,sys\n"
                "sys.stdin.read()\n"
                "text=json.dumps(sys.argv[1:])\n"
                "if '--input-format' in sys.argv:\n"
                "    result={'event':'result','result':{'status':'SUCCESS','response':text}}\n"
                "else:\n"
                "    result={'type':'result','subtype':'success','result':text}\n"
                "print(json.dumps(result))\n",
                encoding="utf-8",
            )
            script.chmod(0o755)
            for cls, model, effort, extra, expected in cases:
                profile = LLMProfile(
                    name="selected",
                    model=model,
                    reasoning_effort=effort,
                    extra_body={
                        **extra,
                        "cli_executable": str(script),
                        "cli_cwd": directory,
                    },
                )
                provider = cls.from_profile(profile)
                for instance in [provider, provider.fork()]:
                    try:
                        response = await instance.chat_complete(
                            [{"role": "user", "content": "Verify parameters"}]
                        )
                        args = json.loads(response.content)
                        self.assertEqual(args[args.index("--model") + 1], expected)
                        self.assertNotIn("--force", args)
                        self.assertNotIn("--dangerously-skip-permissions", args)
                    finally:
                        await instance.close()
                self.assertEqual(profile.model, model)
            self.assertTrue(AgyCoordinatorProvider.supports_native_tools)

    async def test_unsupported_model_parameters_are_rejected(self):
        self.assertEqual(
            agy_model("gemini-pro-orchestrator-g1-pro", ""),
            "gemini-pro-orchestrator-g1-pro",
        )
        for model, effort in [
            ("gemini-4-argon-high", "xhigh"),
            ("gpt-oss-120b-medium", "high"),
            ("gemini-pro-orchestrator-g1-pro", "high"),
        ]:
            with self.subTest(model=model), self.assertRaises(ValueError):
                agy_model(model, effort)
        for model, effort, options in [
            ("", "", {}),
            ("grok-4.7-high", "max", {}),
            ("grok-4.7-high", "high", {"cli_context": "1m"}),
            ("cursor-grok-4.6-high", "high", {"cli_context": "500k"}),
            ("cursor-grok-4.5-high", "xhigh", {}),
            ("grok-4.7-high", "high", {"cli_fast": "true"}),
            ("unknown", "high", {}),
        ]:
            with (
                self.subTest(model=model, options=options),
                self.assertRaises(ValueError),
            ):
                cursor_model(model, effort, options)
