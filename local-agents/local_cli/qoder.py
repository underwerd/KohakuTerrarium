"""Run Qoder with explicit reasoning effort and context-window settings."""

from kohakuterrarium.llm.base import LLMConfig

from local_cli.provider import QoderCLIProvider as BaseQoderCLIProvider

EFFORTS = {"disabled", "off", "none", "low", "medium", "high", "xhigh", "max"}


class QoderCLIProvider(BaseQoderCLIProvider):
    """Forward model-preset parameters to the Qoder CLI for each invocation."""

    def __init__(self, config: LLMConfig):
        super().__init__(config)
        options = config.extra or {}
        self.reasoning_effort = options.get("cli_reasoning_effort", "")
        if not isinstance(self.reasoning_effort, str) or (
            self.reasoning_effort and self.reasoning_effort not in EFFORTS
        ):
            raise ValueError("Unsupported Qoder cli_reasoning_effort")
        self.context_window = options.get("cli_context_window")
        if self.context_window is not None and (
            type(self.context_window) is not int or self.context_window <= 0
        ):
            raise ValueError("cli_context_window must be a positive integer")

    @classmethod
    def from_profile(cls, profile):
        options = dict(profile.extra_body or {})
        if profile.reasoning_effort:
            options["cli_reasoning_effort"] = profile.reasoning_effort
        return cls(LLMConfig(model=profile.model, extra=options))

    def command(self):
        command = super().command()
        if self.reasoning_effort:
            command.extend(["--reasoning-effort", self.reasoning_effort])
        if self.context_window is not None:
            command.extend(["--context-window", str(self.context_window)])
        return command
