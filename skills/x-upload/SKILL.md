---
name: x-upload
description: 当 agent 需要通过已安装的 sau CLI 登录 X（Twitter）、检查会话、发布 X Article 长文、单条图文推文、Thread 推文串或视频，并按结果自行核验原作品时使用这个 skill。适用于已安装含 `sau x` 子命令的 social-auto-upload 环境。
license: MIT-0
slug: social-auto-upload-x-upload
displayName: X（Twitter）文章与推文发布
version: 1.0.0
summary: 使用 sau x 登录 X 并发布 Article 长文、单条/Thread 图文推文与视频，并核验原作品。
---

# X（Twitter）发布

使用仓库的 `sau x` 命令，不另写网页上传逻辑。把 `sau x` 作为唯一主接口；先执行 `sau x --help` 与对应子命令 `--help` 确认当前安装支持哪些参数，不要猜测参数。

> **可用性检查**：本 Skill 约定 `sau x` 命令契约（见 `references/cli-contract.md`）。如果 `sau x --help` 报错或当前 `sau` 版本没有 `x` 子命令，说明这套安装尚未集成 X 支持：**停止并如实告知用户**，不要虚构 `sau x ...` 参数，也不要未经确认改用其他网页脚本或 API 代发。

## 功能概览

| 功能 | 命令入口 | 说明 |
| --- | --- | --- |
| 登录 | `sau x login --account <name>` | 可见 Chrome 中由用户本人登录 X，保存本地会话 |
| 账号检查 | `sau x check --account <name>` | 校验会话并输出当前登录的 X handle |
| 长文发布 | `sau x upload-article ...` | 发布 X Article（Markdown 正文 + 段间配图 + 可选封面） |
| 单条推文 | `sau x upload-post ...` | 发布单条图文推文（正文 + 最多 4 张图） |
| Thread 推文串 | `sau x upload-thread ...` | 按 `---` 分段发布一串按序回复的推文 |
| 视频发布 | `sau x upload-video ...` | 上传单个视频并配正文发布 |
| 作品核对 | `sau x verify --account <name> --result <json>` | 只读打开结果文件中的原作品链接核对内容 |
| 关键词采集 | `sau x search --account <name> --query <关键词>` | 只读抓取 X 搜索结果（`--tab top|latest`，默认 `top`） |
| 账号推文采集 | `sau x user-tweets --account <name> --username <handle>` | 只读抓取指定账号主页最新推文（可选 `--include-replies`） |

`--account` 是本地会话别名，无须与 X handle 相同；账号密码、验证码在登录窗口由用户本人输入，不写进命令、源码或会话记录。

## 默认工作流

1. 先确认用户指定的内容类型：**X Article 长文**、**单条图文推文**、**Thread 推文串** 还是 **视频**。
2. 检查运行前提（`references/runtime-requirements.md`）：`sau x --help` 可用；Markdown 正文首次使用先执行 `sau article setup`。
3. 检查账号：`sau x check --account <name>`。首次使用或会话失效时执行 `sau x login --account <name> [--expected-name "@handle"]`，在可见 Chrome 中由用户本人完成登录；不要假设 Codex/内置浏览器登录会自动生成 CLI 会话。
4. 准备文稿与配图，按 `references/cli-contract.md` 做本地校验（长度、图片数量/格式/路径、Thread 分段）。
5. 先用 `--prepare-only` 预填并核对编辑器/预览（会留下远端草稿并非发表）；向用户确认账号、标题/正文、图片顺序与 alt、封面、可见范围、立即或定时。
6. 去掉 `--prepare-only` 正式提交。仅当命令或平台页面确认平台已受理时才报告发布成功，并给出结果 JSON 路径和原作品链接。
7. `submission_unknown` / 超时 / 断连时**不要重发**：先执行 `sau x verify --account <name> --result <结果.json>` 或到账号主页/创作后台核对，再决定下一步。

## 内容类型与元数据约定

| 类型 | 关键输入 | 要点 |
| --- | --- | --- |
| Article 长文 | `--title` + `--content-file`（Markdown）+ 可选 `--cover` | 需要账号具备 X Articles（Premium+）权限；正文不要重复 H1；图片用相对路径 Markdown 语法写在原稿对应段落 |
| 单条推文 | `--text` + 可选 `--image`（≤4 张） | 按 X 加权规则校验 ≤280；图片可逐张配 `--alt`；可选 `--reply-to` / `--quote-url` |
| Thread | `--content-file`（`---` 分隔每条推文） | 每条独立校验 ≤280 加权字符；每条最多 4 张图；按顺序互链条；部分失败会记录已成功的前序 post id |
| 视频 | `--file` + `--text` | 单条视频推文；视频参数与账号可用时长以平台与 CLI 校验为准 |

**X 加权长度**：普通字符计 1，中文/日文/韩文等 CJK 字符计 2，URL（含 t.co 链接）固定计 23，空白与换行按 Twitter/text 加权规则处理。不要用普通 `len()` 估算；以 CLI 校验和 `--prepare-only` 打印的计数为准。

**图片与封面**：本地 JPEG/PNG（GIF 按 CLI 校验），单张建议 ≤5 MB；单条推文最多 4 张；Article 段间配图按原稿顺序上传，封面建议 16:9（如 1920×1080）。不接受远端图片 URL 或 data URL，除非 CLI `--help` 明确声明支持。

**定时**：只有用户明确要求定时时才传 `--schedule "YYYY-MM-DD HH:MM"`；时间按**北京时间 Asia/Shanghai（UTC+8）**解释，缺失具体时间或有歧义时先问用户，不擅自取整或改成立即发布；平台允许的排期窗口以 CLI 提交前校验为准。

## 文章示例

正文 Markdown（`--title` 单独填写，正文从引子开始，不要把一级标题再写一遍）：

```markdown
> 测试机：RTX 5070 12GB · ComfyUI 0.45.1

引子段落……

![角色设定图](images/03-reference-character.jpg)

小节正文……
```

```powershell
sau x upload-article --account creator --title "文章标题" --content-file "文章.md" --cover "images/01-cover.jpg" --prepare-only
```

## 推文 / Thread 示例

单条图文推文：

```powershell
sau x upload-post --account creator --text "同一角色、同一提示词，3 个本地出图模型实测。" --image images/04-compare-case01.jpg --alt "三模型并排对比"
```

Thread 原稿（`---` 单独成行分隔每条推文；图片写在所属推文段落中）：

```markdown
同一角色、同一提示词，3 个本地出图模型实测。

![三模型并排对比](images/04-compare-case01.jpg)

---

先说结论：画质最好、构图最贴提示词的方案单张约 66 秒；最快最干净的方案约 17 秒/张。

---

折中方案约 29 秒/张，叙事到位但个别镜头出现乱码招牌。完整对比：https://blog.yoo.im/blogs/example
```

```powershell
sau x upload-thread --account creator --content-file "thread.md" --prepare-only
```

## 结果与核验

- 结果 JSON 路径由命令输出（通常位于账号目录的 `x_results/`），保留命令输出、结果 JSON 与截图。
- `prepared` 仅表示表单已填好/草稿已建，**不表示发表成功**；`published` 需包含平台确认与原作品链接（`url` / `urls` / `post_ids`）。
- Thread 中途失败可能返回 `partial_published`：以结果里的已发 `post_ids` 与 `urls` 为准，不要整串重跑。
- `submission_unknown` 或超时：先执行 `sau x verify --account <name> --result "本次结果.json"`，或到账号主页/后台按标题、正文与提交时间核查；未查明前不要重发，避免重复作品。
- 只有平台页面或接口给出本次提交的成功证据才报告已发布；状态不明时如实说明“结果未知，待核查”。

## 参考文档

- 运行前提：`references/runtime-requirements.md`
- CLI 契约与结果字段：`references/cli-contract.md`
- 故障排查：`references/troubleshooting.md`
- 示例脚本（复制用，非运行时依赖）：`scripts/examples/x_commands.sh`、`x_commands.ps1`、`x_cli_template.py`、`x_thread_example.md`
