"""WordPress integration. Phase 3A: read-only public GeoDirectory client only.

Anything needing WordPress/WooCommerce credentials is intentionally NOT implemented yet; see
docs/DISCOVERY.md and docs/PHASE2_ACCESS_REQUESTS.md.
"""

from .geodir import (
    GeoDirClient,
    GeoDirError,
    GeoDirHTTPError,
    HttpResponse,
    TransportError,
    clean_text,
    listing_from_api,
)

__all__ = [
    "GeoDirClient",
    "GeoDirError",
    "GeoDirHTTPError",
    "HttpResponse",
    "TransportError",
    "clean_text",
    "listing_from_api",
]
