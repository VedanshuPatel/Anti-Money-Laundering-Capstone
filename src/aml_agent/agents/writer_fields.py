"""The case findings that the writer gets. A field that is not listed here is not sent.

Left out on purpose: names spelled for a search, the name of whoever confirmed a callback, and the age worked out from
the registry's birth date. The writer still gets the confirmer's role and whether the reported age agrees.
"""

from collections.abc import Mapping
from typing import Any, Final

type Fields = Mapping[str, "Fields | None"]
"""The fields to keep. `None` keeps the whole value."""


def _whole(names: str) -> dict[str, Fields | None]:
    return dict.fromkeys(names.split())


WRITER_FIELDS: Final[Fields] = {
    "alert": _whole(
        "alert_id customer_id account_id rule_id alert_date review_date narrative triggered_transactions documents"
    ),
    "editions": {"policy_ids": None, "editions": _whole("policy_id family status")},
    "flow": {
        **_whole("path stop_reason credited_account payment_date flags"),
        "hops": _whole("tx_id from_account to_account holder_id date amount_usd ratio days other_candidates source"),
        "funnel": _whole("account_id lookback ledger_span raw_counts_met source"),
    },
    "ownership": {
        **_whole("owners_by_entity beneficial_owners related direct_links kyc_differences as_of_dates"),
        **_whole("expected_activity funnel_senders flags"),
        "party_requests": _whole("entity_id name checks role found_through"),
    },
    "screening": {
        **_whole("outcome listed_ownership_by_entity media_outcome flags disagreements"),
        "parties": {
            **_whole("entity_id status list_version hits found_through"),
            # `labelled` needs the search IDs here to take them out of the whole call.
            "attempts": _whole("n http_status search_id"),
        },
        "articles": _whole("article_id subject_id reading matched_identifiers relevance published age_match"),
    },
    "documents": {
        **_whole("account_found_in activity_judgment disagreements"),
        "documents": {
            **_whole("doc_id source"),
            "reading": _whole(
                "kind made_by supplied_by contact_source result confirmed_by_role invoice_numbers account_numbers "
                "invoice_accounts made_on valid_from valid_until unclear_validity stated_purpose signed "
                "supplier_letterhead invoice_amount invoice_currency"
            ),
        },
    },
    "second_reads": None,
    "review_failures": None,
}


def only(value: Any, fields: Fields | None) -> Any:
    """`value` with nothing but the listed fields. A list is cut item by item."""
    if fields is None or value is None:
        return value
    if isinstance(value, list):
        return [only(item, fields) for item in value]
    return {name: only(value[name], inner) for name, inner in fields.items() if name in value}
