import re
import unittest
from pathlib import Path
from server.site_pages import CONTENT_DIR, PUBLIC_CONTACT_EMAIL, privacy_page_html, support_page_html

ROOT = Path(__file__).resolve().parents[1]
WEB_CONTENT = ROOT / "web" / "src" / "site" / "content.ts"

def _ts_template(name: str) -> str:
    source = WEB_CONTENT.read_text(encoding="utf-8")
    bt = chr(96)
    match = re.search(rf"export const {name} = {bt}\n(.*?)\n{bt}", source, re.S)
    if match is None:
        raise AssertionError(f"{name} template literal not found in {WEB_CONTENT}")
    return match.group(1)

PRIVACY = (CONTENT_DIR / "privacy.md").read_text(encoding="utf-8")
SUPPORT = (CONTENT_DIR / "support.md").read_text(encoding="utf-8")
PRIVACY_RENDERED = PRIVACY.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)
SUPPORT_RENDERED = SUPPORT.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)

ACCOUNT_LOG_SENTENCE_EN = "Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking."
REQUIRED_AI_PROVIDER = "Ollama API"
LEAKED_INTERNAL_TERMS = ("deepseek", "assemblyai", "elevenlabs", "parallel", "api.deepseek.com", "clerk", "resend", "cloudflare", "openrouter", "10 minutes", "draft", "aria", "medical", "health", "performance guarantees")

class ContentSyncTests(unittest.TestCase):
    def test_web_and_server_privacy_copy_match(self):
        self.assertEqual(_ts_template("PRIVACY_POLICY"), PRIVACY.rstrip("\n"))

    def test_web_and_server_support_copy_match(self):
        self.assertEqual(_ts_template("SUPPORT"), SUPPORT.rstrip("\n"))

class EnglishOnlySitePagesTests(unittest.TestCase):
    def test_no_chinese_or_lang_switcher_in_privacy_and_support(self):
        for html in (privacy_page_html(), support_page_html()):
            self.assertNotIn("中文", html)
            self.assertNotIn('href="/zh"', html)
            self.assertNotIn("zh-Hans", html)
            self.assertNotIn("section-zh", html)

    def test_no_internal_stack_leaks(self):
        for doc in (PRIVACY_RENDERED.lower(), SUPPORT_RENDERED.lower()):
            for term in LEAKED_INTERNAL_TERMS:
                self.assertNotIn(term, doc)

class PrivacyCopyTests(unittest.TestCase):
    def test_privacy_discloses_required_ai_provider_and_controls(self):
        self.assertIn(REQUIRED_AI_PROVIDER, PRIVACY_RENDERED)
        self.assertIn("contractually required to provide the same or equal protection", PRIVACY_RENDERED)
        self.assertIn("none of these providers uses your data for advertising", PRIVACY_RENDERED)
        self.assertIn("Only after you give explicit permission in the app", PRIVACY_RENDERED)
        self.assertIn("Account → Privacy", PRIVACY_RENDERED)
        self.assertIn(ACCOUNT_LOG_SENTENCE_EN, PRIVACY_RENDERED)
        self.assertIn(ACCOUNT_LOG_SENTENCE_EN, privacy_page_html())

class SupportCopyTests(unittest.TestCase):
    def test_support_is_nodpilot_2_3_english_only(self):
        html = support_page_html()
        self.assertIn(PUBLIC_CONTACT_EMAIL, html)
        self.assertIn('href="/privacy"', html)
        self.assertIn("Reply ideas", SUPPORT_RENDERED)
        self.assertIn("Apple Watch", SUPPORT_RENDERED)
        self.assertIn("iOS 26", SUPPORT_RENDERED)
        self.assertNotIn("bilingual", SUPPORT_RENDERED.lower())
        self.assertNotIn("translation", SUPPORT_RENDERED.lower())
        self.assertNotIn("120 free minutes", SUPPORT_RENDERED.lower())
        self.assertNotIn(REQUIRED_AI_PROVIDER, SUPPORT_RENDERED)

if __name__ == "__main__":
    unittest.main()
