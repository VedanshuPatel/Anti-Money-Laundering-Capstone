"""Create one isolated, read-only input directory per CLI invocation. Never expose the answer key."""

import json
import re
import secrets
import tempfile
from pathlib import Path

from . import review


def prepare(parent, case):
    folder = Path(tempfile.mkdtemp(dir=parent, prefix="desk-"))
    for name, body in (("case", review.packet([case])), ("policy", review.guidelines())):
        path = folder / (name + ".md")
        path.write_text(body + "\n" + name + "_receipt = " + secrets.token_hex(8) + "\n")
        path.chmod(0o444)
    folder.chmod(0o555)
    return folder


def receipts(folder):
    return {
        k + "_receipt": (folder / (k + ".md")).read_text().splitlines()[-1].split(" = ")[-1] for k in ("case", "policy")
    }


def parse_response(raw, case, folder):
    data = json.loads(re.sub(r"^\s*`{3}(?:json)?\s*|\s*`{3}\s*$", "", raw.strip(), flags=re.I))
    if not isinstance(data, dict) or not all(data.get(k) == v for k, v in receipts(folder).items()):
        raise ValueError("missing receipt")
    if data.get("alert_id") != case.aid or type(data.get("valid")) is not bool:
        raise ValueError("invalid case or vote")
    if not isinstance(data.get("rationale"), str) or not data["rationale"].strip():
        raise ValueError("no rationale")
    for key in review.FIELDS:
        expected_type = list if key in (*review.SETS, "flow_path") else str
        if not isinstance(data.get(key), expected_type):
            raise ValueError("invalid " + key)
        if expected_type is list and any(type(i) is not str for i in data[key]):
            raise ValueError("invalid ID")
    return {k: data[k] for k in (*review.FIELDS, "alert_id", "rationale", "valid", "case_receipt", "policy_receipt")}
