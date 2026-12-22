"""One run's screening attempts, keyed exactly like the bank service."""

import re
from dataclasses import dataclass

from aml_agent.contracts import Attempt, CallContext, ScreeningSearch, ScreeningTimeout, ServiceUnavailable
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


@dataclass
class ScreeningSession:
    """Share one session across the alert workers of a run."""

    bank: BankGateway
    journal: Journal
    clock: Clock
    retry_delay: float = 0.1

    async def search(self, alert_id: str, name: str, *, max_attempts: int) -> Search:
        """Reserve the next attempt durably before contacting the bank."""
        key = normalize_name(name)
        used = await self.journal.screening_attempts(alert_id, key)
        ctx = CallContext(alert_id=alert_id, component="screening")
        attempts: list[Attempt] = []
        for n in range(used + 1, max_attempts + 1):
            if n > 1:
                await self.clock.sleep(self.retry_delay)
            await self.journal.record_screening_attempt(alert_id, key, n)
            at = self.clock.now()
            try:
                response = await self.bank.search_screening(ctx, name)
            except (ScreeningTimeout, ServiceUnavailable) as error:
                status = 503 if isinstance(error, ScreeningTimeout) else None
                attempts.append(Attempt(n=n, name_key=key, http_status=status, search_id=None, at=at))
            else:
                attempts.append(Attempt(n=n, name_key=key, http_status=200, search_id=response.search_id, at=at))
                return Search(tuple(attempts), response)
        return Search(tuple(attempts), None)
