import os
import sys
import time
import subprocess
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(line_buffering=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from db import get_supabase  # noqa: E402

BASE_URL = "http://127.0.0.1:5001"
SCREEN_DIR = ROOT / "screenshots"
SCREEN_DIR.mkdir(exist_ok=True)

TEST_USER = {
    "name": os.getenv("TEST_USER_NAME", "Test Student").strip(),
    "roll_no": os.getenv("TEST_USER_ROLL", "2024F-CS-001").strip().upper(),
    "email": os.getenv("TEST_USER_EMAIL", "").strip().lower(),
    "password": os.getenv("TEST_USER_PASSWORD", ""),
}
BAD_ROLL = "BAD-ROLL"


def wait_for_server(url, timeout=20):
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def start_server():
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PORT"] = "5001"
    env["FLASK_DEBUG"] = "0"
    proc = subprocess.Popen(
        [str(ROOT / "venv" / "Scripts" / "python.exe"), "app.py"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    if not wait_for_server(BASE_URL):
        out = ""
        try:
            out = proc.stdout.read(timeout=2) or ""
        except Exception:
            pass
        proc.kill()
        raise RuntimeError("Server did not start.\n" + out)
    return proc


def snap(page, name, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(300)
    path = SCREEN_DIR / f"{name}_{width}.png"
    page.screenshot(path=str(path), full_page=True)
    return path


def record(result, name, ok, detail=""):
    result.append({"name": name, "ok": ok, "detail": detail})
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}" + (f" :: {detail}" if detail else ""))


def cleanup_test_user():
    # only deletes the specific test user from .env (test data)
    sb = get_supabase()
    sb.table("users").delete().eq("email", TEST_USER["email"]).execute()


def main():
    if not TEST_USER["email"] or not TEST_USER["password"]:
        print("Missing TEST_USER_EMAIL/TEST_USER_PASSWORD in .env")
        return 2

    # clean only our test account so test is repeatable
    cleanup_test_user()

    server = start_server()
    results = []
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=200)
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            page = context.new_page()

            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda msg: console_errors.append(f"[{msg.type}]{msg.text}") if msg.type in ("error", "warning") else None)
            page.on("requestfailed", lambda req: console_errors.append(f"[requestfailed]{req.url}::{req.failure}"))

            # 1) protected page redirect
            page.goto(BASE_URL + "/")
            page.wait_for_load_state("networkidle")
            record(results, "Protected home redirects to login", page.url.endswith("/login"), page.url)
            snap(page, "f1_login_redirect", 1280, 800)
            snap(page, "f1_login_redirect", 375, 812)

            # 2) register page loads
            page.goto(BASE_URL + "/register")
            record(results, "Register page loads", page.locator("h1").inner_text().strip() == "Create Account")

            # 3) invalid register - missing/short/bad roll
            page.fill('input[name="name"]', "T")
            page.fill('input[name="roll_no"]', BAD_ROLL)
            page.fill('input[name="email"]', "bad-email")
            page.fill('input[name="password"]', "short")
            page.fill('input[name="confirm_password"]', "short")
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            body = page.content()
            bad_roll_ok = "Roll number must follow" in body
            short_pw_ok = "Password must be at least 8 characters" in body
            record(results, "Invalid register shows bad roll error", bad_roll_ok)
            record(results, "Invalid register shows short password error", short_pw_ok)
            snap(page, "f1_register_invalid", 1280, 800)
            snap(page, "f1_register_invalid", 375, 812)

            # 4) valid register
            page.goto(BASE_URL + "/register")
            page.fill('input[name="name"]', TEST_USER["name"])
            page.fill('input[name="roll_no"]', TEST_USER["roll_no"])
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.fill('input[name="confirm_password"]', TEST_USER["password"])
            snap(page, "f1_register_filled", 1280, 800)
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Valid register redirects to login", page.url.endswith("/login"), page.url)
            record(results, "Register success message shown", "Registration successful" in page.content())
            snap(page, "f1_register_success", 1280, 800)
            snap(page, "f1_register_success", 375, 812)

            # verify hashed password in DB
            sb = get_supabase()
            user_rows = sb.table("users").select("id,name,email,roll_no,password_hash,is_admin").eq("email", TEST_USER["email"]).limit(1).execute().data
            user = user_rows[0] if user_rows else None
            record(results, "User created in DB", bool(user))
            if user:
                record(results, "Password stored hashed (not plain)", user["password_hash"] != TEST_USER["password"] and user["password_hash"].startswith("scrypt:"))
                record(results, "Roll stored uppercase/normalized", user["roll_no"] == TEST_USER["roll_no"])

            # 5) duplicate email
            page.goto(BASE_URL + "/register")
            page.fill('input[name="name"]', "Another Name")
            page.fill('input[name="roll_no"]', "2025S-EE-999")
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.fill('input[name="confirm_password"]', TEST_USER["password"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Duplicate email rejected", "email is already registered" in page.content().lower())

            # 6) duplicate roll
            page.goto(BASE_URL + "/register")
            page.fill('input[name="name"]', "Another Name")
            page.fill('input[name="roll_no"]', TEST_USER["roll_no"])
            page.fill('input[name="email"]', "other_" + TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.fill('input[name="confirm_password"]', TEST_USER["password"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Duplicate roll rejected", "roll number is already registered" in page.content().lower())

            # 7) login wrong password
            page.goto(BASE_URL + "/login")
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', "WrongPass123")
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Wrong password rejected", "Invalid email or password" in page.content())
            snap(page, "f1_login_wrong_password", 1280, 800)

            # 8) login success
            page.goto(BASE_URL + "/login")
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Valid login redirects to home", page.url.rstrip("/").endswith(":5000") or page.url.endswith("/"), page.url)
            record(results, "Login success message shown", "Logged in successfully" in page.content())
            record(results, "User name shown in nav", TEST_USER["name"] in page.content())
            snap(page, "f1_home_logged_in", 1280, 800)
            snap(page, "f1_home_logged_in", 375, 812)

            # 9) logout
            page.locator("#menu-toggle").focus()
            page.keyboard.press("Space")
            page.wait_for_timeout(350)
            page.click('button.link-button:has-text("Logout")')
            page.wait_for_load_state("networkidle")
            record(results, "Logout redirects to login", page.url.endswith("/login"), page.url)
            record(results, "Logout message shown", "logged out" in page.content().lower())
            snap(page, "f1_logged_out", 1280, 800)

            # 10) protected page after logout
            page.goto(BASE_URL + "/")
            page.wait_for_load_state("networkidle")
            record(results, "Protected home redirects after logout", page.url.endswith("/login"), page.url)

            # 11) CSRF missing token
            # use a fresh context with no session cookie carrying token? easier: post via request context
            api = context.request
            resp = api.post(BASE_URL + "/login", form={"email": TEST_USER["email"], "password": TEST_USER["password"]})
            record(results, "POST without CSRF token rejected", resp.status == 400, f"status={resp.status}")

            context.close()
            browser.close()

    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
        out = ""
        try:
            out = server.stdout.read() or ""
        except Exception:
            pass

    # filter benign console messages
    benign_patterns = ["favicon.ico", "DevTools"]
    severe_console = [m for m in console_errors if not any(b.lower() in m.lower() for b in benign_patterns)]
    severe_page = page_errors

    passed = sum(1 for r in results if r["ok"])
    failed = sum(1 for r in results if not r["ok"])
    print(f"\n=== RESULTS: {passed} passed, {failed} failed ===")
    for r in results:
        print(f"{'PASS' if r['ok'] else 'FAIL'} | {r['name']} | {r['detail']}")

    print(f"\nConsole errors/warnings ({len(severe_console)}):")
    for m in severe_console[:20]:
        print(m)
    print(f"Page errors ({len(severe_page)}):")
    for m in severe_page[:20]:
        print(m)

    # show server output tail for debugging
    lines = [l for l in out.splitlines() if l.strip()]
    print("\nServer log tail:")
    for l in lines[-30:]:
        print(l)

    return 0 if failed == 0 and len(severe_page) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
