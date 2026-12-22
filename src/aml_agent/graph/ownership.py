"""Effective ownership over the case graph (`POL-SCREEN-2026` §2, plan §3.4)."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from aml_agent.contracts import Source
from aml_agent.graph.case_graph import CaseGraph

type Chain = tuple[str, ...]
"""The owners from the one next to the entity up to the owner itself. A direct owner's chain is that owner alone."""


@dataclass(frozen=True)
class Stake:
    """What one owner, a person or a company, holds of an entity.

    `pct` adds up `chains`, in exact fractions. `open_chains` pass through a share the registry doesn't state, so
    what they add is not known. `sources` are the relationship records of every company on the way.
    """

    owner_id: str
    pct: Fraction
    chains: tuple[Chain, ...]
    open_chains: tuple[Chain, ...]
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Owners:
    """Everyone above an entity. `cycles` names each company where a chain came back to one it had passed."""

    stakes: Mapping[str, Stake]
    cycles: tuple[str, ...]


def owners_of(graph: CaseGraph, entity_id: str) -> Owners:
    """Every direct and indirect owner of an entity, from the records the graph holds.

    Shares are multiplied along each chain and added across chains. A chain ends at a person, at a company whose
    owners were not read, or where it comes back to a company it has passed, so each circular chain counts once (O-02).
    """
    walk = _Walk(graph, entity_id)
    walk.up(entity_id, Fraction(100), (), ())
    return Owners(stakes=walk.stakes(), cycles=tuple(dict.fromkeys(walk.cycles)))


class _Walk:
    def __init__(self, graph: CaseGraph, entity_id: str) -> None:
        self._graph = graph
        self._entity_id = entity_id
        self._found: dict[str, list[tuple[Chain, Fraction | None, tuple[Source, ...]]]] = {}
        self.cycles: list[str] = []

    def up(self, company_id: str, share: Fraction | None, chain: Chain, sources: tuple[Source, ...]) -> None:
        """Visit the owners of `company_id`, itself `share` percent of the entity through `chain`."""
        relationships = self._graph.relationships(company_id)
        if relationships is None:
            return
        sources = (*sources, self._graph.record_source(company_id, "relationships"))
        links: list[tuple[str, Fraction | None]] = [(link.owner_id, link.pct) for link in relationships.owners]
        links += [(owner_id, None) for owner_id in relationships.owners_without_pct]
        for owner_id, pct in links:
            if owner_id == self._entity_id or owner_id in chain:
                self.cycles.append(owner_id)
                continue
            held = None if share is None or pct is None else share * pct / 100
            above = (*chain, owner_id)
            self._found.setdefault(owner_id, []).append((above, held, sources))
            self.up(owner_id, held, above, sources)

    def stakes(self) -> dict[str, Stake]:
        """The owners found, the largest share first and then by ID."""
        stakes = [
            Stake(
                owner_id=owner_id,
                pct=sum((held for _, held, _ in found if held is not None), Fraction()),
                chains=tuple(dict.fromkeys(chain for chain, held, _ in found if held is not None)),
                open_chains=tuple(dict.fromkeys(chain for chain, held, _ in found if held is None)),
                sources=tuple(dict.fromkeys(source for _, _, sources in found for source in sources)),
            )
            for owner_id, found in self._found.items()
        ]
        return {stake.owner_id: stake for stake in sorted(stakes, key=lambda stake: (-stake.pct, stake.owner_id))}
