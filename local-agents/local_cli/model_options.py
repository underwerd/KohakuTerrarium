"""Map model-picker parameters to supported agy and Cursor CLI selections."""

import json
from dataclasses import replace
from pathlib import Path

from local_cli.coordinator import AgyCoordinatorProvider as BaseCoordinatorProvider
from local_cli.provider import AgyCLIProvider as BaseAgyCLIProvider
from local_cli.provider import CursorCLIProvider as BaseCursorCLIProvider

CAPABILITIES = json.loads(
    Path(__file__).with_name("model_capabilities.json").read_text(encoding="utf-8")
)


def agy_model(model, effort):
    """Resolve an agy effort to a model ID advertised by the CLI."""
    if not effort:
        return model
    for family, variants in CAPABILITIES["agy"].items():
        if model == family or model in variants.values():
            if not isinstance(effort, str) or effort not in variants:
                raise ValueError(f"Unsupported agy effort for {family}: {effort!r}")
            return variants[effort]
    raise ValueError(f"agy model has no adjustable effort: {model}")


def cursor_model(model, effort, options):
    """Resolve Cursor effort, context and speed to a catalogued model variant."""
    if not isinstance(model, str) or not model:
        raise ValueError("Cursor model must be a non-empty string")
    selected = None
    for family in CAPABILITIES["cursor"].values():
        for variant in family["variants"]:
            if model in {variant["legacy"], variant["model"]}:
                selected = (family, variant)
                break
        if selected:
            break
    if selected is None:
        if effort or any(key in options for key in ["cli_context", "cli_fast"]):
            raise ValueError(
                f"Cursor model has no catalogued parameter choices: {model}"
            )
        return model
    family, variant = selected
    parameters = dict(variant["parameters"])
    if effort:
        key = "reasoning_effort" if "reasoning_effort" in parameters else "effort"
        parameters[key] = effort
    if "cli_context" in options:
        if "context" not in family["parameters"]:
            raise ValueError(f"Cursor model has a fixed context window: {model}")
        parameters["context"] = options["cli_context"]
    if "cli_fast" in options:
        if type(options["cli_fast"]) is not bool:
            raise ValueError("cli_fast must be a boolean")
        parameters["fast"] = "true" if options["cli_fast"] else "false"
    for candidate in family["variants"]:
        if candidate["parameters"] == parameters:
            return candidate["model"]
    raise ValueError(f"Unsupported Cursor model parameters for {model}: {parameters}")


class AgyCLIProvider(BaseAgyCLIProvider):
    """Apply the selected effort before building the agy CLI provider."""

    @classmethod
    def from_profile(cls, profile):
        model = agy_model(profile.model, profile.reasoning_effort)
        return super().from_profile(replace(profile, model=model))


class CursorCLIProvider(BaseCursorCLIProvider):
    """Apply Cursor model-picker parameters using the CLI's model catalog."""

    @classmethod
    def from_profile(cls, profile):
        model = cursor_model(
            profile.model, profile.reasoning_effort, profile.extra_body or {}
        )
        return super().from_profile(replace(profile, model=model))

    def with_model(self, name):
        model = cursor_model(name, "", self.config.extra or {})
        clone = type(self)(replace(self.config, model=model))
        clone.cwd = self.cwd
        return clone


class AgyCoordinatorProvider(BaseCoordinatorProvider, AgyCLIProvider):
    """Keep native team scheduling while applying the selected agy effort."""
