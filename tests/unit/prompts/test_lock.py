from hashlib import sha256
from pathlib import Path

import pytest

from aml_agent.contracts import ConfigInvalid
from aml_agent.prompts.lock import LockEntry, verify_lock


@pytest.fixture
def locked_prompt(prompt_file: Path) -> Path:
    digest = sha256(prompt_file.read_bytes()).hexdigest()
    lock = prompt_file.parent / "prompts.lock"
    lock.write_text(f'[prompts.document_example]\nversion = "1.2.3"\nsha256 = "{digest}"\n', encoding="utf-8")
    return prompt_file


def test_lock_rejects_changed_prompt_text(locked_prompt: Path):
    changed = locked_prompt.read_text(encoding="utf-8").replace("Extract the document facts.", "Read the document.")
    locked_prompt.write_text(changed, encoding="utf-8")

    with pytest.raises(ConfigInvalid, match="lock"):
        verify_lock(locked_prompt.parent)


@pytest.mark.parametrize("version", ["1.2.3", "1.2.2"], ids=["unchanged", "decreased"])
def test_version_guard_refuses_changed_hash_without_increase(version: str):
    from aml_agent.prompts.lock import verify_version_bumps

    previous = {"document_example": LockEntry(version="1.2.3", sha256="a" * 64)}
    current = {"document_example": LockEntry(version=version, sha256="b" * 64)}

    with pytest.raises(ConfigInvalid, match="version"):
        verify_version_bumps(previous, current)


def test_lock_returns_the_pinned_version_and_digest(locked_prompt: Path):
    expected = LockEntry(version="1.2.3", sha256=sha256(locked_prompt.read_bytes()).hexdigest())

    actual = verify_lock(locked_prompt.parent)

    assert actual == {"document_example": expected}


def test_lock_missing_manifest_is_a_configuration_error(prompt_file: Path):
    with pytest.raises(ConfigInvalid, match="Missing prompt lock"):
        verify_lock(prompt_file.parent)


@pytest.mark.parametrize("raw", [b"[prompts", b"\xff", b"[prompts.writer]\nversion='x'"], ids=["toml", "utf8", "entry"])
def test_lock_rejects_invalid_manifest(tmp_path: Path, raw: bytes):
    (tmp_path / "prompts.lock").write_bytes(raw)

    with pytest.raises(ConfigInvalid, match="Invalid prompt lock"):
        verify_lock(tmp_path)


def test_version_guard_accepts_an_unchanged_prompt_and_a_numeric_version_increase():
    from aml_agent.prompts.lock import verify_version_bumps

    old = LockEntry(version="1.2.9", sha256="a" * 64)
    new = LockEntry(version="1.2.10", sha256="b" * 64)
    previous = {"writer": old, "reviewer": old}
    current = {"writer": new, "reviewer": old}

    assert verify_version_bumps(previous, current) is None
