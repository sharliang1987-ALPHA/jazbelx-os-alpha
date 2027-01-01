import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path

from guardian_snapshot_sequence_store import (
    FileGuardianSequenceProvider, GuardianSequenceStoreError,
)


def _allocate_many(path, count, queue):
    provider = FileGuardianSequenceProvider(path)
    queue.put([provider() for _ in range(count)])


class FileGuardianSequenceProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "sequence.json"
        os.chmod(self.temp.name, 0o700)
        self.provider = FileGuardianSequenceProvider(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_allocates_from_zero_and_increments(self):
        self.assertEqual([self.provider() for _ in range(4)], [0, 1, 2, 3])

    def test_sequence_survives_provider_recreation(self):
        self.assertEqual(self.provider(), 0)
        restarted = FileGuardianSequenceProvider(self.path)
        self.assertEqual(restarted(), 1)

    def test_parallel_processes_receive_unique_monotonic_values(self):
        ctx = multiprocessing.get_context("fork")
        queue = ctx.Queue()
        processes = [
            ctx.Process(target=_allocate_many, args=(str(self.path), 12, queue))
            for _ in range(4)
        ]
        for process in processes:
            process.start()
        batches = [queue.get(timeout=10) for _ in processes]
        for process in processes:
            process.join(timeout=10)
            self.assertEqual(process.exitcode, 0)
        values = [value for batch in batches for value in batch]
        self.assertEqual(sorted(values), list(range(48)))

    def test_corrupt_state_fails_closed(self):
        self.path.write_text("{broken")
        os.chmod(self.path, 0o600)
        with self.assertRaises(GuardianSequenceStoreError):
            self.provider()

    def test_state_file_with_unsafe_permissions_is_rejected(self):
        self.path.write_text('{"version":1,"last_sequence":4}')
        os.chmod(self.path, 0o644)
        with self.assertRaises(GuardianSequenceStoreError):
            self.provider()

    def test_state_symlink_is_rejected(self):
        target = Path(self.temp.name) / "target"
        target.write_text('{"version":1,"last_sequence":4}')
        os.chmod(target, 0o600)
        self.path.symlink_to(target)
        with self.assertRaises(GuardianSequenceStoreError):
            self.provider()

    def test_lock_symlink_is_rejected(self):
        target = Path(self.temp.name) / "lock-target"
        target.touch(mode=0o600)
        lock_path = self.path.with_name(self.path.name + ".lock")
        lock_path.symlink_to(target)
        with self.assertRaises(GuardianSequenceStoreError):
            self.provider()

    def test_state_directory_symlink_is_rejected(self):
        real_directory = Path(self.temp.name) / "real"
        real_directory.mkdir(mode=0o700)
        alias = Path(self.temp.name) / "alias"
        alias.symlink_to(real_directory, target_is_directory=True)
        provider = FileGuardianSequenceProvider(alias / "sequence.json")
        with self.assertRaises(GuardianSequenceStoreError):
            provider()

    def test_insecure_state_directory_is_rejected(self):
        os.chmod(self.temp.name, 0o777)
        with self.assertRaises(GuardianSequenceStoreError):
            self.provider()

    def test_state_is_committed_with_private_permissions(self):
        self.assertEqual(self.provider(), 0)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            self.path.read_text(),
            '{"last_sequence":0,"version":1}\n',
        )


if __name__ == "__main__":
    unittest.main()
