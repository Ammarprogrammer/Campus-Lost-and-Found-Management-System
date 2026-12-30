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
CLAIMANT1 = {"name": "Admin Claim One", "roll_no": TEST_USER["roll_no"][:-3] + "991", "email": "adminclaim1_" + TEST_USER["email"], "password": "ClaimPass111"}
CLAIMANT2 = {"name": "Admin Claim Two", "roll_no": TEST_USER["roll_no"][:-3] + "992", "email": "adminclaim2_" + TEST_USER["email"], "password": "ClaimPass222"}
ADMIN = {"name": "Admin Test User", "roll_no": TEST_USER["roll_no"][:-3] + "990", "email": "admin6_" + TEST_USER["email"], "password": "AdminPass666"}
PROOF1 = "This is my silver laptop with a blue sticker and cracked corner."
PROOF2 = "My key ring has a red tag and my student ID attached."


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
    proc = subprocess.Popen([str(ROOT / "venv" / "Scripts" / "python.exe"), "app.py"], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    if not wait_for_server(BASE_URL):
        proc.kill()
        raise RuntimeError("Server did not start")
    return proc


def snap(page, name, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(250)
    return page.screenshot(path=str(SCREEN_DIR / f"{name}_{width}.png"), full_page=True)


def record(results, name, ok, detail=""):
    results.append({"name": name, "ok": ok})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" :: {detail}" if detail else ""))


def register_and_login(page, user):
    page.goto(BASE_URL + "/register")
    for key, value in [("name", user["name"]), ("roll_no", user["roll_no"]), ("email", user["email"]), ("password", user["password"]), ("confirm_password", user["password"])]:
        page.fill(f'input[name="{key}"]', value)
    page.click('button:has-text("Register")')
    page.wait_for_load_state("networkidle")
    page.fill('input[name="email"]', user["email"])
    page.fill('input[name="password"]', user["password"])
    page.click('button:has-text("Login")')
    page.wait_for_load_state("networkidle")


def report_item(page, title):
    page.goto(BASE_URL + "/report")
    page.select_option('select[name="type"]', "found")
    page.fill('input[name="title"]', title)
    page.select_option('select[name="category"]', "Electronics")
    page.select_option('select[name="location"]', "Library")
    page.fill('input[name="date_lost_found"]', "2026-12-20")
    page.fill('textarea[name="description"]', "Found item description with enough detail for testing.")
    page.set_input_files('input[name="photo"]', str(ROOT / "tests" / "tmp_files" / "f6.png"))
    page.click('button:has-text("Submit Report")')
    page.wait_for_load_state("networkidle")


def cleanup(emails):
    sb = get_supabase()
    for email in emails:
        rows = sb.table("users").select("id").eq("email", email).limit(1).execute().data
        if not rows:
            continue
        uid = rows[0]["id"]
        items = sb.table("items").select("id,photo_path").eq("user_id", uid).execute().data or []
        for item in items:
            sb.table("claims").delete().eq("item_id", item["id"]).execute()
            try:
                delete_item_photo(item.get("photo_path"))
            except Exception:
                pass
            sb.table("items").delete().eq("id", item["id"]).execute()
        sb.table("claims").delete().eq("claimant_user_id", uid).execute()
        sb.table("users").delete().eq("id", uid).execute()


def main():
    if not TEST_USER["email"] or not TEST_USER["password"]:
        print("Missing test credentials in .env")
        return 2
    normal_email = "normal_" + TEST_USER["email"]
    emails = [TEST_USER["email"], CLAIMANT1["email"], CLAIMANT2["email"], ADMIN["email"], normal_email]
    png = ROOT / "tests" / "tmp_files" / "f6.png"
    png.write_bytes(PNG_BYTES)
    cleanup(emails)
    server = start_server()
    results = []
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=100)
            owner_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            owner = owner_ctx.new_page()
            owner.on("pageerror", lambda e: page_errors.append(str(e)))
            owner.on("console", lambda m: console_errors.append(f"[{m.type}]{m.text}") if m.type in ("error", "warning") else None)
            register_and_login(owner, TEST_USER)
            report_item(owner, "Admin Approval Laptop")
            report_item(owner, "Admin Reject Keys")
            report_item(owner, "Admin Mark Returned Bag")

            sb = get_supabase()
            owner_id = sb.table("users").select("id").eq("email", TEST_USER["email"]).limit(1).execute().data[0]["id"]
            items = sb.table("items").select("*").eq("user_id", owner_id).execute().data
            approval_item = next(item for item in items if item["title"] == "Admin Approval Laptop")
            reject_item = next(item for item in items if item["title"] == "Admin Reject Keys")
            returned_item = next(item for item in items if item["title"] == "Admin Mark Returned Bag")

            claim_contexts = []
            claimant_pages = []
            claimant_ids = []
            for index, claimant in enumerate((CLAIMANT1, CLAIMANT2)):
                ctx = browser.new_context(viewport={"width": 1280, "height": 900})
                page = ctx.new_page()
                register_and_login(page, claimant)
                claimant_id = sb.table("users").select("id").eq("email", claimant["email"]).limit(1).execute().data[0]["id"]
                claimant_ids.append(claimant_id)
                page.goto(BASE_URL + f"/item/{approval_item['id']}")
                page.fill('textarea[name="proof_text"]', PROOF1 if index == 0 else PROOF2)
                page.click('button:has-text("Submit Claim")')
                page.wait_for_load_state("networkidle")
                claim_contexts.append(ctx)
                claimant_pages.append(page)

            c1 = sb.table("claims").select("*").eq("item_id", approval_item["id"]).eq("claimant_user_id", claimant_ids[0]).limit(1).execute().data[0]
            c2 = sb.table("claims").select("*").eq("item_id", approval_item["id"]).eq("claimant_user_id", claimant_ids[1]).limit(1).execute().data[0]

            admin_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            admin = admin_ctx.new_page()
            admin.on("pageerror", lambda e: page_errors.append(str(e)))
            admin.on("console", lambda m: console_errors.append(f"[{m.type}]{m.text}") if m.type in ("error", "warning") else None)
            admin.on("response", lambda response: console_errors.append(f"[image response {response.status}]") if response.request.resource_type == "image" and response.status >= 400 else None)
            register_and_login(admin, ADMIN)
            admin_id = sb.table("users").select("id").eq("email", ADMIN["email"]).limit(1).execute().data[0]["id"]
            sb.table("users").update({"is_admin": True}).eq("id", admin_id).execute()
            admin.goto(BASE_URL + "/admin")
            admin.wait_for_load_state("networkidle")
            record(results, "Non-placeholder admin dashboard loads", admin.url.endswith("/admin") and "Admin Dashboard" in admin.content())
            photo_states = admin.locator(".admin-thumbnail").evaluate_all("(images) => images.map((image) => image.complete && image.naturalWidth > 0)")
            image_failures = [message for message in console_errors if message.startswith("[image response")]
            record(results, "Admin report thumbnails load", bool(photo_states) and all(photo_states), f"states={photo_states}; failed responses={image_failures}")
            snap(admin, "f6_admin_dashboard", 1280, 900)
            snap(admin, "f6_admin_dashboard", 768, 900)
            snap(admin, "f6_admin_dashboard", 375, 812)
            menu_toggle = admin.locator("#menu-toggle")
            menu_toggle.focus()
            admin.keyboard.press("Space")
            record(results, "Mobile navigation opens from keyboard", menu_toggle.is_checked())
            snap(admin, "f6_admin_menu_open", 375, 812)
            admin.keyboard.press("Space")

            csrf = admin.input_value('input[name="csrf_token"]')
            approve_resp = admin_ctx.request.post(BASE_URL + f"/admin/claim/{c1['id']}/approve", form={"csrf_token": csrf}, max_redirects=0)
            record(results, "Approve claim returns redirect", approve_resp.status == 302)
            approved = sb.table("claims").select("*").eq("id", c1["id"]).limit(1).execute().data[0]
            rejected = sb.table("claims").select("*").eq("id", c2["id"]).limit(1).execute().data[0]
            returned = sb.table("items").select("status").eq("id", approval_item["id"]).limit(1).execute().data[0]
            record(results, "Approve sets claim Approved", approved["status"] == "Approved")
            record(results, "Approve rejects other pending claim", rejected["status"] == "Rejected")
            record(results, "Approve marks item Returned", returned["status"] == "Returned")

            reject_page = claimant_pages[0]
            reject_page.goto(BASE_URL + f"/item/{reject_item['id']}")
            reject_page.fill('textarea[name="proof_text"]', "My red keys have a rectangular white keychain.")
            reject_page.click('button:has-text("Submit Claim")')
            reject_page.wait_for_load_state("networkidle")
            reject_claim = sb.table("claims").select("*").eq("item_id", reject_item["id"]).eq("claimant_user_id", claimant_ids[0]).limit(1).execute().data[0]
            admin.goto(BASE_URL + "/admin")
            reject_csrf = admin.input_value('input[name="csrf_token"]')
            reject_resp = admin_ctx.request.post(BASE_URL + f"/admin/claim/{reject_claim['id']}/reject", form={"csrf_token": reject_csrf}, max_redirects=0)
            record(results, "Reject pending claim", reject_resp.status == 302 and sb.table("claims").select("status").eq("id", reject_claim["id"]).limit(1).execute().data[0]["status"] == "Rejected")

            mark_csrf = reject_csrf
            mark_resp = admin_ctx.request.post(BASE_URL + f"/admin/item/{returned_item['id']}/mark-returned", form={"csrf_token": mark_csrf}, max_redirects=0)
            record(results, "Mark item returned", mark_resp.status == 302 and sb.table("items").select("status").eq("id", returned_item["id"]).limit(1).execute().data[0]["status"] == "Returned")

            admin.goto(BASE_URL + f"/item/{returned_item['id']}/edit")
            admin.fill('input[name="title"]', "Admin Edited Returned Bag")
            admin.click('button:has-text("Save Changes")')
            admin.wait_for_load_state("networkidle")
            record(results, "Admin can edit another user's report", sb.table("items").select("title").eq("id", returned_item["id"]).limit(1).execute().data[0]["title"] == "Admin Edited Returned Bag")

            delete_csrf = admin.input_value('input[name="csrf_token"]')
            delete_resp = admin_ctx.request.post(BASE_URL + f"/item/{reject_item['id']}/delete", form={"csrf_token": delete_csrf}, max_redirects=0)
            record(results, "Admin can delete another user's report", delete_resp.status == 302 and len(sb.table("items").select("id").eq("id", reject_item["id"]).execute().data) == 0)

            no_csrf = admin_ctx.request.post(BASE_URL + f"/admin/claim/{c1['id']}/approve", form={}, max_redirects=0)
            record(results, "Admin action without CSRF rejected", no_csrf.status == 400)

            normal_email = "normal_" + TEST_USER["email"]
            student_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            student = student_ctx.new_page()
            register_and_login(student, {"name": "Normal Student", "roll_no": TEST_USER["roll_no"][:-3] + "989", "email": normal_email, "password": "NormalPass123"})
            student.goto(BASE_URL + "/admin")
            record(results, "Normal student cannot open admin dashboard", student.url.endswith("/") or "Admin access only" in student.content())

            for ctx in claim_contexts:
                ctx.close()
            student_ctx.close()
            admin_ctx.close()
            owner_ctx.close()
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
        try:
            cleanup(emails)
        except Exception as e:
            print(f"[WARN] cleanup failed: {e}")

    severe_console = [m for m in console_errors if "404" not in m and "400" not in m and "403" not in m]
    passed = sum(1 for r in results if r["ok"])
    failed = sum(1 for r in results if not r["ok"])
    print(f"\n=== RESULTS: {passed} passed, {failed} failed ===")
    for r in results:
        print(f"{'PASS' if r['ok'] else 'FAIL'} | {r['name']}")
    print(f"\nConsole errors/warnings ({len(severe_console)}):")
    for m in severe_console[:20]:
        print(m)
    print(f"Page errors ({len(page_errors)}):")
    for m in page_errors[:20]:
        print(m)
    return 0 if failed == 0 and len(page_errors) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
