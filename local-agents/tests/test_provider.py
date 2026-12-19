import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kohakuterrarium import Agent
from kohakuterrarium.core.config.types import AgentConfig
from kohakuterrarium.llm.base import LLMConfig

from local_cli.provider import AgyCLIProvider, CursorCLIProvider, QoderCLIProvider
from local_cli.workspace import CLIWorkspacePlugin

FAKE_CLI = """import json,os,sys
payload=sys.stdin.read()
if '--input-format' in sys.argv:
    payload=json.loads(payload)['message']['content']
messages=json.loads(payload.split('\\n',1)[1])['messages']
text=json.dumps({'cwd':os.getcwd(),'messages':messages},ensure_ascii=False)
result={'type':'result','subtype':'success','result':text}
if '--input-format' in sys.argv:
    result={'event':'result','result':{'status':'SUCCESS','response':text}}
print(json.dumps(result))
"""


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_each_protocol_fork_and_completion(self):
        with TemporaryDirectory() as directory:
            script = Path(directory) / "fake cli"
            script.write_text(f"#!{sys.executable}\n" + FAKE_CLI, encoding="utf-8")
            script.chmod(0o755)
            for cls in [CursorCLIProvider, AgyCLIProvider, QoderCLIProvider]:
                with self.subTest(cls=cls):
                    provider = cls(
                        LLMConfig(
                            "test",
                            extra={"cli_executable": str(script), "cli_cwd": directory},
                        )
                    )
                    result = await provider.chat_complete(
                        [{"role": "user", "content": "你好"}]
                    )
                    self.assertEqual(json.loads(result.content)["cwd"], directory)
                    binding = object()
                    provider._coordinator_context = binding
                    sibling = provider.fork()
                    self.assertIsNot(sibling._inflight, provider._inflight)
                    self.assertIsNone(sibling._coordinator_context)
                    self.assertIs(provider._coordinator_context, binding)
                    changed = provider.with_model("other")
                    self.assertEqual(changed.config.model, "other")
                    self.assertIsNone(changed._coordinator_context)
                    await sibling.close()
                    result = await provider.chat_complete(
                        [{"role": "user", "content": "Still usable"}]
                    )
                    self.assertIn("Still usable", result.content)
                    self.assertNotIn(
                        "--dangerously-skip-permissions", provider.command()
                    )
                    self.assertNotIn("--force", provider.command())
                    await provider.close()

    async def test_invalid_timeout_and_native_tool_rejection(self):
        for value in [0, -1, float("inf"), float("nan")]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                CursorCLIProvider(LLMConfig("test", extra={"cli_timeout": value}))
        provider = CursorCLIProvider(LLMConfig("test"))
        with self.assertRaisesRegex(ValueError, "own tools"):
            await provider.chat_complete([], tools=["native-tool"])

    async def test_agent_lifecycle_history_and_workspace_changes(self):
        with (
            TemporaryDirectory() as directory,
            patch.dict(os.environ, {"KT_CONFIG_DIR": str(Path(directory) / "config")}),
        ):
            script = Path(directory) / "fake-cli"
            script.write_text(f"#!{sys.executable}\n" + FAKE_CLI, encoding="utf-8")
            script.chmod(0o755)
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            first.mkdir()
            second.mkdir()
            provider = CursorCLIProvider(
                LLMConfig("test", extra={"cli_executable": str(script)})
            )
            config = AgentConfig(
                name="cli-integration",
                tool_format="bracket",
                fork_enabled=False,
                include_hints_in_prompt=False,
                include_tools_in_prompt=False,
                compact={"enabled": False},
            )
            agent = await Agent.build(
                config,
                llm=provider,
                io="headless",
                pwd=first,
                plugins=[CLIWorkspacePlugin()],
            )
            await agent.start()
            try:
                result = await agent.run("First message", timeout=5)
                self.assertEqual(json.loads(result.text)["cwd"], str(first))
                agent.workspace.set(second)
                result = await agent.run("Second message", timeout=5)
                data = json.loads(result.text)
                self.assertEqual(data["cwd"], str(second))
                users = [
                    item["content"]
                    for item in data["messages"]
                    if item["role"] == "user"
                ]
                self.assertTrue(any("First message" in item for item in users))
                self.assertTrue(any("Second message" in item for item in users))
            finally:
                await agent.stop()
