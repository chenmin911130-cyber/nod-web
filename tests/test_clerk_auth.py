import base64
import os
import unittest
from unittest import mock

from fastapi import HTTPException

from server.clerk_auth import (
    _azp_allowed,
    _frontend_api,
    _issuer_allowed,
    clerk_browser_hosts,
    clerk_js_filename_allowed,
    clerk_js_source_url,
    load_clerk_browser_js,
    load_clerk_js_asset,
    reset_clerk_js_cache,
)


def _live_key(host: str) -> str:
    payload = base64.b64encode(f"{host}$".encode("ascii")).decode("ascii").rstrip("=")
    return f"pk_live_{payload}"


class ClerkCustomDomainTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("CLERK_PUBLISHABLE_KEY", None)

    def test_frontend_api_from_live_key(self):
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")
        self.assertEqual(_frontend_api(), "clerk.nodpilot.com")

    def test_browser_hosts_include_satellite(self):
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")
        hosts = clerk_browser_hosts()
        self.assertIn("clerk.nodpilot.com", hosts)
        self.assertIn("accounts.nodpilot.com", hosts)

    def test_issuer_allows_custom_frontend_api(self):
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")
        self.assertTrue(_issuer_allowed("https://clerk.nodpilot.com"))
        self.assertFalse(_issuer_allowed("https://evil.example"))

    def test_clerk_js_url_stays_on_frontend_api(self):
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")
        self.assertEqual(
            clerk_js_source_url(),
            "https://clerk.nodpilot.com/npm/@clerk/clerk-js@5/dist/clerk.browser.js",
        )
        self.assertEqual(
            clerk_js_source_url("ui-common_clerk.browser_0cc2cc_5.127.2.js"),
            "https://clerk.nodpilot.com/npm/@clerk/clerk-js@5/dist/ui-common_clerk.browser_0cc2cc_5.127.2.js",
        )
        self.assertEqual(
            clerk_js_source_url("subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js"),
            "https://clerk.nodpilot.com/npm/@clerk/clerk-js@5/dist/subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js",
        )
        self.assertEqual(clerk_js_source_url("../clerk.browser.js"), "")
        self.assertEqual(clerk_js_source_url("clerk.browser.js.map"), "")

    def test_clerk_js_filename_allowlist(self):
        self.assertTrue(clerk_js_filename_allowed("clerk.browser.js"))
        self.assertTrue(clerk_js_filename_allowed("framework_clerk.browser_0cc2cc_5.127.2.js"))
        self.assertTrue(clerk_js_filename_allowed("ui-common_clerk.browser_0cc2cc_5.127.2.js"))
        self.assertTrue(clerk_js_filename_allowed("revoke-api-key-modal_clerk.browser_7f6f7c_5.128.3.js"))
        self.assertTrue(clerk_js_filename_allowed("6965_clerk.browser_7f6f7c_5.128.3.js"))
        self.assertFalse(clerk_js_filename_allowed("../clerk.browser.js"))
        self.assertFalse(clerk_js_filename_allowed("evil.js"))
        self.assertFalse(clerk_js_filename_allowed("framework_clerk.browser_0cc2cc_5.127.2.js/../x"))

    def test_clerk_js_filename_allows_camelcase_chunks(self):
        # Live clerk.browser.js 5.128.3 webpack map (i.u) uses these prefixes.
        prefixes = (
            "planDetails",
            "cookieSuffix",
            "taskResetPassword",
            "pricingTable",
            "keylessPrompt",
            "apiKeys",
            "subscriptionDetails",
            "enableOrganizationsPrompt",
            "taskChooseOrganization",
            "oauthConsent",
            "sessionTasks",
            "taskSetupMFA",
        )
        for prefix in prefixes:
            name = f"{prefix}_clerk.browser_7f6f7c_5.128.3.js"
            self.assertTrue(clerk_js_filename_allowed(name), name)

    def test_clerk_js_filename_rejects_illegal_names(self):
        rejected = (
            "",
            "../clerk.browser.js",
            "..\\clerk.browser.js",
            "..%2fclerk.browser.js",
            "%2e%2e%2fclerk.browser.js",
            "foo/bar_clerk.browser_0cc2cc_5.127.2.js",
            "foo\\bar_clerk.browser_0cc2cc_5.127.2.js",
            "framework_clerk.browser_0cc2cc_5.127.2.js/../x",
            "evil.js",
            "clerk.browser.js.map",
            "subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js.map",
            "framework_clerk.browser_0cc2cc_5.127.2.css",
            "framework_clerk.browser_0cc2cc_5.127.2.mjs",
            "framework_clerk.browser_0cc2cc_5.127.2.js.exe",
            "subscriptionDetails_clerk.browser_7F6F7C_5.128.3.js",
            " subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js",
            "subscriptionDetails_clerk.browser_7f6f7c_5.128.3.JS",
        )
        for name in rejected:
            self.assertFalse(clerk_js_filename_allowed(name), name)


class ClerkJsProxyTests(unittest.TestCase):
    def setUp(self):
        reset_clerk_js_cache()
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")

    def tearDown(self):
        reset_clerk_js_cache()
        os.environ.pop("CLERK_PUBLISHABLE_KEY", None)

    def test_rejects_html_challenge(self):
        fake = mock.Mock(status_code=200, content=b"<!doctype html><html>challenge</html>", headers={"content-type": "text/html"})
        with mock.patch("server.clerk_auth.httpx.get", return_value=fake):
            with self.assertRaises(HTTPException) as raised:
                load_clerk_browser_js()
        self.assertEqual(raised.exception.status_code, 502)

    def test_rejects_unknown_clerk_js_file(self):
        with self.assertRaises(HTTPException) as raised:
            load_clerk_js_asset("not-clerk.js")
        self.assertEqual(raised.exception.status_code, 404)

    def test_rejects_map_and_traversal_before_fetch(self):
        with mock.patch("server.clerk_auth.httpx.get") as get:
            for name in (
                "clerk.browser.js.map",
                "../clerk.browser.js",
                "%2e%2e%2fclerk.browser.js",
                "foo\\bar_clerk.browser_7f6f7c_5.128.3.js",
            ):
                with self.assertRaises(HTTPException) as raised:
                    load_clerk_js_asset(name)
                self.assertEqual(raised.exception.status_code, 404, name)
        get.assert_not_called()

    def test_loads_camelcase_clerk_js_chunk(self):
        name = "subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js"
        body = b"!" + (b"chunk" * 20)
        fake = mock.Mock(status_code=200, content=body, headers={"content-type": "application/javascript"})
        with mock.patch("server.clerk_auth.httpx.get", return_value=fake) as get:
            got, media = load_clerk_js_asset(name)
        self.assertEqual(got, body)
        self.assertEqual(media, "application/javascript")
        self.assertEqual(get.call_count, 1)
        self.assertIn(name, get.call_args.args[0])

    def test_caches_javascript(self):
        body = b"!" + (b"clerk" * 3000)
        fake = mock.Mock(status_code=200, content=body, headers={"content-type": "application/javascript"})
        with mock.patch("server.clerk_auth.httpx.get", return_value=fake) as get:
            first, media = load_clerk_browser_js()
            second, _ = load_clerk_browser_js()
        self.assertEqual(first, body)
        self.assertEqual(second, body)
        self.assertEqual(media, "application/javascript")
        self.assertEqual(get.call_count, 1)

    def test_http_serves_camelcase_chunk(self):
        from starlette.testclient import TestClient

        from server.app import app

        name = "subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js"
        body = b"!" + (b"chunk" * 20)
        fake = mock.Mock(status_code=200, content=body, headers={"content-type": "application/javascript"})
        with mock.patch("server.clerk_auth.httpx.get", return_value=fake):
            res = TestClient(app).get(f"/clerk-js/{name}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, body)

    def test_http_rejects_map_and_encoded_traversal(self):
        from starlette.testclient import TestClient

        from server.app import app

        client = TestClient(app)
        map_res = client.get("/clerk-js/subscriptionDetails_clerk.browser_7f6f7c_5.128.3.js.map")
        self.assertEqual(map_res.status_code, 404)
        self.assertEqual(map_res.json(), {"detail": "Not found"})
        for path in (
            "/clerk-js/clerk.browser.js.map",
            "/clerk-js/..%2fclerk.browser.js",
            "/clerk-js/%2e%2e%2fclerk.browser.js",
        ):
            res = client.get(path)
            self.assertEqual(res.status_code, 404, path)


class ClerkAzpTests(unittest.TestCase):
    def setUp(self):
        os.environ["CLERK_PUBLISHABLE_KEY"] = _live_key("clerk.nodpilot.com")

    def tearDown(self):
        os.environ.pop("CLERK_PUBLISHABLE_KEY", None)

    def test_allows_nod_origins_and_capacitor(self):
        with mock.patch("server.clerk_auth.PUBLIC_URL", "https://nodpilot.com"):
            issuer = "https://clerk.nodpilot.com"
            self.assertTrue(_azp_allowed("https://nodpilot.com", issuer))
            self.assertTrue(_azp_allowed("https://www.nodpilot.com", issuer))
            self.assertTrue(_azp_allowed("https://clerk.nodpilot.com", issuer))
            self.assertTrue(_azp_allowed("https://accounts.nodpilot.com", issuer))
            self.assertTrue(_azp_allowed("capacitor://localhost", issuer))
            self.assertTrue(_azp_allowed("ionic://localhost", issuer))
            self.assertTrue(_azp_allowed("https://localhost", issuer))
            self.assertTrue(_azp_allowed("http://127.0.0.1:5174", issuer))
            self.assertTrue(_azp_allowed("", issuer))

    def test_rejects_request_origin_and_railway(self):
        with mock.patch("server.clerk_auth.PUBLIC_URL", "https://nodpilot.com"):
            issuer = "https://clerk.nodpilot.com"
            self.assertFalse(_azp_allowed("https://evil.example", issuer))
            self.assertFalse(_azp_allowed("https://nod-web-production.up.railway.app", issuer))
            self.assertFalse(_azp_allowed("https://foo.clerk.accounts.dev", issuer))


class ClerkProxyGoneTests(unittest.TestCase):
    def test_fapi_proxy_path_is_not_mounted(self):
        from starlette.testclient import TestClient

        from server.app import app
        from server.commerce import router

        paths = [getattr(route, "path", "") for route in router.routes]
        self.assertFalse(any(path.startswith("/__clerk") for path in paths))
        res = TestClient(app).get("/__clerk/v1/environment")
        self.assertEqual(res.status_code, 404)
