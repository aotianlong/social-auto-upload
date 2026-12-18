# 运行前提 — `sau x`

## 1. `sau` 与 X 子命令

先在当前 shell 验证：

```bash
sau --version
sau x --help
sau x upload-article --help
```

- **如果 `sau` 命令不存在**：不要假装已执行；告知用户当前环境未安装 `social-auto-upload`，并停止。
- **如果 `sau x --help` 报错 / 没有 `x` 子命令**：说明当前安装的 `social-auto-upload` 尚未集成 X（Twitter）支持。不要虚构 `sau x ...` 参数，不要自行改用网页脚本、第三方接口或浏览器自动化代发；如用户同意改用别的方案，再单独确认账号、发布形态与内容后执行。
- 在 Windows 未加入 PATH 时，可在 social-auto-upload 仓库根目录使用 `.\.venv\Scripts\sau.exe`，或 `uv run sau x ...`；以用户环境的实际入口为准。

## 2. Markdown 正文渲染

如果命令以 Markdown 作为输入（`upload-article`、`upload-thread` 的原稿图片语法解析），首次使用或环境升级后先执行：

```bash
sau article setup
```

该命令准备仓库的 Markdown 渲染依赖；HTML/TXT 不受影响。正文里的相对图片路径从 `--content-file` 所在目录解析。

## 3. 浏览器与登录会话

- 默认使用可见 Chrome 登录，由用户本人在平台页面输入账号密码、2FA、验证码或扫码；不要索取或保存密码。
- 会话保存在本地账号目录（如 `cookies/`），不要读取、复制、提交 cookie 文件，也不要提交到 git。
- `--headless` 仅在用户明确要求或已确认该账号可无头运行时使用。
- `check` 只验证会话与登录 handle；它不代表账号具备 Article（Premium+）权限。

## 4. 账号能力

- **X Article（`upload-article`）** 需要账号具备 X Articles（Premium+）权限；无权限时命令应在提交前返回 `article_not_available`，不要自动改用 Thread，除非用户确认。
- **Thread / 单条推文 / 视频** 使用标准发帖能力；视频时长与体积限制随账号权限变化，以 CLI 提交前校验为准。
- 发布前核对并打印登录 handle，与用户指定账号不一致时停止。

## 5. 本地文件要求

- 正文：UTF-8 Markdown 文件（Article / Thread）；`--title`、`--text` 为单行/短文本参数，长文放文件里，不要拼进命令行。
- 图片：本地 JPEG/PNG（GIF 以 CLI 校验为准），使用绝对路径或相对原稿目录的相对路径；不接受远端 URL / data URL。
- 视频：本地 MP4/MOV（H.264/AAC），≤512 MB；详见 `cli-contract.md`。
- 账号与素材路径需可被当前命令读取；不同机器的浏览器会话不通用。

## 6. 发布范围与合规

- 只发布用户明确指定的 X 内容；发布前与用户确认账号、内容类型、正文/标题、图片顺序与 alt、封面、可见范围、立即或定时方式。
- 含 AI 生成图片/视频/配音的内容，按账号运营者的披露要求或用户指定文案标注；不要伪造原创、引用或他人身份。
- 不把调试日志或截图中包含的 cookie、令牌、私信内容贴到公开渠道。

## 7. 依赖与回退

- 命令失败先看 `troubleshooting.md`；若 `sau x` 缺失，交付可选替代方案前必须先征得用户同意。
- 只有在命令或平台页面给出本次提交的成功证据时才能报告已发布；超时/结果未知按核验流程处理，不盲目重发。
