"""X 单条图文推文与 Thread 推文串上传。"""
from __future__ import annotations

from pathlib import Path

from uploader.x_uploader.compose import (
    CreateTweetRecorder,
    apply_alt_texts,
    apply_reply_scope,
    apply_schedule,
    attach_media,
    ensure_x_session,
    fill_tweet_text,
    open_compose,
    open_quote_composer,
    open_reply_composer,
    submit_existing_composer,
    tweet_url,
    wait_media_ready,
)
from uploader.x_uploader.constants import REPLY_SCOPES
from uploader.x_uploader.result import (
    XError,
    capture_debug_screenshot,
    fail_result,
    media_entry,
    new_result,
    new_result_file,
    record_error,
    report_prepare_counts,
    utc_now_iso,
    write_result,
)
from uploader.x_uploader.schedule import scheduled_at_iso, validate_x_schedule
from uploader.x_uploader.session import load_x_identity, run_x_browser_task
from uploader.x_uploader.text import (
    normalize_quote_url,
    normalize_reply_target,
    parse_thread_file,
    validate_alts,
    validate_post_images,
    validate_tweet_text,
)


class XPostUpload:
    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        text: str,
        images: list | None = None,
        alts: list | None = None,
        reply_to: str | None = None,
        quote_url: str | None = None,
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
        self.text = text or ""
        self.images_raw = list(images or [])
        self.alts_raw = [str(alt) for alt in (alts or [])]
        self.reply_to = reply_to
        self.quote_url = quote_url
        self.reply_scope = reply_scope
        self.schedule = schedule
        self.prepare_only = prepare_only
        self.headless = headless
        self.debug = debug
        self.proxy = proxy
        self.upload_timeout = upload_timeout
        self.weighted_length = 0
        self.images: list[Path] = []
        self.alts: list[str] = []
        self.reply_target_url: str | None = None
        self.quote_target_url: str | None = None
        self.identity: dict | None = None

    def validate_upload_args(self) -> None:
        if not self.text.strip():
            raise XError("text_required", "推文正文 --text 不能为空")
        self.weighted_length = validate_tweet_text(self.text, "推文")
        self.schedule = validate_x_schedule(self.schedule)
        if self.reply_scope is not None and self.reply_scope not in REPLY_SCOPES:
            raise XError("invalid_input", f"不支持的回复范围: {self.reply_scope}")
        if self.reply_to and self.quote_url:
            raise XError("invalid_input", "--reply-to 与 --quote-url 不能同时使用")
        self.reply_target_url = (
            normalize_reply_target(self.reply_to) if self.reply_to else None
        )
        self.quote_target_url = (
            normalize_quote_url(self.quote_url) if self.quote_url else None
        )
        self.images = validate_post_images(self.images_raw)
        self.alts = validate_alts(self.alts_raw, self.images)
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
        result = new_result(self.account_name, "post")
        result.update(text=self.text, result_file=str(result_file))
        write_result(result_file, result)
        try:
            self.validate_upload_args()
        except Exception as exc:
            fail_result(result, exc)
            write_result(result_file, result)
            return result

        identity = self.identity or {}
        result.update(
            handle=identity.get("handle"),
            scheduled_at=scheduled_at_iso(self.schedule),
            weighted_length=self.weighted_length,
            media=[
                media_entry(path, alt or None)
                for path, alt in zip(self.images, self.alts)
            ],
        )
        if self.reply_target_url:
            result["reply_to"] = self.reply_target_url
        if self.quote_target_url:
            result["quote_url"] = self.quote_target_url
        if self.reply_scope:
            result["reply_scope"] = self.reply_scope
        if self.prepare_only:
            report_prepare_counts([(self.weighted_length, len(self.images))])

        state = {"submitted": False}

        async def body(context, page):
            await ensure_x_session(page, identity)
            recorder = CreateTweetRecorder(page)
            if self.reply_target_url:
                await open_reply_composer(page, self.reply_target_url)
            elif self.quote_target_url:
                await open_quote_composer(page, self.quote_target_url)
            else:
                await open_compose(page)
            await fill_tweet_text(page, self.text)
            if self.images:
                await attach_media(page, self.images)
                await wait_media_ready(
                    page,
                    expected_images=len(self.images),
                    timeout_seconds=self.upload_timeout,
                )
                await apply_alt_texts(page, self.alts)
            await apply_reply_scope(page, self.reply_scope)
            if self.schedule is not None:
                await apply_schedule(page, self.schedule)

            result["status"] = "prepared"
            write_result(result_file, result)
            if self.prepare_only:
                return

            def on_clicking():
                state["submitted"] = True
                result["status"] = "submission_unknown"
                write_result(result_file, result)

            tweet_id = await submit_existing_composer(
                page, recorder, on_clicking=on_clicking
            )
            url = tweet_url(identity["username"], tweet_id)
            result.update(
                status="published",
                url=url,
                urls=[url],
                post_ids=[tweet_id],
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


class XThreadUpload:
    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        content_file: str | Path,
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
        self.content_file = Path(content_file).expanduser().resolve()
        self.reply_scope = reply_scope
        self.schedule = schedule
        self.prepare_only = prepare_only
        self.headless = headless
        self.debug = debug
        self.proxy = proxy
        self.upload_timeout = upload_timeout
        self.posts = []
        self.identity: dict | None = None

    def validate_upload_args(self) -> None:
        if not self.content_file.is_file():
            raise XError("invalid_input", f"Thread 原稿不存在: {self.content_file}")
        self.posts = parse_thread_file(self.content_file)
        self.schedule = validate_x_schedule(self.schedule)
        if self.schedule is not None and len(self.posts) > 1:
            raise XError(
                "schedule_invalid",
                "X 定时发布不支持自动串发多条互链回复的 Thread；请取消 --schedule 或合并为单条",
            )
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
        result = new_result(self.account_name, "thread")
        result.update(result_file=str(result_file))
        write_result(result_file, result)
        try:
            self.validate_upload_args()
        except Exception as exc:
            fail_result(result, exc)
            write_result(result_file, result)
            return result

        identity = self.identity or {}
        result.update(
            handle=identity.get("handle"),
            scheduled_at=scheduled_at_iso(self.schedule),
            text=self.posts[0].text,
            texts=[post.text for post in self.posts],
            weighted_lengths=[post.weighted_length for post in self.posts],
        )
        media = []
        for post_index, post in enumerate(self.posts, 1):
            for path, alt in zip(post.images, post.alts):
                media.append(
                    media_entry(path, alt or None, post_index=post_index)
                )
        result["media"] = media
        if self.reply_scope:
            result["reply_scope"] = self.reply_scope
        if self.prepare_only:
            report_prepare_counts(
                [(post.weighted_length, len(post.images)) for post in self.posts]
            )

        state = {"submitted": False}

        async def body(context, page):
            await ensure_x_session(page, identity)
            username = identity["username"]
            if self.prepare_only:
                await open_compose(page)
                for index, post in enumerate(self.posts):
                    if index > 0:
                        add_button = page.locator('[data-testid="addButton"]').first
                        await add_button.wait_for(state="visible", timeout=15000)
                        await add_button.click()
                        await page.locator(
                            f'[data-testid="tweetTextarea_{index}"]'
                        ).first.wait_for(state="visible", timeout=20000)
                    await fill_tweet_text(page, post.text, index=index)
                    if post.images:
                        await attach_media(page, post.images, input_index=index)
                        await wait_media_ready(
                            page,
                            expected_images=len(post.images),
                            timeout_seconds=self.upload_timeout,
                        )
                        await apply_alt_texts(page, post.alts)
                await apply_reply_scope(page, self.reply_scope)
                if self.schedule is not None:
                    await apply_schedule(page, self.schedule)
                result["status"] = "prepared"
                write_result(result_file, result)
                return

            recorder = CreateTweetRecorder(page)
            post_ids: list[str] = []
            urls: list[str] = []
            for index, post in enumerate(self.posts):
                attempt = {"submitted": False}
                try:
                    if index == 0:
                        await open_compose(page)
                    else:
                        await open_reply_composer(page, urls[-1])
                    await fill_tweet_text(page, post.text)
                    if post.images:
                        await attach_media(page, post.images)
                        await wait_media_ready(
                            page,
                            expected_images=len(post.images),
                            timeout_seconds=self.upload_timeout,
                        )
                        await apply_alt_texts(page, post.alts)
                    await apply_reply_scope(page, self.reply_scope)
                    if index == 0 and self.schedule is not None:
                        await apply_schedule(page, self.schedule)

                    result["status"] = "prepared"
                    result["post_ids"] = list(post_ids)
                    result["urls"] = list(urls)
                    result["url"] = urls[0] if urls else None
                    write_result(result_file, result)

                    def on_clicking():
                        attempt["submitted"] = True
                        state["submitted"] = True
                        result["status"] = "submission_unknown"
                        write_result(result_file, result)

                    tweet_id = await submit_existing_composer(
                        page, recorder, on_clicking=on_clicking
                    )
                except Exception as exc:
                    record_error(result, exc)
                    if post_ids:
                        result["status"] = "partial_published"
                    elif attempt["submitted"] and getattr(
                        exc, "code", None
                    ) != "platform_rejected":
                        result["status"] = "submission_unknown"
                    else:
                        result["status"] = "failed"
                    result["post_ids"] = list(post_ids)
                    result["urls"] = list(urls)
                    result["url"] = urls[0] if urls else None
                    if self.debug:
                        screenshot = await capture_debug_screenshot(
                            page, result_file
                        )
                        if screenshot:
                            result["screenshots"].append(screenshot)
                    write_result(result_file, result)
                    return

                post_ids.append(str(tweet_id))
                urls.append(tweet_url(username, str(tweet_id)))
                result["post_ids"] = list(post_ids)
                result["urls"] = list(urls)
                result["url"] = urls[0]
                write_result(result_file, result)

            result.update(
                status="published",
                url=urls[0],
                urls=list(urls),
                post_ids=list(post_ids),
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
