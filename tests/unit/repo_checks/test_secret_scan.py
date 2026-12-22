"""The secret scan (security guardrails section 5): a key pattern in the files or the history is reported.

The planted keys are joined at run time, so this file never holds one.
"""

import subprocess

import pytest
from repo_checks.secret_scan import main, scan_bytes, scan_folder, scan_history

AWS_KEY = "AKIA" + "Q7ZP2MNB4XCV8LKJ"


def _git(repo, *args):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True)


def _commit(repo, text):
    (repo / "settings.py").write_text(text, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "change")


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init")
    _commit(tmp_path, "workers = 1\n")
    return tmp_path


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(AWS_KEY, id="aws-access-key"),
        pytest.param("AWS_SECRET_ACCESS_KEY=" + "wJ4rXUtnFEMI/K7MDENG" + "+bPxRfiCYzQ8vN2mLk5T", id="aws-secret-key"),
        pytest.param("ABSK" + "Qm9k" * 30, id="bedrock-api-key"),
        pytest.param("ghp_" + "a1B2c3D4e5F6" * 3, id="github-token"),
        pytest.param("sk-ant-" + "api03-a1B2c3D4e5F6g7H8", id="anthropic-key"),
        pytest.param("-----BEGIN " + "RSA PRIVATE KEY-----", id="private-key"),
        pytest.param('api_key = "' + "0a1b2c3d4e5f" * 3 + '"', id="quoted-api-key"),
    ],
)
def test_scan_bytes_key_pattern_is_reported(text):
    problems = scan_bytes(text.encode(), "planted.py")

    assert len(problems) == 1


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('api_key = os.environ["FOUNDRY_API_KEY"]', id="read-from-environment"),
        pytest.param("api_key: ${{ secrets.FOUNDRY_API_KEY }}", id="workflow-secret"),
        pytest.param('sha256 = "' + "0a1b2c3d" * 8 + '"', id="file-hash"),
    ],
)
def test_scan_bytes_ordinary_text_is_not_reported(text):
    problems = scan_bytes(text.encode(), "ordinary.py")

    assert problems == []


def test_scan_bytes_report_never_holds_the_key():
    problems = scan_bytes(f"first\n{AWS_KEY}".encode(), "planted.py")

    assert problems == ["planted.py:2: AWS access key"]


def test_scan_history_clean_repository_has_no_problem(repo):
    problems = scan_history(repo)

    assert problems == []


def test_scan_history_key_removed_in_a_later_commit_is_reported(repo):
    _commit(repo, f'key = "{AWS_KEY}"\n')
    _commit(repo, "workers = 2\n")

    problems = scan_history(repo)

    assert len(problems) == 1


def test_scan_folder_key_in_a_run_folder_is_reported(tmp_path):
    (tmp_path / "trace.jsonl").write_text(AWS_KEY, encoding="utf-8")

    problems = scan_folder(tmp_path)

    assert problems == ["trace.jsonl:1: AWS access key"]


def test_main_folder_that_does_not_exist_fails(tmp_path):
    code = main([str(tmp_path / "absent")])

    assert code == 2


def test_scan_history_shallow_clone_is_refused(repo, tmp_path_factory):
    _commit(repo, "workers = 2\n")
    clone = tmp_path_factory.mktemp("shallow")
    _git(clone, "clone", "--depth", "1", repo.as_uri(), ".")

    with pytest.raises(RuntimeError, match="shallow"):
        scan_history(clone)
