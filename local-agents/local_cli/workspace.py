"""Bind CLI providers to each creature's current working directory."""

from pathlib import Path

from kohakuterrarium.modules.plugin.base import BasePlugin

from local_cli.provider import ExternalCLIProvider


class CLIWorkspacePlugin(BasePlugin):
    """Update the external CLI working directory before each model call."""

    name = "cli_workspace"

    async def on_load(self, context):
        self.context = context

    async def pre_llm_call(self, messages, **kwargs):
        host = self.context.host_agent
        provider = host.llm if host is not None else None
        if isinstance(provider, ExternalCLIProvider):
            provider.cwd = Path(host.workspace.get()).resolve()
        return None
