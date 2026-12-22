"""The committed settings and the policies in force, for the policy tests."""

from aml_agent.contracts import Policy, load_record
from aml_agent.policy import load_rulings, load_settings_table
from tests.contract._docs import REPO_ROOT

CONFIG = REPO_ROOT / "config"
TABLE = load_settings_table(CONFIG / "settings_table.toml")
RULINGS = load_rulings(CONFIG / "rulings.toml")


def policy(policy_id, text):
    return load_record(Policy, {"policy_id": policy_id, "text": text})


def live_policies():
    """Every policy of the library, as the service returns it."""
    paths = sorted((REPO_ROOT / "data" / "policies").glob("*.md"))
    return [policy(path.stem, path.read_text(encoding="utf-8")) for path in paths]


def edited(policy_id, old, new):
    """The library with one policy's text changed."""
    changed = []
    for item in live_policies():
        text = item.text.text
        if item.policy_id == policy_id:
            assert old in text
            text = text.replace(old, new)
        changed.append(policy(item.policy_id, text))
    return changed
