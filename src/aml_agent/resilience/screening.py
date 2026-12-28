"""One run's screening attempts, keyed exactly like the bank service."""

import asyncio
import re
from dataclasses import dataclass, field
from datetime import datetime
from weakref import WeakValueDictionary

from aml_agent.contracts import (
    Attempt,
    BadRequest,
    CallContext,
    Forbidden,
    NotFound,
    RecordInvalid,
    ScreeningNotSent,
    ScreeningSearch,
    ScreeningTimeout,
    ServiceUnavailable,
)
from aml_agent.ports import BankGateway, Clock, Journal

_SUFFIXES = frozenset({"llc", "inc", "ltd", "co", "corp", "plc", "group", "holdings", "limited", "company"})


def normalize_name(name: str) -> str:
    """Match tools/runtime.py's counter key, including its handling of accented names."""
    tokens = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    return " ".join(token for token in tokens if token not in _SUFFIXES)


@dataclass(frozen=True)
class Search:
    """One name's history and the response, if any."""

    attempts: tuple[Attempt, ...]
    response: ScreeningSearch | None
    failure: str | None = None
    # Transport timing is not part of the saved answer. The attempts and
    # response compare equally whether read from the bank or the journal.
    received_at: datetime | None = field(default=None, compare=False)


@dataclass
class ScreeningSession:
    """Share one session across the alert workers of a run."""

    bank: BankGateway
    journal: Journal
    clock: Clock
    retry_delays: tuple[float, ...] = (2.0, 5.0)
    """Seconds before the second try and before each later one, so a short outage does not use up every attempt."""
    _locks: WeakValueDictionary[str, asyncio.Lock] = field(default_factory=WeakValueDictionary, init=False)

    async def search(self, alert_id: str, name: str, *, max_attempts: int) -> Search:
        """Reserve the next attempt durably before contacting the bank."""
        key = normalize_name(name)
        if not key or len(name.strip()) < 3:
            return Search((), None, "screening_unsearchable")
        async with self._locks.setdefault(key, asyncio.Lock()):
            return await self._search(alert_id, name, key, max_attempts)

    async def _search(self, alert_id: str, name: str, key: str, max_attempts: int) -> Search:
        used = await self.journal.screening_attempts(alert_id, key)
        saved, answer = await self.journal.load_screening_results(alert_id, key)
        if answer is not None:
            return Search(saved, answer)
        if used == max_attempts and (not saved or saved[-1].n < used):
            # The last reservation counts. Its HTTP status and original timestamp are unknown.
            return Search(saved, None, "screening_final_attempt_interrupted")
        ctx = CallContext(alert_id=alert_id, component="screening")
        attempts = list(saved)
        n = used + 1
        unsent = 0
        while n <= max_attempts:
            if tried := n - 1 + unsent:
                await self.clock.sleep(self.retry_delays[min(tried, len(self.retry_delays)) - 1])
            await self.journal.record_screening_attempt(alert_id, key, n)
            at = self.clock.now()
            try:
                response = await self.bank.search_screening(ctx, name)
            except (ScreeningTimeout, ServiceUnavailable) as error:
                status = 503 if isinstance(error, ScreeningTimeout) else None
                attempt = Attempt(n=n, name_key=key, http_status=status, search_id=None, at=at)
                await self.journal.save_screening_result(alert_id, attempt, None)
                attempts.append(attempt)
                n += 1
            except ScreeningNotSent:
                # OP-48 releases this number for reuse. Bound connection failures separately.
                await self.journal.release_screening_attempt(alert_id, key, n)
                unsent += 1
                if unsent >= max_attempts:
                    return Search(tuple(attempts), None, "screening_not_sent")
            except (BadRequest, Forbidden, NotFound, RecordInvalid) as error:
                # The gateway validates records only after a successful HTTP response.
                status = {BadRequest: 400, Forbidden: 403, NotFound: 404, RecordInvalid: 200}[type(error)]
                attempt = Attempt(n=n, name_key=key, http_status=status, search_id=None, at=at)
                await self.journal.save_screening_result(alert_id, attempt, None)
                return Search((*attempts, attempt), None, "screening_invalid")
            else:
                received_at = self.clock.now()
                attempt = Attempt(n=n, name_key=key, http_status=200, search_id=response.search_id, at=at)
                await self.journal.save_screening_result(alert_id, attempt, response)
                return Search((*attempts, attempt), response, received_at=received_at)
        return Search(tuple(attempts), None, "screening_exhausted")
