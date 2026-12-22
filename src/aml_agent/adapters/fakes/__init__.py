"""One in-memory fake per interface, and the world builder tests use to make a bank world.

No fake touches the network or a file. Each passes the shared suite for its interface in `tests/contract/suites/`.
"""

from aml_agent.adapters.fakes.bank import BankCall, FakeBankGateway
from aml_agent.adapters.fakes.clock import FakeClock
from aml_agent.adapters.fakes.journal import MemoryJournal
from aml_agent.adapters.fakes.model import Answer, FakeModelClient
from aml_agent.adapters.fakes.trace import MemoryTraceSink
from aml_agent.adapters.fakes.world import WorldBuilder

__all__ = [
    "Answer",
    "BankCall",
    "FakeBankGateway",
    "FakeClock",
    "FakeModelClient",
    "MemoryJournal",
    "MemoryTraceSink",
    "WorldBuilder",
]
