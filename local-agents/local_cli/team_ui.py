"""Package-owned UI operations for previewing and saving role-based teams."""

import asyncio

import yaml

from kohakuterrarium.modules.ui_owner import (
    OwnerArgumentError,
    OwnerForbiddenError,
    UIOwnerMixin,
)

from local_cli.teams import (
    TEAM_ROOT,
    ROLES,
    catalog,
    compile_team,
    save_team,
    team_path,
)


class TeamBuilderUI(UIOwnerMixin):
    """Keep team configuration in the installed package, independent of sessions."""

    def __init__(self, directory=TEAM_ROOT):
        self.directory = directory

    async def ui_state(self, context=None):
        return {
            "types": await asyncio.to_thread(catalog),
            "roles": list(ROLES),
            "saved": sorted(
                p.parent.name for p in self.directory.glob("*/terrarium.yaml")
            ),
        }

    async def ui_call(self, action, args, context=None):
        if action not in {"preview", "save", "load"}:
            raise OwnerArgumentError(f"Unknown team action: {action}")
        if action == "save" and context is not None and not context.is_admin:
            raise OwnerForbiddenError("Saving host team recipes requires admin access")
        try:
            if action == "load":
                path = team_path(args.get("name"), self.directory)
                data = await asyncio.to_thread(path.read_text, encoding="utf-8")
                spec = yaml.safe_load(data)["local_cli_team"]
                return compile_team(spec)["local_cli_team"]
            spec = args.get("team")
            recipe = await asyncio.to_thread(compile_team, spec)
            result = {
                "yaml": yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
                "ref": f"@local-cli/terrariums/teams/{recipe['terrarium']['name']}",
            }
            result["command"] = f"kt run {result['ref']} --mode tui"
            if action == "save":
                path = await asyncio.to_thread(save_team, spec, self.directory)
                result["path"] = str(path)
            return result
        except (ValueError, KeyError, FileNotFoundError, yaml.YAMLError) as error:
            raise OwnerArgumentError(str(error)) from error
