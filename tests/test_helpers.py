import unittest

from app_utils import normalize_candidates, normalize_url, same_host


class HelperTests(unittest.TestCase):
    def test_normalize_url_removes_fragment(self):
        got = normalize_url("https://example.com", "/a/b#section")
        self.assertEqual(got, "https://example.com/a/b")

    def test_normalize_url_skips_assets(self):
        got = normalize_url("https://example.com", "/logo.png")
        self.assertIsNone(got)

    def test_same_host(self):
        self.assertTrue(same_host("https://a.example.com/x", "https://a.example.com/y"))
        self.assertFalse(same_host("https://a.example.com/x", "https://b.example.com/y"))

    def test_normalize_candidates_keeps_unique_same_host_urls(self):
        got = normalize_candidates(
            "https://example.com",
            [
                "/users",
                "https://example.com/users",
                "https://other.example.com/users",
                "javascript:void(0)",
                " JAVASCRIPT:alert(1) ",
            ],
        )
        self.assertEqual(got, ["https://example.com/users"])


if __name__ == "__main__":
    unittest.main()
