"""X 只读采集：URL 构造、数据规整与 CLI 契约；不执行真实浏览器抓取。"""
import json
import tempfile
import unittest
from pathlib import Path

from sau_cli import build_parser
from uploader.x_uploader.fetch import (
    XUserTweetsFetch,
    XSearchFetch,
    build_search_url,
    build_user_tweets_url,
    clamp_tweet_limit,
    clean_metric,
    dedupe_tweets,
    extract_status,
    normalize_raw_tweet,
    normalize_search_tab,
    normalize_username,
)
from uploader.x_uploader.result import XError


def _make_account(root: Path, account: str = "creator") -> Path:
    account_file = root / "cookies" / f"x_{account}.json"
    account_file.parent.mkdir(parents=True, exist_ok=True)
    account_file.write_text("{}", encoding="utf-8")
    account_file.with_suffix(".identity.json").write_text(
        json.dumps({"handle": "@creator", "username": "creator"}),
        encoding="utf-8",
    )
    return account_file


class XFetchUrlTests(unittest.TestCase):
    def test_search_url_encodes_query_and_tab(self):
        url = build_search_url("比特币 OR 以太坊", "top")
        self.assertIn("https://x.com/search?q=", url)
        self.assertIn("&f=top", url)
        self.assertIn("src=typed_query", url)
        self.assertNotIn(" ", url)
        latest = build_search_url("AI news", "latest")
        self.assertIn("&f=live", latest)

    def test_search_tab_validation(self):
        self.assertEqual(normalize_search_tab(None), "top")
        self.assertEqual(normalize_search_tab("latest"), "latest")
        with self.assertRaises(XError) as error:
            normalize_search_tab("media")
        self.assertEqual(error.exception.code, "invalid_input")

    def test_user_tweets_url_and_username_normalization(self):
        self.assertEqual(
            build_user_tweets_url("@elonmusk"), "https://x.com/elonmusk"
        )
        self.assertEqual(
            build_user_tweets_url("elonmusk", include_replies=True),
            "https://x.com/elonmusk/with_replies",
        )
        self.assertEqual(normalize_username("  @creator "), "creator")
        with self.assertRaises(XError) as error:
            normalize_username("@bad handle")
        self.assertEqual(error.exception.code, "invalid_input")
        with self.assertRaises(XError) as error:
            normalize_username("x" * 21)
        self.assertEqual(error.exception.code, "invalid_input")

    def test_tweet_limit_clamping(self):
        self.assertEqual(clamp_tweet_limit(None), 20)
        self.assertEqual(clamp_tweet_limit(500), 100)
        self.assertEqual(clamp_tweet_limit(5), 5)
        with self.assertRaises(XError) as error:
            clamp_tweet_limit(0)
        self.assertEqual(error.exception.code, "invalid_input")


class XFetchNormalizeTests(unittest.TestCase):
    def test_clean_metric_extracts_display_scale(self):
        self.assertEqual(clean_metric("1.2K"), "1.2K")
        self.assertEqual(clean_metric("Liked 1,234 times"), "1234")
        self.assertEqual(clean_metric("3,456"), "3456")
        self.assertIsNone(clean_metric(""))
        self.assertIsNone(clean_metric(None))

    def test_extract_status_strips_author_and_handles_iweb(self):
        self.assertEqual(
            extract_status("https://x.com/alice/status/123?s=20"),
            ("alice", "123"),
        )
        self.assertEqual(
            extract_status("https://x.com/i/web/status/456"),
            (None, "456"),
        )
        self.assertEqual(extract_status("https://x.com/alice"), (None, None))

    def test_normalize_raw_tweet_builds_stable_fields(self):
        item = normalize_raw_tweet(
            {
                "url": "/alice/status/999?utm=1",
                "text": "  hello  ",
                "author": "",
                "author_name": "Alice",
                "posted_at": "2026-12-18T10:00:00.000Z",
                "images": [
                    "https://pbs.twimg.com/media/a.jpg",
                    "not-a-url",
                ],
                "video_url": "",
                "reply": "Reply 12",
                "retweet": "1.2K",
                "like": "3,456",
                "bookmark": "7",
                "views": "10K",
            },
            index=3,
        )
        self.assertEqual(item["url"], "https://x.com/alice/status/999")
        self.assertEqual(item["status_id"], "999")
        self.assertEqual(item["author"], "alice")
        self.assertEqual(item["author_handle"], "@alice")
        self.assertEqual(item["text"], "hello")
        self.assertEqual(item["images"], ["https://pbs.twimg.com/media/a.jpg"])
        self.assertEqual(item["reply_count"], "12")
        self.assertEqual(item["retweet_count"], "1.2K")
        self.assertEqual(item["like_count"], "3456")
        self.assertEqual(item["view_count"], "10K")
        self.assertEqual(item["index"], 3)

    def test_normalize_raw_tweet_skips_unusable_rows(self):
        self.assertIsNone(normalize_raw_tweet({"url": "https://x.com/alice"}))
        self.assertIsNone(
            normalize_raw_tweet(
                {"url": "https://x.com/alice/status/1", "text": " ", "images": []}
            )
        )
        self.assertIsNone(normalize_raw_tweet("not a dict"))
        item = normalize_raw_tweet(
            {
                "url": "https://x.com/i/web/status/2",
                "text": "hi",
                "author": "@bob",
            }
        )
        self.assertEqual(item["url"], "https://x.com/bob/status/2")
        self.assertEqual(item["author"], "bob")

    def test_dedupe_tweets_keeps_first(self):
        tweets = [
            {"url": "https://x.com/a/status/1", "text": "first"},
            {"url": "https://x.com/a/status/1", "text": "dup"},
            {"url": "https://x.com/a/status/2", "text": "second"},
        ]
        unique = dedupe_tweets(tweets)
        self.assertEqual([t["text"] for t in unique], ["first", "second"])


class XFetchValidationTests(unittest.TestCase):
    def test_search_validation_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            with self.assertRaises(XError) as error:
                XSearchFetch("creator", root / "missing.json", "crypto").validate_account()
            self.assertEqual(error.exception.code, "login_required")

            app = XSearchFetch("creator", account_file, "   ")
            with self.assertRaises(XError) as error:
                app.validate_account()
            self.assertEqual(error.exception.code, "invalid_input")

            app = XSearchFetch("creator", account_file, "crypto", tab="top")
            app.validate_account()
            self.assertEqual(app.identity.get("username"), "creator")

    def test_user_tweets_rejects_bad_username_at_construction(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            account_file = _make_account(root)
            with self.assertRaises(XError) as error:
                XUserTweetsFetch("creator", account_file, "")
            self.assertEqual(error.exception.code, "invalid_input")
            app = XUserTweetsFetch("creator", account_file, "@creator", count=999)
            self.assertEqual(app.count, 100)
            self.assertFalse(app.include_replies)


class XFetchCliParserTests(unittest.TestCase):
    def test_search_parser_defaults(self):
        parser = build_parser()
        args = parser.parse_args([
            "x", "search", "--account", "creator", "--query", "crypto OR bitcoin",
        ])
        self.assertEqual(args.action, "search")
        self.assertEqual(args.query, "crypto OR bitcoin")
        self.assertEqual(args.count, 20)
        self.assertEqual(args.tab, "top")

    def test_user_tweets_parser_options(self):
        parser = build_parser()
        args = parser.parse_args([
            "x", "user-tweets", "--account", "creator", "--username", "creator",
            "--count", "50", "--include-replies", "--headless", "--proxy",
            "http://127.0.0.1:7897",
        ])
        self.assertEqual(args.action, "user-tweets")
        self.assertEqual(args.username, "creator")
        self.assertEqual(args.count, 50)
        self.assertTrue(args.include_replies)
        self.assertTrue(args.headless)
        self.assertEqual(args.proxy, "http://127.0.0.1:7897")


if __name__ == "__main__":
    unittest.main()
