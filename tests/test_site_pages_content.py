import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from server.site_pages import (
    CONTENT_DIR,
    PUBLIC_CONTACT_EMAIL,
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

PRIVACY_RENDERED = PRIVACY.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)
SUPPORT_RENDERED = SUPPORT.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)

ACCOUNT_LOG_SENTENCE_EN = (
    "Our servers also keep operation logs that carry your account ID. "
    "We use them only to make the app work and to troubleshoot problems, "
    "never for advertising or tracking."
)
ACCOUNT_LOG_SENTENCE_ZH = (
    "我们的服务器还会保留带有你账号 ID 的运行/操作日志，仅用于让应用正常运行和排查问题，绝不用于广告或跟踪。"
)


class ContentSyncTests(unittest.TestCase):
    def test_web_and_server_privacy_copy_match(self):
        self.assertEqual(_ts_template("PRIVACY_POLICY"), PRIVACY.rstrip("\n"))

    def test_web_and_server_support_copy_match(self):
        self.assertEqual(_ts_template("SUPPORT"), SUPPORT.rstrip("\n"))


class PrivacyCopyTests(unittest.TestCase):
    def test_one_point_zero_facts_are_present_in_both_languages(self):
        required = (
            "Last updated: 2026-12-06",
            "AssemblyAI",
            "DeepSeek",
            "Ollama",
            "ElevenLabs",
            "Clerk",
            "hello@nodpilot.com",
            "under 13",
            "stored on our servers",
            "30 days",
            "Delete account",
            "我们的服务器上",
            "删除账号",
            "13 岁",
            "本政策",
            "说明",
            "Limits",
            "uses the microphone only after you tap Start",
            "audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection",
            "whole session",
            "「听写」里没有语言选择",
            "「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写",
            "not saved to History",
            "输入要翻译的文字",
            "does not promise that audio or text is confined to the device",
            "不承诺音频或文字只保留在设备上",
        )
        for page in (PRIVACY_RENDERED, privacy_page_html()):
            for phrase in required:
                self.assertIn(phrase, page)

    def test_two_point_zero_facts_are_present_in_both_languages(self):
        required = (
            "Recordings stay on your iPhone and are never uploaded",
            "录音只保存在你的 iPhone 上，不会上传",
            "Apple Watch recordings go straight from your Apple Watch to your iPhone",
            "Apple Watch 上的录音通过 Apple 的手表连接直接传到你的 iPhone",
            "Our servers do not keep that transcript or the report",
            "我们的服务器不保存这些转写文字和报告",
            "cross-border transfer",
            "跨境传输",
        )
        for page in (PRIVACY_RENDERED, privacy_page_html()):
            for phrase in required:
                self.assertIn(phrase, page)

    def test_contact_email_is_the_fixed_public_literal(self):
        self.assertEqual(PUBLIC_CONTACT_EMAIL, "hello@nodpilot.com")
        for page in (PRIVACY_RENDERED, privacy_page_html()):
            self.assertIn("mailto:hello@nodpilot.com", page)
        with mock.patch("server.settings.CONTACT_EMAIL", "someone@else.test"):
            html = privacy_page_html()
        self.assertIn("mailto:hello@nodpilot.com", html)
        self.assertNotIn("someone@else.test", html)

    def test_review_and_unsupported_material_is_absent(self):
        for page in (PRIVACY_RENDERED, privacy_page_html()):
            lowered = page.lower()
            for forbidden in (
                "draft",
                "aria",
                "本草案",
                "(draft)",
                "openrouter",
                "live activity",
                "keep recording",
                "medical",
                "free public testing",
                "stays on the device only",
                "mixed chinese and english",
                "listen (dictation)",
                "listen（听写）",
                "listen 里没有语言选择",
                "delete stored history from account",
                "账户页删除已存储的历史",
                "transcription runs on the device by default",
                "转写默认在本机完成",
                "switches to cloud transcription automatically",
                "会自动改用云端转写",
                "health",
                "健康",
                "performance guarantees",
            ):
                self.assertNotIn(forbidden, lowered)


class AccountLogCopyTests(unittest.TestCase):
    def test_account_log_sentence_is_in_the_privacy_md_and_rendered_html(self):
        sources = (PRIVACY, PRIVACY_RENDERED, privacy_page_html(), _ts_template("PRIVACY_POLICY"))
        for page in sources:
            self.assertIn(ACCOUNT_LOG_SENTENCE_EN, page)
            self.assertIn(ACCOUNT_LOG_SENTENCE_ZH, page)

    def test_account_log_sentence_states_no_retention_period(self):
        for sentence in (ACCOUNT_LOG_SENTENCE_EN, ACCOUNT_LOG_SENTENCE_ZH):
            self.assertNotRegex(sentence, r"\d")
            self.assertNotRegex(sentence.lower(), r"days?|天")

    def test_support_page_does_not_mention_logs(self):
        for page in (SUPPORT_RENDERED, support_page_html(), _ts_template("SUPPORT")):
            lowered = page.lower()
            self.assertNotIn("logs", lowered)
            self.assertNotIn("日志", page)


class SupportCopyTests(unittest.TestCase):
    def test_support_faq_is_bilingual_and_has_the_contact_email(self):
        for page in (SUPPORT_RENDERED, support_page_html()):
            self.assertIn("What can I do with Nodpilot?", page)
            self.assertIn("Nodpilot 能做什么？", page)
            self.assertIn("How do I delete my account and data?", page)
            self.assertIn("如何删除账号和数据", page)
            self.assertIn("stored on our servers for History", page)
            self.assertIn(
                "登录后，你的笔记和保存的场次会保存在我们的服务器上，用于历史记录", page
            )
            self.assertIn("not saved to History", page)
            self.assertIn("hello@nodpilot.com", page)
            self.assertIn("mailto:hello@nodpilot.com", page)
        self.assertIn('href="/privacy"', support_page_html())

    def test_support_does_not_mention_unshipped_or_untrue_features(self):
        for page in (SUPPORT_RENDERED, support_page_html()):
            lowered = page.lower()
            for forbidden in (
                "watch",
                "live activity",
                "push notification",
                "medical",
                "health-related",
                "健康相关",
                "is nodpilot for health-related use",
                "health",
                "健康",
                "performance guarantees",
                "keep recording",
                "openrouter",
                "windows",
                "zoom",
                "teams",
                "accuracy",
                "draft",
            ):
                self.assertNotIn(forbidden, lowered)


VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)


class _LangSpanParser(HTMLParser):
    """Collect ``<html>`` attributes and the inner markup of ``lang=zh-Hans`` elements."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_attrs: list[dict[str, str]] = []
        self.zh_spans: list[str] = []
        self._depth = 0
        self._buffer: list[str] = []

    @staticmethod
    def _opening(tag: str, attrs: list[tuple[str, str | None]]) -> str:
        rendered = "".join(f' {name}="{value}"' for name, value in attrs if value is not None)
        return f"<{tag}{rendered}>"

    def handle_starttag(self, tag, attrs):
        if tag == "html":
            self.html_attrs.append(dict(attrs))
        if self._depth:
            self._buffer.append(self._opening(tag, attrs))
            if tag not in VOID_TAGS:
                self._depth += 1
        elif dict(attrs).get("lang") == "zh-Hans":
            if tag in VOID_TAGS:
                self.zh_spans.append("")
            else:
                self._buffer = []
                self._depth = 1

    def handle_startendtag(self, tag, attrs):
        if self._depth:
            self._buffer.append(self._opening(tag, attrs))
        elif dict(attrs).get("lang") == "zh-Hans":
            self.zh_spans.append("")

    def handle_endtag(self, tag):
        if not self._depth:
            return
        self._depth -= 1
        if self._depth:
            self._buffer.append(f"</{tag}>")
        else:
            self.zh_spans.append("".join(self._buffer))
            self._buffer = []

    def handle_data(self, data):
        if self._depth:
            self._buffer.append(data)


def parse_lang_spans(page: str) -> _LangSpanParser:
    parser = _LangSpanParser()
    parser.feed(page)
    parser.close()
    return parser


class BilingualLangAttributeTests(unittest.TestCase):
    def _assert_chinese_half_is_marked(
        self, page: str, *, zh_text: str, english_heading: str, english_text: str
    ) -> None:
        self.assertEqual(page.count("<html"), 1)
        parser = parse_lang_spans(page)
        self.assertEqual(len(parser.html_attrs), 1)
        self.assertEqual(parser.html_attrs[0].get("lang"), "en")
        self.assertTrue(parser.zh_spans, "no lang=zh-Hans element found")
        zh_markup = "\n".join(parser.zh_spans)
        self.assertIn("<h2>中文</h2>", zh_markup)
        self.assertIn(zh_text, zh_markup)
        self.assertNotIn(english_heading, zh_markup)
        self.assertNotIn(english_text, zh_markup)

    def test_privacy_marks_only_the_chinese_half(self):
        self._assert_chinese_half_is_marked(
            privacy_page_html(),
            zh_text="「听写」里没有语言选择",
            english_heading="<h2>English</h2>",
            english_text="Listen has no language picker",
        )

    def test_support_marks_only_the_chinese_half(self):
        self._assert_chinese_half_is_marked(
            support_page_html(),
            zh_text="Nodpilot 能做什么？",
            english_heading="<h2>English</h2>",
            english_text="What can I do with Nodpilot?",
        )


class MarkdownRendererTests(unittest.TestCase):
    def test_renders_paragraphs_bold_headings_and_links(self):
        out = render_markdown("## Title\n\n**Bold.** Text [link](/privacy).\n")
        self.assertIn("<h2>Title</h2>", out)
        self.assertIn("<strong>Bold.</strong>", out)
        self.assertIn('<a href="/privacy">link</a>', out)

    def test_renders_bullet_lists_used_by_the_privacy_page(self):
        out = render_markdown("- one\n- two\n")
        self.assertIn("<ul><li>one</li><li>two</li></ul>", out)


if __name__ == "__main__":
    unittest.main()
