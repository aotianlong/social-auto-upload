"""X 作品提交后的只读核验：作者 handle、正文、标题与媒体数量。"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from patchright.async_api import async_playwright

from uploader.x_uploader.constants import X_VIDEO_EXTENSIONS
from uploader.x_uploader.result import XError, write_result
from uploader.x_uploader.session import (
    browser_launch_kwargs,
    is_x_login_url,
    load_x_identity,
    x_context_kwargs,
)

UNAVAILABLE_PATTERN = re.compile(
    r"(This Post is unavailable|This post is unavailable|"
    r"this post is no longer available|Hmm\.\.\.that page doesn|"
    r"that page doesn’t exist)",
    re.IGNORECASE,
)


def _normalize_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _text_matches(expected: str | None, actual: str | None) -> bool:
    exp = _normalize_text(expected)
    act = _normalize_text(actual)
    if not exp:
        return True
    if exp == act:
        return True
    return exp in act or act in exp


def _usable_x_url(url: str) -> bool:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in {
        "x.com",
        "www.x.com",
        "mobile.x.com",
        "twitter.com",
        "www.twitter.com",
        "mobile.twitter.com",
    }:
        return False
    return bool(
        re.search(
            r"/(?:[A-Za-z0-9_]{1,20}|i/web|i)/(?:status|article)/\d+",
            parsed.path,
        )
    )


async def _read_author_handle(main) -> str | None:
    links = main.locator('[data-testid="User-Name"] a[href^="/"]')
    for index in range(await links.count()):
        href = await links.nth(index).get_attribute("href") or ""
        path = urlsplit(href).path
        segments = [segment for segment in path.split("/") if segment]
        if len(segments) == 1 and re.fullmatch(r"[A-Za-z0-9_]{1,20}", segments[0]):
            return segments[0]
    return None


async def _verify_tweet(
    page,
    url: str,
    expected_username: str,
    expected_text: str | None,
    expected_image_count: int,
    expect_video: bool,
) -> list[str]:
    differences: list[str] = []
    response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    if response is not None and response.status >= 400:
        return [f"作品不可访问（HTTP {response.status}）"]
    main = page.locator('article[data-testid="tweet"]').first
    try:
        await main.wait_for(state="visible", timeout=30000)
    except Exception:
        return ["未找到推文内容（可能不存在或不可访问）"]
    try:
        page_text = await main.inner_text(timeout=5000)
    except Exception:
        page_text = ""
    if UNAVAILABLE_PATTERN.search(page_text):
        return ["推文已不可用"]
    author = await _read_author_handle(main)
    if author is None:
        differences.append("无法读取推文作者 handle")
    elif author.lower() != expected_username.lower():
        differences.append(
            f"作者 handle 不一致：期望 @{expected_username}，实际 @{author}"
        )
    text_locator = main.locator('[data-testid="tweetText"]')
    actual_text = ""
    if await text_locator.count():
        try:
            actual_text = await text_locator.first.inner_text(timeout=5000)
        except Exception:
            actual_text = ""
    if _normalize_text(expected_text) and not _text_matches(expected_text, actual_text):
        differences.append("推文正文与结果文件不一致")
    if expect_video:
        video_locator = main.locator('video, [data-testid="videoPlayer"]')
        if await video_locator.count() < 1:
            try:
                await video_locator.first.wait_for(state="attached", timeout=15000)
            except Exception:
                pass
        video_count = await video_locator.count()
        if video_count < 1:
            differences.append("未找到视频媒体")
    elif expected_image_count > 0:
        photo_locator = main.locator('[data-testid="tweetPhoto"]')
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 15
        while await photo_locator.count() < expected_image_count:
            if loop.time() >= deadline:
                break
            await asyncio.sleep(0.5)
        photo_count = await photo_locator.count()
        if photo_count < expected_image_count:
            differences.append(
                f"图片数量不符：期望 {expected_image_count}，实际 {photo_count}"
            )
    return differences


async def _verify_article(
    page,
    url: str,
    expected_username: str,
    title: str | None,
) -> list[str]:
    differences: list[str] = []
    response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    if response is not None and response.status >= 400:
        return [f"文章不可访问（HTTP {response.status}）"]
    body_text = ""
    try:
        body_text = await page.locator("body").inner_text(timeout=10000)
    except Exception:
        pass
    if title and title not in body_text:
        differences.append("文章标题与结果文件不一致")
    return differences


async def verify_x_result(
    account_file: str | Path,
    result_file: str | Path,
    headless: bool = False,
    proxy: str | None = None,
) -> dict:
    account_file = Path(account_file).expanduser().resolve()
    result_file = Path(result_file).expanduser().resolve()
    result = json.loads(result_file.read_text(encoding="utf-8"))
    expected_identity = load_x_identity(account_file)
    expected_username = str(expected_identity.get("username") or "").strip()
    result_handle = str(result.get("handle") or "").strip().lstrip("@")
    if result_handle and result_handle.lower() != expected_username.lower():
        raise XError(
            "handle_mismatch",
            f"结果文件账号 @{result_handle} 与当前本地账号 @{expected_username} 不一致",
        )
    urls = [str(url).strip() for url in (result.get("urls") or []) if str(url).strip()]
    if not urls and result.get("url"):
        urls = [str(result["url"]).strip()]
    if not urls:
        raise XError(
            "verification_failed",
            "结果文件没有可核验的作品 URL；请到账号主页按正文/标题与提交时间人工核查，勿重发",
        )
    for url in urls:
        if not _usable_x_url(url):
            raise XError("verification_failed", f"结果文件中的作品 URL 不受支持: {url}")

    content_type = result.get("content_type") or "post"
    if content_type == "thread":
        texts = list(result.get("texts") or [])
        if not texts:
            texts = [result.get("text") or ""]
    else:
        texts = [result.get("text") or ""]
    media = list(result.get("media") or [])

    checks: list[dict] = []
    all_differences: list[str] = []
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                **browser_launch_kwargs(headless)
            )
            try:
                context = await browser.new_context(
                    **x_context_kwargs(account_file, proxy)
                )
                page = await context.new_page()
                for index, url in enumerate(urls):
                    if content_type == "article":
                        differences = await _verify_article(
                            page,
                            url,
                            expected_username,
                            result.get("title"),
                        )
                    else:
                        expected_text = texts[index] if index < len(texts) else ""
                        if content_type == "thread":
                            expected_images = sum(
                                1
                                for item in media
                                if int(item.get("post_index") or 0) == index + 1
                                and Path(str(item.get("path") or "")).suffix.lower()
                                not in X_VIDEO_EXTENSIONS
                            )
                            expect_video = False
                        else:
                            expected_images = len(
                                [
                                    item
                                    for item in media
                                    if Path(str(item.get("path") or "")).suffix.lower()
                                    not in X_VIDEO_EXTENSIONS
                                ]
                            )
                            expect_video = content_type == "video"
                        differences = await _verify_tweet(
                            page,
                            url,
                            expected_username,
                            expected_text,
                            expected_images,
                            expect_video,
                        )
                    checks.append(
                        {
                            "url": url,
                            "ok": not differences,
                            "differences": differences,
                        }
                    )
                    all_differences.extend(
                        f"{url}: {difference}" for difference in differences
                    )
            finally:
                await browser.close()
    except XError:
        raise

    verified = not all_differences
    output = {
        "verified": verified,
        "url": urls[0] if urls else None,
        "urls": urls,
        "post_ids": list(result.get("post_ids") or []),
        "differences": all_differences,
        "checked": checks,
        "result_file": str(result_file),
    }
    result["verified"] = verified
    result["verification_differences"] = all_differences
    write_result(result_file, result)
    return output
