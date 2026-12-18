"""X Article 长文上传：Premium+ 能力检查、编辑器预填与提交状态记录。"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from patchright.async_api import Page

from uploader.x_uploader.compose import (
    apply_reply_scope,
    apply_schedule,
    button_ready,
    ensure_x_session,
)
from uploader.x_uploader.constants import (
    REPLY_SCOPES,
    X_ARTICLES_URL,
    X_IMAGE_MAX_BYTES,
)
from uploader.x_uploader.result import (
    XError,
    fail_result,
    media_entry,
    new_result,
    new_result_file,
    utc_now_iso,
    write_result,
)
from uploader.x_uploader.schedule import scheduled_at_iso, validate_x_schedule
from uploader.x_uploader.session import (
    is_x_login_url,
    load_x_identity,
    run_x_browser_task,
)
from uploader.x_uploader.text import (
    parse_article_file,
    validate_image_path,
)

TITLE_SELECTORS = (
    'input[placeholder*="Title" i]',
    'textarea[placeholder*="Title" i]',
    '[data-testid="articleTitle"]',
    '[data-testid="article-title"] input',
)
BODY_SELECTORS = (
    '[data-testid="articleBody"]',
    '[data-testid="article-body"] [contenteditable="true"]',
)
PREMIUM_UPSELL_PATTERN = re.compile(
    r"(Subscribe to Premium|Upgrade to .*Premium|Premium\+ to .*Article|"
    r"Unlock Articles|create Articles with)",
    re.IGNORECASE,
)


async def _first_visible(locator):
    for index in range(await locator.count()):
        candidate = locator.nth(index)
        if await candidate.is_visible():
            return candidate
    return None


async def _find_title_input(page: Page):
    for selector in TITLE_SELECTORS:
        candidate = await _first_visible(page.locator(selector))
        if candidate is not None:
            return candidate
    return None


async def _find_body_editor(page: Page):
    for selector in BODY_SELECTORS:
        candidate = await _first_visible(page.locator(selector))
        if candidate is not None:
            return candidate
    editables = page.locator('[contenteditable="true"]')
    visible = []
    for index in range(await editables.count()):
        candidate = editables.nth(index)
        if await candidate.is_visible():
            visible.append(candidate)
    return visible[-1] if visible else None


async def open_article_editor(page: Page):
    """打开 Articles 编辑器；无 Premium+ 权限时返回 article_not_available。"""
    response = await page.goto(X_ARTICLES_URL, wait_until="domcontentloaded", timeout=45000)
    if is_x_login_url(page.url):
        raise XError("cookie_expired", "X 登录态已失效，请重新执行 sau x login")
    if response is not None and response.status >= 400:
        raise XError(
            "article_not_available",
            f"X Articles 页面访问失败，HTTP {response.status}；"
            "当前账号可能不具备 Premium+ 权限，未自动降级",
        )
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 20
    create_clicked = False
    while loop.time() < deadline:
        if "/premium" in page.url.lower() or "subscribe" in page.url.lower():
            raise XError(
                "article_not_available",
                "当前账号不具备 X Articles（Premium+）权限；"
                "未自动降级，如需发布请改用 sau x upload-thread",
            )
        title_input = await _find_title_input(page)
        if title_input is not None:
            return title_input
        body_text = ""
        try:
            body_text = await page.locator("body").inner_text(timeout=2000)
        except Exception:
            pass
        if PREMIUM_UPSELL_PATTERN.search(body_text):
            raise XError(
                "article_not_available",
                "当前账号不具备 X Articles（Premium+）权限；"
                "未自动降级，如需发布请改用 sau x upload-thread",
            )
        if not create_clicked:
            for role in ("link", "button"):
                create_button = await _first_visible(
                    page.get_by_role(
                        role,
                        name=re.compile(
                            r"^(Create|New article|Write|Start writing|New)$",
                            re.IGNORECASE,
                        ),
                    )
                )
                if create_button is not None:
                    await create_button.click()
                    create_clicked = True
                    break
        await asyncio.sleep(0.5)
    raise XError(
        "article_not_available",
        "未找到 X Article 编辑器入口，当前账号可能不具备 Premium+ 文章权限；未自动降级",
    )


async def _wait_article_progress(page: Page, timeout_seconds: float) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    stable = 0
    while True:
        progress = await page.locator('[role="progressbar"]:visible').count()
        if progress == 0:
            stable += 1
            if stable >= 2:
                return
        else:
            stable = 0
        if loop.time() >= deadline:
            raise TimeoutError("等待 X Article 媒体上传超时")
        await asyncio.sleep(0.5)


async def _insert_article_image(page: Page, image: Path, timeout_seconds: float) -> None:
    inputs = page.locator('input[type="file"][accept*="image"]')
    if await inputs.count() == 0:
        raise RuntimeError("未找到 X Article 图片上传入口")
    await inputs.last.set_input_files(str(image))
    await _wait_article_progress(page, timeout_seconds)


async def _apply_article_cover(page: Page, cover: Path, timeout_seconds: float) -> None:
    button = await _first_visible(
        page.get_by_role(
            "button",
            name=re.compile(
                r"(Add cover image|Choose cover image|Add a cover|Add cover)",
                re.IGNORECASE,
            ),
        )
    )
    if button is None:
        button = await _first_visible(
            page.get_by_text(
                re.compile(r"^(Add cover image|Add cover)$", re.IGNORECASE)
            )
        )
    if button is None:
        raise XError(
            "image_invalid",
            "--cover 未找到 X Article 封面设置入口，请移除 --cover 或在编辑器手动设置",
        )
    try:
        async with page.expect_file_chooser(timeout=10000) as chooser_info:
            await button.click()
        chooser = await chooser_info.value
        await chooser.set_files(str(cover))
    except Exception as exc:
        raise RuntimeError(f"设置 X Article 封面失败: {exc}") from exc
    await _wait_article_progress(page, timeout_seconds)


class XArticleUpload:
    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        title: str,
        content_file: str | Path,
        cover: str | Path | None = None,
        reply_scope: str | None = None,
        schedule=None,
        prepare_only: bool = False,
        headless: bool = True,
        debug: bool = False,
        proxy: str | None = None,
        upload_timeout: int = 600,
    ):
        self.account_name = account_name
        self.account_file = Path(account_file).expanduser().resolve()
        self.title = title or ""
        self.content_file = Path(content_file).expanduser().resolve()
        self.cover = Path(cover).expanduser() if cover else None
        self.reply_scope = reply_scope
        self.schedule = schedule
        self.prepare_only = prepare_only
        self.headless = headless
        self.debug = debug
        self.proxy = proxy
        self.upload_timeout = upload_timeout
        self.content = None
        self.images: list[Path] = []
        self.image_alts: list[str] = []
        self.identity: dict | None = None

    def validate_upload_args(self) -> None:
        if not self.title.strip():
            raise XError("invalid_input", "文章标题 --title 不能为空")
        if not self.content_file.is_file():
            raise XError("invalid_input", f"文章原稿不存在: {self.content_file}")
        self.content = parse_article_file(self.content_file, self.title)
        self.images = list(self.content.images)
        self.image_alts = list(self.content.image_alts)
        if self.cover is not None:
            self.cover = validate_image_path(self.cover, "cover")
            if self.cover.stat().st_size > X_IMAGE_MAX_BYTES:
                raise XError("image_invalid", "文章封面不能超过 5 MB")
        self.schedule = validate_x_schedule(self.schedule)
        if self.reply_scope is not None and self.reply_scope not in REPLY_SCOPES:
            raise XError("invalid_input", f"不支持的回复范围: {self.reply_scope}")
        if not self.account_file.is_file():
            raise XError(
                "login_required",
                f"X 本地会话不存在，请先执行 sau x login --account {self.account_name}",
            )
        self.identity = load_x_identity(self.account_file)
        if self.upload_timeout <= 0:
            raise XError("invalid_input", "上传期限必须大于 0 秒")

    async def main(self) -> dict:
        result_file = new_result_file(self.account_file)
        result = new_result(self.account_name, "article")
        result.update(title=self.title, result_file=str(result_file))
        write_result(result_file, result)
        try:
            self.validate_upload_args()
        except Exception as exc:
            fail_result(result, exc)
            write_result(result_file, result)
            return result

        identity = self.identity or {}
        content = self.content
        result.update(
            handle=identity.get("handle"),
            scheduled_at=scheduled_at_iso(self.schedule),
            text=content.paragraphs[0] if content.paragraphs else "",
            media=[
                media_entry(path, alt or None)
                for path, alt in zip(self.images, self.image_alts)
            ],
            cover=str(self.cover) if self.cover else None,
        )
        if self.reply_scope:
            result["reply_scope"] = self.reply_scope

        state = {"submitted": False}

        async def body(context, page):
            await ensure_x_session(page, identity)
            title_input = await open_article_editor(page)
            await title_input.click()
            await title_input.fill(self.title)
            body_editor = await _find_body_editor(page)
            if body_editor is None:
                raise RuntimeError("未找到 X Article 正文编辑器")

            has_content = False
            for part in content.parts:
                if isinstance(part, Path):
                    await body_editor.click()
                    await _insert_article_image(page, part, self.upload_timeout)
                    has_content = True
                else:
                    if not has_content:
                        await body_editor.fill(part)
                    else:
                        await page.keyboard.press("Enter")
                        await page.keyboard.press("Enter")
                        await page.keyboard.insert_text(part)
                    has_content = True
            if self.cover is not None:
                await _apply_article_cover(page, self.cover, self.upload_timeout)

            await apply_reply_scope(page, self.reply_scope)
            if self.schedule is not None:
                await apply_schedule(page, self.schedule)

            result["status"] = "prepared"
            write_result(result_file, result)
            if self.prepare_only:
                return

            publish_button = None
            for pattern in (
                r"^(Publish|Publish article|Publish Article)$",
                r"^(Post|Post article)$",
            ):
                publish_button = await _first_visible(
                    page.get_by_role(
                        "button", name=re.compile(pattern, re.IGNORECASE)
                    )
                )
                if publish_button is not None:
                    break
            if publish_button is None:
                raise RuntimeError("未找到 X Article 发布按钮")
            if not await button_ready(publish_button):
                raise RuntimeError("X Article 发布按钮不可用，停止提交")

            state["submitted"] = True
            result["status"] = "submission_unknown"
            write_result(result_file, result)
            await publish_button.click()

            loop = asyncio.get_running_loop()
            deadline = loop.time() + 60
            published_url = None
            published_id = None
            while loop.time() < deadline:
                match = re.search(
                    r"^https?://x\.com/(?:[A-Za-z0-9_]{1,20}|i)/"
                    r"(?:status|article)/(\d+)",
                    page.url,
                )
                if match:
                    published_url = page.url.split("?")[0]
                    published_id = match.group(1)
                    break
                await asyncio.sleep(0.5)
            if not published_url or not published_id:
                raise XError(
                    "submission_unknown",
                    "已点击发布但未取得 X Article 确认链接，禁止重试，请先核验",
                )
            if "/article/" in published_url:
                result.update(
                    article_id=published_id,
                    url=published_url,
                    urls=[published_url],
                )
            else:
                result.update(
                    post_ids=[published_id],
                    url=published_url,
                    urls=[published_url],
                )
            result.update(
                status="published",
                published_at=utc_now_iso(),
                error=None,
                error_code=None,
            )
            write_result(result_file, result)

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
        result["result_file"] = str(result_file)
        write_result(result_file, result)
        return result
