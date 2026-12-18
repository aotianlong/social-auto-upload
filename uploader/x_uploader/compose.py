"""X 发帖页面自动化：会话检查、编辑器预填、媒体上传与提交确认。"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path

from patchright.async_api import Page

from uploader.x_uploader.constants import (
    REPLY_SCOPE_LABELS,
    X_COMPOSE_URL,
    X_HOME_URL,
)
from uploader.x_uploader.result import XError
from uploader.x_uploader.session import is_x_login_url, read_x_identity

UNAVAILABLE_PATTERN = re.compile(
    r"(This Post is unavailable|This post is unavailable|"
    r"this post is no longer available|Hmm\.\.\.that page doesn|"
    r"that page doesn’t exist|This account doesn’t exist|Account suspended)",
    re.IGNORECASE,
)
MEDIA_ERROR_PATTERN = re.compile(
    r"(could not be processed|failed to upload|was not uploaded|"
    r"exceeds the maximum|too large|something went wrong)",
    re.IGNORECASE,
)
MEDIA_BUSY_PATTERN = re.compile(
    r"(Uploading|Processing|Preparing media)", re.IGNORECASE
)


class CreateTweetRecorder:
    """捕获本次页面上的 CreateTweet GraphQL 响应，读取新建推文 ID。"""

    def __init__(self, page: Page):
        self.page = page
        self._entries: list[dict] = []
        self._tasks: set = set()
        page.on("response", self._handle_response)

    def mark(self) -> int:
        return len(self._entries)

    def _handle_response(self, response) -> None:
        try:
            if "/CreateTweet" not in response.url:
                return
            if response.request.method.upper() != "POST":
                return
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._capture(response))
        except Exception:
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _capture(self, response) -> None:
        entry: dict = {"tweet_id": None, "error": None, "http_status": response.status}
        try:
            payload = await response.json()
        except Exception as exc:
            entry["error"] = f"无法解析 CreateTweet 响应: {exc}"
            self._entries.append(entry)
            return
        try:
            data = payload.get("data") or {}
            result = (
                ((data.get("create_tweet") or {}).get("tweet_results") or {}).get(
                    "result"
                )
                or {}
            )
            if "tweet" in result:
                result = result.get("tweet") or {}
            rest_id = result.get("rest_id")
            if rest_id:
                entry["tweet_id"] = str(rest_id)
        except Exception as exc:
            entry["error"] = f"解析 CreateTweet 结果失败: {exc}"
        if entry["tweet_id"] is None:
            messages: list[str] = []
            for error in payload.get("errors") or []:
                if isinstance(error, dict):
                    messages.append(
                        str(error.get("message") or error.get("detail") or error)
                    )
                else:
                    messages.append(str(error))
            entry["error"] = (
                "; ".join(messages)
                or f"CreateTweet HTTP {response.status} 未返回推文 ID"
            )
        self._entries.append(entry)

    async def wait_after(self, baseline: int, timeout_ms: int = 90000) -> dict | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_ms / 1000
        while len(self._entries) <= baseline:
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(0.2)
        return self._entries[baseline]


def tweet_url(username: str, tweet_id: str) -> str:
    return f"https://x.com/{username}/status/{tweet_id}"


async def _first_visible(locator):
    for index in range(await locator.count()):
        candidate = locator.nth(index)
        if await candidate.is_visible():
            return candidate
    return None


async def ensure_x_session(page: Page, identity: dict) -> dict:
    response = await page.goto(X_HOME_URL, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    if response is not None and response.status >= 400:
        raise RuntimeError(f"X 首页访问失败，HTTP {response.status}")
    actual = await read_x_identity(page)
    if actual["username"].lower() != str(identity.get("username", "")).lower():
        raise XError(
            "handle_mismatch",
            f"当前 X 账号 {actual['handle']} 与本地绑定 {identity.get('handle')} 不一致",
        )
    return actual


async def open_compose(page: Page) -> None:
    await page.goto(X_COMPOSE_URL, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    box = page.locator('[data-testid="tweetTextarea_0"]').first
    try:
        await box.wait_for(state="visible", timeout=20000)
        return
    except Exception:
        pass
    await page.goto(X_HOME_URL, wait_until="domcontentloaded", timeout=45000)
    button = page.locator('[data-testid="SideNav_NewTweet_Button"]').first
    if await button.count():
        await button.click()
    else:
        link = page.locator('a[href="/compose/post"]').first
        if await link.count():
            await link.click()
        else:
            raise RuntimeError("未找到 X 发帖入口")
    await box.wait_for(state="visible", timeout=20000)


async def find_post_button(page: Page):
    for selector in ('[data-testid="tweetButton"]', '[data-testid="tweetButtonInline"]'):
        locator = page.locator(selector)
        candidate = await _first_visible(locator)
        if candidate is not None:
            return candidate
    raise RuntimeError("未找到 X 发布按钮")


async def button_ready(button) -> bool:
    if not await button.is_enabled():
        return False
    return (await button.get_attribute("aria-disabled")) != "true"


async def fill_tweet_text(page: Page, text: str, index: int = 0) -> None:
    box = page.locator(f'[data-testid="tweetTextarea_{index}"]').first
    await box.wait_for(state="visible", timeout=30000)
    await box.click()
    await box.fill(text)
    first_line = next(
        (line.strip() for line in text.splitlines() if line.strip()), ""
    )
    if not first_line:
        return
    snippet = re.sub(r"\s+", "", first_line[:40])
    if not snippet:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 10
    while True:
        content = re.sub(r"\s+", "", await box.inner_text())
        if snippet in content:
            return
        if loop.time() >= deadline:
            raise RuntimeError("X 编辑器未确认写入推文正文")
        await asyncio.sleep(0.25)


async def attach_media(
    page: Page, files: list[Path], input_index: int = 0
) -> None:
    inputs = page.locator('input[data-testid="fileInput"]')
    if await inputs.count() == 0:
        await inputs.first.wait_for(state="attached", timeout=15000)
    count = await inputs.count()
    target = inputs.nth(input_index) if count > input_index else inputs.first
    await target.set_input_files([str(Path(path)) for path in files])


async def _media_error_message(page: Page) -> str | None:
    toasts = page.locator('[data-testid="toast"]')
    for index in range(await toasts.count()):
        toast = toasts.nth(index)
        try:
            if not await toast.is_visible():
                continue
            text = ((await toast.inner_text(timeout=2000)) or "").strip()
        except Exception:
            continue
        if text and MEDIA_ERROR_PATTERN.search(text):
            return text
    return None


async def wait_media_ready(
    page: Page,
    *,
    expected_images: int = 0,
    is_video: bool = False,
    timeout_seconds: float = 600,
) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    stable = 0
    while True:
        toast = await _media_error_message(page)
        if toast:
            raise XError(
                "video_encode_failed" if is_video else "image_invalid",
                f"X 提示媒体上传失败: {toast}",
            )
        button = await find_post_button(page)
        ready = await button_ready(button)
        attachments = page.locator('[data-testid="attachments"]')
        attachment_text = ""
        if await attachments.count():
            try:
                attachment_text = "\n".join(await attachments.all_inner_texts())
            except Exception:
                attachment_text = ""
        busy = bool(MEDIA_BUSY_PATTERN.search(attachment_text))
        preview_ok = True
        if is_video or expected_images:
            remove_count = await page.locator('[data-testid="removeMedia"]').count()
            if is_video:
                video_count = await page.locator("video").count()
                preview_ok = video_count > 0 or remove_count > 0
            else:
                image_count = await page.locator('[data-testid="attachments"] img').count()
                preview_ok = (
                    image_count >= expected_images or remove_count >= expected_images
                )
        if ready and not busy and preview_ok:
            stable += 1
            if stable >= 2:
                return
        else:
            stable = 0
        if loop.time() >= deadline:
            raise TimeoutError("等待 X 媒体上传/处理超时")
        await asyncio.sleep(0.5)


async def apply_alt_texts(page: Page, alts: list[str]) -> None:
    for index, alt in enumerate(alts or []):
        if not alt or not str(alt).strip():
            continue
        buttons = page.locator('[data-testid="altTextButton"]')
        button_count = await buttons.count()
        if button_count == 0:
            raise RuntimeError("未找到图片 alt 文本编辑入口")
        images = page.locator('[data-testid="attachments"] img')
        if await images.count() > index:
            try:
                await images.nth(index).hover(timeout=3000)
            except Exception:
                pass
        button = buttons.nth(index) if button_count > index else buttons.last
        await button.click(timeout=8000)
        dialog = (
            page.locator('[role="dialog"]')
            .filter(has=page.locator("textarea"))
            .last
        )
        await dialog.wait_for(state="visible", timeout=15000)
        await dialog.locator("textarea").first.fill(str(alt))
        apply_button = dialog.get_by_role(
            "button", name=re.compile(r"^(Apply|Save|Done)$", re.IGNORECASE)
        ).last
        await apply_button.click(timeout=8000)
        await dialog.wait_for(state="hidden", timeout=15000)


async def apply_reply_scope(page: Page, scope: str | None) -> None:
    if not scope:
        return
    if scope not in REPLY_SCOPE_LABELS:
        raise XError("invalid_input", f"不支持的回复范围: {scope}")
    target = await _first_visible(page.locator('[data-testid="replySettingsButton"]'))
    if target is None:
        target = await _first_visible(
            page.get_by_role(
                "button",
                name=re.compile(
                    r"(Everyone can reply|Who can reply|reply settings)",
                    re.IGNORECASE,
                ),
            )
        )
    if target is None:
        raise RuntimeError("未找到 X 回复范围设置入口")
    await target.click()
    for label in REPLY_SCOPE_LABELS[scope]:
        for role in ("menuitem", "menuitemradio", "radio"):
            locator = page.get_by_role(
                role, name=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE)
            )
            item = await _first_visible(locator)
            if item is not None:
                await item.click()
                return
        text_item = await _first_visible(
            page.get_by_text(label, exact=True)
        )
        if text_item is not None:
            await text_item.click()
            return
    raise RuntimeError(f"未找到回复范围选项: {scope}")


async def _click_schedule_confirm(page: Page) -> None:
    dialogs = page.locator('[role="dialog"]')
    for index in range(await dialogs.count()):
        dialog = dialogs.nth(index)
        if not await dialog.is_visible():
            continue
        for pattern in (r"^Confirm$", r"^OK$", r"^Done$", r"^Schedule$"):
            buttons = dialog.get_by_role(
                "button", name=re.compile(pattern, re.IGNORECASE)
            )
            for button_index in range(await buttons.count()):
                button = buttons.nth(button_index)
                if await button.is_visible() and await button.is_enabled():
                    await button.click()
                    return
    raise XError("schedule_invalid", "未找到 X 定时确认按钮，未设置定时")


async def apply_schedule(page: Page, schedule: datetime) -> None:
    target = await _first_visible(page.locator('[data-testid="scheduleOption"]'))
    if target is None:
        target = await _first_visible(page.locator('[data-testid="scheduleButton"]'))
    if target is None:
        target = await _first_visible(
            page.get_by_role(
                "button", name=re.compile(r"^(Schedule|Schedule post)$", re.IGNORECASE)
            )
        )
    if target is None:
        raise XError("schedule_invalid", "未找到 X 定时发布入口，未设置定时")
    await target.click()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5
    while loop.time() < deadline:
        datetime_input = await _first_visible(
            page.locator('input[type="datetime-local"]')
        )
        if datetime_input is not None:
            await datetime_input.fill(schedule.strftime("%Y-%m-%dT%H:%M"))
            await _click_schedule_confirm(page)
            return
        date_input = await _first_visible(page.locator('input[type="date"]'))
        time_input = await _first_visible(page.locator('input[type="time"]'))
        if date_input is not None and time_input is not None:
            await date_input.fill(schedule.strftime("%Y-%m-%d"))
            await time_input.fill(schedule.strftime("%H:%M"))
            await _click_schedule_confirm(page)
            return
        await asyncio.sleep(0.25)
    raise XError("schedule_invalid", "无法识别 X 定时时间选择器，未设置定时")


async def try_apply_thumbnail(page: Page, thumbnail: Path) -> bool:
    """尝试使用页面提供的缩略图入口；无此入口时返回 False。"""
    candidates = page.locator(
        '[data-testid="addThumbnailButton"], '
        '[data-testid="chooseThumbnailButton"], '
        '[data-testid="thumbnailButton"]'
    )
    button = await _first_visible(candidates)
    if button is None:
        return False
    try:
        async with page.expect_file_chooser(timeout=10000) as chooser_info:
            await button.click()
        chooser = await chooser_info.value
        await chooser.set_files(str(thumbnail))
    except Exception:
        return False
    return True


async def wait_tweet_page(
    page: Page, url: str, missing_code: str, missing_message: str
):
    response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    if response is not None and response.status in (404, 410):
        raise XError(missing_code, missing_message)
    main = page.locator('article[data-testid="tweet"]').first
    try:
        await main.wait_for(state="visible", timeout=30000)
    except Exception as exc:
        body = ""
        try:
            body = await page.locator("body").inner_text(timeout=3000)
        except Exception:
            pass
        if UNAVAILABLE_PATTERN.search(body) or (
            response is not None and response.status >= 400
        ):
            raise XError(missing_code, missing_message) from exc
        raise RuntimeError(f"打开 X 推文页面失败: {page.url}") from exc
    try:
        text = await main.inner_text(timeout=5000)
    except Exception:
        text = ""
    if UNAVAILABLE_PATTERN.search(text):
        raise XError(missing_code, missing_message)
    return main


async def open_reply_composer(page: Page, target_url: str) -> None:
    main = await wait_tweet_page(
        page,
        target_url,
        "reply_target_not_found",
        "被回复的推文不存在或不可访问",
    )
    reply_button = main.locator('[data-testid="reply"]').first
    await reply_button.wait_for(state="visible", timeout=15000)
    await reply_button.click()
    box = page.locator('[data-testid="tweetTextarea_0"]').first
    await box.wait_for(state="visible", timeout=20000)


async def open_quote_composer(page: Page, quote_url: str) -> None:
    main = await wait_tweet_page(
        page,
        quote_url,
        "quote_url_invalid",
        "被引用的推文不存在或不可访问",
    )
    retweet = main.locator('[data-testid="retweet"]').first
    await retweet.wait_for(state="visible", timeout=15000)
    await retweet.click()
    item = None
    for role in ("menuitem", "menuitemradio"):
        locator = page.get_by_role(
            role, name=re.compile(r"^(Quote|Quote Post)$", re.IGNORECASE)
        )
        item = await _first_visible(locator)
        if item is not None:
            break
    if item is None:
        text_locator = page.get_by_text(
            re.compile(r"^Quote( Post)?$", re.IGNORECASE)
        )
        item = await _first_visible(text_locator)
    if item is None:
        raise XError("quote_url_invalid", "未找到引用推文入口")
    await item.click()
    box = page.locator('[data-testid="tweetTextarea_0"]').first
    await box.wait_for(state="visible", timeout=20000)


async def submit_existing_composer(
    page: Page,
    recorder: CreateTweetRecorder,
    *,
    on_clicking=None,
    timeout_ms: int = 90000,
) -> str:
    button = await find_post_button(page)
    if not await button_ready(button):
        raise RuntimeError("X 发布按钮不可用，停止提交")
    baseline = recorder.mark()
    if on_clicking is not None:
        on_clicking()
    try:
        await button.click(timeout=8000)
    except Exception as click_error:
        try:
            await button.evaluate("(el) => el.click()")
        except Exception:
            raise click_error
    outcome = await recorder.wait_after(baseline, timeout_ms=timeout_ms)
    if outcome is None:
        raise XError(
            "submission_unknown",
            "已点击发布但未在期限内收到 X 成功响应，禁止重试，请先核验",
        )
    tweet_id = outcome.get("tweet_id")
    if not tweet_id:
        raise XError(
            "platform_rejected",
            f"X 明确拒绝发布: {outcome.get('error') or '未知错误'}",
        )
    return str(tweet_id)
