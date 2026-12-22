"""The kit's unmodified service on a free port, and the ledger reads Flow needs over HTTP.

`HttpBankGateway` is BP-11's. Until it exists this reader sends the same requests, so Flow can be scored through
the API. It has no retry, because the service fails only screening searches.
"""

import asyncio
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from aml_agent.contracts import (
    Account,
    AccountLedger,
    AlertDetail,
    NotFound,
    ServiceUnavailable,
    Transaction,
    load_record,
    load_records,
)
from tests.contract._docs import REPO_ROOT


class LedgerOverHttp:
    """The four `BankGateway` reads that tracing an alert uses."""

    def __init__(self, base_url):
        self._base_url = base_url

    async def _get(self, ctx, path):
        headers = {"X-Alert-Id": ctx.alert_id, "X-Client": ctx.component}
        request = urllib.request.Request(f"{self._base_url}/v1/{path}", headers=headers)

        def send():
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)

        try:
            return await asyncio.to_thread(send)
        except urllib.error.HTTPError as error:
            raise (NotFound(path) if error.code == 404 else ServiceUnavailable(path)) from error

    async def get_alert(self, ctx, alert_id):
        return load_record(AlertDetail, await self._get(ctx, f"alerts/{alert_id}"))

    async def get_transaction(self, ctx, tx_id):
        return load_record(Transaction, await self._get(ctx, f"transactions/{tx_id}"))

    async def get_account(self, ctx, account_id):
        return load_record(Account, await self._get(ctx, f"accounts/{account_id}"))

    async def list_account_transactions(self, ctx, account_id, date_from, date_to):
        answer = await self._get(ctx, f"accounts/{account_id}/transactions?from={date_from}&to={date_to}")
        transactions, invalid = load_records(Transaction, answer["transactions"])
        return AccountLedger(account_id=account_id, transactions=transactions, invalid=invalid)


@contextmanager
def kit_service(data: Path, state: Path, port: int):
    """Serve `data` with tools/runtime.py until the block ends. Yields the base URL."""
    command = [sys.executable, str(REPO_ROOT / "tools" / "runtime.py"), "serve"]
    command += ["--data", str(data), "--state", str(state), "--port", str(port)]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_until_up(process, base_url)
        yield base_url
    finally:
        process.terminate()
        process.wait(timeout=10)


def _wait_until_up(process, base_url):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"the kit service stopped with exit code {process.returncode}")
        try:
            urllib.request.urlopen(f"{base_url}/health", timeout=1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("the kit service did not start")
