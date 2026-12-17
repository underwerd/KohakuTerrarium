import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kohakuterrarium.llm.base import LLMConfig
from kohakuterrarium.llm.profiles.types import LLMProfile

from local_cli.qoder import QoderCLIProvider


class QoderTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_options_reach_process_and_survive_fork(self):
        with TemporaryDirectory() as directory:
            script = Path(directory) / "fake qoder"
            script.write_text(
                f"#!{sys.executable}\n"
                "import json,sys\n"
                "sys.stdin.read()\n"
                "print(json.dumps({'type':'result','subtype':'success',"
                "'result':json.dumps(sys.argv[1:])}))\n",
                encoding="utf-8",
            )
            script.chmod(0o755)
            profile = LLMProfile(
                name="deepseek-v4.1-flash-max-1m",
                model="DeepSeek-Flash",
                max_context=1000000,
                reasoning_effort="max",
                extra_body={
                    "cli_executable": str(script),
                    "cli_cwd": directory,
                    "cli_context_window": 1000000,
                    "cli_reasoning_effort": "low",
                },
            )
            provider = QoderCLIProvider.from_profile(profile)
            for instance in [provider, provider.fork(), provider.with_model("GLM-5.3")]:
                try:
                    result = await instance.chat_complete(
                        [{"role": "user", "content": "Check arguments"}]
                    )
                    argv = json.loads(result.content)
                    self.assertEqual(argv[argv.index("--reasoning-effort") + 1], "max")
                    self.assertEqual(
                        argv[argv.index("--context-window") + 1], "1000000"
                    )
                    self.assertEqual(
                        argv[argv.index("--model") + 1], instance.config.model
                    )
                    self.assertNotIn("--dangerously-skip-permissions", argv)
                    self.assertNotIn("--continue", argv)
                finally:
                    await instance.close()
            self.assertEqual(profile.extra_body["cli_reasoning_effort"], "low")

    async def test_defaults_and_invalid_parameters(self):
        provider = QoderCLIProvider(LLMConfig("Auto"))
        self.assertNotIn("--context-window", provider.command())
        self.assertNotIn("--reasoning-effort", provider.command())
        for value in [0, -1, True, "1000000", 1.5]:
            with self.subTest(context=value), self.assertRaises(ValueError):
                QoderCLIProvider(
                    LLMConfig("DeepSeek-Flash", extra={"cli_context_window": value})
                )
        for effort in ["--force", "ultra", True, 0, ["max"]]:
            with (
                self.subTest(effort=effort),
                self.assertRaisesRegex(ValueError, "reasoning"),
            ):
                QoderCLIProvider(
                    LLMConfig("DeepSeek-Flash", extra={"cli_reasoning_effort": effort})
                )
