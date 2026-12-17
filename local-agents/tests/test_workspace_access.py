import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from local_cli.workspace_access import AccessConflict, workspace_access


class WorkspaceAccessTests(unittest.TestCase):
    def test_trusted_directory_supports_scoped_updates_without_erasing_rules(self):
        with TemporaryDirectory() as state:
            base = Path(state)
            host = base / "qoder-user"
            host.mkdir()
            user = host / "settings.json"
            workspace = base / "project"
            workspace.mkdir()
            settings = workspace / ".qoder/settings.local.json"
            with patch.dict(os.environ, {"QODER_CONFIG_DIR": str(host)}):
                self.assertFalse(workspace_access(str(workspace))["trusted"])
                with self.assertRaisesRegex(ValueError, "Trust this directory"):
                    workspace_access(str(workspace), web=True)
                self.assertFalse(settings.exists())
                user.write_text(
                    json.dumps({"permissions": {"trustDirectories": [str(workspace)]}}),
                    encoding="utf-8",
                )
                saved_user = user.read_bytes()
                settings.parent.mkdir()
                settings.write_text(
                    json.dumps(
                        {
                            "general": {"theme": "dark"},
                            "permissions": {
                                "allow": ["Read"],
                                "deny": ["Bash"],
                                "ask": ["Edit(secrets.txt)"],
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                summary = workspace_access(str(workspace), web=True, edit=True)
                self.assertEqual(
                    summary,
                    {
                        "path": str(workspace),
                        "cli": "qoder",
                        "settings_file": ".qoder/settings.local.json",
                        "trusted": True,
                        "web": True,
                        "edit": True,
                        "rules": {
                            "allow": ["Read", "WebSearch", "WebFetch"],
                            "ask": ["Edit(secrets.txt)"],
                            "deny": ["Bash"],
                        },
                    },
                )
                raw = json.loads(settings.read_text(encoding="utf-8"))
                self.assertEqual(
                    raw["general"],
                    {"theme": "dark", "defaultPermissionMode": "accept_edits"},
                )
                self.assertEqual(
                    raw["permissions"],
                    {
                        "allow": ["Read", "WebSearch", "WebFetch"],
                        "deny": ["Bash"],
                        "ask": ["Edit(secrets.txt)"],
                    },
                )
                self.assertEqual(user.read_bytes(), saved_user)
                with self.assertRaises(AccessConflict):
                    workspace_access(
                        str(workspace),
                        rules={"allow": []},
                        expected_rules={"allow": ["Read"]},
                    )
                with self.assertRaisesRegex(ValueError, "one non-empty"):
                    workspace_access(str(workspace), rules={"deny": ["Read\nWrite"]})
                self.assertEqual(workspace_access(str(workspace)), summary)
                amended = workspace_access(
                    str(workspace),
                    rules={"ask": [], "deny": ["Bash(rm:*)"]},
                    expected_rules={"ask": ["Edit(secrets.txt)"]},
                )
                self.assertEqual(amended["rules"]["deny"], ["Bash(rm:*)"])
                self.assertEqual(amended["rules"]["ask"], [])
                self.assertFalse(workspace_access(str(workspace), web=False)["web"])
                self.assertTrue(workspace_access(str(workspace))["edit"])
                self.assertEqual(
                    json.loads(settings.read_text(encoding="utf-8"))["permissions"][
                        "allow"
                    ],
                    ["Read"],
                )
                with self.assertRaises(ValueError):
                    workspace_access(str(workspace / "missing"), edit=True)

    def test_rejects_workspace_settings_symlink(self):
        with TemporaryDirectory() as state:
            workspace = Path(state)
            target = workspace / "untouched.json"
            target.write_text("{}", encoding="utf-8")
            (workspace / ".qoder").mkdir()
            (workspace / ".qoder/settings.local.json").symlink_to(target)
            with self.assertRaisesRegex(ValueError, "inside the working directory"):
                workspace_access(str(workspace), edit=True)
            self.assertEqual(target.read_text(encoding="utf-8"), "{}")

    def test_cursor_stores_only_native_project_lists(self):
        with TemporaryDirectory() as state:
            workspace = Path(state)
            rules = {
                "allow": ["Shell(ls)", "Mcp(search:find)"],
                "deny": ["Read(secret)"],
            }
            with self.assertRaisesRegex(ValueError, "does not support"):
                workspace_access(str(workspace), cli="cursor", rules={"ask": []})
            self.assertFalse((workspace / ".cursor").exists())
            result = workspace_access(str(workspace), cli="cursor", rules=rules)
            self.assertEqual(result["settings_file"], ".cursor/cli.json")
            self.assertEqual(result["rules"], rules)
            self.assertEqual(
                json.loads(
                    (workspace / ".cursor/cli.json").read_text(encoding="utf-8")
                ),
                {"permissions": rules},
            )
            self.assertFalse((workspace / ".qoder").exists())
