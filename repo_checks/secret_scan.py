"""The secret scan: a key pattern in any committed file or message, now or earlier in the history, is a failure.

`python -m repo_checks.secret_scan` scans every commit. `python -m repo_checks.secret_scan FOLDER` scans the files
in a folder, such as a run folder before its traces are shared. It exits 1 on a finding and never prints the key.
"""

import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATTERNS: dict[str, re.Pattern[bytes]] = {
    "AWS access key": re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "AWS secret key": re.compile(
        rb"(?i)aws_?(?:secret_?access_?key|session_?token)[\"']?\s*[=:]\s*[\"']?[a-z0-9/+=]{40}"
    ),
    "Bedrock API key": re.compile(rb"\bABSK[A-Za-z0-9+/=]{60,}"),
    "GitHub token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40})"),
    "Anthropic or OpenAI key": re.compile(rb"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    "private key": re.compile(rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    "quoted credential": re.compile(
        rb"(?i)(?:api_?key|api-key|secret|password|access_?token|auth_?token)[\"']?\s*[=:]\s*[\"'][a-z0-9/+=_.-]{24,}[\"']"
    ),
}


def scan_bytes(data: bytes, name: str) -> list[str]:
    """Every key pattern in one file, named by line and kind but never by value."""
    return [
        f"{name}:{data.count(b'\n', 0, match.start()) + 1}: {kind}"
        for kind, pattern in PATTERNS.items()
        for match in pattern.finditer(data)
    ]


def scan_folder(folder: Path) -> list[str]:
    """Every key pattern in the files of a folder."""
    problems = []
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            problems += scan_bytes(path.read_bytes(), path.relative_to(folder).as_posix())
    return problems


def _git(repo: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True, check=True).stdout


def scan_history(repo: Path) -> list[str]:
    """Every key pattern in any file or commit message that HEAD or a branch can reach."""
    if _git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise RuntimeError("the clone is shallow, so the history can't be scanned: fetch it in full")
    names: dict[bytes, str] = {}
    for line in _git(repo, "rev-list", "--objects", "--all", "HEAD").splitlines():
        object_id, _, path = line.partition(b" ")
        names[object_id] = path.decode("utf-8", errors="replace") or "commit"
    output = _git(repo, "cat-file", "--batch", stdin=b"\n".join(names) + b"\n")

    problems = []
    position = 0
    for object_id, name in names.items():
        header_end = output.index(b"\n", position)
        kind, size = output[position:header_end].split()[1:]
        start, end = header_end + 1, header_end + 1 + int(size)
        if kind != b"tree":
            problems += scan_bytes(output[start:end], f"{object_id[:10].decode()} {name}")
        position = end + 1
    return problems


def main(argv: Sequence[str]) -> int:
    if argv and not Path(argv[0]).is_dir():
        print(f"secret scan: {argv[0]} is not a folder", file=sys.stderr)
        return 2
    problems = scan_folder(Path(argv[0])) if argv else scan_history(ROOT)
    print("\n".join(problems) if problems else "secret scan: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
