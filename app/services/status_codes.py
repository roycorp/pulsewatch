"""Parse and match expected HTTP status code specs such as ``"200-299,301,302"``."""

from functools import lru_cache


class StatusSpecError(ValueError):
    pass


@lru_cache(maxsize=512)
def parse_status_spec(spec: str) -> tuple[tuple[int, int], ...]:
    """Return the spec as a tuple of inclusive (low, high) ranges.

    Raises StatusSpecError for anything that is not a comma-separated list of
    codes or ranges between 100 and 599.
    """
    ranges: list[tuple[int, int]] = []
    parts = [p.strip() for p in spec.split(",")]
    if not spec.strip() or any(not p for p in parts):
        raise StatusSpecError("status spec must be a comma-separated list like '200-299,301'")
    for part in parts:
        low_s, sep, high_s = part.partition("-")
        try:
            low = int(low_s)
            high = int(high_s) if sep else low
        except ValueError as exc:
            raise StatusSpecError(f"invalid status code or range: {part!r}") from exc
        if not (100 <= low <= 599 and 100 <= high <= 599):
            raise StatusSpecError(f"status codes must be between 100 and 599: {part!r}")
        if low > high:
            raise StatusSpecError(f"range start is greater than its end: {part!r}")
        ranges.append((low, high))
    return tuple(ranges)


def status_matches(code: int, spec: str) -> bool:
    return any(low <= code <= high for low, high in parse_status_spec(spec))
