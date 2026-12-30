from functools import wraps
from flask import session, redirect, url_for, flash
import os


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    try:
        from db import get_supabase
        row = get_supabase().table("users").select("name,email,roll_no,is_admin").eq("id", user_id).limit(1).execute().data
        if row:
            user = row[0]
            session["user_name"] = user.get("name")
            session["user_email"] = user.get("email")
            session["user_roll_no"] = user.get("roll_no")
            session["is_admin"] = bool(user.get("is_admin")) or (
                (user.get("email") or "").lower() == os.getenv("ADMIN_EMAIL", "").strip().lower()
                and bool(os.getenv("ADMIN_EMAIL", "").strip())
            )
    except Exception:
        pass
    return {
        "id": user_id,
        "name": session.get("user_name"),
        "email": session.get("user_email"),
        "roll_no": session.get("user_roll_no"),
        "is_admin": session.get("is_admin", False),
    }


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        get_current_user()
        if not session.get("is_admin"):
            flash("Admin access only.", "error")
            return redirect(url_for("home"))
        return view(*args, **kwargs)

    return wrapped
