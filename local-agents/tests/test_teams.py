import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import yaml

from kohakuterrarium import Terrarium
from kohakuterrarium.modules.ui_owner import OwnerArgumentError, OwnerForbiddenError
from kohakuterrarium.testing.llm import ScriptedLLM
from kohakuterrarium.terrarium.creature.host import build_creature

from local_cli.teams import TYPES, compile_team, save_team
from local_cli.team_ui import TeamBuilderUI


def sample():
    return {
        "name": "example_team",
        "nodes": [
            {
                "name": "root",
                "type": "qoder",
                "role": "lead",
                "model": "qwen4-max",
                "variations": {"reasoning": "xhigh", "context": "1m"},
            },
            {
                "name": "deepseek",
                "type": "qoder",
                "role": "executor",
                "model": "deepseek-v4.1-flash-max-1m",
                "instructions": "Only edit src/.",
            },
            {
                "name": "review",
                "type": "grok",
                "role": "reviewer",
                "model": "grok-4.7-high",
            },
            {
                "name": "research",
                "type": "agy",
                "role": "researcher",
                "model": "gemini-4-argon-high",
            },
        ],
    }


class TeamTests(unittest.IsolatedAsyncioTestCase):
    async def test_each_lead_type_builds_a_mixed_team(self):
        with TemporaryDirectory() as directory:
            for kind, info in TYPES.items():
                with self.subTest(lead=kind):
                    spec = sample()
                    spec["nodes"][0].update(
                        type=kind, model=info["model"], variations={}
                    )
                    path = save_team(spec, Path(directory) / kind)
                    actual = {}

                    def builder(config, **kwargs):
                        creature = build_creature(
                            config, llm=ScriptedLLM([]), io="headless", **kwargs
                        )
                        actual[config.name] = creature
                        return creature

                    async with Terrarium(pwd=directory) as engine:
                        await engine.apply_recipe(
                            path, creature_builder=builder, session=False
                        )
                        self.assertEqual(
                            set(actual), {"root", "deepseek", "review", "research"}
                        )
                        root = actual["root"].agent.config
                        self.assertEqual(root.tool_format, "native")
                        self.assertEqual(
                            root.llm_profile, f"{info['coordinator']}/{info['model']}"
                        )
                        self.assertEqual(
                            root.extra_body["coordinator_workers"],
                            ["deepseek", "review", "research"],
                        )
                        self.assertIn(
                            "Only edit src/.",
                            actual["deepseek"].agent.config.system_prompt,
                        )
                        self.assertIn(
                            "Independently review",
                            actual["review"].agent.config.system_prompt,
                        )
                        self.assertEqual(
                            actual["deepseek"].agent.config.llm_profile,
                            "qoder-cli/deepseek-v4.1-flash-max-1m",
                        )
                    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
                    self.assertEqual(compile_team(loaded["local_cli_team"]), loaded)

    async def test_invalid_team_is_rejected_before_writing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cases = []
            for edit in [
                lambda s: s.update(name="../escape"),
                lambda s: s["nodes"][1].update(name="root"),
                lambda s: s["nodes"][1].update(role="lead"),
                lambda s: s["nodes"][0].update(role="executor"),
                lambda s: s["nodes"][0].update(type=[]),
                lambda s: s["nodes"][0].update(variations={"context": "2m"}),
                lambda s: s["nodes"][1].update(model="qoder-cli/Auto"),
                lambda s: s["nodes"][1].update(
                    model="efficient", variations={"reasoning": "max"}
                ),
            ]:
                spec = sample()
                edit(spec)
                cases.append(spec)
            for spec in cases:
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    save_team(spec, root)
                self.assertEqual(list(root.iterdir()), [])
            good = sample()
            path = save_team(good, root)
            before = path.read_bytes()
            good["nodes"][1]["instructions"] = "different"
            with self.assertRaisesRegex(ValueError, "already exists"):
                save_team(good, root)
            self.assertEqual(path.read_bytes(), before)
            (root / "escape").symlink_to(
                Path(directory).parent, target_is_directory=True
            )
            good["name"] = "escape"
            with self.assertRaisesRegex(ValueError, "escapes"):
                save_team(good, root)

    async def test_owner_preview_save_load_and_permission(self):
        with TemporaryDirectory() as directory:
            owner = TeamBuilderUI(Path(directory))
            spec = sample()
            preview = await owner.ui_call("preview", {"team": spec})
            self.assertIn(
                "qoder-coordinator/qwen4-max@context=1m,reasoning=xhigh",
                preview["yaml"],
            )
            self.assertEqual(list(Path(directory).iterdir()), [])
            with self.assertRaises(OwnerForbiddenError):
                await owner.ui_call(
                    "save", {"team": spec}, SimpleNamespace(is_admin=False)
                )
            saved = await owner.ui_call(
                "save", {"team": spec}, SimpleNamespace(is_admin=True)
            )
            self.assertTrue(Path(saved["path"]).is_file())
            loaded = await owner.ui_call("load", {"name": spec["name"]})
            self.assertEqual(compile_team(loaded), compile_team(spec))
            state = await owner.ui_state()
            self.assertIn(spec["name"], state["saved"])
            self.assertEqual(set(state["types"]), set(TYPES))
            self.assertNotIn("api_key", str(state))
            with self.assertRaises(OwnerArgumentError):
                await owner.ui_call("load", {"name": "../escape"})
            with self.assertRaises(OwnerArgumentError):
                await owner.ui_call("save", {"team": copy.deepcopy(spec)})
