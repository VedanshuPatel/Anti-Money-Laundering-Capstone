"""The kinds of node and edge a case graph may hold (plan §3.4, docs/architecture.md section 8)."""

from enum import StrEnum
from typing import Final

from aml_agent.contracts import Contract, Source


class NodeKind(StrEnum):
    """`ENTITY` is a company or a person. Flow adds one with its ID only, and Ownership sets which it is."""

    ENTITY = "entity"
    ACCOUNT = "account"
    ADDRESS = "address"
    LIST_ENTRY = "list_entry"
    ARTICLE = "article"


class EdgeKind(StrEnum):
    """KYC-declared facts have edge kinds of their own, so they never mix with registry facts."""

    HOLDS = "HOLDS"
    TRANSFERRED_TO = "TRANSFERRED_TO"
    OWNS = "OWNS"
    DIRECTS = "DIRECTS"
    REGISTERED_AT = "REGISTERED_AT"
    DECLARED_OWNS = "DECLARED_OWNS"
    DECLARED_DIRECTS = "DECLARED_DIRECTS"
    DECLARED_RELATED = "DECLARED_RELATED"
    CANDIDATE_HIT = "CANDIDATE_HIT"
    MENTIONED_IN = "MENTIONED_IN"


EDGE_ENDS: Final[dict[EdgeKind, tuple[NodeKind, NodeKind]]] = {
    EdgeKind.HOLDS: (NodeKind.ENTITY, NodeKind.ACCOUNT),
    EdgeKind.TRANSFERRED_TO: (NodeKind.ACCOUNT, NodeKind.ACCOUNT),
    EdgeKind.OWNS: (NodeKind.ENTITY, NodeKind.ENTITY),
    EdgeKind.DIRECTS: (NodeKind.ENTITY, NodeKind.ENTITY),
    EdgeKind.REGISTERED_AT: (NodeKind.ENTITY, NodeKind.ADDRESS),
    EdgeKind.DECLARED_OWNS: (NodeKind.ENTITY, NodeKind.ENTITY),
    EdgeKind.DECLARED_DIRECTS: (NodeKind.ENTITY, NodeKind.ENTITY),
    EdgeKind.DECLARED_RELATED: (NodeKind.ENTITY, NodeKind.ENTITY),
    EdgeKind.CANDIDATE_HIT: (NodeKind.ENTITY, NodeKind.LIST_ENTRY),
    EdgeKind.MENTIONED_IN: (NodeKind.ENTITY, NodeKind.ARTICLE),
}
"""The kind of node each edge runs from and to."""


class Provenance(Contract):
    """Where a graph fact came from: the record, when we read it, the endpoint, and the agent that asked."""

    source: Source
    endpoint: str
    asked_by: str
