"""The public contract models, their JSON schemas and the committed snapshot of those schemas."""

import json
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from aml_agent import contracts

SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"
BASE_CLASSES = frozenset({"Contract", "ModelOutput", "ServiceRecord"})
FORBIDDEN_IN_MODEL_OUTPUT = frozenset({"disposition", "reasons"})


class SnapshotExistsError(Exception):
    """A snapshot for this contract version already exists and differs: the version must go up."""


def public_models() -> dict[str, type[BaseModel]]:
    """Every model `aml_agent.contracts` exports, except the three base classes."""
    found = {}
    for name in contracts.__all__:
        value = getattr(contracts, name)
        if isinstance(value, type) and issubclass(value, BaseModel) and name not in BASE_CLASSES:
            found[name] = value
    return found


def public_enums() -> dict[str, type[Enum]]:
    found = {}
    for name in contracts.__all__:
        value = getattr(contracts, name)
        if isinstance(value, type) and issubclass(value, Enum):
            found[name] = value
    return found


def model_outputs() -> list[type[BaseModel]]:
    """Every subclass of ModelOutput, at any depth."""
    pending, seen = list(contracts.ModelOutput.__subclasses__()), []
    while pending:
        cls = pending.pop()
        if cls not in seen:
            seen.append(cls)
            pending.extend(cls.__subclasses__())
    return sorted(seen, key=lambda cls: cls.__name__)


def _property_names(schema: Any) -> set[str]:
    names: set[str] = set()
    if isinstance(schema, dict):
        if isinstance(schema.get("properties"), dict):
            names.update(schema["properties"])
        for value in schema.values():
            names |= _property_names(value)
    elif isinstance(schema, list):
        for item in schema:
            names |= _property_names(item)
    return names


def forbidden_fields(model: type[BaseModel]) -> list[str]:
    """Names of `disposition` or `reasons` fields anywhere in the model's schema, nested models included."""
    return sorted(_property_names(model.model_json_schema()) & FORBIDDEN_IN_MODEL_OUTPUT)


def contract_schemas() -> dict[str, Any]:
    return {name: model.model_json_schema() for name, model in sorted(public_models().items())}


def snapshot_path(version: str) -> Path:
    return SNAPSHOT_DIR / f"contracts-{version}.json"


def render_snapshot(version: str, schemas: dict[str, Any]) -> str:
    return json.dumps({"contract_version": version, "schemas": schemas}, indent=1, sort_keys=True) + "\n"


def write_snapshot(path: Path, version: str, schemas: dict[str, Any]) -> None:
    """Write the snapshot for a version. Refuse to change one that exists, because that needs a version bump."""
    text = render_snapshot(version, schemas)
    if path.exists() and path.read_text(encoding="utf-8") != text:
        raise SnapshotExistsError(
            f"{path.name} already exists and the schemas differ. Raise CONTRACT_VERSION "
            "(docs/contracts.md section 7) and write a new snapshot."
        )
    path.write_text(text, encoding="utf-8")


def load_snapshot(version: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(snapshot_path(version).read_text(encoding="utf-8"))
    return loaded
