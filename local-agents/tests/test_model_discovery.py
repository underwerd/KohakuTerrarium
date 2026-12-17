import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.llm.profiles.resolve import get_preset
from local_cli.live_catalog import PACKAGE, parse_models, sync_models


class ModelDiscoveryTests(unittest.TestCase):
    def test_reads_native_model_ids_and_ignores_diagnostics(self):
        self.assertEqual(
            parse_models(
                "agy",
                "Fetching available models...\ngemini-4-neon-high\tGemini 4 Neon (High)\n",
            ),
            ["gemini-4-neon-high"],
        )
        self.assertEqual(
            parse_models("qoder", "status\nMODEL\nDeepSeek-Flash\nbad model\n"),
            ["DeepSeek-Flash"],
        )
        self.assertEqual(
            parse_models("cursor", "other - Other\ncursor-grok-4.6-xhigh - Grok\n"),
            ["cursor-grok-4.6-xhigh"],
        )
        self.assertEqual(parse_models("qoder", "Unauthorized"), [])

    def test_published_models_resolve_and_failed_refresh_keeps_previous_entries(self):
        with (
            TemporaryDirectory() as root,
            patch.dict(os.environ, {"KT_CONFIG_DIR": root}),
        ):
            packages = Path(root) / "packages"
            packages.mkdir()
            (packages / "local-cli.link").write_text(
                str(Path(__file__).resolve().parents[1]), encoding="utf-8"
            )
            listing = {
                "agy": ["gemini-4-neon-low", "gemini-4-neon-high"],
                "qoder": ["New-Qoder"],
                "cursor": ["cursor-grok-9.9-high"],
            }
            self.assertNotIn(("agy-cli", "gemini-4-neon-high"), get_all_presets())
            with patch(
                "local_cli.live_catalog._discover", side_effect=listing.get
            ) as read:
                result = sync_models()
                self.assertEqual(result, {"changed": True, "added": 8, "failed": []})
                self.assertFalse(sync_models()["changed"])
                self.assertEqual(read.call_count, 3)
            for provider in ("agy-cli", "agy-coordinator"):
                preset = get_preset("gemini-4-neon-low", provider)
                self.assertEqual(preset.model, "gemini-4-neon-low")
            self.assertEqual(get_preset("new-qoder", "qoder-cli").model, "New-Qoder")
            self.assertEqual(
                get_preset("grok-9.9-high", "cursor-cli").model, "cursor-grok-9.9-high"
            )
            manifest = packages / PACKAGE / "kohaku.yaml"
            before = manifest.read_bytes()
            with (
                patch("local_cli.live_catalog._discover", return_value=[]),
                patch("local_cli.live_catalog.FRESH_SECONDS", 0),
            ):
                failed = sync_models()
            self.assertEqual(failed["failed"], ["agy", "qoder", "cursor"])
            self.assertEqual(manifest.read_bytes(), before)
