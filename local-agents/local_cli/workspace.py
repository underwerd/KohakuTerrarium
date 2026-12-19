"""Bind CLI providers to each creature's current working directory."""

from pathlib import Path

from kohakuterrarium.modules.plugin.base import BasePlugin
from kohakuterrarium.terrarium.channels.channels import TERRARIUM_ENGINE_KEY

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
            if provider.supports_native_tools:
                context = host.executor._build_tool_context()
                provider._coordinator_context = (
                    context
                    if context.environment is not None
                    and context.environment.get(TERRARIUM_ENGINE_KEY) is not None
                    else None
                )
        return None
