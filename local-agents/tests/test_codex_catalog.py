import base64
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kohakuterrarium.llm.codex.auth import CodexTokens
from kohakuterrarium.llm.presets.catalog import get_all_presets
from kohakuterrarium.llm.profiles.resolve import get_preset
from local_cli.codex_catalog import PACKAGE, sync_codex_models


def _token(subject):
    payload = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode()
    return CodexTokens(
        f"header.{payload.rstrip('=')}.signature", "test", account_id="group"
    )


class CodexCatalogTests(unittest.TestCase):
    def test_visible_models_enter_the_native_picker_and_a_mismatched_login_keeps_them(
        self,
    ):
        with (
            TemporaryDirectory() as root,
            patch.dict(os.environ, {"KT_CONFIG_DIR": root, "CODEX_HOME": root}),
        ):
            path = Path(root)
            matching = _token("local-user")
            matching.save(path / "auth.json")
            matching.save(path / "codex-auth.json")
            row = {
                "slug": "gpt-model-sync-test",
                "visibility": "list",
                "supported_in_api": True,
                "context_window": 500_000,
                "max_context_window": 872_000,
                "default_reasoning_level": "low",
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}],
            }
            (path / "models_cache.json").write_text(
                json.dumps(
                    {
                        "models": [
                            row,
                            {**row, "slug": "hidden-sync-test", "visibility": "hide"},
                            {
                                **row,
                                "slug": "unavailable-sync-test",
                                "supported_in_api": False,
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            existing = get_all_presets()[("codex", "gpt-6.1-sol")]
            self.assertEqual(
                sync_codex_models(), {"changed": True, "added": 1, "failed": []}
            )
            self.assertEqual(
                sync_codex_models(), {"changed": False, "added": 0, "failed": []}
            )
            model = get_preset("gpt-model-sync-test@reasoning=high", "codex")
            self.assertEqual(
                (model.model, model.reasoning_effort, model.max_context),
                (row["slug"], "high", 500_000),
            )
            self.assertIsNone(get_preset("hidden-sync-test", "codex"))
            self.assertIsNone(get_preset("unavailable-sync-test", "codex"))
            self.assertEqual(get_all_presets()[("codex", "gpt-6.1-sol")], existing)
            manifest = path / "packages" / PACKAGE / "kohaku.yaml"
            saved = manifest.read_bytes()
            _token("another-user").save(path / "codex-auth.json")
            self.assertEqual(sync_codex_models()["failed"], ["codex"])
            self.assertEqual(manifest.read_bytes(), saved)
