import os
import re
from datetime import datetime

ALLOWED_CATEGORIES = ["Electronics", "ID Cards", "Books", "Keys", "Bags", "Clothing", "Other"]
ALLOWED_LOCATIONS = ["Classroom", "Lab", "Library", "Cafeteria", "Parking", "Ground", "Other"]
ALLOWED_TYPES = ["lost", "found"]
ALLOWED_STATUSES = ["Open", "Returned"]
ALLOWED_CLAIM_STATUSES = ["Pending", "Approved", "Rejected"]
MIN_PROOF_LENGTH = 20
MAX_PROOF_LENGTH = 500
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png"}
MAX_PHOTO_BYTES = 2 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLL_RE = re.compile(r"^\d{4}[FS]-[A-Z]{2,8}-\d{3}$")


def clean(value):
    return (value or "").strip()


def validate_registration(form):
    errors = []
    name = clean(form.get("name"))
    roll_no = clean(form.get("roll_no")).upper()
    email = clean(form.get("email")).lower()
    password = form.get("password") or ""
    confirm = form.get("confirm_password") or ""

    if len(name) < 2 or len(name) > 80:
        errors.append("Name must be between 2 and 80 characters.")
    if not ROLL_RE.match(roll_no):
        errors.append("Roll number must follow: YYYYF-CS-001 (4-digit year, F/S, 2-8 letter dept, 3-digit roll).")
    if not EMAIL_RE.match(email) or len(email) > 120:
        errors.append("Enter a valid email address.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != confirm:
        errors.append("Passwords do not match.")

    return errors, {
        "name": name,
        "roll_no": roll_no,
        "email": email,
        "password": password,
    }


def validate_login(form):
    errors = []
    email = clean(form.get("email")).lower()
    password = form.get("password") or ""
    if not EMAIL_RE.match(email):
        errors.append("Enter a valid email address.")
    if not password:
        errors.append("Password is required.")
    return errors, {"email": email, "password": password}


def validate_item_form(form, photo, photo_required=True):
    errors = []
    item_type = clean(form.get("type")).lower()
    title = clean(form.get("title"))
    category = clean(form.get("category"))
    location = clean(form.get("location"))
    date_lost_found = clean(form.get("date_lost_found"))
    description = clean(form.get("description"))

    if item_type not in ALLOWED_TYPES:
        errors.append("Please select a valid type (Lost or Found).")
    if len(title) < 3 or len(title) > 100:
        errors.append("Title must be between 3 and 100 characters.")
    if category not in ALLOWED_CATEGORIES:
        errors.append("Please select a valid category.")
    if location not in ALLOWED_LOCATIONS:
        errors.append("Please select a valid location.")
    if not date_lost_found:
        errors.append("Date lost/found is required.")
    else:
        try:
            parsed = datetime.strptime(date_lost_found, "%Y-%m-%d").date()
            if parsed > datetime.now().date():
                errors.append("Date lost/found cannot be in the future.")
        except ValueError:
            errors.append("Enter a valid date.")
    if len(description) < 5 or len(description) > 500:
        errors.append("Description must be between 5 and 500 characters.")

    if not photo or not photo.filename:
        if photo_required:
            errors.append("Photo is required (JPG or PNG, max 2 MB).")
    else:
        ext = os.path.splitext(photo.filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            errors.append("Photo must be a JPG or PNG file.")
        if (photo.mimetype or "").lower() not in ALLOWED_MIME_TYPES:
            errors.append("Photo file type must be JPG or PNG.")
        photo.stream.seek(0, os.SEEK_END)
        size = photo.stream.tell()
        photo.stream.seek(0)
        if size > MAX_PHOTO_BYTES:
            errors.append("Photo must be 2 MB or smaller.")
        if size == 0:
            errors.append("Photo file is empty.")

    return errors, {
        "type": item_type,
        "title": title,
        "category": category,
        "location": location,
        "date_lost_found": date_lost_found,
        "description": description,
    }


def validate_claim_form(form):
    errors = []
    proof_text = clean(form.get("proof_text"))
    if len(proof_text) < MIN_PROOF_LENGTH or len(proof_text) > MAX_PROOF_LENGTH:
        errors.append(f"Proof must be between {MIN_PROOF_LENGTH} and {MAX_PROOF_LENGTH} characters.")
    return errors, {"proof_text": proof_text}
