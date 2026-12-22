"""Case facts for a dev alert, gathered through the kit's API by test code (BP-06).

Ownership and Screening are BP-05's and BP-08's. Until they exist, this stands in for them with the settled rules of
the 2026 screening procedure only, so the engine's own verdicts can be checked on the build half. It reads no
document and no article: `payee_authority` and `adverse_media` need a model and are not checked here.
"""

import asyncio
import json
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from fractions import Fraction

from aml_agent.adapters.fakes import FakeClock
from aml_agent.agents import flow
from aml_agent.contracts import CallContext, CaseFacts, Policy, load_record
from aml_agent.graph import CaseGraph
from aml_agent.policy import check_editions, parameters_in_force
from tests.evals._kit_service import LedgerOverHttp
from tests.unit.policy._config import RULINGS, TABLE

AT = datetime(2026, 12, 21, tzinfo=UTC)
OWNER_MIN, SCREEN_MIN = 25, 10


class _Api:
    def __init__(self, base_url, alert_id):
        self._base_url, self._alert_id = base_url, alert_id

    def _send(self, path, body=None):
        headers = {"X-Alert-Id": self._alert_id, "X-Client": "eval", "Content-Type": "application/json"}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self._base_url}/v1/{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, {}

    def get(self, path):
        return self._send(path)[1]

    def screen(self, name):
        """Up to three attempts, as POL-SCREEN-2026 §6 allows."""
        tries = []
        for _ in range(3):
            tries.append(self._send("screening/search", {"name": name}))
            if tries[-1][0] == 200:
                break
        return tries


def _source(record_id):
    return {"system": "registry", "record_id": record_id, "as_of": None, "retrieved_at": AT}


def _effective(api, entity_id, seen=()):
    """Each person's effective share of an entity, in percent."""
    shares = defaultdict(Fraction)
    for link in api.get(f"entities/{entity_id}/relationships")["owners"]:
        owner_id, pct = link["owner_id"], Fraction(str(link["pct"]))
        if api.get(f"entities/{owner_id}")["type"] == "person":
            shares[owner_id] += pct
        elif owner_id not in seen:
            for person, share in _effective(api, owner_id, (*seen, owner_id)).items():
                shares[person] += pct * share / 100
    return shares


def _related(api, alert, path, owners):
    customer = alert.customer_id
    kyc = api.get(f"kyc/{customer}")
    declared = set(kyc["declared_related_parties"])
    home = api.get(f"entities/{customer}")
    directors = set(api.get(f"entities/{customer}/relationships")["directors"])
    found = []
    for entity_id in dict.fromkeys(path):
        if entity_id == customer:
            continue
        shared = {
            "director": directors & set(api.get(f"entities/{entity_id}/relationships")["directors"]),
            "owner": {p for p in owners[customer] if min(owners[customer][p], owners[entity_id][p]) >= OWNER_MIN},
            "address": home["registered_address"] == api.get(f"entities/{entity_id}").get("registered_address"),
        }
        if basis := [name for name, value in shared.items() if value]:
            found.append(
                {
                    "entity_id": entity_id,
                    "basis": basis,
                    "disclosed": entity_id in declared,
                    "source_edges": [_source(entity_id)],
                }
            )
    return found


def _party(api, entity_id):
    entity = api.get(f"entities/{entity_id}")
    tries = api.screen(entity["name"])
    attempts = [
        {"n": n, "name_key": entity["name"], "http_status": status, "search_id": answer.get("search_id"), "at": AT}
        for n, (status, answer) in enumerate(tries, start=1)
    ]
    hits = tries[-1][1].get("hits", [])
    keys = ("date_of_birth", "nationality") if entity["type"] == "person" else ("registration_id",)
    if tries[-1][0] != 200:
        status = "unavailable"
    elif any(hit["score"] == 1 and all(hit.get(key) == entity.get(key) for key in keys) for hit in hits):
        status = "confirmed_match"
    else:
        status = "possible_match_discounted" if hits else "clear"
    return {"entity_id": entity_id, "status": status, "attempts": attempts, "list_version": None, "hits": ()}


def _requests(api, path, customer, owners):
    roles = defaultdict(set)
    for entity_id in set(path) - {customer}:
        roles[entity_id].add("path_entity")
        for director in api.get(f"entities/{entity_id}/relationships")["directors"]:
            roles[director].add("director")
        for person, share in owners[entity_id].items():
            if share >= SCREEN_MIN:
                roles[person].add("owner")
    text = {"text": "name", "source_id": "eval"}
    return [
        {"entity_id": key, "name": text, "name_forms": (), "checks": ["screen"], "role": role, "found_through": ()}
        for key, role in sorted(roles.items())
    ]


async def dev_case(base_url, alert_id):
    """The facts of one alert, and the parameters of the editions in force."""
    bank, api = LedgerOverHttp(base_url), _Api(base_url, alert_id)
    alert = await bank.get_alert(CallContext(alert_id=alert_id, component="eval"), alert_id)
    listed = await asyncio.to_thread(api.get, "policies")
    policies = [load_record(Policy, api.get(f"policies/{item['policy_id']}")) for item in listed["policies"]]
    editions = check_editions(alert.review_date, alert.rule_id, policies, TABLE)
    parameters = parameters_in_force(editions, TABLE, RULINGS)
    numbers = flow.FlowParameters.of(parameters)
    traced = await flow.run(alert, numbers, CaseGraph(alert_id), bank=bank, clock=FakeClock())
    owners = {entity_id: _effective(api, entity_id) for entity_id in dict.fromkeys(traced.path)}
    requests = _requests(api, traced.path, alert.customer_id, owners)
    ownership = {
        "owners_by_entity": {
            entity_id: [{"owner_id": p, "pct": pct, "chains": (), "sources": ()} for p, pct in shares.items()]
            for entity_id, shares in owners.items()
        },
        "beneficial_owners": (),
        "related": _related(api, alert, traced.path, owners),
        "direct_links": (),
        "party_requests": requests,
        "kyc_differences": (),
        "as_of_dates": (),
        "expected_activity": None,
        "funnel_senders": (),
    }
    screening = {
        "parties": [_party(api, request["entity_id"]) for request in requests],
        "outcome": "clear",
        "listed_ownership_by_entity": {},
        "articles": (),
        "media_outcome": "none",
    }
    documents = {"documents": (), "account_found_in": (), "activity_judgment": None, "disagreements": ()}
    facts = CaseFacts.model_validate(
        {
            "alert": alert,
            "editions": editions,
            "flow": traced,
            "ownership": ownership,
            "screening": screening,
            "documents": documents,
        }
    )
    return facts, parameters
