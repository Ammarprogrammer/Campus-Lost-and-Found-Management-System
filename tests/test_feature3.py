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

SEED_ITEMS = [
    {"type": "lost", "title": "Silver Laptop", "category": "Electronics", "location": "Lab", "date_lost_found": "2026-12-20", "description": "Silver laptop left in the computer lab near window."},
    {"type": "found", "title": "Physics Textbook", "category": "Books", "location": "Library", "date_lost_found": "2026-12-21", "description": "Found a physics textbook on the second floor reading table."},
    {"type": "found", "title": "Hostel Room Keys", "category": "Keys", "location": "Cafeteria", "date_lost_found": "2026-12-22", "description": "Key ring with a blue tag found near cafeteria entrance."},
    {"type": "lost", "title": "Blue Backpack", "category": "Bags", "location": "Ground", "date_lost_found": "2026-12-23", "description": "Blue backpack with a football keychain."},
]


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


def titles_on_page(page):
    return [el.inner_text().strip() for el in page.locator(".item-title").all()]


def cleanup_test_user_and_items():
    sb = get_supabase()
    user_rows = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data
    if not user_rows:
        return
    user_id = user_rows[0]["id"]
    items = sb.table("items").select("id,photo_path").eq("user_id", user_id).execute().data or []
    for it in items:
        sb.table("claims").delete().eq("item_id", it["id"]).execute()
        try:
            delete_item_photo(it.get("photo_path"))
        except Exception:
            pass
        sb.table("items").delete().eq("id", it["id"]).execute()
    sb.table("users").delete().eq("id", user_id).execute()


def main():
    if not TEST_USER["email"] or not TEST_USER["password"]:
        print("Missing TEST_USER_EMAIL/TEST_USER_PASSWORD in .env")
        return 2

    tmp_dir = ROOT / "tests" / "tmp_files"
    tmp_dir.mkdir(exist_ok=True)
    valid_png = tmp_dir / "valid.png"
    valid_png.write_bytes(PNG_BYTES)

    cleanup_test_user_and_items()
    server = start_server()
    results = []
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=120)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda msg: console_errors.append(f"[{msg.type}]{msg.text}") if msg.type in ("error", "warning") else None)
            page.on("requestfailed", lambda req: console_errors.append(f"[requestfailed]{req.url}::{req.failure}"))

            # register + login
            page.goto(BASE_URL + "/register")
            for k, v in [("name", TEST_USER["name"]), ("roll_no", TEST_USER["roll_no"]), ("email", TEST_USER["email"]), ("password", TEST_USER["password"]), ("confirm_password", TEST_USER["password"])]:
                page.fill(f'input[name="{k}"]', v)
            page.click('button:has-text("Register")')
            page.wait_for_load_state("networkidle")
            for k, v in [("email", TEST_USER["email"]), ("password", TEST_USER["password"])]:
                page.fill(f'input[name="{k}"]', v)
            page.click('button:has-text("Login")')
            page.wait_for_load_state("networkidle")

            # seed items through the real report form
            for it in SEED_ITEMS:
                page.goto(BASE_URL + "/report")
                page.select_option('select[name="type"]', it["type"])
                page.fill('input[name="title"]', it["title"])
                page.select_option('select[name="category"]', it["category"])
                page.select_option('select[name="location"]', it["location"])
                page.fill('input[name="date_lost_found"]', it["date_lost_found"])
                page.fill('textarea[name="description"]', it["description"])
                page.set_input_files('input[name="photo"]', str(valid_png))
                page.click('button:has-text("Submit Report")')
                page.wait_for_load_state("networkidle")

            # mark one item as Returned via DB (admin action is later feature; test data setup only)
            sb = get_supabase()
            user_id = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data[0]["id"]
            returned_item = sb.table("items").select("id").eq("user_id", user_id).eq("title", "Blue Backpack").limit(1).execute().data[0]
            sb.table("items").update({"status": "Returned"}).eq("id", returned_item["id"]).execute()

            # default: Open only
            page.goto(BASE_URL + "/")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            expected_open = {"Silver Laptop", "Physics Textbook", "Hostel Room Keys"}
            record(results, "Default shows Open items only", expected_open.issubset(set(titles)) and "Blue Backpack" not in titles, str(titles))
            record(results, "All 3 Open items shown", expected_open.issubset(set(titles)), str(titles))
            snap(page, "f3_home_default", 1280, 900)
            snap(page, "f3_home_default", 375, 812)

            # status = Returned
            page.goto(BASE_URL + "/?status=Returned")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Status Returned shows returned items", "Blue Backpack" in titles, str(titles))

            # status = All
            page.goto(BASE_URL + "/?status=All")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Status All shows all 4 items", {"Silver Laptop", "Physics Textbook", "Hostel Room Keys", "Blue Backpack"}.issubset(set(titles)), str(titles))
            snap(page, "f3_home_all", 1280, 900)

            # search by title (case-insensitive)
            page.goto(BASE_URL + "/?status=All&q=laptop")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Search by title matches case-insensitively", titles == ["Silver Laptop"], str(titles))

            # search by description
            page.goto(BASE_URL + "/?status=All&q=keychain")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Search by description works", titles == ["Blue Backpack"], str(titles))

            # search by location
            page.goto(BASE_URL + "/?status=All&q=Lab")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Search by location works", titles == ["Silver Laptop"], str(titles))

            # search no match
            page.goto(BASE_URL + "/?status=All&q=nonexistent-xyz")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Search with no match shows empty state", len(titles) == 0 and "No items found" in page.content(), str(titles))
            snap(page, "f3_home_no_match", 375, 812)

            # type filter
            page.goto(BASE_URL + "/?status=All&type=found")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Filter type=found works", {"Physics Textbook", "Hostel Room Keys"}.issubset(set(titles)), str(titles))

            # category filter
            page.goto(BASE_URL + "/?status=All&category=Keys")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Filter category=Keys works", "Hostel Room Keys" in titles, str(titles))

            # location filter
            page.goto(BASE_URL + "/?status=All&location=Library")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Filter location=Library works", "Physics Textbook" in titles, str(titles))

            # combined filters via form UI
            page.goto(BASE_URL + "/?status=All")
            page.set_viewport_size({"width": 1280, "height": 900})
            page.fill('input[name="q"]:visible', "found")
            page.select_option('select[name="type"]:visible', "found")
            page.select_option('select[name="category"]:visible', "Books")
            page.select_option('select[name="location"]:visible', "Library")
            page.select_option('select[name="status"]:visible', "All")
            page.locator('button:has-text("Apply"):visible').click()
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Combined search + filters via UI", "Physics Textbook" in titles, str(titles))
            snap(page, "f3_home_filtered", 1280, 900)
            snap(page, "f3_home_filtered", 375, 812)

            # wrong / invalid filter values (server-side)
            page.goto(BASE_URL + "/?status=Hacked&type=invalid&category=NotACat&location=Nowhere")
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Invalid filter values safely ignored", expected_open.issubset(set(titles)) and "Blue Backpack" not in titles, str(titles))

            # reset link
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(BASE_URL + "/?status=All&type=found")
            page.locator('a:has-text("Reset"):visible').click()
            page.wait_for_load_state("networkidle")
            titles = titles_on_page(page)
            record(results, "Reset restores default Open view", expected_open.issubset(set(titles)) and "Blue Backpack" not in titles, str(titles))

            # signed URLs load for each seeded test card, regardless of unrelated database data
            loaded = {
                title: page.locator(".item-card").filter(has_text=title).locator("img.item-photo").evaluate("el => el.naturalWidth > 0")
                for title in expected_open
            }
            record(results, "All card photos load via signed URLs", all(loaded.values()), str(loaded))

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

    try:
        cleanup_test_user_and_items()
    except Exception as e:
        print(f"[WARN] cleanup failed: {e}")

    benign = ["favicon.ico", "DevTools"]
    severe_console = [m for m in console_errors if not any(b.lower() in m.lower() for b in benign)]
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
    for l in lines[-25:]:
        print(l)
    return 0 if failed == 0 and len(page_errors) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
