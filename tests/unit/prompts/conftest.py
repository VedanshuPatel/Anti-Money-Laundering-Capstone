from pathlib import Path

import pytest

PROMPT_TEXT = """id = "document_example"
version = "1.2.3"
owner = "Jihyung"
output_model = "DocReading"
allowed_fields = ["document_text", "payment_date"]
text = "Extract the document facts."

[parameters]
max_tokens = 512
"""


@pytest.fixture
def prompt_file(tmp_path: Path) -> Path:
    path = tmp_path / "document_example.toml"
    path.write_text(PROMPT_TEXT, encoding="utf-8")
    return path
