"""Privacy-minimal directory snapshot, cache and relevance search (no network access here)."""

from .cache import DEFAULT_CACHE_PATH, SnapshotCache
from .models import Category, Listing, Review, Snapshot
from .search import DirectoryIndex, Match, SearchResult
from .service import LoadResult, load_directory

__all__ = [
    "DEFAULT_CACHE_PATH",
    "Category",
    "DirectoryIndex",
    "Listing",
    "LoadResult",
    "Match",
    "Review",
    "SearchResult",
    "Snapshot",
    "SnapshotCache",
    "load_directory",
]
