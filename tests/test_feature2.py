import os
import sys
import time
import subprocess
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.stdout.reconfigure(line_buffering=True)
load_dotenv(ROOT / ".env")

from db import get_supabase, delete_item_photo  # noqa: E402
from test_images import PNG_BYTES  # noqa: E402

BASE_URL = "http://127.0.0.1:5001"
SCREEN_DIR = ROOT / "screenshots"
SCREEN_DIR.mkdir(exist_ok=True)

TEST_USER = {
    "name": os.getenv("TEST_USER_NAME", "Test Student").strip(),
    "roll_no": os.getenv("TEST_USER_ROLL", "2024F-CS-001").strip().upper(),
    "email": os.getenv("TEST_USER_EMAIL", "").strip().lower(),
    "password": os.getenv("TEST_USER_PASSWORD", ""),
}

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


def record(results, name, ok, detail=""):
    results.append({"name": name, "ok": ok, "detail": detail})
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}" + (f" :: {detail}" if detail else ""))


def cleanup_test_user_and_items():
    sb = get_supabase()
    user_rows = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data
    if not user_rows:
        return
    user_id = user_rows[0]["id"]
    items = sb.table("items").select("id,photo_path").eq("user_id", user_id).execute().data or []
    for it in items:
        # delete claims for test item (none expected now) then photo then item
        sb.table("claims").delete().eq("item_id", it["id"]).execute()
        try:
            delete_item_photo(it.get("photo_path"))
        except Exception:
            pass
        sb.table("items").delete().eq("id", it["id"]).execute()
    sb.table("users").delete().eq("id", user_id).execute()


def make_big_png(path: Path):
    # create a file > 2MB with png header + padding (invalid as real image but size check triggers)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + (b"0" * (2 * 1024 * 1024 + 100)))


def main():
    if not TEST_USER["email"] or not TEST_USER["password"]:
        print("Missing TEST_USER_EMAIL/TEST_USER_PASSWORD in .env")
        return 2

    tmp_dir = ROOT / "tests" / "tmp_files"
    tmp_dir.mkdir(exist_ok=True)
    valid_png = tmp_dir / "valid.png"
    valid_png.write_bytes(PNG_BYTES)
    bad_txt = tmp_dir / "bad.txt"
    bad_txt.write_text("not an image", encoding="utf-8")
    big_png = tmp_dir / "big.png"
    make_big_png(big_png)

    cleanup_test_user_and_items()

    server = start_server()
    results = []
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=150)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda msg: console_errors.append(f"[{msg.type}]{msg.text}") if msg.type in ("error", "warning") else None)
            page.on("requestfailed", lambda req: console_errors.append(f"[requestfailed]{req.url}::{req.failure}"))

            # register + login
            page.goto(BASE_URL + "/register")
            page.fill('input[name="name"]', TEST_USER["name"])
            page.fill('input[name="roll_no"]', TEST_USER["roll_no"])
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.fill('input[name="confirm_password"]', TEST_USER["password"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            page.fill('input[name="email"]', TEST_USER["email"])
            page.fill('input[name="password"]', TEST_USER["password"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            record(results, "Login for feature 2", page.url.rstrip("/").endswith(":5001"), page.url)

            # report page loads
            page.goto(BASE_URL + "/report")
            page.wait_for_load_state("networkidle")
            record(results, "Report page loads", page.locator("h1").inner_text().strip() == "Report a Lost or Found Item")
            snap(page, "f2_report_empty", 1280, 800)
            snap(page, "f2_report_empty", 375, 812)

            # invalid: missing photo and bad fields
            page.select_option('select[name="type"]', "lost")
            page.fill('input[name="title"]', "ab")
            page.select_option('select[name="category"]', "Books")
            page.select_option('select[name="location"]', "Library")
            page.fill('input[name="date_lost_found"]', "2099-01-01")
            page.fill('textarea[name="description"]', "bad")
            page.set_input_files('input[name="photo"]', str(bad_txt))
            page.click('button:has-text("Submit Report")')
            page.wait_for_load_state("networkidle")
            body = page.content()
            record(results, "Invalid report rejects bad title", "Title must be between 3 and 100 characters." in body)
            record(results, "Invalid report rejects future date", "Date lost/found cannot be in the future." in body)
            record(results, "Invalid report rejects short description", "Description must be between 5 and 500 characters." in body)
            record(results, "Invalid report rejects bad photo type", "Photo must be a JPG or PNG file." in body)
            snap(page, "f2_report_invalid", 1280, 800)
            snap(page, "f2_report_invalid", 375, 812)

            # invalid: big file
            page.goto(BASE_URL + "/report")
            page.select_option('select[name="type"]', "found")
            page.fill('input[name="title"]', "Blue Bottle")
            page.select_option('select[name="category"]', "Other")
            page.select_option('select[name="location"]', "Cafeteria")
            page.fill('input[name="date_lost_found"]', "2026-12-29")
            page.fill('textarea[name="description"]', "A blue water bottle found near cafeteria counter.")
            page.set_input_files('input[name="photo"]', str(big_png))
            page.click('button:has-text("Submit Report")')
            page.wait_for_load_state("networkidle")
            record(results, "Invalid report rejects >2MB photo", "Photo must be 2 MB or smaller." in page.content())
            snap(page, "f2_report_big_photo", 1280, 900)

            # valid report
            page.goto(BASE_URL + "/report")
            page.select_option('select[name="type"]', "found")
            page.fill('input[name="title"]', "Blue Water Bottle")
            page.select_option('select[name="category"]', "Other")
            page.select_option('select[name="location"]', "Cafeteria")
            page.fill('input[name="date_lost_found"]', "2026-12-29")
            page.fill('textarea[name="description"]', "A blue water bottle found near cafeteria counter. Has a sticker on it.")
            page.set_input_files('input[name="photo"]', str(valid_png))
            snap(page, "f2_report_filled", 1280, 900)
            page.click('button:has-text("Submit Report")')
            page.wait_for_load_state("networkidle")
            record(results, "Valid report redirects to home", page.url.rstrip("/").endswith(":5001") or page.url.endswith("/"), page.url)
            record(results, "Success message shown", "Item reported successfully." in page.content())
            snap(page, "f2_home_after_report", 1280, 900)
            snap(page, "f2_home_after_report", 375, 812)

            # verify item in DB and on page
            body = page.content()
            record(results, "Reported item title visible on home", "Blue Water Bottle" in body)
            record(results, "Reported item category visible", "Other" in body)
            record(results, "Reported item location visible", "Cafeteria" in body)

            sb = get_supabase()
            user_rows = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data
            user_id = user_rows[0]["id"]
            items = sb.table("items").select("*").eq("user_id", user_id).execute().data or []
            record(results, "Item saved in DB", len(items) == 1, f"count={len(items)}")
            if items:
                it = items[0]
                record(results, "Photo path stored", bool(it.get("photo_path")))
                record(results, "Status defaults to Open", it.get("status") == "Open")
                # signed url works
                photo_url = None
                try:
                    from db import get_signed_photo_url
                    photo_url = get_signed_photo_url(it["photo_path"])
                except Exception as e:
                    photo_url = None
                record(results, "Signed photo URL generated", bool(photo_url and photo_url.startswith("http")))

            # photo renders on page
            img = page.locator("img.item-photo").first
            record(results, "Photo image rendered on home", img.count() > 0)
            if img.count() > 0:
                natural_width = img.evaluate("el => el.naturalWidth")
                record(results, "Photo image loads (naturalWidth>0)", natural_width > 0, f"naturalWidth={natural_width}")

            # missing-photo server-side check via API-like POST (no file) - browser blocks required, so use request
            # do a logged-in request without photo
            api = context.request
            # get csrf from page
            page.goto(BASE_URL + "/report")
            csrf = page.input_value('input[name="csrf_token"]')
            resp = api.post(BASE_URL + "/report", multipart={
                "csrf_token": csrf,
                "type": "lost",
                "title": "Wallet",
                "category": "Bags",
                "location": "Library",
                "date_lost_found": "2026-12-20",
                "description": "Black wallet missing",
                # no photo
            })
            record(results, "Missing photo rejected server-side", resp.status == 400, f"status={resp.status}")
            body_text = resp.text()
            record(results, "Missing photo error message returned", "Photo is required" in body_text)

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

    # cleanup test data (items/photos/user) - only our test user
    try:
        cleanup_test_user_and_items()
    except Exception as e:
        print(f"[WARN] cleanup failed: {e}")

    benign_patterns = ["favicon.ico", "DevTools"]
    severe_console = [m for m in console_errors if not any(b.lower() in m.lower() for b in benign_patterns)]
    passed = sum(1 for r in results if r["ok"])
    failed = sum(1 for r in results if not r["ok"])
    print(f"\n=== RESULTS: {passed} passed, {failed} failed ===")
    for r in results:
        print(f"{'PASS' if r['ok'] else 'FAIL'} | {r['name']} | {r['detail']}")
    print(f"\nConsole errors/warnings ({len(severe_console)}):")
    for m in severe_console[:30]:
        print(m)
    print(f"Page errors ({len(page_errors)}):")
    for m in page_errors[:20]:
        print(m)
    lines = [l for l in out.splitlines() if l.strip()]
    print("\nServer log tail:")
    for l in lines[-30:]:
        print(l)
    return 0 if failed == 0 and len(page_errors) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
