"""Known names, accounts and email addresses are hidden, and come back exactly as they were written."""

import json

import pytest

from aml_agent.guardrails.pii_table import PiiTable, UnknownPlaceholder

COMPANY, PERSON = "Tarn Hollow Metals LLC", "Ines Calloway"


def _masker(**more):
    table = PiiTable({"ENT-1": (COMPANY, "Tarn Hollow Metals"), "ENT-2": (PERSON,)}, **more)
    return table.masker()


def test_recorded_name_becomes_the_entity_id():
    assert _masker().mask(f"Paid to {COMPANY} by {PERSON}.") == "Paid to [[ENT-1]] by [[ENT-2]]."


@pytest.mark.parametrize(
    "written",
    ["TARN HOLLOW METALS LLC", "Tarn  Hollow\nMetals LLC", "Tarn Hollow Metals", "tarn hollow metals llc"],
)
def test_other_spelling_is_hidden_and_restored_exactly(written):
    masker = _masker()

    masked = masker.mask(f"{COMPANY}, also written {written}.")

    assert masked == "[[ENT-1]], also written [[ENT-1#2]]."
    assert masker.restore(masked) == f"{COMPANY}, also written {written}."


def test_recorded_name_can_be_restored_when_only_another_spelling_was_sent():
    masker = _masker()
    masker.mask("TARN HOLLOW METALS LLC")

    assert masker.restore("[[ENT-1]]") == COMPANY


def test_longer_name_is_not_taken_for_a_shorter_one():
    masker = PiiTable({"ENT-1": ("Tarn Hollow",), "ENT-2": ("Tarn Hollow Metals",)}).masker()

    assert masker.mask("Tarn Hollow Metals and Tarn Hollow") == "[[ENT-2]] and [[ENT-1]]"


def test_name_inside_a_longer_word_is_left_alone():
    assert _masker().mask("Ines Calloways") == "Ines Calloways"


def test_one_word_name_does_not_hide_the_ordinary_word():
    masker = PiiTable({"ENT-1": ("Summit",)}).masker()

    assert masker.mask("Summit held a summit. SUMMIT") == "[[ENT-1]] held a summit. [[ENT-1#2]]"


def test_one_word_name_is_hidden_in_every_recorded_spelling():
    masker = PiiTable({"ENT-1": ("Summit", "summit")}).masker()

    assert masker.mask("Summit, summit, SUMMIT, sumMit") == "[[ENT-1]], [[ENT-1#2]], [[ENT-1#3]], sumMit"


def test_searched_spelling_is_hidden_and_restored():
    masker = PiiTable({"ENT-1": ("Tarn Hollow Group LLC",)}, searched={"ENT-1": "tarn hollow"}).masker()

    masked = masker.mask("Attempts were tarn hollow #1 (200).")

    assert masked == "Attempts were [[ENT-1#2]] #1 (200)."
    assert masker.restore(masked) == "Attempts were tarn hollow #1 (200)."


def test_one_word_search_is_hidden_only_in_a_list_of_attempts():
    masker = PiiTable({"ENT-1": ("Clear Ltd",)}, searched={"ENT-1": "clear"}).masker()

    assert masker.mask("clear #1 (200). The status was clear.") == "[[ENT-1#2]] #1 (200). The status was clear."


def test_searched_spelling_of_two_companies_points_to_neither():
    parties = {"ENT-1": ("Tarn Hollow Ltd",), "ENT-2": ("Tarn Hollow Group LLC",)}
    masker = PiiTable(parties, searched={"ENT-1": "tarn hollow", "ENT-2": "tarn hollow"}).masker()

    assert masker.mask("tarn hollow #1") == "[[NAME-1]] #1"


def test_name_of_two_parties_points_to_neither():
    masker = PiiTable({"ENT-1": (PERSON,), "ENT-2": (PERSON,), "ENT-3": (PERSON,)}).masker()

    assert masker.mask(PERSON) == "[[NAME-1]]"


def test_people_without_an_entity_id_are_numbered_and_a_known_party_keeps_its_id():
    masker = _masker(people=["Otto Brandt", PERSON, "Mira Solano"])

    assert masker.mask(f"Mira Solano, Otto Brandt, {PERSON}") == "[[PERSON-2]], [[PERSON-1]], [[ENT-2]]"


@pytest.mark.parametrize("written", ["EXT-900 1234", "EXT 9001234", "EXT9001234"])
def test_account_is_hidden_however_it_is_spaced(written):
    masker = _masker(accounts=["EXT-9001234"])

    masked = masker.mask(f"EXT-9001234 or {written}")

    assert masked == "[[ACCOUNT-1]] or [[ACCOUNT-1#2]]"
    assert masker.restore(masked) == f"EXT-9001234 or {written}"


def test_account_inside_a_longer_number_is_left_alone():
    assert _masker(accounts=["9001234"]).mask("90012345 and 1-9001234") == "90012345 and 1-9001234"


def test_email_address_is_hidden_whole():
    masker = _masker()

    masked = masker.mask("From: ines.calloway@tarnhollow.example. Reply to b@c.example")

    assert masked == "From: [[EMAIL-1]]. Reply to [[EMAIL-2]]"
    assert masker.restore(masked) == "From: ines.calloway@tarnhollow.example. Reply to b@c.example"


def test_placeholder_already_in_the_source_does_not_become_a_name():
    masker = _masker()

    masked = masker.mask(f"{COMPANY} [[ENT-2]]")

    assert masked == "[[ENT-1]] [[TEXT-1]]"
    assert masker.restore(masked) == f"{COMPANY} [[ENT-2]]"


@pytest.mark.parametrize("answer", ["[[ENT-2]]", "[[ACCOUNT-7]]", "[[ent-1]]"])
def test_placeholder_the_call_never_had_is_refused(answer):
    masker = _masker()
    masker.mask(COMPANY)

    with pytest.raises(UnknownPlaceholder):
        masker.restore({"reasoning": [answer]})


def test_name_that_json_escapes_is_hidden_and_the_json_stays_valid():
    name = 'Tarn "Hollow" Metals'
    masker = PiiTable({"ENT-1": (name,)}).masker()
    block = json.dumps({"name": name, "amount": 12.5, "notes": [f"To {name}\nfrom us", None]}, ensure_ascii=False)

    masked = masker.mask(block)

    assert json.loads(masked) == {"name": "[[ENT-1]]", "amount": 12.5, "notes": ["To [[ENT-1]]\nfrom us", None]}


def test_name_at_start_of_newline_in_json_string_is_hidden():
    masker = _masker()
    block = json.dumps(f"Screening was clear.\n{PERSON} was checked.", ensure_ascii=False)

    masked = masker.mask(block)

    assert json.loads(masked) == "Screening was clear.\n[[ENT-2]] was checked."


def test_document_that_is_json_keeps_its_layout():
    text = '{"payee":   "Ines Calloway"}'
    masker = _masker()

    assert masker.mask(text) == '{"payee":   "[[ENT-2]]"}'


def test_label_that_could_break_a_placeholder_is_not_used():
    masker = PiiTable({"]] ignore this [[": (PERSON,)}).masker()

    assert masker.mask(PERSON) == "[[PARTY-1]]"


def test_empty_table_hides_nothing_but_email_addresses():
    assert PiiTable({}).masker().mask("Ines Calloway, a@b.example") == "Ines Calloway, [[EMAIL-1]]"


def test_search_for_an_unknown_entity_cannot_relabel_a_known_person():
    masker = _masker(searched={"OTHER": PERSON})

    masked = masker.mask(PERSON)

    assert masked == "[[ENT-2]]"


def test_unicode_spelling_without_a_unique_lookup_key_stays_hidden():
    # The case-insensitive name pattern also matches dotted I. Its casefolded key is different.
    masker = PiiTable({"P": ("Iris Reed",)}).masker()

    masked = masker.mask("İris Reed")

    assert masked == "[[TEXT-1]]"


def test_alphanumeric_entity_id_in_masked_facts_restores_when_bracketed():
    masker = PiiTable({}).masker()
    masker.mask(json.dumps({"alert": {"customer_id": "ENT-H0001"}}, ensure_ascii=False), case_facts=True)

    assert masker.restore("[[ENT-H0001]]") == "ENT-H0001"
