"""Copy-and-edit example: drive the `sau x` CLI through subprocess.

Run `sau x --help` first and adjust flags to the installed CLI. Commands may create
real posts/articles when `--prepare-only` is removed.
"""
from subprocess import run

ACCOUNT = "account_a"

commands = [
    ["sau", "x", "login", "--account", ACCOUNT, "--expected-name", "@your_handle"],
    ["sau", "x", "check", "--account", ACCOUNT],
    [
        "sau", "x", "upload-article", "--account", ACCOUNT,
        "--title", "同一角色、同一提示词：3 个本地出图模型实测",
        "--content-file", "articles/demo.md",
        "--cover", "articles/images/01-cover.jpg",
        "--prepare-only",
    ],
    [
        "sau", "x", "upload-post", "--account", ACCOUNT,
        "--text", "同一角色、同一提示词，3 个本地出图模型实测。",
        "--image", "articles/images/04-compare-case01.jpg",
        "--alt", "三模型并排对比",
        "--prepare-only",
    ],
    [
        "sau", "x", "upload-thread", "--account", ACCOUNT,
        "--content-file", "articles/thread.md",
        "--prepare-only",
    ],
    [
        "sau", "x", "upload-video", "--account", ACCOUNT,
        "--file", "videos/demo.mp4",
        "--text", "本地 3D 卡通短片测试片段。",
        "--prepare-only",
    ],
    [
        "sau", "x", "verify", "--account", ACCOUNT,
        "--result", "cookies/x_results/demo-result.json",
    ],
]

for command in commands:
    run(command, check=True)
