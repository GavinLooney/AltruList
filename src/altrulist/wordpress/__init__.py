"""WordPress directory integration (Phase 1: interface + mock only).

The real WordPress data model (post types, REST exposure, plugins) is UNVERIFIED.
See docs/ASSUMPTIONS.md before implementing a live client.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from altrulist.common import Settings, require_live


@dataclass(frozen=True)
class Listing:
    id: str
    name: str
    category: str
    location: str
    description: str
    url: str


class DirectoryClient(Protocol):
    def search(self, query: str, category: str | None = None, limit: int = 10) -> list[Listing]: ...
    def get(self, listing_id: str) -> Listing | None: ...


class MockDirectoryClient:
    """In-memory directory for development and tests. Contains fictional data."""

    def __init__(self, listings: list[Listing] | None = None) -> None:
        self._listings = list(listings or [])

    def search(self, query: str, category: str | None = None, limit: int = 10) -> list[Listing]:
        terms = [t for t in query.lower().split() if t]
        out = []
        for item in self._listings:
            if category and item.category.lower() != category.lower():
                continue
            hay = f"{item.name} {item.category} {item.location} {item.description}".lower()
            if not terms or any(t in hay for t in terms):
                out.append(item)
        return out[: max(0, limit)]

    def get(self, listing_id: str) -> Listing | None:
        return next((i for i in self._listings if i.id == listing_id), None)


class LiveDirectoryClient:
    """Placeholder for the real WordPress client. Read-only by design."""

    def __init__(self, settings: Settings) -> None:
        require_live(settings)
        raise NotImplementedError("Live WordPress client is not implemented (Phase 1).")
