"""X 文本加权长度、推文/图片校验、Thread 与 Article 原稿解析。"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from uploader.x_uploader.constants import (
    X_IMAGE_EXTENSIONS,
    X_MAX_IMAGES,
    X_MAX_WEIGHTED_LENGTH,
    X_URL_WEIGHT,
)
from uploader.x_uploader.result import XError

URL_PATTERN = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
MARKDOWN_IMAGE_PATTERN = re.compile(
    r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)"
)
TWEET_STATUS_PATTERN = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/"
    r"(?:[A-Za-z0-9_]{1,20}|i/web)/status/(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)
REMOTE_REF_PATTERN = re.compile(r"^(?:https?://|data:)", re.IGNORECASE)


def _is_emoji_codepoint(cp: int) -> bool:
    return (
        0x1F000 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x2B00 <= cp <= 0x2BFF
        or 0x231A <= cp <= 0x231B
        or 0x23E9 <= cp <= 0x23F3
        or 0x23F8 <= cp <= 0x23FA
        or cp in (0x3030, 0x303D, 0x3297, 0x3299)
    )


def _plain_weighted_length(text: str) -> int:
    total = 0
    for char in text:
        cp = ord(char)
        category = unicodedata.category(char)
        # 组合符、变体选择符、ZWJ 与肤色修饰符不单独计数。
        if category in ("Mn", "Me", "Cf") or cp in (0xFE0E, 0xFE0F, 0x200D):
            continue
        if 0x1F3FB <= cp <= 0x1F3FF:
            continue
        if _is_emoji_codepoint(cp):
            total += 2
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            total += 2
        else:
            total += 1
    return total


def weighted_length(text: str) -> int:
    """按 X 加权规则计数：ASCII 1、CJK/宽字符/emoji 2、URL 固定 23。"""
    total = 0
    position = 0
    for match in URL_PATTERN.finditer(text or ""):
        total += _plain_weighted_length(text[position:match.start()])
        total += X_URL_WEIGHT
        position = match.end()
    total += _plain_weighted_length((text or "")[position:])
    return total


def validate_tweet_text(text: str, context: str = "推文") -> int:
    length = weighted_length(text)
    if length > X_MAX_WEIGHTED_LENGTH:
        raise XError(
            "text_too_long",
            f"{context}加权长度 {length} 超过 {X_MAX_WEIGHTED_LENGTH}",
        )
    return length


def resolve_local_image_ref(ref: str, base_dir: Path) -> Path:
    raw = str(ref).strip()
    if REMOTE_REF_PATTERN.match(raw):
        raise XError("image_invalid", f"仅支持本地图片路径，不接受远端/data URL: {raw}")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    path = path.resolve()
    if not path.is_file():
        raise XError("image_invalid", f"图片文件不存在: {raw}")
    if path.suffix.lower() not in X_IMAGE_EXTENSIONS:
        raise XError("image_invalid", f"图片格式仅支持 JPEG/PNG: {raw}")
    return path


def validate_image_path(path: str | Path, label: str = "图片") -> Path:
    raw = str(path)
    if REMOTE_REF_PATTERN.match(raw.strip()):
        raise XError("image_invalid", f"--{label} 仅支持本地图片路径: {raw}")
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise XError("image_invalid", f"{label}文件不存在: {raw}")
    if resolved.suffix.lower() not in X_IMAGE_EXTENSIONS:
        raise XError("image_invalid", f"{label}格式仅支持 JPEG/PNG: {raw}")
    return resolved


def validate_post_images(images: list | None) -> list[Path]:
    raw_images = list(images or [])
    if len(raw_images) > X_MAX_IMAGES:
        raise XError(
            "media_limit",
            f"单条推文最多 {X_MAX_IMAGES} 张图片，当前 {len(raw_images)} 张",
        )
    return [validate_image_path(image) for image in raw_images]


def validate_alts(alts: list | None, images: list[Path]) -> list[str]:
    raw_alts = [str(alt) for alt in (alts or [])]
    if raw_alts:
        if len(raw_alts) != len(images):
            raise XError(
                "alt_mismatch",
                f"--alt 数量（{len(raw_alts)}）必须与 --image 数量（{len(images)}）一致",
            )
        if any(not alt.strip() for alt in raw_alts):
            raise XError("alt_mismatch", "--alt 文本不能为空")
        return raw_alts
    return ["" for _ in images]


def normalize_reply_target(value: str) -> str:
    raw = value.strip()
    if raw.isdigit():
        return f"https://x.com/i/web/status/{raw}"
    match = TWEET_STATUS_PATTERN.match(raw)
    if not match:
        raise XError("reply_target_not_found", f"无法识别的被回复推文链接或 ID: {value}")
    return f"https://x.com/i/web/status/{match.group(1)}"


def normalize_quote_url(value: str) -> str:
    raw = value.strip()
    match = TWEET_STATUS_PATTERN.match(raw)
    if not match:
        raise XError("quote_url_invalid", f"无效的被引用推文 URL: {value}")
    return f"https://x.com/i/web/status/{match.group(1)}"


@dataclass
class ThreadPost:
    text: str
    images: list[Path] = field(default_factory=list)
    alts: list[str] = field(default_factory=list)

    @property
    def weighted_length(self) -> int:
        return weighted_length(self.text)


def parse_thread_file(content_file: str | Path) -> list[ThreadPost]:
    source = Path(content_file).expanduser().resolve()
    base_dir = source.parent
    content = source.read_text(encoding="utf-8-sig")
    sections: list[list[str]] = [[]]
    for line in content.splitlines():
        if line.strip() == "---":
            sections.append([])
        else:
            sections[-1].append(line)
    while sections and not any(line.strip() for line in sections[0]):
        sections.pop(0)
    while sections and not any(line.strip() for line in sections[-1]):
        sections.pop()
    if not sections:
        raise XError("empty_thread", "Thread 原稿为空")

    posts: list[ThreadPost] = []
    for index, section_lines in enumerate(sections, 1):
        images: list[Path] = []
        alts: list[str] = []

        def _take_image(match: re.Match) -> str:
            alt = match.group(1).strip()
            ref = match.group(2).strip()
            images.append(resolve_local_image_ref(ref, base_dir))
            alts.append(alt)
            return ""

        section_text = "\n".join(section_lines)
        plain = MARKDOWN_IMAGE_PATTERN.sub(_take_image, section_text)
        cleaned_lines = [line.rstrip() for line in plain.splitlines()]
        text = "\n".join(cleaned_lines).strip()
        text = re.sub(r"\n{3,}", "\n\n", text)
        if len(images) > X_MAX_IMAGES:
            raise XError(
                "media_limit",
                f"第 {index} 条推文图片 {len(images)} 张，最多 {X_MAX_IMAGES} 张",
            )
        if not text and not images:
            raise XError("empty_post", f"第 {index} 条推文为空")
        validate_tweet_text(text, context=f"第 {index} 条推文")
        posts.append(ThreadPost(text=text, images=images, alts=alts))
    return posts


@dataclass
class ArticleContent:
    parts: list
    images: list[Path]
    image_alts: list[str]

    @property
    def paragraphs(self) -> list[str]:
        return [part for part in self.parts if isinstance(part, str)]

    @property
    def plain_text(self) -> str:
        return "\n\n".join(self.paragraphs)


def _clean_article_lines(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1", text)
    cleaned: list[str] = []
    for line in text.splitlines():
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)
        line = line.replace("**", "").replace("__", "").replace("`", "")
        line = re.sub(r"(?<!\w)\*([^*]+)\*(?!\w)", r"\1", line)
        line = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", line)
        cleaned.append(line.rstrip())
    while cleaned and not cleaned[0].strip():
        cleaned.pop(0)
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()


def parse_article_file(content_file: str | Path, title: str) -> ArticleContent:
    """解析 Article Markdown；首行 H1 忽略，未验证结构在创建草稿前报错。"""
    source = Path(content_file).expanduser().resolve()
    base_dir = source.parent
    lines = source.read_text(encoding="utf-8-sig").splitlines()

    first_index = next(
        (i for i, line in enumerate(lines) if line.strip()), None
    )
    if first_index is not None and re.match(r"^#\s+\S", lines[first_index].strip()):
        lines = lines[:first_index] + lines[first_index + 1:]

    html_pattern = re.compile(r"</?[a-zA-Z][^>]*>|<script|<style", re.IGNORECASE)
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            raise XError(
                "unsupported_content",
                f"X Article 暂不支持代码块（原稿第 {number} 行），请在提交前移除或改写",
            )
        if re.match(r"^\s*\|.*\|\s*$", line):
            raise XError(
                "unsupported_content",
                f"X Article 暂不支持表格（原稿第 {number} 行），请在提交前移除或改写",
            )
        if re.match(r"^\s{2,}(?:[-*+]|\d+[.)])\s+", line):
            raise XError(
                "unsupported_content",
                f"X Article 暂不支持嵌套列表（原稿第 {number} 行），请在提交前移除或改写",
            )
        if html_pattern.search(line):
            raise XError(
                "unsupported_content",
                f"X Article 暂不支持内嵌 HTML/脚本/CSS（原稿第 {number} 行），请在提交前移除或改写",
            )

    images: list[Path] = []
    image_alts: list[str] = []
    parts: list = []
    buffer: list[str] = []

    def _flush_buffer() -> None:
        if not buffer:
            return
        cleaned = _clean_article_lines("\n".join(buffer))
        buffer.clear()
        if cleaned:
            parts.append(cleaned)

    for line in lines:
        matches = list(MARKDOWN_IMAGE_PATTERN.finditer(line))
        if not matches:
            buffer.append(line)
            continue
        position = 0
        for match in matches:
            before = line[position:match.start()]
            if before.strip():
                buffer.append(before)
            _flush_buffer()
            alt = match.group(1).strip()
            ref = match.group(2).strip()
            path = resolve_local_image_ref(ref, base_dir)
            images.append(path)
            image_alts.append(alt)
            parts.append(path)
            position = match.end()
        remainder = line[position:]
        if remainder.strip():
            buffer.append(remainder)
    _flush_buffer()
    if not title.strip():
        raise XError("invalid_input", "文章标题不能为空")
    if not parts:
        raise XError("empty_article", "文章正文不能为空")
    return ArticleContent(parts=parts, images=images, image_alts=image_alts)
