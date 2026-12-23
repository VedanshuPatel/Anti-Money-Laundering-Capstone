"""The saved result of the stability eval: the dispositions of the same alerts in several runs of the real models."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from evals.build_half import ROOT

RUNS_COMPARED = 3
SAVED = ROOT / "evals" / "results" / "stability.json"

type Dispositions = Mapping[str, Sequence[str | None]]


def prompts_now() -> str:
    """Changes with any prompt. A result measured with other prompts says nothing about these."""
    return hashlib.sha256((ROOT / "config" / "prompts" / "prompts.lock").read_bytes()).hexdigest()


def is_stable(dispositions: Sequence[str | None]) -> bool:
    return len(dispositions) >= RUNS_COMPARED and len(set(dispositions)) == 1 and None not in dispositions


def load_stability(path: Path = SAVED) -> dict[str, list[str | None]]:
    """The dispositions by fixture. Empty when nothing was measured with the prompts of today."""
    if not path.exists():
        return {}
    saved = json.loads(path.read_text(encoding="utf-8"))
    return dict(saved["dispositions"]) if saved["prompts"] == prompts_now() else {}


def save_stability(given: Dispositions, path: Path = SAVED) -> None:
    """Add these alerts to the ones measured before with the same prompts, so they can be measured in groups."""
    path.parent.mkdir(parents=True, exist_ok=True)
    together = {**load_stability(path), **{key: list(value) for key, value in given.items()}}
    text = json.dumps({"prompts": prompts_now(), "dispositions": together}, indent=1, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")
