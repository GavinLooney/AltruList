"""Privacy-minimal directory models.

These classes are the ONLY shape in which vendor data is held or cached locally. They have no
fields for email, phone, contact person, WordPress author/user ids, or LinkedIn profiles, so
such data cannot be stored even by accident.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SCHEMA_VERSION = 3
SUPPORTED_SCHEMAS = (1, 2, 3)  # older snapshots load with the newer fields empty


@dataclass(frozen=True)
class Listing:
    id: int
    name: str
    url: str  # the AltruList listing page (source of truth for the vendor)
    description: str = ""
    categories: tuple[str, ...] = ()
    city: str = ""
    region: str = ""
    country: str = ""
    service_area: str = ""
    website: str = ""
    modified: str = ""
    # Vendor-written specialty text per service category (GeoDirectory category_info fields).
    service_details: tuple[tuple[str, str], ...] = ()
    # Platform review data (from reviewers, not vendor-written). 0 reviews today.
    rating: float = 0.0
    rating_count: int = 0
    # Deliberately NOT modelled: package_id / featured (paid status), lat/long/street/zip.

    @property
    def location(self) -> str:
        return ", ".join(p for p in (self.city, self.region) if p)

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "description": self.description,
            "categories": list(self.categories),
            "city": self.city,
            "region": self.region,
            "country": self.country,
            "service_area": self.service_area,
            "website": self.website,
            "modified": self.modified,
            "service_details": [[c, t] for c, t in self.service_details],
            "rating": self.rating,
            "rating_count": self.rating_count,
        }

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> Listing:
        """Rebuild from cached data, reading whitelisted keys only."""
        return cls(
            id=int(d["id"]),  # type: ignore[arg-type]
            name=str(d["name"]),
            url=str(d.get("url", "")),
            description=str(d.get("description", "")),
            categories=tuple(str(c) for c in d.get("categories", ())),  # type: ignore[union-attr]
            city=str(d.get("city", "")),
            region=str(d.get("region", "")),
            country=str(d.get("country", "")),
            service_area=str(d.get("service_area", "")),
            website=str(d.get("website", "")),
            modified=str(d.get("modified", "")),
            service_details=tuple(
                (str(c), str(t)) for c, t in d.get("service_details", ())  # type: ignore[union-attr]
            ),
            rating=float(d.get("rating", 0.0) or 0.0),  # type: ignore[arg-type]
            rating_count=int(d.get("rating_count", 0) or 0),  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class Review:
    """A published customer review. Deliberately has NO author/email/user fields."""
    id: int
    listing_id: int
    rating: float  # 1..5
    text: str = ""
    created: str = ""
    modified: str = ""
    verified: bool = False  # True only if the platform marks the review as a verified customer

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "listing_id": self.listing_id, "rating": self.rating,
                "text": self.text, "created": self.created, "modified": self.modified,
                "verified": self.verified}

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> Review:
        return cls(int(d["id"]), int(d["listing_id"]), float(d["rating"]),  # type: ignore[arg-type]
                   str(d.get("text", "")), str(d.get("created", "")), str(d.get("modified", "")),
                   bool(d.get("verified", False)))


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    slug: str = ""


@dataclass(frozen=True)
class Snapshot:
    listings: tuple[Listing, ...]
    categories: tuple[Category, ...]
    fetched_at: float  # unix seconds
    source: str = ""
    schema_version: int = field(default=SCHEMA_VERSION)
    reviews: tuple[Review, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "fetched_at": self.fetched_at,
            "source": self.source,
            "categories": [{"id": c.id, "name": c.name, "slug": c.slug} for c in self.categories],
            "listings": [x.to_dict() for x in self.listings],
            "reviews": [r.to_dict() for r in self.reviews],
        }

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> Snapshot:
        if d.get("schema_version") not in SUPPORTED_SCHEMAS:
            raise ValueError("Unsupported snapshot schema version")
        return cls(
            listings=tuple(Listing.from_dict(x) for x in d["listings"]),  # type: ignore[union-attr]
            categories=tuple(
                Category(int(c["id"]), str(c["name"]), str(c.get("slug", "")))
                for c in d["categories"]  # type: ignore[union-attr]
            ),
            fetched_at=float(d["fetched_at"]),  # type: ignore[arg-type]
            source=str(d.get("source", "")),
            reviews=tuple(Review.from_dict(r) for r in d.get("reviews", ())),  # type: ignore[union-attr]
        )
