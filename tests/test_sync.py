import json

from altrulist.directory import Snapshot, SnapshotCache
from altrulist.directory.sync import SyncLog, diff_snapshots, sync_directory
from altrulist.wordpress import GeoDirError


def with_changes(snap, drop=(), edit=None, add=()):
    import dataclasses
    ls = [x for x in snap.listings if x.id not in drop]
    if edit:
        ls = [dataclasses.replace(x, description="CHANGED") if x.id == edit else x for x in ls]
    return Snapshot(tuple(ls) + tuple(add), snap.categories, snap.fetched_at + 100, snap.source)


def test_diff_detects_added_updated_removed(convo_snapshot):
    import dataclasses
    new_listing = dataclasses.replace(convo_snapshot.listings[0], id=777, name="Brand New")
    new = with_changes(convo_snapshot, drop=(2,), edit=3, add=(new_listing,))
    added, updated, removed, unchanged = diff_snapshots(convo_snapshot, new)
    assert added == [777] and updated == [3] and removed == [2]
    assert unchanged == len(convo_snapshot.listings) - 2


def test_first_sync_without_cache(tmp_path, convo_snapshot):
    cache, log = SnapshotCache(tmp_path / "c.json"), SyncLog(tmp_path / "log.jsonl")
    snap, rep = sync_directory(cache, lambda: convo_snapshot, log)
    assert rep.status == "ok" and len(rep.added) == len(convo_snapshot.listings)
    assert cache.load() == convo_snapshot and snap == convo_snapshot


def test_incremental_sync_reports_changes_and_saves(tmp_path, convo_snapshot):
    cache, log = SyncLog and SnapshotCache(tmp_path / "c.json"), SyncLog(tmp_path / "log.jsonl")
    cache.save(convo_snapshot)
    new = with_changes(convo_snapshot, drop=(2,), edit=3)
    _, rep = sync_directory(cache, lambda: new, log)
    assert rep.status == "ok" and rep.removed_or_unpublished == (2,) and rep.updated == (3,)
    assert 2 not in {x.id for x in cache.load().listings}


def test_api_failure_falls_back_and_is_logged(tmp_path, convo_snapshot):
    cache, log = SnapshotCache(tmp_path / "c.json"), SyncLog(tmp_path / "log.jsonl")
    cache.save(convo_snapshot)

    def down():
        raise GeoDirError("HTTP 503 from directory API")
    snap, rep = sync_directory(cache, down, log)
    assert rep.status == "fallback" and rep.used_cache and snap == convo_snapshot
    assert "503" in rep.error and cache.load() == convo_snapshot
    _, rep2 = sync_directory(SnapshotCache(tmp_path / "none.json"), down, log)
    assert rep2.status == "failed"


def test_mass_removal_is_held_for_confirmation(tmp_path, convo_snapshot):
    cache, log = SnapshotCache(tmp_path / "c.json"), SyncLog(tmp_path / "log.jsonl")
    cache.save(convo_snapshot)
    keep = {x.id for x in convo_snapshot.listings[:3]}
    drop = tuple(x.id for x in convo_snapshot.listings if x.id not in keep)
    new = with_changes(convo_snapshot, drop=drop)
    snap, rep = sync_directory(cache, lambda: new, log)
    assert rep.status == "suspicious" and snap == convo_snapshot and cache.load() == convo_snapshot
    _, rep2 = sync_directory(cache, lambda: new, log, accept_large_removals=True)
    assert rep2.status == "ok" and len(cache.load().listings) == 3


def test_empty_response_never_replaces_cache(tmp_path, convo_snapshot):
    cache = SnapshotCache(tmp_path / "c.json")
    cache.save(convo_snapshot)
    _, rep = sync_directory(cache, lambda: Snapshot((), (), 1.0))
    assert rep.status == "suspicious" and cache.load() == convo_snapshot


def test_sync_log_contains_ids_and_counts_only(tmp_path, convo_snapshot):
    cache, log = SnapshotCache(tmp_path / "c.json"), SyncLog(tmp_path / "log.jsonl")
    sync_directory(cache, lambda: convo_snapshot, log)
    raw = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    row = json.loads(raw.splitlines()[0])
    assert "Peer Giving Pros" not in raw and "description" not in raw
    assert row["status"] == "ok" and log.last()["total_after"] == len(convo_snapshot.listings)
    assert log.read(5)[0]["status"] == "ok"


def test_removed_vendor_leaves_search_immediately(tmp_path, convo_snapshot):
    from altrulist.directory import DirectoryIndex
    cache = SnapshotCache(tmp_path / "c.json")
    cache.save(convo_snapshot)
    new = with_changes(convo_snapshot, drop=(2,))
    snap, _ = sync_directory(cache, lambda: new)
    assert not DirectoryIndex(snap).search("attorney legal bylaws").matches
