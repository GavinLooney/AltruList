import pytest

from altrulist.common import SafetyError
from altrulist.directory import Snapshot, SnapshotCache, load_directory
from altrulist.directory.service import DirectoryUnavailable
from altrulist.wordpress import GeoDirError


def test_fresh_cache_is_used_without_network(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json")
    cache.save(snapshot)

    def boom():
        raise AssertionError("must not fetch")
    r = load_directory(cache, boom, now=snapshot.fetched_at + 60)
    assert r.source == "cache" and r.snapshot == snapshot


def test_stale_cache_triggers_refresh_and_saves(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json", ttl_seconds=10)
    cache.save(snapshot)
    fresh = Snapshot(snapshot.listings[:2], snapshot.categories, snapshot.fetched_at + 999)
    r = load_directory(cache, lambda: fresh, now=snapshot.fetched_at + 500)
    assert r.source == "live" and len(cache.load().listings) == 2


def test_api_down_falls_back_to_stale_cache(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json", ttl_seconds=1)
    cache.save(snapshot)

    def down():
        raise GeoDirError("API unavailable")
    r = load_directory(cache, down, force_refresh=True)
    assert r.source == "stale-cache" and r.notes and r.snapshot == snapshot
    assert cache.load() == snapshot  # good cache untouched


def test_api_down_and_no_cache_raises_clear_error(tmp_path):
    def down():
        raise GeoDirError("API unavailable")
    with pytest.raises(DirectoryUnavailable, match="no cache"):
        load_directory(SnapshotCache(tmp_path / "none.json"), down)


def test_safety_block_falls_back_to_cache(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json", ttl_seconds=1)
    cache.save(snapshot)

    def blocked():
        raise SafetyError("Live integrations are disabled")
    assert load_directory(cache, blocked, force_refresh=True).source == "stale-cache"


def test_empty_api_response_does_not_wipe_good_cache(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json")
    cache.save(snapshot)
    empty = Snapshot((), (), snapshot.fetched_at + 5)
    r = load_directory(cache, lambda: empty, force_refresh=True)
    assert r.source == "stale-cache" and cache.load() == snapshot


def test_cache_only_mode_never_fetches(snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "c.json")
    with pytest.raises(DirectoryUnavailable):
        load_directory(cache, None)
    cache.save(snapshot)
    assert load_directory(cache, None, force_refresh=True).source == "stale-cache"


def test_corrupt_cache_is_treated_as_missing(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{not json", encoding="utf-8")
    assert SnapshotCache(p).load() is None
