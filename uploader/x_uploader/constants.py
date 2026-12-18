"""X（Twitter）发布相关常量。"""
from __future__ import annotations

X_ORIGIN = "https://x.com"
X_HOME_URL = f"{X_ORIGIN}/home"
X_LOGIN_URL = f"{X_ORIGIN}/login"
X_COMPOSE_URL = f"{X_ORIGIN}/compose/post"
X_ARTICLES_URL = f"{X_ORIGIN}/compose/articles"

TIMEZONE = "Asia/Shanghai"

X_MAX_WEIGHTED_LENGTH = 280
X_URL_WEIGHT = 23
X_MAX_IMAGES = 4
X_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
X_IMAGE_MAX_BYTES = 5 * 1024 * 1024
X_VIDEO_EXTENSIONS = {".mp4", ".mov"}
X_VIDEO_MAX_BYTES = 512 * 1024 * 1024
# 标准账号时长较短、Premium 账号更高；超过平台最宽松上限前直接拒绝。
X_VIDEO_MAX_SECONDS = 4 * 60 * 60

REPLY_SCOPES = ("everyone", "following", "verified", "mentioned")
REPLY_SCOPE_LABELS = {
    "everyone": ("Everyone",),
    "following": ("Accounts you follow",),
    "verified": ("Verified accounts",),
    "mentioned": ("Only accounts you mention",),
}
