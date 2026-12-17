import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kohakuterrarium.core.config.load import load_agent_config
from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.llm.profiles.backend_registry import load_backend_class
from kohakuterrarium.llm.profiles.resolve import get_preset

from local_cli.qoder import QoderCLIProvider
from local_cli.event_runtime import (
    QoderCoordinatorProvider,
    CursorCoordinatorProvider,
    AgyCoordinatorProvider,
)
from local_cli.model_options import (
    CAPABILITIES,
    AgyCLIProvider,
    CursorCLIProvider,
)


class CatalogTests(unittest.TestCase):
    def test_installed_catalog_and_deepseek_variations(self):
        root = Path(__file__).resolve().parents[1]
        with (
            TemporaryDirectory() as directory,
            patch.dict(os.environ, {"KT_CONFIG_DIR": directory}),
        ):
            packages = Path(directory) / "packages"
            packages.mkdir()
            (packages / "local-cli.link").write_text(str(root), encoding="utf-8")
            self.assertIs(load_backend_class("qoder-cli"), QoderCLIProvider)
            self.assertIs(
                load_backend_class("qoder-coordinator"), QoderCoordinatorProvider
            )
            self.assertIs(load_backend_class("agy-cli"), AgyCLIProvider)
            self.assertIs(load_backend_class("agy-coordinator"), AgyCoordinatorProvider)
            self.assertIs(load_backend_class("cursor-cli"), CursorCLIProvider)
            self.assertIs(
                load_backend_class("cursor-coordinator"), CursorCoordinatorProvider
            )
            presets = get_all_presets()
            for provider, count in [
                ("agy-cli", 18),
                ("agy-coordinator", 18),
                ("qoder-cli", 16),
                ("qoder-coordinator", 16),
                ("cursor-cli", 22),
                ("cursor-coordinator", 22),
            ]:
                keys = [key for key in presets if key[0] == provider]
                self.assertEqual(len(keys), count)
                for backend, name in keys:
                    profile = get_preset(name, backend)
                    self.assertIsNotNone(profile)
                    self.assertEqual(profile.provider, provider)
                    groups = presets[(provider, name)].get("variation_groups", {})
                    for group, options in groups.items():
                        for option in options:
                            varied = get_preset(f"{name}@{group}={option}", provider)
                            instance = load_backend_class(provider).from_profile(varied)
                            if group == "context" and provider == "qoder-cli":
                                self.assertEqual(
                                    instance.context_window, varied.max_context
                                )
                            if group == "reasoning" and provider.startswith("agy"):
                                self.assertTrue(
                                    instance.config.model.endswith("-" + option)
                                )
            alias = get_preset("qwen4-max-preview", "qoder-cli")
            self.assertEqual(alias.model, "Qwen4-Max")
            default = get_preset("deepseek-v4.1-flash-max-1m", "qoder-cli")
            self.assertEqual(default.model, "DeepSeek-Flash")
            self.assertEqual(default.reasoning_effort, "max")
            self.assertEqual(default.max_context, 1000000)
            for effort in ["none", "low", "high", "max"]:
                for context, size in [
                    ("200k", 200000),
                    ("400k", 400000),
                    ("1m", 1000000),
                ]:
                    selector = (
                        "deepseek-v4.1-flash-max-1m"
                        f"@reasoning={effort},context={context}"
                    )
                    profile = get_preset(selector, "qoder-cli")
                    self.assertEqual(profile.max_context, size)
                    command = QoderCLIProvider.from_profile(profile).command()
                    self.assertEqual(
                        command[command.index("--reasoning-effort") + 1], effort
                    )
                    self.assertEqual(
                        command[command.index("--context-window") + 1], str(size)
                    )
            for variation in ["reasoning=ultra", "context=2m"]:
                with self.subTest(variation=variation), self.assertRaises(ValueError):
                    get_preset(f"deepseek-v4.1-flash-max-1m@{variation}", "qoder-cli")
            creature = load_agent_config("@local-cli/creatures/qoder-deepseek")
            self.assertEqual(
                creature.llm_profile, "qoder-cli/deepseek-v4.1-flash-max-1m"
            )
            efficient = get_preset("efficient", "qoder-cli")
            self.assertEqual(efficient.max_context, 200000)
            self.assertNotIn(
                "context",
                presets[("qoder-cli", "efficient")].get("variation_groups", {}),
            )
            self.assertNotIn(
                "reasoning", presets[("qoder-cli", "auto")]["variation_groups"]
            )
            for selector in ["grok-4.7-high", "grok-4.7-high-fast"]:
                for effort in ["low", "medium", "high", "xhigh"]:
                    for context in ["256k", "500k"]:
                        for speed in ["normal", "fast"]:
                            profile = get_preset(
                                f"{selector}@reasoning={effort},context={context},speed={speed}",
                                "cursor-cli",
                            )
                            instance = CursorCLIProvider.from_profile(profile)
                            self.assertEqual(
                                profile.max_context, int(context[:-1]) * 1000
                            )
                            self.assertIn(
                                instance.config.model,
                                [
                                    v["model"]
                                    for v in CAPABILITIES["cursor"]["grok-4.7"][
                                        "variants"
                                    ]
                                ],
                            )
