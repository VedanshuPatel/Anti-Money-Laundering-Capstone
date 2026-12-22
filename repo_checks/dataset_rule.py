"""The dataset rule: nothing under src/ may name the dev data or the labels, because the holdout has neither.

Run it with `python -m repo_checks.dataset_rule`. It exits 1 and lists every breach.
"""

import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

_FORBIDDEN = re.compile(r"dataset\.json|data/dev\b|feedback/", re.IGNORECASE)
# `"data") / "dev"` and `"data", "dev"` are read as `data/dev`.
_JOIN = re.compile(r"""["']\s*\)?\s*[/,]\s*["']""")


def check_text(text: str, name: str) -> list[str]:
    """Every line of one file that names the dev data or the labels."""
    return [
        f"{name}:{number}: names the dev data or the labels"
        for number, line in enumerate(text.splitlines(), start=1)
        if _FORBIDDEN.search(_JOIN.sub("/", line))
    ]


def check_tree(src: Path) -> list[str]:
    """Every breach in any file under `src`."""
    problems = []
    for path in sorted(src.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            text = path.read_text(encoding="utf-8", errors="replace")
            problems += check_text(text, path.relative_to(src).as_posix())
    return problems


def main() -> int:
    problems = check_tree(SRC)
    print("\n".join(problems) if problems else "dataset rule: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
