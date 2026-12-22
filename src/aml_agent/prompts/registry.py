"""Load reviewed TOML system prompts and identify their exact file contents."""

import re
import tomllib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from pydantic import Field

from aml_agent import contracts
from aml_agent.contracts import ConfigInvalid, Contract, JsonScalar, ModelOutput, Prompt

_PROMPT_ID = r"[a-z][a-z0-9_]*"
_VERSION = r"^[0-9]+\.[0-9]+\.[0-9]+$"


class _PromptFile(Contract):
    id: str
    version: Annotated[str, Field(pattern=_VERSION)]
    owner: Annotated[str, Field(min_length=1)]
    output_model: str
    allowed_fields: tuple[str, ...]
    text: Annotated[str, Field(min_length=1)]
    parameters: dict[str, JsonScalar]


@dataclass(frozen=True)
class PromptDefinition:
    prompt: Prompt
    owner: str
    allowed_fields: tuple[str, ...]
    output_model: type[ModelOutput]


class PromptRegistry:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def load(self, prompt_id: str) -> PromptDefinition:
        if not re.fullmatch(_PROMPT_ID, prompt_id):
            raise ConfigInvalid("Invalid prompt ID")
        path = self.directory / f"{prompt_id}.toml"
        try:
            raw = path.read_bytes()
            file = _PromptFile.model_validate(tomllib.loads(raw.decode("utf-8")))
        except FileNotFoundError as exc:
            raise ConfigInvalid(f"Unknown prompt: {prompt_id}") from exc
        except (OSError, ValueError) as exc:
            raise ConfigInvalid(f"Invalid prompt: {prompt_id}") from exc
        if file.id != prompt_id:
            raise ConfigInvalid(f"Prompt ID does not match filename: {prompt_id}")

        output_model = getattr(contracts, file.output_model, None)
        if (
            not isinstance(output_model, type)
            or not issubclass(output_model, ModelOutput)
            or output_model is ModelOutput
        ):
            raise ConfigInvalid(f"Invalid output model: {prompt_id}")

        prompt = Prompt(
            prompt_id=prompt_id,
            version=file.version,
            prompt_hash=sha256(raw).hexdigest(),
            instructions=file.text,
            parameters=file.parameters,
        )
        return PromptDefinition(prompt, file.owner, file.allowed_fields, output_model)
