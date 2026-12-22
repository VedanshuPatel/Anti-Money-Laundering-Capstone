"""Check the prompt manifest and enforce version changes."""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import Field

from aml_agent.contracts import ConfigInvalid, Contract
from aml_agent.prompts.registry import PromptRegistry


class LockEntry(Contract):
    version: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _LockFile(Contract):
    prompts: dict[str, LockEntry]


def read_lock(raw: bytes) -> dict[str, LockEntry]:
    try:
        return _LockFile.model_validate(tomllib.loads(raw.decode("utf-8"))).prompts
    except ValueError as exc:
        raise ConfigInvalid("Invalid prompt lock") from exc


def verify_lock(directory: Path) -> dict[str, LockEntry]:
    try:
        locked = read_lock((directory / "prompts.lock").read_bytes())
    except OSError as exc:
        raise ConfigInvalid("Missing prompt lock") from exc

    registry = PromptRegistry(directory)
    actual = {}
    for path in sorted(directory.glob("*.toml")):
        prompt = registry.load(path.stem).prompt
        actual[prompt.prompt_id] = LockEntry(version=prompt.version, sha256=prompt.prompt_hash)
    if actual != locked:
        raise ConfigInvalid("Prompt lock does not match the prompt files")
    return locked


def verify_version_bumps(previous: Mapping[str, LockEntry], current: Mapping[str, LockEntry]) -> None:
    for prompt_id in previous.keys() & current.keys():
        before, after = previous[prompt_id], current[prompt_id]
        old_version = tuple(map(int, before.version.split(".")))
        new_version = tuple(map(int, after.version.split(".")))
        if new_version < old_version or (before.sha256 != after.sha256 and new_version == old_version):
            raise ConfigInvalid(f"Prompt version must increase: {prompt_id}")
