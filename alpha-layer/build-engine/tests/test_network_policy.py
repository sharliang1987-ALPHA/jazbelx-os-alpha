import socket
import unittest

from alpha_repository_acquisition.network_policy import (
    NetworkPolicyError,
    resolve_approved_destination,
    validate_redirect_chain,
)
from alpha_repository_acquisition.source import validate_source


ALLOWED = {"github.com", "gitlab.com"}


def dns_records(*addresses):
    return [
        (socket.AF_INET6 if ":" in address else socket.AF_INET,
         socket.SOCK_STREAM, 6, "", (address, 443, 0, 0) if ":" in address else (address, 443))
        for address in addresses
    ]


class NetworkPolicyTests(unittest.TestCase):
    def test_accepts_public_ipv4(self):
        result = resolve_approved_destination(
            "github.com", ALLOWED,
            resolver=lambda *args, **kwargs: dns_records("140.82.112.4"),
        )
        self.assertEqual(result.addresses, ("140.82.112.4",))
        self.assertEqual(result.port, 443)

    def test_accepts_public_ipv6(self):
        result = resolve_approved_destination(
            "github.com", ALLOWED,
            resolver=lambda *args, **kwargs: dns_records("2606:50c0:8000::153"),
        )
        self.assertEqual(result.addresses, ("2606:50c0:8000::153",))

    def test_rejects_private_loopback_and_link_local(self):
        for address in ("127.0.0.1", "10.0.0.1", "169.254.1.1", "::1", "fe80::1"):
            with self.subTest(address=address), self.assertRaises(NetworkPolicyError):
                resolve_approved_destination(
                    "github.com", ALLOWED,
                    resolver=lambda *args, **kwargs: dns_records(address),
                )

    def test_rejects_mixed_public_and_private_answers(self):
        with self.assertRaises(NetworkPolicyError):
            resolve_approved_destination(
                "github.com", ALLOWED,
                resolver=lambda *args, **kwargs: dns_records("140.82.112.4", "10.0.0.4"),
            )

    def test_rejects_unapproved_hostname_before_dns(self):
        def forbidden_resolver(*args, **kwargs):
            raise AssertionError("DNS must not be called for unapproved host")
        with self.assertRaises(NetworkPolicyError):
            resolve_approved_destination("attacker.example", ALLOWED, resolver=forbidden_resolver)

    def test_rejects_empty_dns_response(self):
        with self.assertRaises(NetworkPolicyError):
            resolve_approved_destination(
                "github.com", ALLOWED,
                resolver=lambda *args, **kwargs: [],
            )

    def test_allows_bounded_same_allowlist_redirect(self):
        initial = validate_source("https://github.com/a/repo", ALLOWED)
        result = validate_redirect_chain(
            initial, ("https://gitlab.com/b/repo",), ALLOWED
        )
        self.assertEqual(result.host, "gitlab.com")

    def test_rejects_redirect_to_unapproved_host(self):
        initial = validate_source("https://github.com/a/repo", ALLOWED)
        with self.assertRaises(NetworkPolicyError):
            validate_redirect_chain(
                initial, ("https://attacker.example/b/repo",), ALLOWED
            )

    def test_rejects_redirect_to_http(self):
        initial = validate_source("https://github.com/a/repo", ALLOWED)
        with self.assertRaises(NetworkPolicyError):
            validate_redirect_chain(
                initial, ("http://github.com/b/repo",), ALLOWED
            )

    def test_rejects_too_many_redirects(self):
        initial = validate_source("https://github.com/a/repo", ALLOWED)
        with self.assertRaises(NetworkPolicyError):
            validate_redirect_chain(
                initial,
                tuple("https://github.com/a/repo" for _ in range(4)),
                ALLOWED,
            )


if __name__ == "__main__":
    unittest.main()
