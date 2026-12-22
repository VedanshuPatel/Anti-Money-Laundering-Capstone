"""The image check: a built image holds src/ and config/ only, with no dev data, labels, tests or evals (ADR 0007).

Run it with `python -m repo_checks.image_contents IMAGE`. It needs Docker, and exits 1 listing every problem.
"""

import subprocess
import sys
import tarfile
from collections.abc import Iterable, Sequence
from pathlib import PurePosixPath

APP = "app"
REQUIRED = ("src", "config")
ALLOWED = frozenset({*REQUIRED, "runs"})
FORBIDDEN_FILES = frozenset({"dataset.json", "dev_labels.json", ".env"})


def check_paths(paths: Iterable[str]) -> list[str]:
    """Every problem in an image, given the paths it holds."""
    in_app = set()
    problems = set()
    for path in map(PurePosixPath, paths):
        if path.parts[:1] == (APP,) and len(path.parts) > 1:
            in_app.add(path.parts[1])
        elif path.name in FORBIDDEN_FILES:
            problems.add(f"{path} is in the image")
    problems |= {f"{APP}/{name} is in the image" for name in in_app - ALLOWED}
    problems |= {f"{APP}/{name} is missing from the image" for name in REQUIRED if name not in in_app}
    return sorted(problems)


def image_paths(image: str) -> list[str]:
    """Every path in an image, read from a container that is created but never started."""
    created = subprocess.run(["docker", "create", image], capture_output=True, text=True, check=True)
    container = created.stdout.strip()
    try:
        with (
            subprocess.Popen(["docker", "export", container], stdout=subprocess.PIPE) as export,
            tarfile.open(fileobj=export.stdout, mode="r|") as archive,
        ):
            return [member.name for member in archive]
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True, check=True)


def main(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m repo_checks.image_contents IMAGE", file=sys.stderr)
        return 2
    problems = check_paths(image_paths(argv[0]))
    print("\n".join(problems) if problems else "image contents: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
