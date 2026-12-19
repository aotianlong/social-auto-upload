"""X（Twitter）只读内容采集：搜索结果与用户时间线。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from uploader.x_uploader.compose import ensure_x_session
from uploader.x_uploader.constants import X_ORIGIN
from uploader.x_uploader.result import (
    XError,
    fail_result,
    new_result,
    new_result_file,
    write_result,
)
from uploader.x_uploader.session import (
    is_x_login_url,
    load_x_identity,
    run_x_browser_task,
)

SEARCH_TABS = {"top": "top", "latest": "live"}
DEFAULT_TWEET_LIMIT = 20
MAX_TWEET_LIMIT = 100
_SCROLL_WAIT_MS = 1500
_STAGNANT_ROUNDS = 3

STATUS_PATH_PATTERN = re.compile(
    r"/([A-Za-z0-9_]{1,20}|i/web)/status/(\d+)"
)
HANDLE_PATTERN = re.compile(r"^[A-Za-z0-9_]{1,20}$")
METRIC_PATTERN = re.compile(r"([\d.,]+[KMB]?)", re.IGNORECASE)
ACCOUNT_MISSING_PATTERN = re.compile(
    r"(This account doesn.t exist|Account suspended|这些帖子目前不可用|"
    r"该账号不存在|此账户不存在)",
    re.IGNORECASE,
)

_EXTRACT_TWEETS_JS = r"""
() => {
    const metric = (raw) => {
        if (!raw) return '';
        const m = String(raw).replace(/,/g, '').match(/([\d.]+[KMB]?)/i);
        return m ? m[1] : '';
    };
    const stat = (article, testid) => {
        const el = article.querySelector(`[data-testid="${testid}"]`);
        if (!el) return '';
        return metric(el.getAttribute('aria-label') || el.innerText || '');
    };
    const out = [];
    for (const article of document.querySelectorAll('article[data-testid="tweet"]')) {
        try {
            const timeEl = article.querySelector('time');
            const timeLink = timeEl ? timeEl.closest('a[href*="/status/"]') : null;
            const anyLink = article.querySelector('a[href*="/status/"]');
            let url = (timeLink && timeLink.href) || (anyLink && anyLink.href) || '';
            url = url.split('?')[0].split('#')[0];
            if (!/\/status\/\d+/.test(url)) continue;

            const textEl = article.querySelector('[data-testid="tweetText"]');
            const text = textEl ? (textEl.innerText || '').trim() : '';

            let author = '';
            let authorName = '';
            const userName = article.querySelector('[data-testid="User-Name"]');
            if (userName) {
                for (const a of userName.querySelectorAll('a[href^="/"]')) {
                    const segs = (a.getAttribute('href') || '')
                        .split('?')[0].split('/').filter(Boolean);
                    if (segs.length === 1 && /^[A-Za-z0-9_]{1,20}$/.test(segs[0])) {
                        author = segs[0];
                        break;
                    }
                }
                const spans = [...userName.querySelectorAll('span')]
                    .map((s) => (s.textContent || '').trim())
                    .filter((s) => s && !s.startsWith('@') && s !== '·');
                authorName = spans[0] || '';
            }
            if (!author) {
                const m = url.match(/x\.com\/([A-Za-z0-9_]{1,20})\/status\/\d+/);
                if (m) author = m[1];
            }

            const images = [...article.querySelectorAll('[data-testid="tweetPhoto"] img')]
                .map((img) => img.getAttribute('src') || img.src || '')
                .filter(Boolean);

            let video = '';
            const videoEl = article.querySelector('video');
            if (videoEl) video = videoEl.getAttribute('src') || videoEl.src || '';
            if (!video) {
                const source = article.querySelector('[data-testid="videoPlayer"] source');
                if (source) video = source.getAttribute('src') || '';
            }
            if (!video) {
                const vlink = [...article.querySelectorAll('a[href*="/video/"]')]
                    .map((a) => a.href).find(Boolean);
                if (vlink) video = vlink;
            }

            const viewsEl = article.querySelector('a[href*="/analytics"]');
            const views = viewsEl
                ? metric(viewsEl.getAttribute('aria-label') || '')
                : '';

            out.push({
                url,
                text,
                author,
                author_name: authorName,
                posted_at: timeEl ? (timeEl.getAttribute('datetime') || '') : '',
                images,
                video_url: video || '',
                reply: stat(article, 'reply'),
                retweet: stat(article, 'retweet'),
                like: stat(article, 'like'),
                bookmark: stat(article, 'bookmark'),
                views,
            });
        } catch (e) {
            /* skip malformed article */
        }
    }
    return out;
}
"""


def normalize_search_tab(value: str | None) -> str:
    tab = (value or "top").strip().lower()
    if tab not in SEARCH_TABS:
        raise XError(
            "invalid_input", f"不支持的搜索标签: {value!r}（可选 top / latest）"
        )
    return tab


def clamp_tweet_limit(value: int | None) -> int:
    limit = DEFAULT_TWEET_LIMIT if value is None else int(value)
    if limit <= 0:
        raise XError("invalid_input", "采集条数必须大于 0")
    return min(limit, MAX_TWEET_LIMIT)


def normalize_username(raw: str | None) -> str:
    username = (raw or "").strip().lstrip("@")
    if not HANDLE_PATTERN.match(username):
        raise XError("invalid_input", f"X 用户名不合法: {raw!r}")
    return username


def build_search_url(query: str, tab: str = "top") -> str:
    normalized = normalize_search_tab(tab)
    return (
        f"{X_ORIGIN}/search?q={quote(query.strip())}"
        f"&src=typed_query&f={SEARCH_TABS[normalized]}"
    )


def build_user_tweets_url(username: str, include_replies: bool = False) -> str:
    handle = normalize_username(username)
    suffix = "/with_replies" if include_replies else ""
    return f"{X_ORIGIN}/{handle}{suffix}"


def clean_metric(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    match = METRIC_PATTERN.search(text.replace(",", ""))
    return match.group(1) if match else None


def extract_status(url: str) -> tuple[str | None, str | None]:
    match = STATUS_PATH_PATTERN.search(url or "")
    if not match:
        return None, None
    author = match.group(1)
    return (None if author == "i/web" else author), match.group(2)


def normalize_raw_tweet(raw: dict[str, Any], index: int = 0) -> dict[str, Any] | None:
    """把页面 DOM 抓到的原始条目规整为稳定结构；无有效链接则丢弃。"""
    if not isinstance(raw, dict):
        return None
    raw_url = str(raw.get("url") or "").strip()
    if not raw_url.startswith("http"):
        raw_url = f"{X_ORIGIN}{raw_url}" if raw_url.startswith("/") else ""
    url = raw_url.split("?")[0].split("#")[0]
    url_author, status_id = extract_status(url)
    if not status_id:
        return None

    author_raw = str(raw.get("author") or "").strip().lstrip("@")
    author = author_raw if HANDLE_PATTERN.match(author_raw) else url_author
    if not author:
        author = url_author
    if url_author is None and author:
        url = f"{X_ORIGIN}/{author}/status/{status_id}"

    text = str(raw.get("text") or "").strip()
    images = [
        str(item).strip()
        for item in (raw.get("images") or [])
        if str(item or "").strip().startswith("http")
    ]
    video_url = str(raw.get("video_url") or "").strip() or None
    if not text and not images and not video_url:
        return None

    posted_at = str(raw.get("posted_at") or "").strip() or None
    return {
        "index": index,
        "url": url,
        "status_id": status_id,
        "author": author,
        "author_handle": f"@{author}" if author else None,
        "author_name": str(raw.get("author_name") or "").strip() or None,
        "text": text,
        "posted_at": posted_at,
        "images": images,
        "video_url": video_url,
        "reply_count": clean_metric(raw.get("reply")),
        "retweet_count": clean_metric(raw.get("retweet")),
        "like_count": clean_metric(raw.get("like")),
        "bookmark_count": clean_metric(raw.get("bookmark")),
        "view_count": clean_metric(raw.get("views")),
    }


def dedupe_tweets(tweets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for tweet in tweets:
        url = str(tweet.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(tweet)
    return unique


async def collect_tweets_from_page(page, target_count: int) -> list[dict[str, Any]]:
    """在当前页面不断滚动，按链接去重收集推文，直到达到条数或不再增长。"""
    tweets: list[dict[str, Any]] = []
    seen: set[str] = set()
    stagnant = 0
    max_rounds = max(target_count, 10) + _STAGNANT_ROUNDS

    for _ in range(max_rounds):
        raw_rows = await page.evaluate(_EXTRACT_TWEETS_JS)
        added = 0
        for index, row in enumerate(raw_rows or []):
            item = normalize_raw_tweet(row, index)
            if not item or item["url"] in seen:
                continue
            seen.add(item["url"])
            tweets.append(item)
            added += 1
        if len(tweets) >= target_count:
            break
        stagnant = 0 if added else stagnant + 1
        if stagnant >= _STAGNANT_ROUNDS:
            break
        await page.evaluate(
            "window.scrollBy(0, Math.max(window.innerHeight, 900))"
        )
        await page.wait_for_timeout(_SCROLL_WAIT_MS)

    return tweets[:target_count]


class _XFetchBase:
    content_type = "fetch"

    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        count: int = DEFAULT_TWEET_LIMIT,
        headless: bool = True,
        debug: bool = False,
        proxy: str | None = None,
    ):
        self.account_name = account_name
        self.account_file = Path(account_file).expanduser().resolve()
        self.count = clamp_tweet_limit(count)
        self.headless = headless
        self.debug = debug
        self.proxy = proxy
        self.identity: dict | None = None

    def validate_account(self) -> None:
        if not self.account_file.is_file():
            raise XError(
                "login_required",
                f"X 本地会话不存在，请先执行 sau x login --account {self.account_name}",
            )
        self.identity = load_x_identity(self.account_file)

    def build_url(self) -> str:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {}

    async def main(self) -> dict:
        result_file = new_result_file(self.account_file)
        result = new_result(self.account_name, self.content_type)
        result.update(self.describe())
        result["result_file"] = str(result_file)
        write_result(result_file, result)
        try:
            self.validate_account()
        except Exception as exc:
            fail_result(result, exc)
            write_result(result_file, result)
            return result

        identity = self.identity or {}
        result["handle"] = identity.get("handle")
        state = {"submitted": False}

        async def body(context, page):
            await ensure_x_session(page, identity)
            await page.goto(
                self.build_url(), wait_until="domcontentloaded", timeout=45000
            )
            if is_x_login_url(page.url):
                raise XError(
                    "cookie_expired", "X 登录态已失效，请重新执行 sau x login"
                )
            try:
                await page.locator('article[data-testid="tweet"]').first.wait_for(
                    state="visible", timeout=25000
                )
            except Exception:
                if ACCOUNT_MISSING_PATTERN.search(await page.inner_text("body")):
                    raise XError(
                        "account_not_found", "目标 X 账号不存在或不可访问"
                    )
            tweets = await collect_tweets_from_page(page, self.count)
            result["tweets"] = tweets
            result["tweet_count"] = len(tweets)
            result["status"] = "success"

        await run_x_browser_task(
            self.account_file,
            result_file,
            result,
            state,
            body,
            headless=self.headless,
            proxy=self.proxy,
            debug=self.debug,
        )
        write_result(result_file, result)
        return result


class XSearchFetch(_XFetchBase):
    """按关键词在 X 搜索结果页抓取推文（Top / Latest）。"""

    content_type = "search"

    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        query: str,
        count: int = DEFAULT_TWEET_LIMIT,
        tab: str = "top",
        headless: bool = True,
        debug: bool = False,
        proxy: str | None = None,
    ):
        super().__init__(
            account_name,
            account_file,
            count=count,
            headless=headless,
            debug=debug,
            proxy=proxy,
        )
        self.query = (query or "").strip()
        self.tab = normalize_search_tab(tab)

    def validate_account(self) -> None:
        if not self.query:
            raise XError("invalid_input", "--query 不能为空")
        super().validate_account()

    def build_url(self) -> str:
        return build_search_url(self.query, self.tab)

    def describe(self) -> dict[str, Any]:
        return {"query": self.query, "tab": self.tab}


class XUserTweetsFetch(_XFetchBase):
    """抓取指定 X 账号主页的最新推文。"""

    content_type = "user_tweets"

    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        username: str,
        count: int = DEFAULT_TWEET_LIMIT,
        include_replies: bool = False,
        headless: bool = True,
        debug: bool = False,
        proxy: str | None = None,
    ):
        super().__init__(
            account_name,
            account_file,
            count=count,
            headless=headless,
            debug=debug,
            proxy=proxy,
        )
        self.username = normalize_username(username)
        self.include_replies = bool(include_replies)

    def build_url(self) -> str:
        return build_user_tweets_url(self.username, self.include_replies)

    def describe(self) -> dict[str, Any]:
        return {
            "username": self.username,
            "include_replies": self.include_replies,
        }
