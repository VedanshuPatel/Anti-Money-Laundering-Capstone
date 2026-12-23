"""Sanctions, listed-party, news and unavailable-screening verdicts of POL-SCREEN-2026 (S-07, S-08, S-13)."""

from fractions import Fraction

import pytest

from tests.unit.policy._facts import case, codes, decision, owner, party, reasons, request, rulings, shown


def _held(*holdings, entity="X", **options):
    """Confirmed listed persons holding the given shares of one path entity."""
    owners = [owner(f"P{n}", pct) for n, pct in enumerate(holdings)]
    parties = [party(f"P{n}") for n in range(len(holdings))]
    return reasons(case(owners_by_entity={entity: owners}, parties=parties), **options)


# ---------- S-07: combined and single holdings ----------
@pytest.mark.parametrize(
    ("holdings", "expected"),
    [
        pytest.param((50,), {"sanctions_exposure"}, id="50-percent"),
        pytest.param((30, 20), {"sanctions_exposure"}, id="30-and-20-together"),
        pytest.param(("49.9",), {"listed_party_interest"}, id="49.9-percent"),
        pytest.param((Fraction(100, 3), Fraction(50, 3)), {"sanctions_exposure"}, id="thirds-add-up-exactly"),
        pytest.param((10,), {"listed_party_interest"}, id="10-percent"),
        pytest.param(("9.99",), set(), id="9.99-percent"),
        pytest.param((6, 6), set(), id="two-below-ten"),
    ],
)
def test_confirmed_holdings_give_the_sanctions_code(holdings, expected):
    assert _held(*holdings) == expected


def test_holdings_in_two_entities_are_not_added_together():
    facts = case(
        path=("CUST", "X", "Y"),
        owners_by_entity={"X": [owner("P", 30)], "Y": [owner("P", 30)]},
        parties=[party("P")],
    )

    assert reasons(facts) == {"listed_party_interest"}


def test_discounted_person_with_a_holding_gives_no_code():
    facts = case(owners_by_entity={"X": [owner("P", 60)]}, parties=[party("P", "possible_match_discounted")])

    assert reasons(facts) == set()


def test_listed_director_with_no_stake_gives_listed_party_interest():
    assert reasons(case(party_requests=[request("D", "director")], parties=[party("D")])) == {"listed_party_interest"}


# ---------- S-13: the path entity itself ----------
def test_confirmed_path_entity_gives_sanctions_exposure():
    assert reasons(case(party_requests=[request("X", "path_entity")], parties=[party("X")])) == {"sanctions_exposure"}


# ---------- S-08, OP-14: the customer counts ----------
def _customer_holding():
    return case(owners_by_entity={"X": [owner("P", 12)], "CUST": [owner("P", 60)]}, parties=[party("P")])


def test_confirmed_person_holding_the_customer_gives_sanctions_exposure():
    assert reasons(_customer_holding()) == {"sanctions_exposure"}


def test_customer_holding_follows_the_ruling():
    changed = rulings("sanctions", "customer_is_path_entity", False)

    assert reasons(_customer_holding(), with_rulings=changed) == {"listed_party_interest"}


# ---------- §6 service failures ----------
def test_screening_that_failed_after_its_attempts_gives_screening_unavailable():
    assert reasons(case(parties=[party("X", "unavailable", (503, 503, 503))])) == {"screening_unavailable"}


def test_party_that_was_never_searched_is_not_a_service_failure():
    assert shown(case(parties=[party("X", "unavailable", ())])) == set()


def test_party_whose_name_was_refused_is_not_a_service_failure():
    assert shown(case(parties=[party("X", "unavailable", (400,))])) == set()


def test_party_that_was_never_searched_is_a_failed_check():
    facts = case(parties=[party("X", "unavailable", ())])

    assert "party_not_screened" in codes(decision(facts).failed_checks)


# ---------- §7 news ----------
@pytest.mark.parametrize(
    ("outcome", "expected"), [("relevant", {"adverse_media"}), ("discounted", set()), ("none", set())]
)
def test_news_outcome_gives_adverse_media_only_when_relevant(outcome, expected):
    assert reasons(case(media_outcome=outcome)) == expected


# ---------- OP-04: client Q1 includes 2025 reviews ----------
def test_2025_review_uses_the_2026_screening_attempt_limit():
    facts = case("2025-08-01", alert_date="2025-07-30", parties=[party("X", "unavailable", (503, 503, 503))])

    result = reasons(facts)

    assert result == {"screening_unavailable"}
