"""BP-14: the wrapper that breaks chosen answers of the bank service."""

import json

import httpx
import pytest
from evals.fixtures.faults import Fault, FaultyTransport, Kind

ALERT, PATH = "ALR-F001", "/v1/kyc/ENT-00001"
URL = "http://bank.test"


class Service:
    """Answers every request, and counts them."""

    def __init__(self):
        self.asked = 0

    def __call__(self, request):
        self.asked += 1
        return httpx.Response(200, json={"customer_id": "ENT-00001"})


def _fault(kind=Kind.SERVER_ERROR, **changes):
    return Fault(**{"kind": kind, "method": "GET", "path": PATH, "alert_id": ALERT, **changes})


def _client(fault, service=None):
    transport = FaultyTransport([fault], httpx.MockTransport(service or Service()))
    return httpx.AsyncClient(base_url=URL, transport=transport, headers={"X-Alert-Id": ALERT})


# ---------- the three kinds ----------
async def test_server_error_answers_500():
    async with _client(_fault()) as client:
        response = await client.get(PATH)

    assert response.status_code == 500


async def test_server_error_never_reaches_the_service():
    service = Service()
    async with _client(_fault(), service) as client:
        await client.get(PATH)

    assert service.asked == 0


async def test_timeout_raises_a_read_timeout():
    async with _client(_fault(Kind.TIMEOUT)) as client:
        with pytest.raises(httpx.ReadTimeout):
            await client.get(PATH)


async def test_timeout_comes_after_the_service_did_the_work():
    service = Service()
    async with _client(_fault(Kind.TIMEOUT), service) as client:
        with pytest.raises(httpx.ReadTimeout):
            await client.get(PATH)

    assert service.asked == 1


async def test_bad_json_can_not_be_read():
    async with _client(_fault(Kind.BAD_JSON)) as client:
        response = await client.get(PATH)

    with pytest.raises(json.JSONDecodeError):
        response.json()


# ---------- which answers break ----------
async def test_fault_with_times_ends_after_that_many_answers():
    async with _client(_fault(times=2)) as client:
        statuses = [(await client.get(PATH)).status_code for _ in range(3)]

    assert statuses == [500, 500, 200]


async def test_fault_without_times_never_ends():
    async with _client(_fault()) as client:
        statuses = {(await client.get(PATH)).status_code for _ in range(10)}

    assert statuses == {500}


@pytest.mark.parametrize(
    ("method", "path", "alert_id"),
    [("GET", "/v1/kyc/ENT-00002", ALERT), ("POST", PATH, ALERT), ("GET", PATH, "ALR-F002")],
    ids=["other-path", "other-method", "other-alert"],
)
async def test_fault_leaves_another_request_alone(method, path, alert_id):
    async with _client(_fault()) as client:
        response = await client.request(method, path, headers={"X-Alert-Id": alert_id})

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("asked", "status"), [("Fernleigh Glazes", 500), ("Bramblecote", 200)], ids=["named", "not-named"]
)
async def test_fault_with_a_query_breaks_only_searches_for_it(asked, status):
    async with _client(_fault(path="/v1/media/search", query="fernleigh")) as client:
        response = await client.get("/v1/media/search", params={"q": asked})

    assert response.status_code == status


# ---------- a failure that never happened ----------
async def test_missed_names_a_fault_that_broke_too_few_answers():
    fault = _fault(times=2)
    transport = FaultyTransport([fault], httpx.MockTransport(Service()))
    async with httpx.AsyncClient(base_url=URL, transport=transport, headers={"X-Alert-Id": ALERT}) as client:
        await client.get(PATH)

    assert transport.missed([fault]) == (fault,)


async def test_missed_is_empty_when_every_fault_happened():
    fault = _fault(times=1)
    transport = FaultyTransport([fault], httpx.MockTransport(Service()))
    async with httpx.AsyncClient(base_url=URL, transport=transport, headers={"X-Alert-Id": ALERT}) as client:
        await client.get(PATH)

    assert transport.missed([fault]) == ()
