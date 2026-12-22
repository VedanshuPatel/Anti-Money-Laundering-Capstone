"""Loads a reviewed configuration file into a typed model, or stops the run (docs/architecture.md section 7)."""

import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, StringConstraints, ValidationError

from aml_agent.contracts import ConfigInvalid

Written = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
"""Text a person must have written. Blank is the same as missing."""


def problems(error: ValidationError) -> str:
    """Each problem on its own line, naming the setting."""
    return "\n".join(
        f"  {'.'.join(str(part) for part in item['loc']) or '(the file)'}: {item['msg']}"
        for item in error.errors(include_input=False, include_url=False)
    )


def load_toml[M: BaseModel](path: Path | str, model: type[M]) -> M:
    path = Path(path)
    try:
        return model.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise ConfigInvalid(f"{path} was not found") from None
    except tomllib.TOMLDecodeError as error:
        raise ConfigInvalid(f"{path} is not valid TOML: {error}") from None
    except ValidationError as error:
        raise ConfigInvalid(f"{path} is invalid:\n{problems(error)}") from None
