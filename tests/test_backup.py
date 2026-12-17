import importlib.util
import tarfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("backup", Path(__file__).parent.parent / "scripts" / "backup.py")
bk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bk)


def test_backup_restore_roundtrip_excludes_secrets(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "accounts.json").write_text('{"a":1}')
    (data / ".env").write_text("ANTHROPIC_API_KEY=secret")
    out = tmp_path / "out"
    a = bk.backup(data, out, keep=14)
    with tarfile.open(a) as t:
        assert t.getnames() == ["accounts.json"]
    assert bk.verify(a)
    target = tmp_path / "restored"
    bk.restore(a, target, force=False)
    assert (target / "accounts.json").read_text() == '{"a":1}'
    a.write_bytes(a.read_bytes() + b"x")  # tamper
    assert not bk.verify(a)


def test_retention_keeps_newest(tmp_path):
    data = tmp_path / "d"
    data.mkdir()
    (data / "f").write_text("x")
    out = tmp_path / "o"
    out.mkdir()
    for i in range(3):
        (out / f"truly-data-2026010{i}-000000.tar.gz").write_bytes(b"")
    bk.backup(data, out, keep=2)
    assert len(list(out.glob("truly-data-*.tar.gz"))) == 2
