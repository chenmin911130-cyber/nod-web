import re
import unittest
from pathlib import Path

from server.settings import CONTACT_EMAIL
from server.site_pages import (
    CONTENT_DIR,
    privacy_page_html,
    render_markdown,
    support_page_html,
)

ROOT = Path(__file__).resolve().parents[1]
WEB_CONTENT = ROOT / "web" / "src" / "site" / "content.ts"


def _ts_template(name: str) -> str:
    source = WEB_CONTENT.read_text(encoding="utf-8")
    match = re.search(rf"export const {name} = `\n(.*?)\n`", source, re.S)
    if match is None:
        raise AssertionError(f"{name} template literal not found in {WEB_CONTENT}")
    return match.group(1)


PRIVACY = (CONTENT_DIR / "privacy.md").read_text(encoding="utf-8")
SUPPORT = (CONTENT_DIR / "support.md").read_text(encoding="utf-8")


class ContentSyncTests(unittest.TestCase):
    def test_web_and_server_privacy_copy_match(self):
        self.assertEqual(_ts_template("PRIVACY_POLICY"), PRIVACY.rstrip("\n"))

    def test_web_and_server_support_copy_match(self):
        self.assertEqual(_ts_template("SUPPORT"), SUPPORT.rstrip("\n"))


class PrivacyCopyTests(unittest.TestCase):
    def test_one_point_zero_claims_are_present_in_both_languages(self):
        for page in (PRIVACY, privacy_page_html()):
            self.assertIn("Transcription runs on the device by default", page)
            self.assertIn("AssemblyAI", page)
            self.assertIn("uses the microphone only after you tap Start", page)
            self.assertIn("not for health-related use", page)
            self.assertIn("no performance guarantees", page)
            self.assertIn("转写默认在本机完成", page)
            self.assertIn("不涉及健康相关用途", page)
            self.assertIn("正式上线文案以 Aria 审核后的隐私政策为准", page)

    def test_internal_review_banners_are_not_public(self):
        page = privacy_page_html()
        self.assertNotIn("DRAFT FOR ARIA", page)
        self.assertNotIn("NOT THE LIVE POLICY", page)
        self.assertNotIn("not legal advice", page)

    def test_old_web_only_claims_are_absent(self):
        for page in (PRIVACY, privacy_page_html()):
            self.assertNotIn("30 days", page)
            self.assertNotIn("Keep recording", page)
            self.assertNotIn("streamed to AssemblyAI", page)
            self.assertNotIn("free public testing", page)
            self.assertNotIn("DeepSeek", page)
            self.assertNotIn("OpenRouter", page)
            self.assertNotIn("Watch", page)
            self.assertNotIn("medical", page)


class SupportCopyTests(unittest.TestCase):
    def test_support_faq_is_bilingual_and_has_the_contact_email(self):
        page = support_page_html()
        self.assertIn("What can I do with Nodpilot?", page)
        self.assertIn("Nodpilot 能做什么？", page)
        self.assertIn(CONTACT_EMAIL, page)
        self.assertIn(f"mailto:{CONTACT_EMAIL}", page)
        self.assertIn('href="/privacy"', page)

    def test_support_does_not_mention_unshipped_or_unsupported_features(self):
        page = support_page_html()
        for forbidden in (
            "Watch",
            "Live Activity",
            "push notification",
            "medical",
            "30 days",
            "Keep recording",
            "DeepSeek",
            "OpenRouter",
            "Windows",
            "Zoom",
            "Teams",
            "accuracy",
        ):
            self.assertNotIn(forbidden, page)


class MarkdownRendererTests(unittest.TestCase):
    def test_renders_paragraphs_bold_headings_and_links(self):
        out = render_markdown("## Title\n\n**Bold.** Text [link](/privacy).\n")
        self.assertIn("<h2>Title</h2>", out)
        self.assertIn("<strong>Bold.</strong>", out)
        self.assertIn('<a href="/privacy">link</a>', out)


if __name__ == "__main__":
    unittest.main()
