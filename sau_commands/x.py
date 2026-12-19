"""x（Twitter）的命令参数与执行逻辑。"""
from __future__ import annotations

import json

from uploader.x_uploader.article import XArticleUpload
from uploader.x_uploader.constants import REPLY_SCOPES
from uploader.x_uploader.fetch import (
    SEARCH_TABS,
    XSearchFetch,
    XUserTweetsFetch,
)
from uploader.x_uploader.post import XPostUpload, XThreadUpload
from uploader.x_uploader.session import check_x_account, login_x_account
from uploader.x_uploader.verify import verify_x_result
from uploader.x_uploader.video import XVideoUpload
from sau_commands.arguments import (
    SCHEDULE_FORMAT,
    add_runtime_flags,
    existing_file_path,
    resolve_account_file,
    schedule_value,
)


def register(platform_parsers):
    """声明本平台命令、参数及合法选项。"""
    schedule_help = SCHEDULE_FORMAT.replace("%", "%%")
    x_parser = platform_parsers.add_parser(
        "x", help="X（Twitter）登录、内容采集、推文/Thread/长文/视频发布与核验"
    )
    actions = x_parser.add_subparsers(dest="action", required=True)

    login = actions.add_parser("login", help="在可见 Chrome 中登录 X 并保存本地会话")
    login.add_argument("--account", required=True, help="本地会话别名，可与 X handle 不同")
    login.add_argument(
        "--expected-name",
        help="期望登录的 X handle（如 @yourhandle）；不一致时失败且不保存会话",
    )
    login.add_argument("--timeout", type=int, default=600, help="登录等待秒数")
    login.add_argument(
        "--headless", action="store_true", default=False,
        help="无头模式（仅在用户明确要求或已确认账号可无头使用时）",
    )
    login.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")

    check = actions.add_parser("check", help="检查 X 本地会话并输出当前登录 handle")
    check.add_argument("--account", required=True, help="本地会话别名")
    add_runtime_flags(check)
    check.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    check.set_defaults(headless=False)

    verify = actions.add_parser("verify", help="按已保存的作品 URL 只读核对提交结果")
    verify.add_argument("--account", required=True, help="本地会话别名")
    verify.add_argument("--result", required=True, type=existing_file_path, help="结果 JSON 文件")
    add_runtime_flags(verify)
    verify.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    verify.set_defaults(headless=False)

    article = actions.add_parser("upload-article", help="发布 X Article 长文（需 Premium+）")
    article.add_argument("--account", required=True, help="本地会话别名")
    article.add_argument("--title", required=True, help="文章标题")
    article.add_argument(
        "--content-file", required=True, type=existing_file_path,
        help="UTF-8 Markdown 原稿，本地图片用相对路径 Markdown 语法",
    )
    article.add_argument("--cover", help="可选文章封面 JPEG/PNG，建议 16:9，≤5 MB")
    article.add_argument("--reply-scope", choices=REPLY_SCOPES, help="谁可以回复")
    article.add_argument(
        "--schedule", type=schedule_value,
        help=f"定时发布，格式 {schedule_help}，按北京时间 Asia/Shanghai 解释",
    )
    article.add_argument("--prepare-only", action="store_true", help="仅预填/检查，不提交")
    article.add_argument("--upload-timeout", type=int, default=600, help="媒体上传等待秒数")
    add_runtime_flags(article)
    article.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    article.set_defaults(headless=False)

    post = actions.add_parser("upload-post", help="发布单条图文推文（正文≤280 加权字符，≤4 张图）")
    post.add_argument("--account", required=True, help="本地会话别名")
    post.add_argument("--text", required=True, help="推文正文")
    post.add_argument(
        "--image", action="append", dest="images", default=[], metavar="IMAGE",
        help="本地 JPEG/PNG 图片，可重复，最多 4 张",
    )
    post.add_argument(
        "--alt", action="append", dest="alts", default=[], metavar="ALT",
        help="与 --image 顺序一一对应的 alt 文本",
    )
    post.add_argument("--reply-to", help="被回复推文 URL 或推文 ID")
    post.add_argument("--quote-url", help="被引用推文 URL")
    post.add_argument("--reply-scope", choices=REPLY_SCOPES, help="谁可以回复")
    post.add_argument(
        "--schedule", type=schedule_value,
        help=f"定时发布，格式 {schedule_help}，按北京时间 Asia/Shanghai 解释",
    )
    post.add_argument("--prepare-only", action="store_true", help="仅预填/检查，不提交")
    post.add_argument("--upload-timeout", type=int, default=600, help="媒体上传等待秒数")
    add_runtime_flags(post)
    post.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    post.set_defaults(headless=False)

    thread = actions.add_parser("upload-thread", help="发布 Thread 推文串（原稿用单独一行 --- 分隔）")
    thread.add_argument("--account", required=True, help="本地会话别名")
    thread.add_argument(
        "--content-file", required=True, type=existing_file_path,
        help="UTF-8 Markdown 原稿，每条推文用单独一行 --- 分隔",
    )
    thread.add_argument("--reply-scope", choices=REPLY_SCOPES, help="谁可以回复")
    thread.add_argument(
        "--schedule", type=schedule_value,
        help=f"定时发布，格式 {schedule_help}，按北京时间 Asia/Shanghai 解释",
    )
    thread.add_argument("--prepare-only", action="store_true", help="仅预填/检查，不提交")
    thread.add_argument("--upload-timeout", type=int, default=600, help="媒体上传等待秒数")
    add_runtime_flags(thread)
    thread.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    thread.set_defaults(headless=False)

    video = actions.add_parser("upload-video", help="上传单个视频并配正文发布（≤512 MB）")
    video.add_argument("--account", required=True, help="本地会话别名")
    video.add_argument("--file", required=True, help="本地 MP4/MOV 视频，≤512 MB")
    video.add_argument("--text", required=True, help="推文正文，≤280 加权字符")
    video.add_argument("--thumbnail", help="可选本地 JPEG/PNG 缩略图")
    video.add_argument("--reply-scope", choices=REPLY_SCOPES, help="谁可以回复")
    video.add_argument(
        "--schedule", type=schedule_value,
        help=f"定时发布，格式 {schedule_help}，按北京时间 Asia/Shanghai 解释",
    )
    video.add_argument("--prepare-only", action="store_true", help="仅预填/检查，不提交")
    video.add_argument("--upload-timeout", type=int, default=1200, help="视频上传等待秒数")
    add_runtime_flags(video)
    video.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")
    video.set_defaults(headless=False)

    search = actions.add_parser("search", help="只读：按关键词抓取 X 搜索结果推文")
    search.add_argument("--account", required=True, help="本地会话别名")
    search.add_argument("--query", required=True, help="X 搜索查询（支持 OR 等搜索语法）")
    search.add_argument(
        "--count", type=int, default=20, help="期望抓取的推文条数（1-100，默认 20）"
    )
    search.add_argument(
        "--tab", choices=sorted(SEARCH_TABS), default="top",
        help="搜索标签：top（热门，默认）或 latest（最新）",
    )
    add_runtime_flags(search)
    search.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")

    user_tweets = actions.add_parser(
        "user-tweets", help="只读：抓取指定 X 账号主页的最新推文"
    )
    user_tweets.add_argument("--account", required=True, help="本地会话别名")
    user_tweets.add_argument(
        "--username", required=True, help="目标 X 用户名（不含 @）"
    )
    user_tweets.add_argument(
        "--count", type=int, default=20, help="期望抓取的推文条数（1-100，默认 20）"
    )
    user_tweets.add_argument(
        "--include-replies", action="store_true", default=False,
        help="同时抓取回复推文（/with_replies）",
    )
    add_runtime_flags(user_tweets)
    user_tweets.add_argument("--proxy", help="Chromium 代理地址，如 http://127.0.0.1:7890")


async def run(args):
    """执行本平台命令；发布结果 JSON 由各上传类写入账号目录 x_results/。"""
    account_name = args.account
    account_file = resolve_account_file("x", account_name)
    proxy = getattr(args, "proxy", None)
    if args.action == "login":
        result = await login_x_account(
            account_file,
            timeout=args.timeout,
            expected_name=args.expected_name,
            headless=args.headless,
            proxy=proxy,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.action == "check":
        result = await check_x_account(
            account_file, headless=args.headless, proxy=proxy
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("valid") else 1
    if args.action == "verify":
        result = await verify_x_result(
            account_file, args.result, headless=args.headless, proxy=proxy
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("verified") else 1
    if args.action == "search":
        app = XSearchFetch(
            account_name=account_name,
            account_file=account_file,
            query=args.query,
            count=args.count,
            tab=args.tab,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
        )
        result = await app.main()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("status") == "success" else 1
    if args.action == "user-tweets":
        app = XUserTweetsFetch(
            account_name=account_name,
            account_file=account_file,
            username=args.username,
            count=args.count,
            include_replies=args.include_replies,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
        )
        result = await app.main()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("status") == "success" else 1
    if args.action == "upload-article":
        app = XArticleUpload(
            account_name=account_name,
            account_file=account_file,
            title=args.title,
            content_file=args.content_file,
            cover=args.cover,
            reply_scope=args.reply_scope,
            schedule=args.schedule,
            prepare_only=args.prepare_only,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
            upload_timeout=args.upload_timeout,
        )
    elif args.action == "upload-post":
        app = XPostUpload(
            account_name=account_name,
            account_file=account_file,
            text=args.text,
            images=args.images,
            alts=args.alts,
            reply_to=args.reply_to,
            quote_url=args.quote_url,
            reply_scope=args.reply_scope,
            schedule=args.schedule,
            prepare_only=args.prepare_only,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
            upload_timeout=args.upload_timeout,
        )
    elif args.action == "upload-thread":
        app = XThreadUpload(
            account_name=account_name,
            account_file=account_file,
            content_file=args.content_file,
            reply_scope=args.reply_scope,
            schedule=args.schedule,
            prepare_only=args.prepare_only,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
            upload_timeout=args.upload_timeout,
        )
    else:
        app = XVideoUpload(
            account_name=account_name,
            account_file=account_file,
            file_path=args.file,
            text=args.text,
            thumbnail=args.thumbnail,
            reply_scope=args.reply_scope,
            schedule=args.schedule,
            prepare_only=args.prepare_only,
            headless=args.headless,
            debug=args.debug,
            proxy=proxy,
            upload_timeout=args.upload_timeout,
        )
    result = await app.main()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in {"published", "prepared"} else 1
