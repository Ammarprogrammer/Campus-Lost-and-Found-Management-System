import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash

from db import get_supabase, upload_item_photo, get_signed_photo_urls, delete_item_photo
from auth import login_required, admin_required, get_current_user
from validators import (
    validate_registration, validate_login, validate_item_form, validate_claim_form,
    ALLOWED_CATEGORIES, ALLOWED_LOCATIONS, ALLOWED_TYPES,
)

load_dotenv()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "dev-change-me")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=6)
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024  # slight buffer over 2MB photo limit


def ensure_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    form_token = request.form.get("csrf_token", "")
    session_token = session.get("csrf_token")
    if not session_token or not form_token or form_token != session_token:
        abort(400, description="Invalid CSRF token.")


@app.context_processor
def inject_globals():
    return {
        "csrf_token": ensure_csrf_token(),
        "current_user": get_current_user(),
    }


@app.get("/")
def home():
    if not session.get("user_id"):
        return redirect(url_for("login"))

    sb = get_supabase()
    status = request.args.get("status", "Open")
    if status not in ("Open", "Returned", "All"):
        status = "Open"
    item_type = request.args.get("type", "all")
    category = request.args.get("category", "all")
    location = request.args.get("location", "all")
    q = (request.args.get("q") or "").strip()

    query = sb.table("items").select("id,type,title,category,location,date_lost_found,description,photo_path,status,created_at").order("created_at", desc=True)
    if status in ("Open", "Returned"):
        query = query.eq("status", status)
    if item_type in ALLOWED_TYPES:
        query = query.eq("type", item_type)
    if category in ALLOWED_CATEGORIES:
        query = query.eq("category", category)
    if location in ALLOWED_LOCATIONS:
        query = query.eq("location", location)

    items = query.execute().data or []
    if q:
        ql = q.lower()
        items = [it for it in items if ql in (it.get("title") or "").lower() or ql in (it.get("description") or "").lower() or ql in (it.get("location") or "").lower()]

    signed = get_signed_photo_urls([it.get("photo_path") for it in items])
    for it in items:
        it["photo_url"] = signed.get(it.get("photo_path"))

    return render_template(
        "home.html",
        items=items,
        filters={"status": status, "type": item_type, "category": category, "location": location, "q": q},
        categories=ALLOWED_CATEGORIES,
        locations=ALLOWED_LOCATIONS,
    )


def delete_item_completely(item_id):
    # claims, item and photo are all removed for a deleted report
    sb = get_supabase()
    item = sb.table("items").select("photo_path").eq("id", item_id).limit(1).execute().data
    photo_path = item[0].get("photo_path") if item else None
    sb.table("claims").delete().eq("item_id", item_id).execute()
    sb.table("items").delete().eq("id", item_id).execute()
    if photo_path:
        try:
            delete_item_photo(photo_path)
        except Exception:
            pass


@app.get("/my-reports")
@login_required
def my_reports():
    sb = get_supabase()
    user_id = session["user_id"]
    items = sb.table("items").select("id,type,title,category,location,date_lost_found,description,photo_path,status,created_at").eq("user_id", user_id).order("created_at", desc=True).execute().data or []
    signed = get_signed_photo_urls([it.get("photo_path") for it in items])
    for it in items:
        it["photo_url"] = signed.get(it.get("photo_path"))

    my_claims = sb.table("claims").select("id,item_id,status,proof_text,created_at").eq("claimant_user_id", user_id).order("created_at", desc=True).execute().data or []
    item_titles = {it["id"]: it["title"] for it in items}
    all_titles = {}
    if my_claims:
        ids = [c["item_id"] for c in my_claims]
        title_rows = sb.table("items").select("id,title").in_("id", ids).execute().data or []
        all_titles = {r["id"]: r["title"] for r in title_rows}
    for c in my_claims:
        c["item_title"] = all_titles.get(c["item_id"], "Item")

    return render_template("my_reports.html", items=items, my_claims=my_claims)


def claim_eligibility(item, user_id):
    sb = get_supabase()
    claims = sb.table("claims").select("id,claimant_user_id,status,proof_text,created_at").eq("item_id", item["id"]).execute().data or []
    own_claims = [c for c in claims if c["claimant_user_id"] == user_id]
    approved = [c for c in claims if c["status"] == "Approved"]
    can_claim = (
        item.get("type") == "found"
        and item.get("status") == "Open"
        and item.get("user_id") != user_id
        and not own_claims
        and not approved
    )
    return can_claim, own_claims[0] if own_claims else None, approved[0] if approved else None, claims


@app.get("/item/<item_id>")
@login_required
def item_detail(item_id):
    sb = get_supabase()
    rows = sb.table("items").select("id,user_id,type,title,category,location,date_lost_found,description,photo_path,status,created_at").eq("id", item_id).limit(1).execute().data
    if not rows:
        abort(404)
    item = rows[0]
    photo_url = get_signed_photo_urls([item.get("photo_path")]).get(item.get("photo_path"))

    current_claim = None
    own_claim = None
    approved_claim = None
    can_claim = False
    if item["type"] == "found":
        can_claim, own_claim, approved_claim, claims = claim_eligibility(item, session["user_id"])
        if session.get("is_admin"):
            current_claim = claims[0] if claims else None
        else:
            current_claim = own_claim

    return render_template(
        "item_detail.html",
        item=item,
        photo_url=photo_url,
        can_claim=can_claim,
        own_claim=own_claim,
        approved_claim=approved_claim,
        current_claim=current_claim,
        is_owner=item["user_id"] == session["user_id"],
    )


@app.post("/item/<item_id>/claim")
@login_required
def submit_claim(item_id):
    check_csrf()
    sb = get_supabase()
    rows = sb.table("items").select("*").eq("id", item_id).limit(1).execute().data
    if not rows:
        abort(404)
    item = rows[0]
    user_id = session["user_id"]

    if item.get("type") != "found" or item.get("status") != "Open":
        flash("Only open found items can be claimed.", "error")
        return redirect(url_for("item_detail", item_id=item_id))
    if item.get("user_id") == user_id:
        flash("You cannot claim your own item.", "error")
        return redirect(url_for("item_detail", item_id=item_id))

    existing = sb.table("claims").select("id,claimant_user_id,status").eq("item_id", item_id).execute().data or []
    if any(c["claimant_user_id"] == user_id for c in existing):
        flash("You have already claimed this item.", "error")
        return redirect(url_for("item_detail", item_id=item_id))
    if any(c["status"] == "Approved" for c in existing):
        flash("This item already has an approved claim.", "error")
        return redirect(url_for("item_detail", item_id=item_id))

    errors, data = validate_claim_form(request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("item_detail", item_id=item_id))

    sb.table("claims").insert({
        "item_id": item_id,
        "claimant_user_id": user_id,
        "proof_text": data["proof_text"],
        "status": "Pending",
    }).execute()
    flash("Claim submitted. You can track its status in My Reports.", "success")
    return redirect(url_for("item_detail", item_id=item_id))


@app.route("/item/<item_id>/edit", methods=["GET", "POST"])
@login_required
def edit_item(item_id):
    sb = get_supabase()
    rows = sb.table("items").select("*").eq("id", item_id).limit(1).execute().data
    if not rows:
        abort(404)
    item = rows[0]
    if item["user_id"] != session["user_id"] and not session.get("is_admin"):
        abort(403)

    form = {k: item.get(k, "") for k in ["type", "title", "category", "location", "date_lost_found", "description"]}
    photo_url = get_signed_photo_urls([item.get("photo_path")]).get(item.get("photo_path"))

    if request.method == "POST":
        check_csrf()
        photo = request.files.get("photo")
        errors, data = validate_item_form(request.form, photo, photo_required=False)
        form = data.copy()
        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("edit_item.html", form=form, item=item, photo_url=photo_url, categories=ALLOWED_CATEGORIES, locations=ALLOWED_LOCATIONS), 400

        new_photo_path = None
        try:
            updates = dict(data)
            if photo and photo.filename:
                photo.stream.seek(0)
                new_photo_path = upload_item_photo(photo, item["user_id"])
                updates["photo_path"] = new_photo_path
            sb.table("items").update(updates).eq("id", item_id).execute()
        except Exception:
            if new_photo_path:
                try:
                    delete_item_photo(new_photo_path)
                except Exception:
                    pass
            flash("Could not update the item. Please try again.", "error")
            return render_template("edit_item.html", form=form, item=item, photo_url=photo_url, categories=ALLOWED_CATEGORIES, locations=ALLOWED_LOCATIONS), 500

        if new_photo_path and item.get("photo_path"):
            try:
                delete_item_photo(item["photo_path"])
            except Exception:
                pass
        flash("Item updated successfully.", "success")
        return redirect(url_for("my_reports"))

    return render_template("edit_item.html", form=form, item=item, photo_url=photo_url, categories=ALLOWED_CATEGORIES, locations=ALLOWED_LOCATIONS)


@app.post("/item/<item_id>/delete")
@login_required
def delete_item(item_id):
    check_csrf()
    sb = get_supabase()
    rows = sb.table("items").select("user_id").eq("id", item_id).limit(1).execute().data
    if not rows:
        abort(404)
    if rows[0]["user_id"] != session["user_id"] and not session.get("is_admin"):
        abort(403)
    delete_item_completely(item_id)
    flash("Item deleted successfully.", "success")
    return redirect(url_for("my_reports"))


@app.get("/admin")
@admin_required
def admin_dashboard():
    sb = get_supabase()
    items = sb.table("items").select("id,user_id,type,title,category,location,date_lost_found,description,photo_path,status,created_at").order("created_at", desc=True).execute().data or []
    claims = sb.table("claims").select("id,item_id,claimant_user_id,proof_text,status,created_at,reviewed_at").order("created_at", desc=True).execute().data or []

    item_ids = [item["id"] for item in items]
    user_ids = list({item["user_id"] for item in items} | {claim["claimant_user_id"] for claim in claims})
    users = []
    if user_ids:
        users = sb.table("users").select("id,name,email,roll_no").in_("id", user_ids).execute().data or []
    users_by_id = {user["id"]: user for user in users}

    signed = get_signed_photo_urls([item.get("photo_path") for item in items])
    for item in items:
        item["photo_url"] = signed.get(item.get("photo_path"))
        item["owner"] = users_by_id.get(item["user_id"], {})
        item["claims"] = [claim for claim in claims if claim["item_id"] == item["id"]]
        for claim in item["claims"]:
            claim["claimant"] = users_by_id.get(claim["claimant_user_id"], {})

    return render_template("admin_dashboard.html", items=items)


@app.post("/admin/claim/<claim_id>/approve")
@admin_required
def approve_claim(claim_id):
    check_csrf()
    sb = get_supabase()
    rows = sb.table("claims").select("*").eq("id", claim_id).limit(1).execute().data
    if not rows:
        abort(404)
    claim = rows[0]
    if claim["status"] != "Pending":
        flash("Only pending claims can be approved.", "error")
        return redirect(url_for("admin_dashboard"))

    item_rows = sb.table("items").select("id,type,status").eq("id", claim["item_id"]).limit(1).execute().data
    if not item_rows or item_rows[0].get("type") != "found" or item_rows[0].get("status") != "Open":
        flash("Only open found items can have approved claims.", "error")
        return redirect(url_for("admin_dashboard"))

    sb.table("claims").update({"status": "Approved"}).eq("id", claim_id).execute()
    sb.table("claims").update({"status": "Rejected"}).eq("item_id", claim["item_id"]).eq("status", "Pending").neq("id", claim_id).execute()
    sb.table("items").update({"status": "Returned"}).eq("id", claim["item_id"]).execute()
    flash("Claim approved. Other pending claims were rejected and the item was marked returned.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/claim/<claim_id>/reject")
@admin_required
def reject_claim(claim_id):
    check_csrf()
    sb = get_supabase()
    rows = sb.table("claims").select("id,status").eq("id", claim_id).limit(1).execute().data
    if not rows:
        abort(404)
    if rows[0]["status"] != "Pending":
        flash("Only pending claims can be rejected.", "error")
        return redirect(url_for("admin_dashboard"))
    sb.table("claims").update({"status": "Rejected"}).eq("id", claim_id).execute()
    flash("Claim rejected.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/item/<item_id>/mark-returned")
@admin_required
def mark_item_returned(item_id):
    check_csrf()
    sb = get_supabase()
    rows = sb.table("items").select("id,status").eq("id", item_id).limit(1).execute().data
    if not rows:
        abort(404)
    sb.table("items").update({"status": "Returned"}).eq("id", item_id).execute()
    flash("Item marked returned.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/report", methods=["GET", "POST"])
@login_required
def report_item():
    form = {
        "type": "",
        "title": "",
        "category": "",
        "location": "",
        "date_lost_found": "",
        "description": "",
    }
    if request.method == "POST":
        check_csrf()
        photo = request.files.get("photo")
        errors, data = validate_item_form(request.form, photo)
        form = data.copy()
        if errors:
            for err in errors:
                flash(err, "error")
            return render_template(
                "report_item.html",
                form=form,
                categories=ALLOWED_CATEGORIES,
                locations=ALLOWED_LOCATIONS,
            ), 400

        photo_path = None
        try:
            photo.stream.seek(0)
            photo_path = upload_item_photo(photo, session["user_id"])
            sb = get_supabase()
            sb.table("items").insert({
                "user_id": session["user_id"],
                "type": data["type"],
                "title": data["title"],
                "category": data["category"],
                "location": data["location"],
                "date_lost_found": data["date_lost_found"],
                "description": data["description"],
                "photo_path": photo_path,
                "status": "Open",
            }).execute()
        except Exception:
            if photo_path:
                try:
                    delete_item_photo(photo_path)
                except Exception:
                    pass
            flash("Could not save the item. Please try again.", "error")
            return render_template(
                "report_item.html",
                form=form,
                categories=ALLOWED_CATEGORIES,
                locations=ALLOWED_LOCATIONS,
            ), 500

        flash("Item reported successfully.", "success")
        return redirect(url_for("home"))

    return render_template(
        "report_item.html",
        form=form,
        categories=ALLOWED_CATEGORIES,
        locations=ALLOWED_LOCATIONS,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("home"))

    form = {"name": "", "roll_no": "", "email": ""}
    if request.method == "POST":
        check_csrf()
        errors, data = validate_registration(request.form)
        form = {k: data.get(k, "") for k in ["name", "roll_no", "email"]}

        if not errors:
            sb = get_supabase()
            existing_email = sb.table("users").select("id").eq("email", data["email"]).limit(1).execute().data
            existing_roll = sb.table("users").select("id").eq("roll_no", data["roll_no"]).limit(1).execute().data
            if existing_email:
                errors.append("This email is already registered.")
            if existing_roll:
                errors.append("This roll number is already registered.")

        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("register.html", form=form), 400

        password_hash = generate_password_hash(data["password"])
        sb = get_supabase()
        sb.table("users").insert({
            "name": data["name"],
            "roll_no": data["roll_no"],
            "email": data["email"],
            "password_hash": password_hash,
            "is_admin": False,
        }).execute()
        flash("Registration successful. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("home"))

    form = {"email": ""}
    if request.method == "POST":
        check_csrf()
        errors, data = validate_login(request.form)
        form = {"email": data["email"]}
        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("login.html", form=form), 400

        sb = get_supabase()
        result = sb.table("users").select("id,name,email,roll_no,password_hash,is_admin").eq("email", data["email"]).limit(1).execute()
        user = result.data[0] if result.data else None
        if not user or not check_password_hash(user["password_hash"], data["password"]):
            flash("Invalid email or password.", "error")
            return render_template("login.html", form=form), 401

        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        session["user_email"] = user["email"]
        session["user_roll_no"] = user["roll_no"]
        session["is_admin"] = bool(user.get("is_admin")) or (
            (user.get("email") or "").lower() == os.getenv("ADMIN_EMAIL", "").strip().lower()
            and bool(os.getenv("ADMIN_EMAIL", "").strip())
        )
        session.permanent = True
        ensure_csrf_token()
        flash("Logged in successfully.", "success")
        return redirect(url_for("home"))

    return render_template("login.html", form=form)


@app.post("/logout")
def logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.errorhandler(403)
def forbidden(_err):
    return render_template("error.html", message="You are not allowed to do that."), 403


@app.errorhandler(400)
def bad_request(err):
    message = getattr(err, "description", "Bad request.")
    return render_template("error.html", message=message), 400


@app.errorhandler(404)
def not_found(_err):
    return render_template("error.html", message="Page not found."), 404


@app.errorhandler(500)
def server_error(_err):
    return render_template("error.html", message="Something went wrong. Please try again."), 500


if __name__ == "__main__":
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

    class ThreadedServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    port = int(os.getenv("PORT", "5000"))
    server = make_server("127.0.0.1", port, app, server_class=ThreadedServer, handler_class=QuietHandler)
    print(f"Running on http://127.0.0.1:{port}")
    server.serve_forever()
