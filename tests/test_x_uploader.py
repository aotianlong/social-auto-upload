"""X 上传的文字规则、输入校验与 CLI 契约；不执行真实浏览器上传。"""
import json
import tempfile
import unittest
from pathlib import Path

from sau_cli import PLATFORMS, build_parser
from uploader.x_uploader.article import XArticleUpload
from uploader.x_uploader.constants import REPLY_SCOPES
from uploader.x_uploader.post import XPostUpload, XThreadUpload
from uploader.x_uploader.result import XError, new_result
from uploader.x_uploader.schedule import validate_x_schedule
from uploader.x_uploader.text import (
    normalize_quote_url,
    normalize_reply_target,
    parse_article_file,
    parse_thread_file,
    validate_alts,
    validate_post_images,
    validate_tweet_text,
    weighted_length,
)
from uploader.x_uploader.video import XVideoUpload


def _make_account(root: Path, account: str = "creator") -> Path:
    account_file = root / "cookies" / f"x_{account}.json"
    account_file.parent.mkdir(parents=True, exist_ok=True)
    account_file.write_text("{}", encoding="utf-8")
    identity_file = account_file.with_suffix(".identity.json")
    identity_file.write_text(
        json.dumps(
            {
                "handle": "@creator",
                "username": "creator",
                "display_name": "Creator",
            }
        ),
        encoding="utf-8",
    )
    return account_file


class XTextRuleTests(unittest.TestCase):
    def test_weighted_length_counts_ascii_cjk_url_and_emoji(self):
        self.assertEqual(weighted_length("hello"), 5)
        self.assertEqual(weighted_length("行情"), 4)
        self.assertEqual(weighted_length("看 https://example.com/a?b=1"), 2 + 1 + 23)
        self.assertEqual(weighted_length("🚀"), 2)
        self.assertEqual(weighted_length("a b"), 3)

    def test_text_limit_uses_weighted_length(self):
        self.assertEqual(validate_tweet_text("汉" * 140), 280)
        with self.assertRaises(XError) as error:
            validate_tweet_text("汉" * 141)
        self.assertEqual(error.exception.code, "text_too_long")
        with self.assertRaises(XError) as error:
            validate_tweet_text("a" * 281)
        self.assertEqual(error.exception.code, "text_too_long")

    def test_tweet_url_normalization_and_validation(self):
        self.assertEqual(
            normalize_reply_target("1234567890"),
            "https://x.com/i/web/status/1234567890",
        )
        self.assertEqual(
            normalize_reply_target("https://twitter.com/someone/status/42?s=20"),
            "https://x.com/i/web/status/42",
        )
        with self.assertRaises(XError) as error:
            normalize_reply_target("not-a-tweet")
        self.assertEqual(error.exception.code, "reply_target_not_found")
        with self.assertRaises(XError) as error:
            normalize_quote_url("https://example.com/status/1")
        self.assertEqual(error.exception.code, "quote_url_invalid")

    def test_thread_parsing_splits_posts_and_images(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "images").mkdir()
            image = root / "images" / "01.jpg"
            image.write_bytes(b"image")
            source = root / "thread.md"
            source.write_text(
                "第一条正文\n\n![配图](images/01.jpg)\n\n---\n\n第二条正文\n",
                encoding="utf-8",
            )
            posts = parse_thread_file(source)
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0].text, "第一条正文")
        self.assertEqual(posts[0].images, [image.resolve()])
        self.assertEqual(posts[0].alts, ["配图"])
        self.assertEqual(posts[1].text, "第二条正文")
        self.assertEqual(posts[1].images, [])

    def test_thread_parsing_rejects_empty_remote_and_too_many_images(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "thread.md"
            source.write_text("一\n\n---\n\n---\n\n二\n", encoding="utf-8")
            with self.assertRaises(XError) as error:
                parse_thread_file(source)
            self.assertEqual(error.exception.code, "empty_post")

            source.write_text("图 ![x](https://example.com/a.jpg)", encoding="utf-8")
            with self.assertRaises(XError) as error:
                parse_thread_file(source)
            self.assertEqual(error.exception.code, "image_invalid")

            image_lines = []
            for index in range(5):
                (root / f"{index}.jpg").write_bytes(b"image")
                image_lines.append(f"![图{index}]({index}.jpg)")
            source.write_text(" ".join(image_lines), encoding="utf-8")
            with self.assertRaises(XError) as error:
                parse_thread_file(source)
            self.assertEqual(error.exception.code, "media_limit")

            source.write_text("正文", encoding="utf-8")
            posts = parse_thread_file(source)
            self.assertEqual(len(posts), 1)

    def test_article_parser_strips_h1_and_rejects_unsupported_structures(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / "cover.jpg"
            image.write_bytes(b"image")
            source = root / "article.md"
            source.write_text("# 标题\n\n第一段 **重点**\n\n![说明](cover.jpg)\n", encoding="utf-8")
            content = parse_article_file(source, "标题")
            self.assertEqual(content.paragraphs, ["第一段 重点"])
            self.assertEqual(content.images, [image.resolve()])
            self.assertEqual(content.parts[-1], image.resolve())

            source.write_text("| a | b |\n| - | - |\n", encoding="utf-8")
            with self.assertRaises(XError) as error:
                parse_article_file(source, "标题")
            self.assertEqual(error.exception.code, "unsupported_content")

            source.write_text("段落 ![x](https://example.com/a.jpg)", encoding="utf-8")
            with self.assertRaises(XError) as error:
                parse_article_file(source, "标题")
            self.assertEqual(error.exception.code, "image_invalid")

    def test_schedule_validation_uses_beijing_window(self):
        from datetime import datetime, timedelta

        self.assertIsNone(validate_x_schedule(None))
        self.assertIsNone(validate_x_schedule(0))
        past = datetime.now() - timedelta(hours=1)
        with self.assertRaises(XError) as error:
            validate_x_schedule(past)
        self.assertEqual(error.exception.code, "schedule_invalid")
        future = datetime.now() + timedelta(days=1)
        self.assertEqual(validate_x_schedule(future), future)


class XValidationTests(unittest.TestCase):
    def test_post_validation_error_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            image = root / "one.jpg"
            image.write_bytes(b"image")
            other = root / "two.jpg"
            other.write_bytes(b"image")

            app = XPostUpload("creator", account_file, "正文", images=[str(image)])
            app.validate_upload_args()
            self.assertEqual(app.alts, [""])

            with self.assertRaises(XError) as error:
                XPostUpload(
                    "creator", account_file, "正文",
                    images=[str(image), str(other)], alts=["只有一个"],
                ).validate_upload_args()
            self.assertEqual(error.exception.code, "alt_mismatch")

            with self.assertRaises(XError) as error:
                XPostUpload("creator", account_file, "正文", images=["a.gif"]).validate_upload_args()
            self.assertEqual(error.exception.code, "image_invalid")

            images = []
            for index in range(5):
                path = root / f"img{index}.png"
                path.write_bytes(b"image")
                images.append(str(path))
            with self.assertRaises(XError) as error:
                XPostUpload("creator", account_file, "正文", images=images).validate_upload_args()
            self.assertEqual(error.exception.code, "media_limit")

            with self.assertRaises(XError) as error:
                XPostUpload(
                    "creator", account_file, "正文",
                    reply_to="123", quote_url="https://x.com/a/status/456",
                ).validate_upload_args()
            self.assertEqual(error.exception.code, "invalid_input")

            with self.assertRaises(XError) as error:
                XPostUpload("creator", account_file, "").validate_upload_args()
            self.assertEqual(error.exception.code, "text_required")

            with self.assertRaises(XError) as error:
                XPostUpload("creator", root / "missing.json", "正文").validate_upload_args()
            self.assertEqual(error.exception.code, "login_required")

    def test_thread_multi_post_schedule_is_rejected(self):
        from datetime import datetime, timedelta

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            source = root / "thread.md"
            source.write_text("第一条\n\n---\n\n第二条\n", encoding="utf-8")
            app = XThreadUpload(
                "creator", account_file, source,
                schedule=datetime.now() + timedelta(days=1),
            )
            with self.assertRaises(XError) as error:
                app.validate_upload_args()
            self.assertEqual(error.exception.code, "schedule_invalid")

    def test_video_validation_error_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            bad = root / "bad.mp4"
            bad.write_bytes(b"not a real video")
            app = XVideoUpload("creator", account_file, bad, "视频正文")
            with self.assertRaises(XError) as error:
                app.validate_upload_args()
            self.assertEqual(error.exception.code, "video_encode_failed")

            wrong_ext = root / "bad.avi"
            wrong_ext.write_bytes(b"video")
            with self.assertRaises(XError) as error:
                XVideoUpload("creator", account_file, wrong_ext, "视频正文").validate_upload_args()
            self.assertEqual(error.exception.code, "video_encode_failed")

            with self.assertRaises(XError) as error:
                XVideoUpload("creator", account_file, bad, "汉" * 141).validate_upload_args()
            self.assertEqual(error.exception.code, "text_too_long")

            with self.assertRaises(XError) as error:
                XVideoUpload("creator", account_file, root / "nope.mp4", "视频正文").validate_upload_args()
            self.assertEqual(error.exception.code, "invalid_input")

    def test_article_validation_requires_cover_format_and_account(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            source = root / "article.md"
            source.write_text("正文段落\n", encoding="utf-8")
            app = XArticleUpload("creator", account_file, "标题", source)
            app.validate_upload_args()
            with self.assertRaises(XError) as error:
                XArticleUpload(
                    "creator", account_file, "标题", source, cover=str(root / "missing.jpg"),
                ).validate_upload_args()
            self.assertEqual(error.exception.code, "image_invalid")
            with self.assertRaises(XError) as error:
                XArticleUpload("creator", account_file, "", source).validate_upload_args()
            self.assertEqual(error.exception.code, "invalid_input")

    def test_result_schema_contains_contract_fields(self):
        result = new_result("creator", "video")
        for key in (
            "platform", "content_type", "account", "handle", "status", "url",
            "urls", "post_ids", "article_id", "title", "text", "media",
            "scheduled_at", "published_at", "error", "screenshots",
        ):
            self.assertIn(key, result)
        self.assertEqual(result["platform"], "x")


class XCliParserTests(unittest.TestCase):
    def test_x_platform_registered(self):
        self.assertIn("x", PLATFORMS)
        parser = build_parser()
        args = parser.parse_args(["x", "login", "--account", "creator", "--expected-name", "@creator"])
        self.assertEqual(args.action, "login")
        self.assertEqual(args.expected_name, "@creator")
        self.assertFalse(args.headless)

    def test_upload_post_parser_collects_images_and_alts(self):
        parser = build_parser()
        args = parser.parse_args([
            "x", "upload-post", "--account", "creator", "--text", "正文",
            "--image", "one.jpg", "--image", "two.jpg",
            "--alt", "第一张", "--alt", "第二张",
            "--reply-scope", "verified", "--prepare-only",
        ])
        self.assertEqual(args.images, ["one.jpg", "two.jpg"])
        self.assertEqual(args.alts, ["第一张", "第二张"])
        self.assertEqual(args.reply_scope, "verified")
        self.assertTrue(args.prepare_only)
        self.assertFalse(args.headless)
        self.assertEqual(set(args.reply_scope for _ in [0]), {"verified"})
        self.assertEqual(REPLY_SCOPES, ("everyone", "following", "verified", "mentioned"))

    def test_upload_video_parser_and_headless_flags(self):
        parser = build_parser()
        args = parser.parse_args([
            "x", "upload-video", "--account", "creator", "--file", "demo.mp4",
            "--text", "视频正文", "--headless", "--schedule", "2026-12-20 10:30",
        ])
        self.assertEqual(args.file, "demo.mp4")
        self.assertTrue(args.headless)
        self.assertEqual(args.schedule.hour, 10)
        self.assertEqual(args.schedule.minute, 30)

        args = parser.parse_args([
            "x", "check", "--account", "creator", "--headed",
        ])
        self.assertFalse(args.headless)

    def test_thread_and_article_and_verify_require_existing_content(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            content = root / "thread.md"
            content.write_text("一条推文\n", encoding="utf-8")
            result = root / "result.json"
            result.write_text("{}", encoding="utf-8")
            parser = build_parser()
            args = parser.parse_args([
                "x", "upload-thread", "--account", "creator",
                "--content-file", str(content), "--prepare-only",
            ])
            self.assertEqual(args.action, "upload-thread")
            args = parser.parse_args([
                "x", "upload-article", "--account", "creator", "--title", "标题",
                "--content-file", str(content),
            ])
            self.assertEqual(args.action, "upload-article")
            args = parser.parse_args([
                "x", "verify", "--account", "creator", "--result", str(result),
            ])
            self.assertEqual(args.action, "verify")


if __name__ == "__main__":
    unittest.main()
