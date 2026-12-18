"""X 单视频上传：提交前校验、编辑器预填、上传等待与提交状态记录。"""
from __future__ import annotations

import math
from pathlib import Path

import cv2

from uploader.x_uploader.compose import (
    CreateTweetRecorder,
    apply_reply_scope,
    apply_schedule,
    attach_media,
    ensure_x_session,
    fill_tweet_text,
    open_compose,
    submit_existing_composer,
    try_apply_thumbnail,
    tweet_url,
    wait_media_ready,
)
from uploader.x_uploader.constants import (
    REPLY_SCOPES,
    X_VIDEO_EXTENSIONS,
    X_VIDEO_MAX_BYTES,
    X_VIDEO_MAX_SECONDS,
)
from uploader.x_uploader.result import (
    XError,
    fail_result,
    media_entry,
    new_result,
    new_result_file,
    report_prepare_counts,
    utc_now_iso,
    write_result,
)
from uploader.x_uploader.schedule import scheduled_at_iso, validate_x_schedule
from uploader.x_uploader.session import load_x_identity, run_x_browser_task
from uploader.x_uploader.text import validate_image_path, validate_tweet_text


class XVideoUpload:
    def __init__(
        self,
        account_name: str,
        account_file: str | Path,
        file_path: str | Path,
        text: str,
        thumbnail: str | Path | None = None,
        reply_scope: str | None = None,
        schedule=None,
        prepare_only: bool = False,
        headless: bool = True,
        debug: bool = False,
        proxy: str | None = None,
        upload_timeout: int = 1200,
    ):
        self.account_name = account_name
        self.account_file = Path(account_file).expanduser().resolve()
        self.file_path = Path(file_path).expanduser()
        self.text = text or ""
        self.thumbnail = Path(thumbnail).expanduser() if thumbnail else None
        self.reply_scope = reply_scope
        self.schedule = schedule
        self.prepare_only = prepare_only
        self.headless = headless
        self.debug = debug
        self.proxy = proxy
        self.upload_timeout = upload_timeout
        self.weighted_length = 0
        self.duration_seconds: float | None = None
        self.identity: dict | None = None

    def validate_upload_args(self) -> None:
        if not self.text.strip():
            raise XError("text_required", "视频推文正文 --text 不能为空")
        self.weighted_length = validate_tweet_text(self.text, "推文")
        self.schedule = validate_x_schedule(self.schedule)
        if self.reply_scope is not None and self.reply_scope not in REPLY_SCOPES:
            raise XError("invalid_input", f"不支持的回复范围: {self.reply_scope}")
        self.file_path = self.file_path.resolve()
        if not self.file_path.is_file():
            raise XError("invalid_input", f"视频文件不存在: {self.file_path}")
        if self.file_path.suffix.lower() not in X_VIDEO_EXTENSIONS:
            raise XError(
                "video_encode_failed",
                f"X 仅支持 MP4/MOV 视频: {self.file_path.suffix}",
            )
        size = self.file_path.stat().st_size
        if size > X_VIDEO_MAX_BYTES:
            raise XError(
                "video_too_large",
                f"视频文件 {size / 1024 / 1024:.1f} MB 超过 512 MB 上限",
            )
        capture = cv2.VideoCapture(str(self.file_path))
        try:
            if not capture.isOpened():
                raise XError(
                    "video_encode_failed",
                    "无法读取视频文件，可能编码不受支持（建议 H.264/AAC MP4）",
                )
            fps = capture.get(cv2.CAP_PROP_FPS)
            frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        finally:
            capture.release()
        if (
            not math.isfinite(fps)
            or not math.isfinite(frames)
            or fps <= 0
            or frames <= 0
        ):
            raise XError(
                "video_encode_failed",
                "无法读取视频帧率或帧数，拒绝上传未知素材",
            )
        duration = frames / fps
        if duration > X_VIDEO_MAX_SECONDS:
            raise XError(
                "duration_not_allowed",
                f"视频时长 {duration:.1f} 秒超过 X 上限 {X_VIDEO_MAX_SECONDS} 秒",
            )
        self.duration_seconds = duration
        if self.thumbnail is not None:
            self.thumbnail = validate_image_path(self.thumbnail, "缩略图")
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
        result = new_result(self.account_name, "video")
        result.update(text=self.text, result_file=str(result_file))
        write_result(result_file, result)
        try:
            self.validate_upload_args()
        except Exception as exc:
            fail_result(result, exc)
            write_result(result_file, result)
            return result

        identity = self.identity or {}
        result["handle"] = identity.get("handle")
        result["scheduled_at"] = scheduled_at_iso(self.schedule)
        result["weighted_length"] = self.weighted_length
        result["media"] = [media_entry(self.file_path)]
        result["thumbnail"] = str(self.thumbnail) if self.thumbnail else None
        if self.duration_seconds is not None:
            result["duration_seconds"] = round(self.duration_seconds, 2)
        if self.reply_scope:
            result["reply_scope"] = self.reply_scope
        if self.prepare_only:
            report_prepare_counts([(self.weighted_length, 0)])

        state = {"submitted": False}

        async def body(context, page):
            await ensure_x_session(page, identity)
            recorder = CreateTweetRecorder(page)
            await open_compose(page)
            await fill_tweet_text(page, self.text)
            await attach_media(page, [self.file_path])
            await wait_media_ready(
                page, is_video=True, timeout_seconds=self.upload_timeout
            )
            if self.thumbnail is not None:
                applied = await try_apply_thumbnail(page, self.thumbnail)
                if not applied:
                    result.setdefault("warnings", []).append(
                        "当前 X 页面未提供自定义缩略图入口，--thumbnail 未应用"
                    )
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
