"""Privacy: email addresses, phones, user records and contact people never reach the cache."""

import dataclasses
import json
import re

from altrulist.directory import Listing, SnapshotCache
from altrulist.directory.models import Snapshot

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def test_listing_model_has_no_private_fields():
    names = {f.name for f in dataclasses.fields(Listing)}
    assert not names & {"email", "phone", "contact_name", "author", "linkedin", "user"}


def test_cached_file_contains_no_emails_phones_or_user_data(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "snap.json")
    cache.save(snapshot)
    text = (tmp_path / "snap.json").read_text(encoding="utf-8")
    assert not EMAIL.search(text)
    for banned in ("owner1@", "555-0199", "123-4567", "Person 1", "linkedin", '"author"',
                   "wp/v2/users", "contact_name", '"email"', '"phone"'):
        assert banned not in text, banned
    assert "Bright Grants LLC" in text  # but public business info is kept


def test_emails_and_phones_scrubbed_from_descriptions(snapshot):
    desc = next(x for x in snapshot.listings if x.id == 1).description
    assert "@" not in desc and "614-555-0199" not in desc
    assert "grant proposals" in desc


def test_cache_reload_ignores_smuggled_fields(snapshot, tmp_path):
    d = snapshot.to_dict()
    d["listings"][0]["email"] = "leak@example.test"
    (tmp_path / "s.json").write_text(json.dumps(d), encoding="utf-8")
    loaded = SnapshotCache(tmp_path / "s.json").load()
    assert loaded is not None and "leak@" not in json.dumps(loaded.to_dict())


def test_search_output_never_contains_emails(index):
    from altrulist.truly import MockLLM, Truly
    t = Truly(index, MockLLM())
    for q in ("grant writing in Ohio", "legal help", "website", "donor analytics"):
        r = t.ask(q)
        assert not EMAIL.search(r.text + r.cards)


def test_snapshot_roundtrip_is_lossless(snapshot):
    assert Snapshot.from_dict(snapshot.to_dict()) == snapshot
