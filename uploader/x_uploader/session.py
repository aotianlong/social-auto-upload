"""X 登录会话、身份绑定与浏览器任务辅助。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from patchright.async_api import Page, async_playwright, expect

from uploader.x_uploader.constants import TIMEZONE, X_HOME_URL, X_LOGIN_URL
from uploader.x_uploader.result import (
    XError,
    capture_debug_screenshot,
    fail_result,
    write_result,
)

try:
    from conf import LOCAL_CHROME_PATH
except ImportError:
    LOCAL_CHROME_PATH = ""
try:
    from conf import BROWSER_LAUNCH_ARGS
except ImportError:
    BROWSER_LAUNCH_ARGS = []

PROFILE_LINK_SELECTOR = 'a[data-testid="AppTabBar_Profile_Link"]'
ACCOUNT_SWITCHER_SELECTOR = '[data-testid="SideNav_AccountSwitcher_Button"]'


def resolve_proxy(proxy: str | None = None) -> str | None:
    return (proxy or "").strip() or (os.environ.get("SAU_X_PROXY") or "").strip() or None


def browser_launch_kwargs(headless: bool) -> dict:
    kwargs = {
        "executable_path": LOCAL_CHROME_PATH or None,
        "channel": "chrome",
        "headless": headless,
    }
    if BROWSER_LAUNCH_ARGS:
        kwargs["args"] = list(BROWSER_LAUNCH_ARGS)
    return kwargs


def x_context_kwargs(
    account_file: str | Path | None = None, proxy: str | None = None
) -> dict:
    kwargs: dict = {"timezone_id": TIMEZONE, "locale": "en-US"}
    if account_file is not None:
        kwargs["storage_state"] = str(account_file)
    server = resolve_proxy(proxy)
    if server:
        kwargs["proxy"] = {"server": server}
    return kwargs


def is_x_login_url(url: str) -> bool:
    path = urlsplit(url).path.lower()
    if path.startswith("/login") or path.startswith("/account/access"):
        return True
    return any(
        part in path
        for part in (
            "/i/flow/login",
            "/i/flow/signup",
            "/i/flow/consent",
        )
    )


def normalize_expected_name(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lstrip("@").lower()
    if not cleaned:
        raise XError("handle_mismatch", "--expected-name 不能为空")
    return cleaned


async def read_x_identity(page: Page) -> dict:
    """从主页侧栏入口读取当前登录账号 handle 与显示名。"""
    link = page.locator(PROFILE_LINK_SELECTOR).first
    await expect(link).to_be_visible(timeout=30000)
    href = (await link.get_attribute("href") or "").strip()
    path = urlsplit(href).path if "://" in href else href
    segments = [segment for segment in path.split("/") if segment]
    username = segments[0].lstrip("@") if segments else ""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,20}", username):
        raise RuntimeError("X 页面没有可读取的当前账号 handle")
    display_name = ""
    switcher = page.locator(ACCOUNT_SWITCHER_SELECTOR)
    if await switcher.count():
        try:
            label = await switcher.first.inner_text(timeout=3000)
        except Exception:
            label = ""
        for line in label.splitlines():
            cleaned = line.strip()
            if not cleaned or cleaned.startswith("@"):
                continue
            display_name = cleaned
            break
    return {
        "handle": f"@{username}",
        "username": username,
        "display_name": display_name or f"@{username}",
    }


def load_x_identity(account_file: str | Path) -> dict:
    identity_file = Path(account_file).with_suffix(".identity.json")
    if not identity_file.is_file():
        raise XError(
            "login_required",
            f"X 账号绑定缺失，请重新执行 sau x login: {identity_file}",
        )
    try:
        identity = json.loads(identity_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise XError(
            "login_required", f"X 账号绑定文件损坏，请重新执行 sau x login: {exc}"
        ) from exc
    if not identity.get("username") or not identity.get("handle"):
        raise XError(
            "login_required",
            f"X 账号绑定不完整，请重新执行 sau x login: {identity_file}",
        )
    return identity


async def login_x_account(
    account_file: str | Path,
    timeout: int = 600,
    expected_name: str | None = None,
    headless: bool = False,
    proxy: str | None = None,
) -> dict:
    """在可见 Chrome 完成登录，核对后保存本地 storage state 与身份绑定。"""
    if timeout <= 0:
        raise ValueError("登录期限必须大于 0 秒")
    expected_username = normalize_expected_name(expected_name)
    account_file = Path(account_file).expanduser().resolve()
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**browser_launch_kwargs(headless))
        try:
            context = await browser.new_context(**x_context_kwargs(None, proxy))
            page = await context.new_page()
            await page.goto(
                X_LOGIN_URL, wait_until="domcontentloaded", timeout=45000
            )
            print(
                "请在打开的 Chrome 中完成 X 登录；账号密码、2FA 与验证码直接在网页输入。",
                flush=True,
            )
            try:
                await page.locator(PROFILE_LINK_SELECTOR).first.wait_for(
                    state="visible", timeout=timeout * 1000
                )
            except Exception as exc:
                raise RuntimeError(f"等待 X 登录完成超时: {exc}") from exc
            identity = await read_x_identity(page)
            if (
                expected_username
                and identity["username"].lower() != expected_username
            ):
                raise XError(
                    "handle_mismatch",
                    f"实际登录账号 {identity['handle']} 与 --expected-name "
                    f"{expected_name} 不一致，未保存本地会话",
                )
            binding = account_file.with_suffix(".identity.json")
            if binding.is_file():
                bound = load_x_identity(account_file)
                if bound.get("username", "").lower() != identity["username"].lower():
                    raise XError(
                        "handle_mismatch",
                        f"当前 X 账号 {identity['handle']} 与已绑定会话 "
                        f"{bound.get('handle')} 不同，请使用新的 --account",
                    )
            account_file.parent.mkdir(parents=True, exist_ok=True)
            await context.storage_state(path=str(account_file))
            binding.write_text(
                json.dumps(identity, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return {
                "success": True,
                "valid": True,
                "account_file": str(account_file),
                **identity,
            }
        finally:
            await browser.close()


async def check_x_account(
    account_file: str | Path,
    headless: bool = True,
    proxy: str | None = None,
) -> dict:
    """检查本地会话；仅在明确回到登录路径时判定失效。"""
    account_file = Path(account_file).expanduser().resolve()
    if not account_file.is_file():
        return {
            "valid": False,
            "handle": None,
            "display_name": None,
            "error_code": "login_required",
            "error": "本地 X 会话不存在，请先执行 sau x login",
        }
    expected = load_x_identity(account_file)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**browser_launch_kwargs(headless))
        try:
            context = await browser.new_context(
                **x_context_kwargs(account_file, proxy)
            )
            page = await context.new_page()
            response = await page.goto(
                X_HOME_URL, wait_until="domcontentloaded", timeout=45000
            )
            if is_x_login_url(page.url):
                return {
                    "valid": False,
                    "handle": expected.get("handle"),
                    "display_name": expected.get("display_name"),
                    "error_code": "cookie_expired",
                    "error": "X 登录态已失效，请重新执行 sau x login",
                }
            if response is not None and response.status >= 400:
                raise RuntimeError(f"X 首页访问失败，HTTP {response.status}")
            try:
                actual = await read_x_identity(page)
            except Exception:
                if is_x_login_url(page.url):
                    return {
                        "valid": False,
                        "handle": expected.get("handle"),
                        "display_name": expected.get("display_name"),
                        "error_code": "cookie_expired",
                        "error": "X 登录态已失效，请重新执行 sau x login",
                    }
                raise
            if actual["username"].lower() != expected["username"].lower():
                raise XError(
                    "handle_mismatch",
                    f"X 当前账号 {actual['handle']} 与本地绑定 "
                    f"{expected.get('handle')} 不一致",
                )
            return {
                "valid": True,
                "handle": actual["handle"],
                "display_name": actual["display_name"],
                "username": actual["username"],
                "account_file": str(account_file),
            }
        finally:
            await browser.close()


async def _apply_task_error(
    exc: Exception,
    result: dict,
    result_file: Path,
    page: Page | None,
    debug: bool,
    state: dict,
) -> None:
    fail_result(result, exc, submitted=bool(state.get("submitted")))
    if debug and page is not None:
        screenshot = await capture_debug_screenshot(page, result_file)
        if screenshot:
            result.setdefault("screenshots", []).append(screenshot)
    write_result(result_file, result)


async def run_x_browser_task(
    account_file: Path,
    result_file: Path,
    result: dict,
    state: dict,
    body,
    *,
    headless: bool = True,
    proxy: str | None = None,
    debug: bool = False,
) -> None:
    """创建带本地会话的上下文并执行 body(context, page)；统一错误落盘。"""
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                **browser_launch_kwargs(headless)
            )
            page = None
            try:
                context = await browser.new_context(
                    **x_context_kwargs(account_file, proxy)
                )
                page = await context.new_page()
                await body(context, page)
            except Exception as exc:
                await _apply_task_error(
                    exc, result, result_file, page, debug, state
                )
            finally:
                try:
                    await browser.close()
                except Exception:
                    pass
    except Exception as exc:
        await _apply_task_error(exc, result, result_file, None, debug, state)
