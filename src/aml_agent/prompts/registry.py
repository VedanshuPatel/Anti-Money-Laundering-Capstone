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


class _BasePrompt(Contract):
    """Pin the shared file inside the derived prompt's own hash and replay key."""

    id: str
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _PromptFile(Contract):
    id: str
    version: Annotated[str, Field(pattern=_VERSION)]
    owner: Annotated[str, Field(min_length=1)]
    output_model: str
    allowed_fields: tuple[str, ...]
    text: Annotated[str, Field(min_length=1)]
    parameters: dict[str, JsonScalar]
    base: _BasePrompt | None = None


@dataclass(frozen=True)
class PromptDefinition:
    prompt: Prompt
    owner: str
    allowed_fields: tuple[str, ...]
    output_model: type[ModelOutput]


class PromptRegistry:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _read(self, prompt_id: str) -> tuple[_PromptFile, str]:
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
        return file, sha256(raw).hexdigest()

    def load(self, prompt_id: str) -> PromptDefinition:
        file, digest = self._read(prompt_id)
        instructions = file.text
        if file.base is not None:
            base, base_digest = self._read(file.base.id)
            if base_digest != file.base.sha256:
                raise ConfigInvalid(f"Base prompt {base.id} changed. Review and update {prompt_id}.")
            if base.base is not None or (base.output_model, base.allowed_fields) != (
                file.output_model,
                file.allowed_fields,
            ):
                raise ConfigInvalid(f"Incompatible base prompt {base.id} for {prompt_id}")
            instructions = base.text + "\n" + file.text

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
            prompt_hash=digest,
            instructions=instructions,
            parameters=file.parameters,
        )
        return PromptDefinition(prompt, file.owner, file.allowed_fields, output_model)
