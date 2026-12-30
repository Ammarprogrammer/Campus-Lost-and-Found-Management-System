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

OWNER = {
    "name": "Claim Owner Test",
    "roll_no": os.getenv("TEST_USER_ROLL", "2024F-CS-001").strip().upper()[:-3] + "998",
    "email": "owner_" + os.getenv("TEST_USER_EMAIL", "").strip().lower(),
    "password": os.getenv("TEST_USER_PASSWORD", ""),
}
CLAIMANT = {
    "name": "Claim Test Student",
    "roll_no": OWNER["roll_no"][:-3] + "997",
    "email": "claim_" + OWNER["email"],
    "password": "ClaimPass123",
}
OTHER = {
    "name": "Other2 Test Student",
    "roll_no": OWNER["roll_no"][:-3] + "996",
    "email": "other2_" + OWNER["email"],
    "password": "Other2Pass123",
}
ADMIN_TEST = {
    "name": "Admin5 Test",
    "roll_no": OWNER["roll_no"][:-3] + "995",
    "email": "admin5_" + OWNER["email"],
    "password": "Admin5Pass123",
}
PROOF = "It is my black laptop with a blue sticker, dented corner and my roll number engraved."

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


def report_item(page, item_type, title, category, location, desc, png_path):
    page.goto(BASE_URL + "/report")
    page.select_option('select[name="type"]', item_type)
    page.fill('input[name="title"]', title)
    page.select_option('select[name="category"]', category)
    page.select_option('select[name="location"]', location)
    page.fill('input[name="date_lost_found"]', "2026-12-20")
    page.fill('textarea[name="description"]', desc)
    page.set_input_files('input[name="photo"]', str(png_path))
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
    if not OWNER["email"] or not OWNER["password"]:
        print("Missing test credentials in .env")
        return 2
    emails = [OWNER["email"], CLAIMANT["email"], OTHER["email"], ADMIN_TEST["email"]]

    tmp = ROOT / "tests" / "tmp_files"
    tmp.mkdir(exist_ok=True)
    png = tmp / "f5.png"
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

            register_and_login(owner, OWNER)
            report_item(owner, "found", "Silver Laptop", "Electronics", "Library", "Found a silver laptop near the periodicals desk.", png)
            report_item(owner, "lost", "Blue Notebook", "Books", "Classroom", "Lost a blue spiral notebook.", png)

            sb = get_supabase()
            owner_id = sb.table("users").select("id").eq("email", OWNER["email"]).limit(1).execute().data[0]["id"]
            items = sb.table("items").select("*").eq("user_id", owner_id).execute().data
            found = next(i for i in items if i["type"] == "found")
            lost = next(i for i in items if i["type"] == "lost")
            detail_url = BASE_URL + f"/item/{found['id']}"

            # owner view
            owner.goto(detail_url)
            owner.wait_for_load_state("networkidle")
            record(results, "Detail page shows title and photo", "Silver Laptop" in owner.content() and owner.locator("img.detail-photo-img").count() == 1)
            record(results, "Owner sees own-item message", "You cannot claim your own item" in owner.content())
            record(results, "Owner has no claim form", owner.locator('textarea[name="proof_text"]').count() == 0)
            resp_own = owner_ctx.request.post(BASE_URL + f"/item/{found['id']}/claim", form={"csrf_token": owner.input_value('input[name="csrf_token"]'), "proof_text": PROOF}, max_redirects=0)
            owner_after = owner_ctx.request.get(detail_url).text()
            record(results, "Owner POST claim blocked", resp_own.status == 302 and "You cannot claim your own item" in owner_after, f"status={resp_own.status} flash={'You cannot claim your own item' in owner_after}")
            record(results, "Owner claim not created", len(sb.table("claims").select("id").eq("item_id", found["id"]).execute().data) == 0)

            # claimant
            claim_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            claimant = claim_ctx.new_page()
            claimant.on("pageerror", lambda e: page_errors.append(str(e)))
            claimant.on("console", lambda m: console_errors.append(f"[{m.type}]{m.text}") if m.type in ("error", "warning") else None)
            register_and_login(claimant, CLAIMANT)

            claimant.goto(detail_url)
            claimant.wait_for_load_state("networkidle")
            record(results, "Claimant sees claim form", claimant.locator('textarea[name="proof_text"]').count() == 1)
            snap(claimant, "f5_detail_claim_form", 1280, 900)
            snap(claimant, "f5_detail_claim_form", 375, 812)

            claimant.fill('textarea[name="proof_text"]', "too short")
            claimant.click('button:has-text("Submit Claim")')
            claimant.wait_for_load_state("networkidle")
            record(results, "Short proof rejected", "Proof must be between 20 and 500 characters." in claimant.content())
            record(results, "No claim after short proof", len(sb.table("claims").select("id").eq("item_id", found["id"]).execute().data) == 0)

            claimant.fill('textarea[name="proof_text"]', PROOF)
            claimant.click('button:has-text("Submit Claim")')
            claimant.wait_for_load_state("networkidle")
            claims = sb.table("claims").select("*").eq("item_id", found["id"]).execute().data
            record(results, "Valid claim created in DB", len(claims) == 1 and claims[0]["status"] == "Pending" and claims[0]["proof_text"] == PROOF)
            claimant_id = sb.table("users").select("id").eq("email", CLAIMANT["email"]).limit(1).execute().data[0]["id"]
            record(results, "Claim linked to claimant", claims[0]["claimant_user_id"] == claimant_id)
            record(results, "Claimant sees Pending status", "Your claim status:" in claimant.content() and "Pending" in claimant.content())
            record(results, "Claimant sees own proof", PROOF in claimant.content())
            record(results, "Claim form hidden after claiming", claimant.locator('textarea[name="proof_text"]').count() == 0)
            snap(claimant, "f5_detail_after_claim", 1280, 900)
            snap(claimant, "f5_detail_after_claim", 375, 812)

            csrf = claimant.input_value('input[name="csrf_token"]')
            resp_dup = claim_ctx.request.post(BASE_URL + f"/item/{found['id']}/claim", form={"csrf_token": csrf, "proof_text": PROOF}, max_redirects=0)
            dup_after = claim_ctx.request.get(detail_url).text()
            record(results, "Duplicate claim POST rejected", resp_dup.status == 302 and len(sb.table("claims").select("id").eq("item_id", found["id"]).execute().data) == 1, f"status={resp_dup.status} flash={'already claimed' in dup_after} count={len(sb.table('claims').select('id').eq('item_id', found['id']).execute().data)}")

            resp_nocsrf = claim_ctx.request.post(BASE_URL + f"/item/{found['id']}/claim", form={"proof_text": PROOF}, max_redirects=0)
            record(results, "Claim without CSRF rejected (400)", resp_nocsrf.status == 400, f"status={resp_nocsrf.status}")

            claimant.goto(BASE_URL + "/my-reports")
            claimant.wait_for_load_state("networkidle")
            body = claimant.content()
            record(results, "My Claims shows status + proof", "badge-claim-pending" in body and PROOF in body)
            snap(claimant, "f5_my_reports_claim", 1280, 900)
            snap(claimant, "f5_my_reports_claim", 375, 812)

            # claim lost item rejected
            resp_lost = claim_ctx.request.post(BASE_URL + f"/item/{lost['id']}/claim", form={"csrf_token": csrf, "proof_text": PROOF}, max_redirects=0)
            lost_after = claim_ctx.request.get(BASE_URL + f"/item/{lost['id']}").text()
            record(results, "Claiming lost item rejected", resp_lost.status == 302 and len(sb.table("claims").select("id").eq("item_id", lost["id"]).execute().data) == 0, f"status={resp_lost.status} flash={'Only open found items' in lost_after}")

            # third student cannot see proof
            other_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            other = other_ctx.new_page()
            other.on("pageerror", lambda e: page_errors.append(str(e)))
            register_and_login(other, OTHER)
            other.goto(detail_url)
            other.wait_for_load_state("networkidle")
            record(results, "Other student cannot see proof", PROOF not in other.content())
            other.goto(BASE_URL + "/my-reports")
            other.wait_for_load_state("networkidle")
            record(results, "Other student's My Reports hides proof", PROOF not in other.content())
            other_csrf = other.input_value('input[name="csrf_token"]')
            resp_other = other_ctx.request.post(BASE_URL + f"/item/{found['id']}/claim", form={"csrf_token": other_csrf, "proof_text": PROOF}, max_redirects=0)
            record(results, "Other student can submit claim", resp_other.status == 302 and len(sb.table("claims").select("id").eq("item_id", found["id"]).execute().data) == 2)

            # owner cannot see claimant proof
            owner.goto(detail_url)
            owner.wait_for_load_state("networkidle")
            record(results, "Item owner cannot see claimant proof", PROOF not in owner.content())
            owner.goto(BASE_URL + "/my-reports")
            owner.wait_for_load_state("networkidle")
            record(results, "Owner's My Reports hides proof", PROOF not in owner.content())

            # admin test user can see proof
            admin_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            admin = admin_ctx.new_page()
            admin.on("pageerror", lambda e: page_errors.append(str(e)))
            register_and_login(admin, ADMIN_TEST)
            admin_id = sb.table("users").select("id").eq("email", ADMIN_TEST["email"]).limit(1).execute().data[0]["id"]
            sb.table("users").update({"is_admin": True}).eq("id", admin_id).execute()
            admin.goto(BASE_URL + "/")
            admin.wait_for_load_state("networkidle")
            admin.goto(detail_url)
            admin.wait_for_load_state("networkidle")
            record(results, "Admin sees claimant proof", PROOF in admin.content() and "Claimant Proof (Admin Only)" in admin.content())

            # layout geometry
            for w, h in [(1280, 900), (375, 812)]:
                for page in (claimant, owner):
                    page.set_viewport_size({"width": w, "height": h})
                    page.goto(detail_url)
                    page.wait_for_load_state("networkidle")
                    m = page.evaluate("""() => ({
                        overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
                        scrollWidth: document.documentElement.scrollWidth,
                        innerWidth: window.innerWidth,
                        navOverflow: document.querySelector('.main-nav').getBoundingClientRect().right > window.innerWidth + 1
                    })""")
                    record(results, f"Layout no overflow w={w}", not m["overflowX"] and not m["navOverflow"], str(m))

            admin_ctx.close()
            other_ctx.close()
            claim_ctx.close()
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
