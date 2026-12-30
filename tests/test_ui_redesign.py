import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.stdout.reconfigure(line_buffering=True)
load_dotenv(ROOT / ".env")

from db import delete_item_photo, get_supabase  # noqa: E402
from test_images import PNG_BYTES  # noqa: E402

BASE_URL = "http://127.0.0.1:5002"
SCREEN_DIR = ROOT / "screenshots" / "after"
SCREEN_DIR.mkdir(parents=True, exist_ok=True)

BASE_ROLL = os.getenv("TEST_USER_ROLL", "2024F-CS-001").strip().upper()
BASE_EMAIL = os.getenv("TEST_USER_EMAIL", "").strip().lower()
USERS = [
    {"name": "UI Test Owner", "roll_no": BASE_ROLL[:-3] + "981", "email": "ui_owner_" + BASE_EMAIL, "password": "UiOwnerPass123"},
    {"name": "UI Test Claimant", "roll_no": BASE_ROLL[:-3] + "982", "email": "ui_claimant_" + BASE_EMAIL, "password": "UiClaimPass123"},
    {"name": "UI Test Admin", "roll_no": BASE_ROLL[:-3] + "983", "email": "ui_admin_" + BASE_EMAIL, "password": "UiAdminPass123"},
    {"name": "UI Test Other", "roll_no": BASE_ROLL[:-3] + "984", "email": "ui_other_" + BASE_EMAIL, "password": "UiOtherPass123"},
]
TEST_IMAGE = ROOT / "tests" / "tmp_files" / "ui_redesign.png"
VIEWPORTS = [(1280, 900), (768, 900), (375, 812)]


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
    env["PORT"] = "5002"
    proc = subprocess.Popen(
        [str(ROOT / "venv" / "Scripts" / "python.exe"), "app.py"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    if not wait_for_server(BASE_URL + "/login"):
        proc.kill()
        raise RuntimeError("UI test server did not start")
    return proc


def cleanup():
    sb = get_supabase()
    for user in USERS:
        rows = sb.table("users").select("id").eq("email", user["email"]).limit(1).execute().data
        if not rows:
            continue
        user_id = rows[0]["id"]
        items = sb.table("items").select("id,photo_path").eq("user_id", user_id).execute().data or []
        for item in items:
            sb.table("claims").delete().eq("item_id", item["id"]).execute()
            if item.get("photo_path"):
                try:
                    delete_item_photo(item["photo_path"])
                except Exception:
                    pass
            sb.table("items").delete().eq("id", item["id"]).execute()
        sb.table("claims").delete().eq("claimant_user_id", user_id).execute()
        sb.table("users").delete().eq("id", user_id).execute()


def register_and_login(page, user):
    page.goto(BASE_URL + "/register")
    for key in ("name", "roll_no", "email", "password"):
        page.fill(f'input[name="{key}"]', user[key])
    page.fill('input[name="confirm_password"]', user["password"])
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    if not page.url.endswith("/login"):
        raise AssertionError("Registration did not return to login")
    page.fill('input[name="email"]', user["email"])
    page.fill('input[name="password"]', user["password"])
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    if not page.url.endswith("/"):
        raise AssertionError("Login did not return to home")


def report_item(page, item_type, title, description, category):
    page.goto(BASE_URL + "/report")
    page.select_option('select[name="type"]', item_type)
    page.fill('input[name="title"]', title)
    page.select_option('select[name="category"]', category)
    page.select_option('select[name="location"]', "Library")
    page.fill('input[name="date_lost_found"]', "2026-12-20")
    page.fill('textarea[name="description"]', description)
    page.set_input_files('input[name="photo"]', str(TEST_IMAGE))
    page.click('button:has-text("Submit Report")')
    page.wait_for_load_state("networkidle")
    if not page.url.endswith("/"):
        raise AssertionError("Report did not return to home")


def record(results, name, passed, detail=""):
    results.append((name, bool(passed)))
    print(f"[{'PASS' if passed else 'FAIL'}] {name}" + (f" :: {detail}" if detail else ""))


def watch_page(page, console_errors, page_errors, request_failures):
    page.on(
        "console",
        lambda message: console_errors.append(message.type)
        if message.type in ("error", "warning") and "404 (NOT FOUND)" not in message.text
        else None,
    )
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.on("requestfailed", lambda request: request_failures.append(request.resource_type))


def capture_route(page, name, url, results, console_errors, page_errors, request_failures):
    for width, height in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": height})
        response = page.goto(url, wait_until="networkidle")
        page.wait_for_timeout(120)
        if response is None or response.status not in (200, 404):
            record(results, f"{name} loads at {width}px", False, f"status={response.status if response else 'none'}")
            continue

        layout = page.evaluate("""() => ({
          viewport: window.innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          headerHeight: Math.round(document.querySelector('.site-header').getBoundingClientRect().height)
        })""")
        record(results, f"{name} no horizontal overflow at {width}px", layout["documentWidth"] <= layout["viewport"] + 1, str(layout))
        record(results, f"{name} navbar is 64px at {width}px", layout["headerHeight"] == 64, str(layout["headerHeight"]))

        if name == "home" and width >= 768:
            filters_visible = page.locator(".desktop-filter-panel input[name='q']").is_visible()
            record(results, f"Desktop filters visible at {width}px", filters_visible)

        if width == 375:
            if name == "home":
                filters = page.locator("details.filter-disclosure")
                initially_closed = not filters.evaluate("(details) => details.open")
                filters.locator("summary").click()
                opened_filters = filters.evaluate("(details) => details.open")
                page.wait_for_timeout(250)
                page.screenshot(path=str(SCREEN_DIR / "home_filters_open_375.png"), full_page=True)
                filters.locator("summary").click()
                record(results, "Phone filters start collapsed and can open", initially_closed and opened_filters and not filters.evaluate("(details) => details.open"))
            toggle = page.locator("#menu-toggle")
            toggle.focus()
            page.keyboard.press("Space")
            page.wait_for_timeout(300)
            opened = toggle.is_checked() and page.locator(".main-nav").evaluate("(nav) => getComputedStyle(nav).opacity") == "1"
            record(results, f"{name} mobile menu opens by keyboard", opened)
            if name == "home":
                page.screenshot(path=str(SCREEN_DIR / "home_menu_open_375.png"), full_page=True)
            page.keyboard.press("Space")
            record(results, f"{name} mobile menu closes by keyboard", not toggle.is_checked())
            page.wait_for_timeout(300)

        page.screenshot(path=str(SCREEN_DIR / f"{name}_{width}.png"), full_page=True)

    record(results, f"{name} has no browser errors", not console_errors and not page_errors and not request_failures,
           f"console={len(console_errors)} page={len(page_errors)} requests={len(request_failures)}")


def main():
    if not BASE_EMAIL:
        print("Missing TEST_USER_EMAIL in .env")
        return 2

    TEST_IMAGE.write_bytes(PNG_BYTES)
    cleanup()
    server = start_server()
    results = []
    console_errors = []
    page_errors = []
    request_failures = []
    browser = None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            public_context = browser.new_context(viewport={"width": 1280, "height": 900})
            public_page = public_context.new_page()
            watch_page(public_page, console_errors, page_errors, request_failures)

            capture_route(public_page, "login", BASE_URL + "/login", results, console_errors, page_errors, request_failures)
            capture_route(public_page, "register", BASE_URL + "/register", results, console_errors, page_errors, request_failures)

            owner_context = browser.new_context(viewport={"width": 1280, "height": 900})
            owner = owner_context.new_page()
            watch_page(owner, console_errors, page_errors, request_failures)
            register_and_login(owner, USERS[0])
            report_item(owner, "found", "UI Owner Laptop", "Silver laptop with a yellow sticker.", "Electronics")
            report_item(owner, "lost", "UI Owner Notebook", "Blue notebook with handwritten notes.", "Books")

            sb = get_supabase()
            owner_id = sb.table("users").select("id").eq("email", USERS[0]["email"]).limit(1).execute().data[0]["id"]
            owner_items = sb.table("items").select("id,title").eq("user_id", owner_id).execute().data or []
            found = next(item for item in owner_items if item["title"] == "UI Owner Laptop")
            lost = next(item for item in owner_items if item["title"] == "UI Owner Notebook")

            claimant_context = browser.new_context(viewport={"width": 1280, "height": 900})
            claimant = claimant_context.new_page()
            watch_page(claimant, console_errors, page_errors, request_failures)
            register_and_login(claimant, USERS[1])

            other_context = browser.new_context(viewport={"width": 1280, "height": 900})
            other = other_context.new_page()
            watch_page(other, console_errors, page_errors, request_failures)
            register_and_login(other, USERS[3])
            report_item(other, "lost", "UI Other Report", "A test report owned by another user.", "Bags")

            admin_context = browser.new_context(viewport={"width": 1280, "height": 900})
            admin = admin_context.new_page()
            watch_page(admin, console_errors, page_errors, request_failures)
            register_and_login(admin, USERS[2])
            admin_id = sb.table("users").select("id").eq("email", USERS[2]["email"]).limit(1).execute().data[0]["id"]
            sb.table("users").update({"is_admin": True}).eq("id", admin_id).execute()
            admin.goto(BASE_URL + "/admin", wait_until="networkidle")

            capture_route(owner, "home", BASE_URL + "/", results, console_errors, page_errors, request_failures)
            card_counts = []
            for width, _height in VIEWPORTS:
                owner.set_viewport_size({"width": width, "height": 900})
                owner.goto(BASE_URL + "/")
                card_counts.append(owner.locator(".cards-grid").evaluate("(grid) => getComputedStyle(grid).gridTemplateColumns.split(' ').length"))
            record(results, "Home cards use 3/2/1 columns", card_counts == [3, 2, 1], str(card_counts))
            record(results, "Home dates use readable format", "20 Dec 2026" in owner.content())
            equal_photo_sizes = owner.locator(".item-photo").evaluate_all("(images) => images.length > 1 && images.every((image) => Math.round(image.getBoundingClientRect().height) === Math.round(images[0].getBoundingClientRect().height))")
            record(results, "Home item photos have equal heights", equal_photo_sizes)

            capture_route(owner, "report", BASE_URL + "/report", results, console_errors, page_errors, request_failures)
            owner.goto(BASE_URL + "/report")
            owner.set_input_files('input[name="photo"]', str(TEST_IMAGE))
            chosen_name = owner.locator('input[name="photo"]').evaluate("(input) => input.files[0].name")
            record(results, "Upload control keeps selected filename", chosen_name == TEST_IMAGE.name, chosen_name)
            report_columns = []
            for width, height in VIEWPORTS:
                owner.set_viewport_size({"width": width, "height": 900})
                owner.screenshot(path=str(SCREEN_DIR / f"report-with-file_{width}.png"), full_page=True)
                report_columns.append(owner.locator(".item-form").evaluate("(form) => getComputedStyle(form).gridTemplateColumns.split(' ').length"))
            record(results, "Report form uses two/one columns", report_columns == [2, 2, 1], str(report_columns))

            capture_route(owner, "edit", BASE_URL + f"/item/{found['id']}/edit", results, console_errors, page_errors, request_failures)
            capture_route(owner, "my-reports", BASE_URL + "/my-reports", results, console_errors, page_errors, request_failures)
            owner_reports = owner.locator(".my-reports-table").first.inner_text()
            record(results, "My Reports contains only owner's reports", "UI Owner Laptop" in owner_reports and "UI Owner Notebook" in owner_reports and "UI Other Report" not in owner_reports)
            capture_route(owner, "item-detail-owner", BASE_URL + f"/item/{found['id']}", results, console_errors, page_errors, request_failures)

            claimant.goto(BASE_URL + f"/item/{found['id']}")
            claim_form_visible = claimant.locator('textarea[name="proof_text"]').count() == 1
            record(results, "Claimant can see written-proof form", claim_form_visible)
            capture_route(claimant, "item-detail-claim-form", BASE_URL + f"/item/{found['id']}", results, console_errors, page_errors, request_failures)
            claimant.fill('textarea[name="proof_text"]', "This laptop has a yellow sticker and a small dent.")
            claimant.click('button:has-text("Submit Claim")')
            claimant.wait_for_load_state("networkidle")
            capture_route(claimant, "item-detail-after-claim", BASE_URL + f"/item/{found['id']}", results, console_errors, page_errors, request_failures)

            capture_route(admin, "admin", BASE_URL + "/admin", results, console_errors, page_errors, request_failures)
            admin_photos = admin.locator(".admin-thumbnail").evaluate_all("(images) => images.length > 0 && images.every((image) => image.complete && image.naturalWidth > 0)")
            record(results, "Admin thumbnails render stored photos", admin_photos)
            mobile_rows = []
            for width in (768, 375):
                admin.set_viewport_size({"width": width, "height": 900})
                admin.goto(BASE_URL + "/admin", wait_until="networkidle")
                mobile_rows.append(admin.locator(".responsive-table tr").first.evaluate("(row) => getComputedStyle(row).display") == "block")
            record(results, "Admin rows become cards on tablet and phone", all(mobile_rows), str(mobile_rows))

            capture_route(owner, "error-404", BASE_URL + "/ui-test-missing-page", results, console_errors, page_errors, request_failures)

            for context in (admin_context, other_context, claimant_context, owner_context, public_context):
                context.close()
            browser.close()
            browser = None
    finally:
        if browser:
            browser.close()
        server.terminate()
        try:
            server_output, _ = server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server_output, _ = server.communicate()
        if "Traceback" in server_output:
            page_errors.append("Server traceback")
        cleanup()
        if TEST_IMAGE.exists():
            TEST_IMAGE.unlink()

    passed = sum(ok for _name, ok in results)
    failed = len(results) - passed
    print(f"\n=== UI RESULTS: {passed} passed, {failed} failed ===")
    for name, ok in results:
        print(f"{'PASS' if ok else 'FAIL'} | {name}")
    print(f"Browser errors: console={len(console_errors)}, page={len(page_errors)}, requests={len(request_failures)}")
    return 0 if failed == 0 and not console_errors and not page_errors and not request_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
