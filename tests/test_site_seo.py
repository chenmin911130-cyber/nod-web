import unittest
from fastapi.testclient import TestClient
from server.site_seo import inject_site_seo, site_canonical_url, site_shell_path

SHELL = """<!doctype html>
<html lang="en">
  <head>
    <link rel="canonical" href="https://nodpilot.com/" />
    <meta property="og:url" content="https://nodpilot.com/" />
  </head>
</html>
"""

class SiteSeoHelpersTests(unittest.TestCase):
    def test_site_shell_path_normalizes_paths(self):
        self.assertEqual(site_shell_path(""), "/")
        self.assertEqual(site_shell_path("privacy"), "/privacy")
        self.assertEqual(site_shell_path("support/"), "/support")

    def test_site_canonical_url_matches_site_origin_rules(self):
        base = "https://nodpilot.com"
        self.assertEqual(site_canonical_url(base, "/"), "https://nodpilot.com/")
        self.assertEqual(site_canonical_url(base, "privacy"), "https://nodpilot.com/privacy")

    def test_inject_site_seo_sets_english_canonical_without_hreflang(self):
        out = inject_site_seo(SHELL, "https://nodpilot.com", "/")
        self.assertIn('<link rel="canonical" href="https://nodpilot.com/" />', out)
        self.assertIn('<meta property="og:url" content="https://nodpilot.com/" />', out)
        self.assertIn('<html lang="en"', out)
        self.assertNotIn("hreflang", out)
        self.assertNotIn("zh-Hans", out)

    def test_inject_site_seo_sets_legal_page_canonical(self):
        out = inject_site_seo(SHELL, "https://nodpilot.com", "privacy")
        self.assertIn('<link rel="canonical" href="https://nodpilot.com/privacy" />', out)
        self.assertIn('<meta property="og:url" content="https://nodpilot.com/privacy" />', out)

    def test_inject_site_seo_sets_support_page_canonical(self):
        out = inject_site_seo(SHELL, "https://nodpilot.com", "support")
        self.assertIn('<link rel="canonical" href="https://nodpilot.com/support" />', out)
        self.assertIn('<meta property="og:url" content="https://nodpilot.com/support" />', out)

class SiteSeoHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server.app import app
        cls.client = TestClient(app)

    def test_sitemap_is_english_only(self):
        res = self.client.get("/sitemap.xml")
        self.assertEqual(res.status_code, 200)
        self.assertIn("<loc>http", res.text)
        self.assertNotIn("/zh<", res.text)
        self.assertIn("/privacy<", res.text)
        self.assertIn("/support<", res.text)

    def test_zh_urls_redirect_to_english(self):
        for src, dst in [
            ("/zh", "/"),
            ("/zh/anything", "/"),
            ("/zh/privacy", "/privacy"),
            ("/zh/support", "/support"),
            ("/zh/terms", "/terms"),
            ("/zh/consent", "/consent"),
        ]:
            res = self.client.get(src, follow_redirects=False)
            self.assertEqual(res.status_code, 301, f"{src} should 301")
            self.assertEqual(res.headers.get("location"), dst, f"{src} -> {dst}")

    def test_zh_trailing_slash_redirects_to_root(self):
        r1 = self.client.get("/zh/", follow_redirects=False)
        self.assertIn(r1.status_code, (301, 307, 308))
        loc = r1.headers.get("location")
        if loc == "/zh":
            r2 = self.client.get(loc, follow_redirects=False)
            self.assertEqual(r2.status_code, 301)
            self.assertEqual(r2.headers.get("location"), "/")
        else:
            self.assertEqual(loc, "/")

if __name__ == "__main__":
    unittest.main()
