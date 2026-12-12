from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from .materialize import metadata
from .staged_xet import fingerprint, ship


class FakeHub:
    def __init__(self):
        self.files = {}
        self.state = None
        self.head = 0
        self.interrupt = False
        self.corrupt = False

    def snapshot(self):
        return self.head, self.files.copy(), self.state

    def commit(self, head, paths, state):
        assert head == self.head
        for name, path in paths.items():
            assert name not in self.files
            record = fingerprint(path)
            self.files[name] = SimpleNamespace(
                size=record["size"], xet_hash="xet", lfs=SimpleNamespace(sha256=record["sha256"]))
        self.state = state
        self.head += 1
        if self.interrupt:
            self.interrupt = False
            raise ConnectionError("lost response after commit")
        return self.head

    def verify(self, name, record, revision, staging):
        assert revision == self.head
        if self.corrupt or self.files[name].lfs.sha256 != record["sha256"]:
            raise ValueError("checksum mismatch")


class StagedUploadTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.output = Path(scratch.name)
        (self.output / "data").mkdir()
        disk = patch("survival_foundation_model.simulator.staged_xet.shutil.disk_usage",
                     return_value=SimpleNamespace(free=1 << 35))
        disk.start()
        self.addCleanup(disk.stop)

    def test_resume_after_lost_commit_response(self):
        hub = FakeHub()
        hub.interrupt = True
        spec = metadata(36, 184, 12)
        with ThreadPoolExecutor(1) as pool:
            with self.assertRaises(ConnectionError):
                ship(self.output, spec, hub, pool, 2)
            self.assertEqual(len(list((self.output / "data").glob("*.parquet"))), 2)
            self.assertFalse(hub.state["complete"])
            self.assertEqual(ship(self.output, spec, hub, pool, 2), (3, 3))
            self.assertEqual(ship(self.output, spec, hub, pool, 2), (3, 3))
        self.assertTrue(hub.state["complete"])
        self.assertEqual(hub.head, 3)  # Two data commits, then the completion marker.
        self.assertFalse(list((self.output / "data").iterdir()))

    def test_verification_failure_preserves_local_file(self):
        hub = FakeHub()
        hub.corrupt = True
        with ThreadPoolExecutor(1) as pool:
            with self.assertRaisesRegex(ValueError, "checksum"):
                ship(self.output, metadata(12, 184, 12), hub, pool, 1)
        self.assertEqual(len(list((self.output / "data").glob("*.parquet"))), 1)
        self.assertFalse(hub.state["complete"])
