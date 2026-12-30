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
from test_images import PNG_BYTES, PNG2_BYTES  # noqa: E402

BASE_URL = "http://127.0.0.1:5001"
SCREEN_DIR = ROOT / "screenshots"
SCREEN_DIR.mkdir(exist_ok=True)

TEST_USER = {
    "name": os.getenv("TEST_USER_NAME", "Test Student").strip(),
    "roll_no": os.getenv("TEST_USER_ROLL", "2024F-CS-001").strip().upper(),
    "email": os.getenv("TEST_USER_EMAIL", "").strip().lower(),
    "password": os.getenv("TEST_USER_PASSWORD", ""),
}
OTHER_USER = {
    "name": "Other Test Student",
    "roll_no": TEST_USER["roll_no"][:-3] + "998",
    "email": "other_" + TEST_USER["email"],
    "password": "OtherPass123",
}

BAD_TXT = ROOT / "tests" / "tmp_files" / "bad.txt"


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
    proc = subprocess.Popen(
        [str(ROOT / "venv" / "Scripts" / "python.exe"), "app.py"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    if not wait_for_server(BASE_URL):
        proc.kill()
        raise RuntimeError("Server did not start")
    return proc


def snap(page, name, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(250)
    path = SCREEN_DIR / f"{name}_{width}.png"
    page.screenshot(path=str(path), full_page=True)
    return path


def record(results, name, ok, detail=""):
    results.append({"name": name, "ok": ok, "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" :: {detail}" if detail else ""))


def register_and_login(page, user):
    page.goto(BASE_URL + "/register")
    for k, v in [("name", user["name"]), ("roll_no", user["roll_no"]), ("email", user["email"]), ("password", user["password"]), ("confirm_password", user["password"])]:
        page.fill(f'input[name="{k}"]', v)
    page.click('button:has-text("Register")')
    page.wait_for_load_state("networkidle")
    for k, v in [("email", user["email"]), ("password", user["password"])]:
        page.fill(f'input[name="{k}"]', v)
    page.click('button:has-text("Login")')
    page.wait_for_load_state("networkidle")


def cleanup(emails):
    sb = get_supabase()
    for email in emails:
        rows = sb.table("users").select("id").eq("email", email).limit(1).execute().data
        if not rows:
            continue
        uid = rows[0]["id"]
        items = sb.table("items").select("id,photo_path").eq("user_id", uid).execute().data or []
        for it in items:
            sb.table("claims").delete().eq("item_id", it["id"]).execute()
            try:
                delete_item_photo(it.get("photo_path"))
            except Exception:
                pass
            sb.table("items").delete().eq("id", it["id"]).execute()
        sb.table("claims").delete().eq("claimant_user_id", uid).execute()
        sb.table("users").delete().eq("id", uid).execute()


def main():
    if not TEST_USER["email"] or not TEST_USER["password"]:
        print("Missing test credentials in .env")
        return 2

    tmp = ROOT / "tests" / "tmp_files"
    tmp.mkdir(exist_ok=True)
    png1 = tmp / "f4_one.png"
    png2 = tmp / "f4_two.png"
    png1.write_bytes(PNG_BYTES)
    png2.write_bytes(PNG2_BYTES)
    BAD_TXT.write_text("not an image", encoding="utf-8")

    cleanup([TEST_USER["email"], OTHER_USER["email"]])
    server = start_server()
    results = []
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=100)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.on("dialog", lambda d: d.accept())
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda msg: console_errors.append(f"[{msg.type}]{msg.text}") if msg.type in ("error", "warning") else None)

            register_and_login(page, TEST_USER)

            # report two items via UI
            for title, desc in [("Original Wallet", "Black wallet with student card inside."), ("Study Notes", "Handwritten notes from CS lecture.")]:
                page.goto(BASE_URL + "/report")
                page.select_option('select[name="type"]', "lost")
                page.fill('input[name="title"]', title)
                page.select_option('select[name="category"]', "Bags" if "Wallet" in title else "Books")
                page.select_option('select[name="location"]', "Library")
                page.fill('input[name="date_lost_found"]', "2026-12-20")
                page.fill('textarea[name="description"]', desc)
                page.set_input_files('input[name="photo"]', str(png1))
                page.click('button:has-text("Submit Report")')
                page.wait_for_load_state("networkidle")

            sb = get_supabase()
            owner_id = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data[0]["id"]
            owner_items = sb.table("items").select("*").eq("user_id", owner_id).order("created_at", desc=True).execute().data
            record(results, "Two items created", len(owner_items) == 2, f"count={len(owner_items)}")
            wallet = next(it for it in owner_items if it["title"] == "Original Wallet")
            notes = next(it for it in owner_items if it["title"] == "Study Notes")

            # my reports lists own items only
            page.goto(BASE_URL + "/my-reports")
            page.wait_for_load_state("networkidle")
            body = page.content()
            record(results, "My Reports shows own items", "Original Wallet" in body and "Study Notes" in body)
            record(results, "My Reports has Edit and Delete controls", page.locator('a:has-text("Edit")').count() == 2 and page.locator('button:has-text("Delete")').count() == 2)
            record(results, "My Reports shows My Claims section", "My Claims" in body)
            snap(page, "f4_my_reports", 1280, 900)
            snap(page, "f4_my_reports", 375, 812)

            # edit form loads with current values
            page.goto(BASE_URL + f"/item/{wallet['id']}/edit")
            page.wait_for_load_state("networkidle")
            record(results, "Edit page shows current title", page.input_value('input[name="title"]') == "Original Wallet")
            snap(page, "f4_edit_form", 1280, 900)
            snap(page, "f4_edit_form", 375, 812)

            # invalid edit
            page.fill('input[name="title"]', "x")
            page.fill('textarea[name="description"]', "bad")
            page.click('button:has-text("Save Changes")')
            page.wait_for_load_state("networkidle")
            body = page.content()
            record(results, "Invalid edit rejected (title + description)", "Title must be between 3 and 100 characters." in body and "Description must be between 5 and 500 characters." in body)

            # valid edit without photo
            page.goto(BASE_URL + f"/item/{wallet['id']}/edit")
            page.fill('input[name="title"]', "Updated Wallet")
            page.select_option('select[name="category"]', "Other")
            page.fill('textarea[name="description"]', "Black wallet with student card and cash.")
            page.click('button:has-text("Save Changes")')
            page.wait_for_load_state("networkidle")
            record(results, "Valid edit redirects to My Reports", page.url.endswith("/my-reports"), page.url)
            record(results, "Edit success message shown", "Item updated successfully." in page.content())
            updated = sb.table("items").select("*").eq("id", wallet["id"]).limit(1).execute().data[0]
            record(results, "DB title updated", updated["title"] == "Updated Wallet")
            record(results, "DB category updated", updated["category"] == "Other")
            record(results, "Photo kept when no new file", updated["photo_path"] == wallet["photo_path"])

            # edit with new photo
            page.goto(BASE_URL + f"/item/{wallet['id']}/edit")
            page.set_input_files('input[name="photo"]', str(png2))
            page.click('button:has-text("Save Changes")')
            page.wait_for_load_state("networkidle")
            updated2 = sb.table("items").select("*").eq("id", wallet["id"]).limit(1).execute().data[0]
            record(results, "New photo replaces old photo path", updated2["photo_path"] != wallet["photo_path"] and bool(updated2["photo_path"]))
            old_exists = sb.storage.from_("item-photos").list(os.path.dirname(wallet["photo_path"]))
            old_names = [f["name"] for f in old_exists]
            record(results, "Old photo removed from storage", os.path.basename(wallet["photo_path"]) not in old_names)

            # invalid new photo on edit
            page.goto(BASE_URL + f"/item/{wallet['id']}/edit")
            page.set_input_files('input[name="photo"]', str(BAD_TXT))
            page.click('button:has-text("Save Changes")')
            page.wait_for_load_state("networkidle")
            record(results, "Invalid replacement photo rejected", "Photo must be a JPG or PNG file." in page.content())

            # second student (other user) - ownership checks
            other_context = browser.new_context(viewport={"width": 1280, "height": 900})
            other_page = other_context.new_page()
            other_page.on("dialog", lambda d: d.accept())
            register_and_login(other_page, OTHER_USER)

            other_page.goto(BASE_URL + "/my-reports")
            other_page.wait_for_load_state("networkidle")
            obody = other_page.content()
            record(results, "Other student's My Reports hides others' items", "Updated Wallet" not in obody and "Study Notes" not in obody)

            resp_edit = other_page.goto(BASE_URL + f"/item/{wallet['id']}/edit")
            record(results, "Other student blocked from edit page (403)", resp_edit.status == 403, f"status={resp_edit.status}")
            record(results, "403 message shown", "not allowed" in other_page.content().lower())

            csrf = other_page.evaluate("() => document.querySelector('meta[name=x]') ? '' : ''")
            # get csrf from a page
            other_page.goto(BASE_URL + "/")
            other_csrf = other_page.input_value('input[name="csrf_token"]')
            resp_del = other_context.request.post(BASE_URL + f"/item/{wallet['id']}/delete", form={"csrf_token": other_csrf})
            record(results, "Other student blocked from delete (403)", resp_del.status == 403, f"status={resp_del.status}")

            still = sb.table("items").select("id").eq("id", wallet["id"]).limit(1).execute().data
            record(results, "Owner's item still exists after other student's delete attempt", len(still) == 1)

            # delete own item via UI
            page.goto(BASE_URL + "/my-reports")
            row = page.locator("tr", has_text="Study Notes")
            row.locator('button:has-text("Delete")').click()
            page.wait_for_load_state("networkidle")
            record(results, "Delete own item redirects to My Reports", page.url.endswith("/my-reports"), page.url)
            record(results, "Delete success message shown", "Item deleted successfully." in page.content())
            record(results, "Deleted item gone from page", "Study Notes" not in page.content())
            deleted = sb.table("items").select("id").eq("id", notes["id"]).limit(1).execute().data
            record(results, "Deleted item removed from DB", len(deleted) == 0)
            left_files = [f["name"] for f in sb.storage.from_("item-photos").list(os.path.dirname(notes["photo_path"]))]
            record(results, "Deleted item's photo removed from storage", os.path.basename(notes["photo_path"]) not in left_files)

            # delete without CSRF
            resp_nocsrf = context.request.post(BASE_URL + f"/item/{wallet['id']}/delete", form={})
            record(results, "Delete without CSRF rejected (400)", resp_nocsrf.status == 400, f"status={resp_nocsrf.status}")

            # layout geometry
            for w, h in [(1280, 900), (375, 812)]:
                page.set_viewport_size({"width": w, "height": h})
                for path in ["/my-reports", f"/item/{wallet['id']}/edit"]:
                    page.goto(BASE_URL + path)
                    page.wait_for_load_state("networkidle")
                    m = page.evaluate("""() => ({
                        overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
                        scrollWidth: document.documentElement.scrollWidth,
                        innerWidth: window.innerWidth,
                        navOverflow: document.querySelector('.main-nav').getBoundingClientRect().right > window.innerWidth + 1
                    })""")
                    record(results, f"Layout no overflow w={w} {path}", not m["overflowX"] and not m["navOverflow"], str(m))

            other_context.close()
            context.close()
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
        try:
            cleanup([TEST_USER["email"], OTHER_USER["email"]])
        except Exception as e:
            print(f"[WARN] cleanup failed: {e}")

    benign = ["favicon.ico", "DevTools"]
    severe_console = [m for m in console_errors if not any(b.lower() in m.lower() for b in benign) and "403" not in m and "400" not in m]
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
    return 0 if failed == 0 and len(page_errors) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
