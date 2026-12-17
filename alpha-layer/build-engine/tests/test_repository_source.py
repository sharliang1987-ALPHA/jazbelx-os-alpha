import unittest

from alpha_repository_acquisition import (
    SourceValidationError,
    validate_source,
)


ALLOWED = {"github.com", "gitlab.com"}


class ValidateSourceTests(unittest.TestCase):
    def test_normalizes_https_repository(self):
        result = validate_source("https://github.com/Alpha/Project", ALLOWED)
        self.assertEqual(result.url, "https://github.com/Alpha/Project.git")
        self.assertEqual(result.host, "github.com")
        self.assertEqual(result.owner, "Alpha")
        self.assertEqual(result.repository, "Project")

    def test_accepts_git_suffix(self):
        result = validate_source("github.com/Alpha/Project.git", ALLOWED)
        self.assertEqual(result.url, "https://github.com/Alpha/Project.git")

    def test_accepts_known_web_path_suffix(self):
        result = validate_source(
            "https://github.com/Alpha/Project/tree/main", ALLOWED
        )
        self.assertEqual(result.repository, "Project")

    def test_rejects_non_https(self):
        for value in (
            "http://github.com/Alpha/Project",
            "ssh://git@github.com/Alpha/Project",
            "git@github.com:Alpha/Project",
        ):
            with self.subTest(value=value), self.assertRaises(SourceValidationError):
                validate_source(value, ALLOWED)

    def test_rejects_embedded_credentials(self):
        with self.assertRaises(SourceValidationError):
            validate_source("https://user:secret@github.com/Alpha/Project", ALLOWED)

    def test_rejects_query_and_fragment(self):
        for suffix in ("?token=secret", "#readme"):
            with self.subTest(suffix=suffix), self.assertRaises(SourceValidationError):
                validate_source("https://github.com/Alpha/Project" + suffix, ALLOWED)

    def test_rejects_nonstandard_port(self):
        with self.assertRaises(SourceValidationError):
            validate_source("https://github.com:8443/Alpha/Project", ALLOWED)

    def test_rejects_ip_literal(self):
        with self.assertRaises(SourceValidationError):
            validate_source("https://127.0.0.1/Alpha/Project", {"127.0.0.1"})

    def test_rejects_unapproved_host(self):
        with self.assertRaises(SourceValidationError):
            validate_source("https://attacker.example/Alpha/Project", ALLOWED)

    def test_rejects_invalid_repository_paths(self):
        for value in (
            "https://github.com/Alpha",
            "https://github.com/Alpha/Project/../../etc",
            "https://github.com/Alpha/Project/download/archive",
        ):
            with self.subTest(value=value), self.assertRaises(SourceValidationError):
                validate_source(value, ALLOWED)

    def test_rejects_control_and_non_ascii_characters(self):
        for value in (
            "https://github.com/Alpha/Project\n",
            "https://github.com/Alpha/Project\r",
            "https://github.com/Alpha/Project\t",
            "\nhttps://github.com/Alpha/Project",
            "https://github.com/Álpha/Project",
        ):
            with self.subTest(value=value), self.assertRaises(SourceValidationError):
                validate_source(value, ALLOWED)


if __name__ == "__main__":
    unittest.main()
