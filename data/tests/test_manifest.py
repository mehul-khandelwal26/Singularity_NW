import pytest
from filelock import Timeout

from data.bhavcopy.calendar import CUTOFF as DAY
from data.bhavcopy.manifest import open_cache


def test_corruption_and_recovery(make_zip, tmp_path):
    original = make_zip(DAY, count=1000)
    root = tmp_path / "raw"
    with open_cache(root) as cache:
        assert cache.reconcile(DAY, folder=tmp_path) == "VERIFIED"
        saved = next(cache.root.rglob("*.zip"))
        assert saved.read_bytes() == original.read_bytes()
        saved.write_bytes(b"broken")
        assert cache.reconcile(DAY) == "CACHE_CORRUPT"
        assert not saved.exists()
        assert cache.reconcile(DAY, folder=tmp_path) == "VERIFIED"
        assert saved.read_bytes() == original.read_bytes()


def test_revision(make_zip, tmp_path):
    original = make_zip(DAY, count=1000)
    root = tmp_path / "raw"
    with open_cache(root) as cache:
        cache.reconcile(DAY, folder=tmp_path)
        old, valid = cache.current(DAY)
        assert valid
        original.write_bytes(b"broken")
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "CORRUPT_RESPONSE"
        assert cache.current(DAY) == (old, True)
        make_zip(DAY, count=1001)
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "REVISION_PENDING"
        assert cache.current(DAY) == (old, True)
    with open_cache(root) as cache:
        assert cache.reconcile(DAY) == "REVISION_PENDING"
        digest, = cache.db.execute("SELECT checksum FROM pending").fetchone()
        with pytest.raises(ValueError):
            cache.accept_revision(DAY, digest, "")
        cache.accept_revision(DAY, digest, "synthetic evidence")
        assert cache.current(DAY) == (digest, True)
        assert cache.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 2


def test_lock_and_restart(tmp_path):
    with open_cache(tmp_path):
        with pytest.raises(Timeout):
            with open_cache(tmp_path):
                pytest.fail("Second writer entered")
        (tmp_path / "old.part").write_bytes(b"incomplete")
    with open_cache(tmp_path) as cache:
        assert list((tmp_path / "quarantine").iterdir())
        assert cache.reconcile(DAY, pending_notice="synthetic") == "PENDING_PUBLICATION"
