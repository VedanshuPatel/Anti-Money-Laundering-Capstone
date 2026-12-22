"""The default test gate enforces ADR 0005 against the repository's main branch."""

import subprocess
from pathlib import Path

import pytest

from aml_agent.prompts.lock import read_lock, verify_lock, verify_version_bumps

ROOT = Path(__file__).resolve().parents[2]
PROMPT_DIR = ROOT / "config" / "prompts"
LOCK_PATH = "config/prompts/prompts.lock"


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)


def _main_lock() -> bytes:
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        if _git("rev-parse", "--verify", ref).returncode == 0:
            break
    else:
        pytest.fail("Fetch origin/main before running the prompt version gate.")
    listing = _git("ls-tree", ref, "--", LOCK_PATH)
    if listing.returncode:
        pytest.fail(f"Cannot inspect the prompt lock on {ref}.")
    if not listing.stdout:
        # The first prompt PR has no lock on main yet.
        return b"[prompts]\n"
    result = _git("show", f"{ref}:{LOCK_PATH}")
    if result.returncode:
        pytest.fail(f"Cannot read the prompt lock on {ref}.")
    return result.stdout


def test_repository_prompt_lock_matches_files():
    verify_lock(PROMPT_DIR)


def test_repository_prompt_changes_raise_version_against_main():
    previous = read_lock(_main_lock())
    current = verify_lock(PROMPT_DIR)

    verify_version_bumps(previous, current)
