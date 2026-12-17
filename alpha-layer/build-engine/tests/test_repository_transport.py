"""Pruebas unitarias del coordinador; el fake no acredita TLS ni pinning."""
from __future__ import annotations

import io
import ipaddress
import tempfile
import unittest
from pathlib import Path

from alpha_repository_acquisition.network_policy import ApprovedDestination
from alpha_repository_acquisition.source import validate_source
from alpha_repository_acquisition.transport import (
    DownloadPolicy,
    DownloadRejected,
    RepositoryDownloader,
    TransportResponse,
    TransportUnavailable,
)


def public_resolver(host, port, type):
    return [(None, None, None, None, ("8.8.8.8", port))]


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, url, destination, *, connect_timeout, read_timeout):
        self.calls.append((url, destination, connect_timeout, read_timeout))
        return self.responses.pop(0)


class RepositoryDownloaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.allowed = frozenset({"github.com"})
        self.source = validate_source("https://github.com/example/project", self.allowed)

    def tearDown(self):
        self.temp.cleanup()

    def downloader(self, transport, policy=DownloadPolicy()):
        return RepositoryDownloader(
            allowed_hosts=self.allowed,
            staging_root=self.root,
            transport=transport,
            policy=policy,
            resolver=public_resolver,
        )

    def test_missing_backend_fails_closed(self):
        downloader = RepositoryDownloader(
            allowed_hosts=self.allowed, staging_root=self.root
        )
        with self.assertRaises(TransportUnavailable):
            downloader.download(self.source)

    def test_download_hashes_and_publishes_without_overwrite(self):
        payload = b"alpha repository archive"
        transport = FakeTransport([
            TransportResponse(200, io.BytesIO(payload), len(payload))
        ])
        receipt = self.downloader(transport).download(self.source)
        self.assertEqual(receipt.size, len(payload))
        self.assertEqual(receipt.path.read_bytes(), payload)
        self.assertEqual(receipt.sha256, __import__("hashlib").sha256(payload).hexdigest())
        self.assertEqual(len(transport.calls), 1)

    def test_rejects_truncated_content_length_and_cleans_staging(self):
        transport = FakeTransport([
            TransportResponse(200, io.BytesIO(b"short"), 99)
        ])
        with self.assertRaises(DownloadRejected):
            self.downloader(transport).download(self.source)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_rejects_stream_over_limit_and_cleans_staging(self):
        transport = FakeTransport([
            TransportResponse(200, io.BytesIO(b"123456"), 6)
        ])
        policy = DownloadPolicy(max_bytes=5)
        with self.assertRaises(DownloadRejected):
            self.downloader(transport, policy).download(self.source)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_rejects_forged_source_descriptor(self):
        from alpha_repository_acquisition.source import SourceDescriptor
        forged = SourceDescriptor(
            url=self.source.url,
            host="attacker.example",
            owner=self.source.owner,
            repository=self.source.repository,
            slug=self.source.slug,
        )
        transport = FakeTransport([])
        with self.assertRaises(DownloadRejected):
            self.downloader(transport).download(forged)
        self.assertEqual(transport.calls, [])


if __name__ == "__main__":
    unittest.main()
