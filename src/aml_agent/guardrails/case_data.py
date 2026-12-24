"""Keep request-specific metadata out of model inputs and draft evidence (ADR 0006)."""

from collections.abc import Iterator, Mapping


def stable_fields(values: Mapping[str, object]) -> dict[str, object]:
    """Strip clocks and generated screening IDs from JSON-shaped case data, including source references."""
    searches = set(_search_ids(values))

    def stable(value: object) -> object:
        if isinstance(value, dict):
            return {
                k: stable(v)
                for k, v in value.items()
                if k not in ("retrieved_at", "at", "search_id") and not (k == "record_id" and v in searches)
            }
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value

    return {key: stable(value) for key, value in values.items()}


def _search_ids(value: object) -> Iterator[str]:
    """Every search ID in the case facts."""
    if isinstance(value, dict):
        if isinstance(value.get("search_id"), str):
            yield value["search_id"]
        for item in value.values():
            yield from _search_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _search_ids(item)
