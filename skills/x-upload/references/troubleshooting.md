# 故障排查 — `sau x`

| 现象 / 错误 | 可能原因 | 处理 |
| --- | --- | --- |
| `sau: command not found` | 当前环境未安装 social-auto-upload，或未加入 PATH | 不伪造执行；告知用户未安装。Windows 可在仓库根目录用 `.\.venv\Scripts\sau.exe`，或按仓库说明配置 PATH / 使用 `uv run sau`。 |
| `x` 不是已知子命令 / `sau x --help` 失败 | 当前 social-auto-upload 版本尚未包含 X CLI | 如实告知「当前安装不支持 `sau x`」并停止。不要虚构参数或擅自改用其他脚本/接口发布；如需替代方案先征得用户明确同意。 |
| `login_required` / `cookie_expired` / 页面跳转到登录页 | 本地会话不存在或已过期 | 重新执行 `sau x login --account <name>`，在可见 Chrome 由用户本人登录（2FA/验证码/扫码由用户完成）。不要读取或手改 cookie 文件。 |
| `handle_mismatch` / `--expected-name` 失败 | 登录到另一个 X 账号 | 停止，展示当前登录 handle 与期望 handle；由用户确认后切换正确账号再操作。 |
| `article_not_available` / 找不到 Articles 入口 | 账号不具备 X Articles（Premium+）权限 | 不自动降级；向用户说明需要 Premium+，询问是否改用 `upload-thread`（图文 Thread）发布。 |
| `text_too_long` | 单条推文超过 280 加权字符（CJK 计 2、URL 计 23） | 查看 CLI 输出的加权计数与分段位置；改写、删减或拆成 Thread（`---` 分隔），不要依赖自动截断。 |
| `media_limit` / `image_invalid` | 单条推文超过 4 张图；文件不是 JPEG/PNG（或 GIF 不支持）；路径不存在；文件过大 | 检查 `--image` 数量与顺序；图片放本地并用相对原稿路径的 Markdown 语法；压缩到建议 ≤5 MB；把多余图片移到下一条 Thread。 |
| `alt_mismatch` | `--alt` 数量与 `--image` 不一致 | 按图片顺序补齐或删除 alt；不要留空白占位。 |
| `video_too_large` / `video_encode_failed` / `duration_not_allowed` | 视频超过账号时长/体积上限、编码不受支持或转码失败 | 转成 H.264/AAC 的 MP4（≤512 MB）；确认账号允许的时长上限；先剪短或降码率后重试；保留原始错误。 |
| `schedule_invalid` | 定时格式不对、按北京时间解释后不在平台允许窗口内、或有歧义 | 只在用户明确要求定时时使用 `YYYY-MM-DD HH:MM`（Asia/Shanghai UTC+8）；向用户说明解释后的时间与允许窗口；不要擅自改成立即发布。 |
| `reply_target_not_found` / `quote_url_invalid` | 被回复/引用推文不存在、不可访问或 URL 无效 | 让用户确认原推文链接或取消 `--reply-to` / `--quote-url`；不要伪造目标。 |
| 流程中断 / 超时 / `submission_unknown` | 已提交但未取得平台确认（网络、页面变更、人工验证拦截、浏览器断开） | **不要重试或重新点击发布**。先执行 `sau x verify --account <name> --result <结果.json>` 只读核对，或到账号主页/后台按正文/标题与时间核查；确认不存在后才考虑重新提交。 |
| `partial_published` | Thread 中间某条失败或状态未知 | 查看结果 JSON 中已成功的 `post_ids` / `urls`；不要整串重跑。先核对已发条目，再手动补发后续或删掉重复后处理。 |
| 人机验证 / 二次确认弹窗 / 页面结构变化 | X 风控或页面改版 | 停止自动操作，保留截图与错误；由用户在可见浏览器中完成验证或确认；不要循环点击绕过风控。 |
| 网络超时或 403/429 | 代理、IP 限流、会话异常 | 保留具体错误；检查是否需要 `--proxy` 或稍后重试；**不要据此断言 cookie 一定失效**；重试发布前先确认上一次没有成功。 |

## 通用原则

- 提交前问题（校验失败、草稿预填）可以修正输入后重试；提交后结果未知一律先核验原作品，不盲目重发。
- 保留每次命令的结果 JSON、控制台输出与截图，并记录使用的正文/图片版本；核验与后续处理都以这些记录为准。
- 只做用户明确要求的操作：不擅自删除推文、不修改他人内容、不批量重发。
