"""The dev-wording check: no run of five consecutive dev words in src/ or config/prompts/.

Dev words come from the documents, the articles and the alert narratives. Policy text may be quoted anywhere.
Run it with `python -m repo_checks.dev_wording`. It exits 1 and lists every breach.
"""

import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "dev" / "dataset.json"
POLICIES = ROOT / "data" / "policies"
CHECKED = (ROOT / "src", ROOT / "config" / "prompts")
RUN_LENGTH = 5

type Run = tuple[str, ...]

_WORD = re.compile(r"[^\W_]+")
_ESCAPE = re.compile(r"\\[nrt]")


def _words(text: str) -> list[tuple[str, int]]:
    """Each word in lower case with its position. An escaped newline or tab counts as a space."""
    spaced = _ESCAPE.sub("  ", text)
    return [(match.group().casefold(), match.start()) for match in _WORD.finditer(spaced)]


def _runs(text: str) -> list[tuple[Run, int]]:
    """Every run of RUN_LENGTH words with the position of its first word."""
    words = _words(text)
    return [
        (tuple(word for word, _ in words[start : start + RUN_LENGTH]), words[start][1])
        for start in range(len(words) - RUN_LENGTH + 1)
    ]


def dev_runs(dev_texts: Iterable[str], policy_texts: Iterable[str]) -> set[Run]:
    """The runs that may not appear: those of the dev texts, less those of the policies."""
    dev = {run for text in dev_texts for run, _ in _runs(text)}
    policy = {run for text in policy_texts for run, _ in _runs(text)}
    return dev - policy


def check_text(text: str, name: str, forbidden: set[Run]) -> list[str]:
    """Every forbidden run in one file."""
    return [
        f"{name}:{text.count(chr(10), 0, position) + 1}: dev wording: {' '.join(run)}"
        for run, position in _runs(text)
        if run in forbidden
    ]


def check_repository() -> list[str]:
    """Every breach in the checked folders of this repository."""
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    dev_texts = [
        *data["documents"].values(),
        *(article[field] for article in data["media"].values() for field in ("headline", "text")),
        *(alert["narrative"] for alert in data["alerts"]),
    ]
    forbidden = dev_runs(dev_texts, [path.read_text(encoding="utf-8") for path in sorted(POLICIES.glob("*.md"))])
    problems = []
    for folder in CHECKED:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                text = path.read_text(encoding="utf-8", errors="replace")
                problems += check_text(text, path.relative_to(ROOT).as_posix(), forbidden)
    return problems


def main() -> int:
    problems = check_repository()
    print("\n".join(problems) if problems else "dev wording: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
