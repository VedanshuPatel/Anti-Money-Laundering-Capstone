"""One alert's graph of what was read (plan §3.4). Nothing in it is shared between alerts."""

import copy
from typing import Any, Self

import networkx as nx
from pydantic import JsonValue

from aml_agent.contracts import Account, DateSpan, GuardrailViolation, InvalidRecord, Source, Transaction
from aml_agent.graph.schema import EDGE_ENDS, EdgeKind, NodeKind, Provenance

type Node = tuple[NodeKind, str]


def _key(node: Node) -> str:
    kind, node_id = node
    return f"{kind.value}:{node_id}"


def _edge_key(kind: EdgeKind, key: str | None) -> str:
    return f"{kind.value}:{key or ''}"


class CaseGraph:
    """Nodes are keyed by the service's IDs, never by name. Every edge carries its `Provenance`.

    Attributes are held as JSON values, so a snapshot restores to an equal graph. A fact already in the graph is
    kept as first read: a transaction added twice is one edge.
    """

    def __init__(self, alert_id: str) -> None:
        self.alert_id = alert_id
        self._graph: Any = nx.MultiDiGraph(alert_id=alert_id)
        self._transfers: dict[str, dict[str, Any]] = {}

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CaseGraph):
            return NotImplemented
        return self.alert_id == other.alert_id and bool(nx.utils.graphs_equal(self._graph, other._graph))

    __hash__ = None  # type: ignore[assignment]  # it changes as records are read

    # ---------- nodes and edges ----------
    def _add_node(self, node: Node, **attributes: JsonValue) -> None:
        self._graph.add_node(_key(node), kind=node[0].value, service_id=node[1], **attributes)

    def _node(self, node: Node) -> dict[str, Any] | None:
        found: dict[str, Any] | None = self._graph.nodes.get(_key(node))
        return found

    def add_edge(
        self,
        kind: EdgeKind,
        start: Node,
        end: Node,
        provenance: Provenance,
        *,
        key: str | None = None,
        **attributes: JsonValue,
    ) -> None:
        """Add one fact, with its two nodes. `key` tells apart edges of one kind between the same two nodes."""
        ends = EDGE_ENDS[kind]
        if (start[0], end[0]) != ends:
            raise ValueError(f"{kind} runs from {ends[0]} to {ends[1]}, not from {start[0]} to {end[0]}")
        edge_key = _edge_key(kind, key)
        if self._graph.has_edge(_key(start), _key(end), edge_key):
            return
        self._add_node(start)
        self._add_node(end)
        self._graph.add_edge(
            _key(start),
            _key(end),
            key=edge_key,
            kind=kind.value,
            provenance=provenance.model_dump(mode="json"),
            **attributes,
        )

    # ---------- entities ----------
    def add_holder(self, entity_id: str) -> None:
        """Add an entity with its ID only. Ownership sets its type and name."""
        self._add_node((NodeKind.ENTITY, entity_id))

    def entity(self, entity_id: str) -> dict[str, JsonValue] | None:
        """What is known of an entity beyond its ID, or None when it is not in the graph."""
        node = self._node((NodeKind.ENTITY, entity_id))
        if node is None:
            return None
        return {name: copy.deepcopy(value) for name, value in node.items() if name not in ("kind", "service_id")}

    # ---------- accounts and transfers ----------
    def add_account(self, account: Account, provenance: Provenance) -> None:
        """Add an account record, its holder and the `HOLDS` edge between them."""
        node = (NodeKind.ACCOUNT, account.account_id)
        self._add_node(node, record=account.model_dump(mode="json"))
        self.add_edge(EdgeKind.HOLDS, (NodeKind.ENTITY, account.holder_id), node, provenance)

    def account(self, account_id: str) -> Account | None:
        """The account's record, or None when it has not been read. A transfer alone does not make it read."""
        node = self._node((NodeKind.ACCOUNT, account_id))
        return Account.model_validate(node["record"]) if node is not None and "record" in node else None

    def add_transaction(self, transaction: Transaction, provenance: Provenance) -> None:
        """Add a transfer between two accounts. One already in the graph, by its ID, is left as it was."""
        if transaction.tx_id in self._transfers:
            return
        start = (NodeKind.ACCOUNT, transaction.from_account)
        end = (NodeKind.ACCOUNT, transaction.to_account)
        record = transaction.model_dump(mode="json")
        self.add_edge(EdgeKind.TRANSFERRED_TO, start, end, provenance, key=transaction.tx_id, record=record)
        edge_key = _edge_key(EdgeKind.TRANSFERRED_TO, transaction.tx_id)
        self._transfers[transaction.tx_id] = self._graph.edges[_key(start), _key(end), edge_key]

    def transaction(self, tx_id: str) -> Transaction | None:
        edge = self._transfers.get(tx_id)
        return Transaction.model_validate(edge["record"]) if edge is not None else None

    def provenance(self, tx_id: str) -> Provenance:
        """Where a transaction in the graph came from."""
        return Provenance.model_validate(self._transfers[tx_id]["provenance"])

    def _listed(self, end: str, account_id: str, span: DateSpan) -> tuple[Transaction, ...]:
        records = [edge["record"] for edge in self._transfers.values() if edge["record"][end] == account_id]
        transfers = [Transaction.model_validate(record) for record in records]
        return tuple(sorted((tx for tx in transfers if span.contains(tx.date)), key=lambda tx: (tx.date, tx.tx_id)))

    def outgoing(self, account_id: str, span: DateSpan) -> tuple[Transaction, ...]:
        """The transfers out of an account in `span`, by date and then ID."""
        return self._listed("from_account", account_id, span)

    def incoming(self, account_id: str, span: DateSpan) -> tuple[Transaction, ...]:
        """The transfers into an account in `span`, by date and then ID."""
        return self._listed("to_account", account_id, span)

    # ---------- ledger reads ----------
    def add_ledger_read(
        self, account_id: str, span: DateSpan, invalid: tuple[InvalidRecord, ...], provenance: Provenance
    ) -> None:
        """Note that an account's ledger was read for `span`, and which of its records could not be loaded."""
        node: Node = (NodeKind.ACCOUNT, account_id)
        self._add_node(node)
        self._graph.nodes[_key(node)].setdefault("ledger_reads", []).append(
            {
                "span": span.model_dump(mode="json"),
                "invalid": [record.model_dump(mode="json") for record in invalid],
                "provenance": provenance.model_dump(mode="json"),
            }
        )

    def ledger_read(self, account_id: str, span: DateSpan) -> tuple[tuple[InvalidRecord, ...], Source] | None:
        """The unreadable records and the source of a read that covers `span`, or None when none does."""
        node = self._node((NodeKind.ACCOUNT, account_id)) or {}
        for read in node.get("ledger_reads", []):
            covered = DateSpan.model_validate(read["span"])
            if covered.contains(span.date_from) and covered.contains(span.date_to):
                invalid = tuple(InvalidRecord.model_validate(record) for record in read["invalid"])
                return invalid, Provenance.model_validate(read["provenance"]).source
        return None

    # ---------- snapshot and restore ----------
    def snapshot(self) -> dict[str, JsonValue]:
        """The whole graph as node-link JSON data, for the journal. Later changes to the graph don't reach it."""
        data: dict[str, JsonValue] = copy.deepcopy(nx.node_link_data(self._graph, edges="edges"))
        return data

    @classmethod
    def restore(cls, alert_id: str, snapshot: JsonValue) -> Self:
        """The graph a snapshot was taken from. An alert is restored from its own snapshot only."""
        stored = nx.node_link_graph(copy.deepcopy(snapshot), directed=True, multigraph=True, edges="edges")
        if stored.graph.get("alert_id") != alert_id:
            raise GuardrailViolation(f"the snapshot given for {alert_id} belongs to {stored.graph.get('alert_id')}")
        graph = cls(alert_id)
        graph._graph = stored
        graph._transfers = {
            edge["record"]["tx_id"]: edge
            for _, _, edge in stored.edges(data=True)
            if edge["kind"] == EdgeKind.TRANSFERRED_TO.value
        }
        return graph
