import os
import uuid
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

_supabase = None
BUCKET_NAME = "item-photos"


def get_supabase():
    global _supabase
    if _supabase is None:
        url = os.getenv("SUPABASE_URL", "").strip()
        key = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env")
        _supabase = create_client(url, key)
    return _supabase


def upload_item_photo(file_storage, user_id):
    ext = os.path.splitext(file_storage.filename)[1].lower()
    if ext == ".jpeg":
        ext = ".jpg"
    path = f"{user_id}/{uuid.uuid4().hex}{ext}"
    content = file_storage.read()
    sb = get_supabase()
    sb.storage.from_(BUCKET_NAME).upload(
        path,
        content,
        {"content-type": file_storage.mimetype or "application/octet-stream"},
    )
    return path


def get_signed_photo_url(path, expires_in=3600):
    if not path:
        return None
    sb = get_supabase()
    res = sb.storage.from_(BUCKET_NAME).create_signed_url(path, expires_in)
    if isinstance(res, dict):
        return res.get("signedURL") or res.get("signedUrl")
    return None


def get_signed_photo_urls(paths, expires_in=3600):
    # one batch call for a whole page of item photos
    unique = []
    for p in paths:
        if p and p not in unique:
            unique.append(p)
    if not unique:
        return {}
    sb = get_supabase()
    results = sb.storage.from_(BUCKET_NAME).create_signed_urls(unique, expires_in)
    urls = {}
    for entry in results or []:
        url = entry.get("signedURL") or entry.get("signedUrl") if isinstance(entry, dict) else None
        if url:
            urls[entry["path"]] = url
    return urls


def delete_item_photo(path):
    if not path:
        return
    sb = get_supabase()
    sb.storage.from_(BUCKET_NAME).remove([path])
