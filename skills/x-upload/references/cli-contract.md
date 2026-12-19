# `sau x` CLI 契约

本文件定义 `x-upload` Skill 依赖的命令面、校验规则与结果状态。执行前始终先查当前安装的 `sau x --help` 与子命令 `--help`；若当前 `sau` 没有 `x` 子命令，按 `runtime-requirements.md` 停止并告知用户，不要虚构参数。

## 账号与会话

```bash
sau x login --account <name> [--expected-name "@handle"] [--headless]
sau x check --account <name>
```

- `--account`：本地会话别名；`login` 保存会话到本地账号目录（如 `cookies/x_<account>.json` 或账号目录，以 CLI 输出为准），不提交到仓库。
- `--expected-name "@handle"`：可选，登录后若实际登录账号与期望不一致则失败退出，不保存/不继续发布。
- 默认打开可见 Chrome 由用户本人登录（账号密码、2FA、验证码由用户输入）；`--headless` 仅在用户明确要求或已确认该账号可用无头模式时使用。出现二维码/人机验证时展示本地图片给用户处理。
- `check` 输出当前登录 handle、显示名与会话有效性；不要读取、复制或打印 cookie 文件内容。
- 多账号/代理选项如 `--proxy <url>`、环境变量等以 `--help` 为准；需要代理时显式传参。

## 通用选项

所有发布命令默认**实际提交**；仅检查预填与草稿时加 `--prepare-only`（可能留下远端草稿）。其它常用约定：

- `--account <name>`：必填，对应已登录的本地会话。
- `--schedule "YYYY-MM-DD HH:MM"`：可选，仅在用户明确要求定时时使用；按北京时间 Asia/Shanghai（UTC+8）解释；平台允许的排期窗口在提交前由 CLI 校验。不传默认立即发布。
- `--reply-scope everyone|following|verified|mentioned`：可选，谁可以回复（仅 `upload-post` / `upload-thread` / `upload-video`）；默认不传则保持平台/账号默认。
- `--debug`：保存失败截图与调试信息（如 CLI 支持）。
- `--json` / 结果文件：每条命令输出结果 JSON 路径；字段见下文。

## 1. X Article 长文

```bash
sau x upload-article --account <name> \
  --title "<标题>" \
  --content-file <文章.md> \
  [--cover <封面图.jpg>] \
  [--reply-scope everyone|following|verified|mentioned] \
  [--schedule "YYYY-MM-DD HH:MM"] \
  [--prepare-only] [--debug]
```

规则：

- 需要账号具备 X Articles（Premium+）能力；不具备时在提交前返回 `article_not_available`，**不要自动降级**为 Thread，先询问用户是否改用 `upload-thread`。
- `--title` 为文章标题；正文 Markdown 不要把同一 H1 重复写一遍（若原稿首行是 `# 标题`，CLI 可去除或忽略首行 H1）。
- 正文支持常见 Markdown 结构（段落、二级/三级标题、加粗、斜体、引用、链接、有序/无序列表、本地图片）；表格、代码块、嵌套列表、内嵌 HTML/脚本、自定义 CSS 等未验证结构在创建草稿前报错或明确警告，不要假定会原样保留。
- 图片写在原稿对应段落，使用相对路径（相对 `--content-file` 所在目录）：`![说明](images/xx.jpg)`；接受本地 JPEG/PNG（GIF 按 CLI 校验），单张建议 ≤5 MB；远端 URL、data URL 不接受。
- `--cover`：可选，文章封面/头图；建议 16:9（如 1920×1080），JPEG/PNG，≤5 MB。未提供时走平台默认策略，不保证自动取首图。
- 提交前核对：标题、正文首段、图片顺序与说明、封面、账号 handle、定时（如有）。先用 `--prepare-only` 核对。

## 2. 单条图文推文

```bash
sau x upload-post --account <name> --text "<正文>" \
  [--image <图片1> --image <图片2> ...] \
  [--alt "<图片1的alt>" --alt "<图片2的alt>" ...] \
  [--reply-to <推文URL或ID>] \
  [--quote-url <被引用推文URL>] \
  [--reply-scope everyone|following|verified|mentioned] \
  [--schedule "YYYY-MM-DD HH:MM"] \
  [--prepare-only] [--debug]
```

规则：

- `--text` 必填，按 X 加权规则必须 ≤280（见下）；不能为空（纯图片也至少提供简短正文或按 CLI 规则处理）。
- `--image` 可重复，最多 **4** 张；本地 JPEG/PNG（GIF 按 CLI 校验），单张建议 ≤5 MB。
- `--alt` 可选，按 `--image` 顺序一一对应；数量不匹配时报错，不要静默丢弃。
- `--reply-to` 与 `--quote-url` 可同时存在吗：以 CLI 校验为准；目标推文不存在/不可访问时提交前失败，不伪造引用对象。
- 定时与 `--prepare-only` 规则同通用选项。

## 3. Thread 推文串

```bash
sau x upload-thread --account <name> --content-file <thread.md> \
  [--reply-scope everyone|following|verified|mentioned] \
  [--schedule "YYYY-MM-DD HH:MM"] \
  [--prepare-only] [--debug]
```

Thread 原稿格式：

- 每条推文之间用**单独一行的 `---`** 分隔；首尾空行忽略。
- 每条推文可以包含本地 Markdown 图片引用 `![alt](images/xx.jpg)`（相对 `--content-file` 目录），**每条最多 4 张**；其余文字（去掉图片语法后）按 X 加权规则校验 ≤280。
- 空推文（无文字且无图片）在提交前报错。
- 图片/正文按原稿顺序；发布为按序互相回复的推文串，遇到某条提交失败或结果未知时停止后续提交（不跳条、不重排）。
- 第 1 条若包含图片，结果 JSON 中记录该条 `post_ids[0]` 作为封面/首图参考；平台不保证自动将其设为书签封面。

## 4. 视频推文

```bash
sau x upload-video --account <name> --file <视频.mp4> --text "<正文>" \
  [--thumbnail <封面.jpg>] \
  [--reply-scope everyone|following|verified|mentioned] \
  [--schedule "YYYY-MM-DD HH:MM"] \
  [--prepare-only] [--debug]
```

规则：

- 接受本地 MP4/MOV（H.264/AAC 最稳），单文件 ≤512 MB；时长与画质上限以账号当前权限与 CLI 提交前校验为准（标准账号通常较短，Premium 账号上限更高），超限时在提交前报错并保留错误。
- `--text` 按 X 加权规则 ≤280（含视频时同样校验）；可选 `--thumbnail` 本地 JPEG/PNG。
- 视频转码进度、上传超时或平台审核提示按命令输出处理；结果未知时走核验流程，不重传。

## 5. 关键词搜索采集（只读）

```bash
sau x search --account <name> --query "<搜索查询>" \
  [--count 20] [--tab top|latest] [--headless] [--debug] [--proxy <url>]
```

规则：

- 只读打开 X 搜索结果页，不发布、不互动、不修改任何内容。
- `--query` 必填，支持 X 搜索语法（如 `OR`、引号、`from:` 等），按原样 URL 编码后访问。
- `--count`：期望抓取条数，默认 20，范围 1-100（超过 100 按 100 处理）；通过滚动页面去重收集，达到条数或页面不再增长时停止。
- `--tab`：`top`（热门，默认）或 `latest`（最新，对应页面 `live`）。
- `--headless` / `--debug` / `--proxy` 含义同其他命令；登录态失效返回 `cookie_expired`。

## 6. 账号最新推文采集（只读）

```bash
sau x user-tweets --account <name> --username <handle> \
  [--count 20] [--include-replies] [--headless] [--debug] [--proxy <url>]
```

规则：

- 只读打开 `https://x.com/<username>` 时间线抓取推文；`--include-replies` 时访问 `/with_replies`。
- `--username` 必填，不含 `@`，需符合 X handle 规则（1-20 位字母/数字/下划线）。
- `--count` 规则同 `search`；目标账号不存在或不可访问返回 `account_not_found`。
- 每条推文输出 `url`、`status_id`、`author`、`author_handle`、`author_name`、`text`、`posted_at`（UTC ISO 时间）、`images`、`video_url`、`reply_count`、`retweet_count`、`like_count`、`bookmark_count`、`view_count`；计数为页面展示的原始量级字符串（如 `1.2K`）。

## 加权长度计算

按 X 的加权计数规则校验（与普通 Python `len()` 不同）：

| 内容 | 权重 |
| --- | --- |
| 普通 ASCII 字符、空格、标点 | 1 |
| CJK 汉字/假名/谚文等宽字符 | 2 |
| URL（`http://` / `https://` 或会被平台转成 t.co 的链接） | 23（整条 URL 计 23） |

- `--prepare-only` 必须打印每条推文的加权计数与图片数量；超出 280 时在提交前返回 `text_too_long`，由作者拆分或改用 Thread，不自动截断。
- Emoji 与特殊字符按 twitter-text 权重（通常 2）处理；如与 CLI 计数不同，以 CLI/平台校验为准。

## 结果 JSON 与状态

命令输出结果文件路径（通常在账号目录的 `x_results/`）。建议结构：

```json
{
  "platform": "x",
  "content_type": "article | post | thread | video",
  "account": "creator",
  "handle": "@yourhandle",
  "status": "published",
  "url": "https://x.com/yourhandle/status/1234567890",
  "urls": ["https://x.com/.../status/..."],
  "post_ids": ["1234567890", "1234567891"],
  "article_id": null,
  "title": "文章标题（Article）",
  "text": "推文正文或首条摘要",
  "media": [{"path": "images/01-cover.jpg", "alt": "…", "bytes": 339000}],
  "scheduled_at": null,
  "published_at": "2026-12-18T04:00:00Z",
  "error": null,
  "screenshots": ["x_results/xxx.png"]
}
```

状态语义：

| status | 含义 | 后续动作 |
| --- | --- | --- |
| `prepared` | 仅预填/草稿完成，未提交 | 向用户展示核对项；去掉 `--prepare-only` 后再提交 |
| `published` | 平台确认受理并取得作品链接/ID | 报告成功并给出 URL；必要时 `verify` 复核 |
| `partial_published` | Thread 部分推文已成功提交、后续失败或未知 | 保留已发 `post_ids`/`urls`；先核查再手动续发，不要整串重跑 |
| `submission_unknown` | 已点击提交/上传但未取得平台确认 | **禁止重试**；先 `verify` 或到主页/后台核对，确认不存在后才考虑重新提交 |
| `failed` | 提交前校验或平台明确拒绝 | 保留 `error` 与截图；按错误原因修正后重试 |

只读采集命令（`search` / `user-tweets`）成功后 `status` 为 `success`，结果额外包含 `tweets`（规整后的推文列表）与 `tweet_count`，并写入对应 `result_file`；失败时退出码非零且 `status` 为 `failed`、`error` 含错误码与说明。

## 核验命令

```bash
sau x verify --account <name> --result <本次结果.json>
```

- 只读打开结果中的 `url` / `urls`，核对作者 handle、正文/标题、媒体数量与可见状态；不发布、不修改、不删除。
- 输出包含 `verified: true|false`、`url`、`post_ids`、差异说明；找不到作品或内容不匹配时返回非零并说明，不当作“已发布”。
- 若结果文件无 URL/ID，进入账号主页或后台按正文、标题与提交时间人工核查。
