"""Breaks chosen answers of the bank service on purpose. The kit's service can only fail a screening search.

It sits between our HTTP client and the service, so the agent's own code runs unchanged.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

import httpx


class Kind(StrEnum):
    TIMEOUT = "timeout"
    """The service gets the request and does the work, but its answer never arrives."""
    SERVER_ERROR = "server_error"
    """The service answers 500 and does nothing."""
    BAD_JSON = "bad_json"
    """The answer stops halfway."""


@dataclass(frozen=True)
class Fault:
    """Break the answers to one request of one alert. No `times` means always.

    `query` narrows it to the searches that hold this text. The book fills in `alert_id` when it is left out.
    """

    kind: Kind
    method: str
    path: str
    query: str = ""
    times: int | None = None
    alert_id: str = ""

    def hits(self, request: httpx.Request) -> bool:
        asked = " ".join(value for _, value in request.url.params.multi_items()).casefold()
        sent = (request.method, request.url.path, request.headers.get("X-Alert-Id"))
        return sent == (self.method, self.path, self.alert_id) and self.query.casefold() in asked


class FaultyTransport(httpx.AsyncBaseTransport):
    """Sends each request on with `inner`, unless a fault names it. `broken` counts the broken answers of each fault."""

    def __init__(self, faults: Iterable[Fault], inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self.broken = dict.fromkeys(faults, 0)

    def missed(self, faults: Iterable[Fault]) -> tuple[Fault, ...]:
        """The faults that broke fewer answers than they should. A case that met no failure proves nothing."""
        return tuple(fault for fault in faults if self.broken[fault] < (fault.times or 1))

    async def __aenter__(self) -> Self:
        await self._inner.__aenter__()
        return self

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        fault = next((item for item, count in self.broken.items() if item.hits(request) and count != item.times), None)
        if fault is None:
            return await self._inner.handle_async_request(request)
        self.broken[fault] += 1
        if fault.kind is Kind.SERVER_ERROR:
            return httpx.Response(500, json={"error": "internal"}, request=request)
        response = await self._inner.handle_async_request(request)
        body = await response.aread()
        await response.aclose()
        if fault.kind is Kind.TIMEOUT:
            raise httpx.ReadTimeout("the answer never arrived", request=request)
        return httpx.Response(response.status_code, content=body[: len(body) // 2], request=request)
