"""Record model calls in the live tier and answer from the recordings everywhere else (ADR 0006).

A recording is one JSON file, `<prompt ID>/<key>.json`. It holds the key, the parsed answer, the token counts and the
model that answered. It holds no input, no header and no credential. A failed read is never recorded.
"""

import json
import os
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from aml_agent.contracts import ModelCall, ModelOutput, ModelResult, RecordingMissing, Usage
from aml_agent.contracts.base import Contract
from aml_agent.ports import ModelClient


class Recording[OutputT: ModelOutput](Contract):
    key: str
    parsed: OutputT
    provider: str
    model: str
    usage: Usage


def recording_key(call: ModelCall[Any]) -> str:
    """The hash of the prompt, the output schema and the input. The alert, step and agent are not part of it."""
    identity = {
        "prompt_hash": call.prompt.prompt_hash,
        "output_schema": call.output_model.model_json_schema(),
        "data": [block.model_dump(mode="json") for block in call.data],
    }
    return sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ReplayModelClient:
    """With `record_from` it sends each call to that client and saves the answer. Without it, it only replays."""

    def __init__(self, folder: Path, *, record_from: ModelClient | None = None) -> None:
        self._folder = folder
        self._live = record_from

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        key = recording_key(call)
        path = self._folder / call.prompt.prompt_id / f"{key}.json"
        if self._live is None:
            return _replay(call, key, path)
        result = await self._live.complete(call)
        recording = Recording[OutputT](
            key=key, parsed=result.parsed, provider=result.provider, model=result.model, usage=result.usage
        )
        _write(path, recording.model_dump_json(indent=2) + "\n")
        return result


def _replay[OutputT: ModelOutput](call: ModelCall[OutputT], key: str, path: Path) -> ModelResult[OutputT]:
    what = f"{call.prompt.prompt_id} {call.prompt.version}, key {key[:12]}"
    try:
        # The class is built from `output_model` at run time, which a type checker can't follow.
        recording: Recording[OutputT] = Recording[call.output_model].model_validate_json(  # type: ignore[name-defined]
            path.read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        raise RecordingMissing(f"no recording for {what}: run the live tier") from None
    except ValidationError:
        raise RecordingMissing(f"the recording for {what} is damaged: run the live tier") from None
    return ModelResult[OutputT](
        parsed=recording.parsed,
        provider=recording.provider,
        model=recording.model,
        usage=recording.usage,
        duration_ms=0,
        tries=1,
        replayed=True,
    )


def _write(path: Path, text: str) -> None:
    """Write to a temporary file and rename it, so a stopped run never leaves half a recording."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        file.write(text)
    os.replace(file.name, path)
