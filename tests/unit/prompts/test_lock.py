from hashlib import sha256
from pathlib import Path

import pytest

from aml_agent.contracts import ConfigInvalid


@pytest.fixture
def locked_prompt(prompt_file: Path) -> Path:
    digest = sha256(prompt_file.read_bytes()).hexdigest()
    lock = prompt_file.parent / "prompts.lock"
    lock.write_text(f'[prompts.document_example]\nversion = "1.2.3"\nsha256 = "{digest}"\n', encoding="utf-8")
    return prompt_file


def test_lock_rejects_changed_prompt_text(locked_prompt: Path):
    from aml_agent.prompts.lock import verify_lock

    changed = locked_prompt.read_text(encoding="utf-8").replace("Extract the document facts.", "Read the document.")
    locked_prompt.write_text(changed, encoding="utf-8")

    with pytest.raises(ConfigInvalid, match="lock"):
        verify_lock(locked_prompt.parent)
