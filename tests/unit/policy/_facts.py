"""Saved case facts for the engine tests. Each builder gives a clean case, and a test states only what differs."""

from datetime import UTC, date, datetime, timedelta

from aml_agent.contracts import CaseFacts, Flag, ReasonCode, VerdictStatus
from aml_agent.policy import check_editions, decide, parameters_in_force
from tests.unit.policy._config import RULINGS, TABLE, live_policies

AT = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
POLICIES = live_policies()
FIRST_DAY = date(2026, 8, 1)


def source(record_id, system="registry"):
    return {"system": system, "record_id": record_id, "as_of": None, "retrieved_at": AT}


# ---------- flow ----------
def flow(*path, stop_reason="other_bank", funnel=None, flags=()):
    hops = [
        {
            "tx_id": f"TX-{n}",
            "from_account": f"NMB-{n}",
            "to_account": f"NMB-{n + 1}",
            "holder_id": holder,
            "date": "2026-07-10",
            "amount": 1000,
            "ratio": 1,
            "days": 0,
            "other_candidates": (),
            "source": source(f"TX-{n}", "ledger"),
        }
        for n, holder in enumerate(path[1:], start=1)
    ]
    return {
        "path": path,
        "hops": hops,
        "stop_reason": stop_reason,
        "credited_account": "NMB-2",
        "payment_date": "2026-07-10",
        "funnel": funnel,
        "flags": [Flag(code=code) for code in flags],
    }


def funnel(credits, debits, raw_counts_met=True):
    """`credits` are (day, sender, amount) and `debits` are (day, amount), with days counted from 1 August."""

    def on(day):
        return FIRST_DAY + timedelta(days=day)

    return {
        "account_id": "NMB-1",
        "lookback": {"date_from": FIRST_DAY, "date_to": on(30)},
        "ledger_span": {"date_from": FIRST_DAY, "date_to": on(33)},
        "credits": [
            {
                "tx_id": f"TX-C{n}",
                "date": on(day),
                "amount": amount,
                "from_account": f"EXT-{sender}",
                "sender_id": sender,
                "triggering": False,
            }
            for n, (day, sender, amount) in enumerate(credits)
        ],
        "debits": [
            {"tx_id": f"TX-D{n}", "date": on(day), "amount": amount, "triggering": False}
            for n, (day, amount) in enumerate(debits)
        ],
        "raw_counts_met": raw_counts_met,
        "source": source("NMB-1", "ledger"),
    }


# ---------- ownership and screening ----------
def owner(owner_id, pct):
    return {"owner_id": owner_id, "pct": pct, "chains": [[owner_id]], "sources": [source(owner_id)]}


def related(entity_id, *, disclosed=False, basis=("director",)):
    return {"entity_id": entity_id, "basis": basis, "disclosed": disclosed, "source_edges": [source(entity_id)]}


def link(entity_id, relation="owned_by_customer", pct=100):
    return {"entity_id": entity_id, "relation": relation, "pct": pct, "source": source(entity_id)}


def request(entity_id, *role):
    name = {"text": entity_id, "source_id": entity_id}
    return {
        "entity_id": entity_id,
        "name": name,
        "name_forms": [name],
        "checks": ["screen"],
        "role": role,
        "found_through": (),
    }


def party(entity_id, status="confirmed_match", http_statuses=(200,)):
    attempts = [
        {"n": n, "name_key": entity_id, "http_status": http, "search_id": f"scr_{entity_id}_{n}", "at": AT}
        for n, http in enumerate(http_statuses, start=1)
    ]
    return {"entity_id": entity_id, "status": status, "attempts": attempts, "list_version": "L1", "hits": ()}


# ---------- the case ----------
def case(review_date="2026-08-09", *, path=("CUST", "X"), rule_id="RM-07", alert_date="2026-06-15", **parts):
    """Facts for a review. `parts` replaces fields of the flow, ownership, screening and document findings."""
    ownership = {
        "owners_by_entity": {},
        "beneficial_owners": (),
        "related": (),
        "direct_links": (),
        "party_requests": (),
        "kyc_differences": (),
        "as_of_dates": (),
        "expected_activity": None,
        "funnel_senders": (),
        "flags": (),
    }
    screening = {
        "parties": (),
        "outcome": "clear",
        "listed_ownership_by_entity": {},
        "articles": (),
        "media_outcome": "none",
    }
    documents = {"documents": (), "account_found_in": (), "activity_judgment": None, "disagreements": ()}
    flow_part = parts.pop("flow", None) or flow(*path)
    for name, value in parts.items():
        section = next(part for part in (ownership, screening, documents) if name in part)
        section[name] = value
    return CaseFacts.model_validate(
        {
            "alert": {
                "alert_id": "ALR-W001",
                "customer_id": "CUST",
                "account_id": "NMB-1",
                "rule_id": rule_id,
                "alert_date": alert_date,
                "review_date": review_date,
                "triggered_transactions": ["TX-1"],
                "documents": [],
            },
            "editions": check_editions(date.fromisoformat(review_date), rule_id, POLICIES, TABLE),
            "flow": flow_part,
            "ownership": ownership,
            "screening": screening,
            "documents": documents,
        }
    )


def rulings(section, name, value):
    """The committed rulings with one value changed."""
    data = RULINGS.model_dump()
    data[section][name]["value"] = value
    return type(RULINGS).model_validate(data)


def decision(facts, *, with_rulings=RULINGS):
    return decide(facts, parameters_in_force(facts.editions, TABLE, with_rulings))


def shown(facts, **options):
    """The codes a rule found to apply, without those a failed check gives."""
    return {item.code.value for item in decision(facts, **options).verdicts if item.status is VerdictStatus.APPLIES}


def reasons(facts, **options):
    return {reason.value for reason in decision(facts, **options).reasons}


def verdict(facts, code):
    return next(item for item in decision(facts).verdicts if item.code == ReasonCode(code))


def codes(flags):
    return [flag.code for flag in flags]
