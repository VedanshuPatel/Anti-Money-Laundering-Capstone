"""Publishing a private challenge must never turn a missing or unverified read into acceptance."""

import json

import pytest

from evals.policy_holdout import release, review, worlds


@pytest.fixture
def candidates():
    return worlds.build()


@pytest.fixture
def reports(tmp_path, candidates):
    # In-memory example reports written only inside this test's disposable directory.
    directory = tmp_path / "audit"
    for n, name in enumerate(review.MODELS):
        (directory / name).mkdir(parents=True)
        for i, case in enumerate(candidates):
            offset = (n * len(candidates) + i) * 2
            report = {
                "provider_cli": {"astra": "codex", "opus": "claude", "neon": "agy"}[name],
                "model": review.MODELS[name],
                "alert_id": case.aid,
                "valid": True,
                "case_hash": review.fingerprint(case),
                "request_hash": review.digest(review.PROMPT),
                "policy_hash": review.digest(review.guidelines()),
                "case_receipt": f"{offset:016x}",
                "policy_receipt": f"{offset + 1:016x}",
                "rationale": "This is a synthetic vote for a unit test.",
                **{key: case.label[key] for key in review.FIELDS},
            }
            (directory / name / (case.aid + ".json")).write_text(json.dumps(report))
    return directory


def amend(path, **changes):
    path.write_text(json.dumps(json.loads(path.read_text()) | changes))


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("provider_cli", "claude"),
        ("model", "another"),
        ("alert_id", "ALR-H000"),
        ("policy_hash", "unreviewed"),
        ("request_hash", "changed"),
        ("case_hash", "changed"),
        ("case_receipt", ""),
        ("policy_receipt", "0000000000000000"),
        ("valid", "true"),
    ],
    ids=["cli", "model", "case", "policy", "prompt", "ledger", "missing-receipt", "reused-receipt", "non-bool"],
)
def test_verification_rejects_an_inconsistent_record(reports, candidates, key, bad):
    path = reports / "astra" / (candidates[0].aid + ".json")
    amend(path, **{key: bad})

    with pytest.raises(ValueError, match=candidates[0].aid):
        release.load_votes(reports, candidates)


def test_a_missing_judgment_stops_release(reports, candidates):
    (reports / "neon" / (candidates[2].aid + ".json")).unlink()

    with pytest.raises(ValueError, match="missing"):
        release.load_votes(reports, candidates)


def test_selector_excludes_a_case_with_a_valid_vote_but_the_wrong_screening_result(reports, candidates):
    match = review.stratify(candidates)[0]
    path = reports / "opus" / (match.aid + ".json")
    amend(path, screening_result="other")
    votes = release.load_votes(reports, candidates)

    exported = release.bundle(candidates, votes)

    assert match.aid not in exported["private/labels.json"]


def test_selector_records_every_rejected_check(reports, candidates):
    case = candidates[0]
    amend(reports / "neon" / (case.aid + ".json"), valid=False)
    votes = release.load_votes(reports, candidates)

    exported = release.bundle(candidates, votes)

    assert exported["private/selection.json"]["rejected"] == {case.aid: ["neon veto"]}


def test_selected_bank_and_private_key_are_exactly_paired(reports, candidates):
    votes = release.load_votes(reports, candidates)

    exported = release.bundle(candidates, votes)
    alerts = exported["data/dataset.json"]["alerts"]

    assert [a["alert_id"] for a in alerts] == sorted(exported["private/labels.json"])


def test_only_bank_input_is_exported_in_the_server_directory(reports, candidates):
    votes = release.load_votes(reports, candidates)

    exported = release.bundle(candidates, votes)

    assert [path for path in exported if path.startswith("data/")] == ["data/dataset.json"]


def test_publisher_does_not_pad_a_shortfall(reports, candidates):
    votes = release.load_votes(reports, candidates)
    for c in candidates[29:]:
        votes["astra"][c.aid]["valid"] = False

    with pytest.raises(ValueError, match="29"):
        release.bundle(candidates, votes)


def test_change_to_a_frozen_submission_key_is_detected(tmp_path):
    snapshot = {"private/labels.json": {"id": "original"}}
    release.write_once(tmp_path, snapshot)
    (tmp_path / "private/labels.json").write_text("{}")

    with pytest.raises(ValueError, match=r"labels\.json"):
        release.verify(tmp_path, snapshot)


def test_rerunning_publisher_does_not_replace_an_existing_file(tmp_path):
    release.write_once(tmp_path, {"data/dataset.json": ["first"]})

    with pytest.raises(FileExistsError):
        release.write_once(tmp_path, {"data/dataset.json": ["second"]})


@pytest.fixture
def session_info(reports, candidates):
    case = candidates[0]
    votes = release.load_votes(reports, [case])
    receipts = {}
    for role, records in votes.items():
        row = records[case.aid]
        session = {
            "session": review.digest("unit-test-" + role),
            "case": review.digest(review.packet([case]) + "\ncase_receipt = " + row["case_receipt"] + "\n"),
            "policy": review.digest(review.guidelines() + "\npolicy_receipt = " + row["policy_receipt"] + "\n"),
            "vote": release.checksum(row),
        }
        receipts[role] = {case.aid: session}
    return case, votes, receipts


def test_evidence_of_one_read_per_model_is_accepted(session_info):
    case, votes, receipts = session_info

    result = release.check_sessions([case], votes, receipts)

    assert result == 3


def test_session_cannot_be_shared_across_two_models(session_info):
    case, votes, receipts = session_info
    receipts["opus"][case.aid]["session"] = receipts["astra"][case.aid]["session"]

    with pytest.raises(ValueError, match="session"):
        release.check_sessions([case], votes, receipts)


@pytest.mark.parametrize("part", ["case", "policy", "vote"])
def test_a_changed_input_or_reply_fails_the_session_audit(session_info, part):
    case, votes, receipts = session_info
    receipts["neon"][case.aid][part] = review.digest("different")

    with pytest.raises(ValueError, match=part):
        release.check_sessions([case], votes, receipts)


def test_selection_uses_the_same_input_plan_as_the_blind_readings(candidates):
    actual = release.plan_hash(candidates)

    assert actual == "46db93bbaf9a1ceb9f8d409e861af24394da757ff46ea58d10ead17023726389"
