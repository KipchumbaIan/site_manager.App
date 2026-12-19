"""Login, logout, current user, password change, user management and settings."""
import base64
import binascii
import hashlib
import io
import logging
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from typing import List, Literal, Optional
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from reportlab.lib.utils import ImageReader

from .. import audit
from ..db import IntegrityError, get_db, in_clause
from ..security import (admin_only, create_session, current_user, end_session, hash_password,
                        throttle_check, throttle_clear, throttle_fail, verify_password)
from ..utils import iso_now, today

router = APIRouter(prefix="/api", tags=["auth"])
logger = logging.getLogger(__name__)

RESET_TOKEN_SECONDS = 30 * 60
RESET_REQUEST_WINDOW = 15 * 60
RESET_REQUEST_LIMIT = 3
_reset_requests: dict[str, list[float]] = {}


def _password_reset_configuration():
    email = os.environ.get("ADMIN_RESET_EMAIL", "").strip().lower()
    base_url = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_username = os.environ.get("SMTP_USERNAME", "").strip()
    smtp_password = os.environ.get("SMTP_PASSWORD", "")
    smtp_from = os.environ.get("SMTP_FROM", smtp_username).strip()
    try:
        smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as exc:
        raise HTTPException(503, "Password reset email is not configured.") from exc

    try:
        parsed_url = urlsplit(base_url)
        url_port = parsed_url.port
    except ValueError as exc:
        raise HTTPException(503, "Password reset email is not configured.") from exc
    if (not email or "@" not in email or not smtp_host or not smtp_username or not smtp_password
            or not smtp_from or not parsed_url.netloc
            or not parsed_url.hostname
            or parsed_url.username or parsed_url.password
            or (url_port is not None and not 1 <= url_port <= 65535)
            or not (parsed_url.scheme == "https" or
                    parsed_url.scheme == "http" and parsed_url.hostname in {"localhost", "127.0.0.1"})
            or parsed_url.path or parsed_url.query or parsed_url.fragment
            or any("\r" in value or "\n" in value for value in (email, smtp_host, smtp_username, smtp_from))):
        raise HTTPException(503, "Password reset email is not configured.")
    if not 1 <= smtp_port <= 65535:
        raise HTTPException(503, "Password reset email is not configured.")
    return email, base_url, smtp_host, smtp_port, smtp_username, smtp_password, smtp_from


def _send_password_reset_email(to_email, reset_url, smtp_settings):
    host, port, username, password, sender = smtp_settings
    message = EmailMessage()
    message["Subject"] = "Reset your Site Manager password"
    message["From"] = sender
    message["To"] = to_email
    message.set_content(
        "A password reset was requested for your Site Manager admin account.\n\n"
        f"Use this link within 30 minutes to set a new password:\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        smtp.login(username, password)
        smtp.send_message(message)


def _reset_request_is_limited(client_key):
    now = time.monotonic()
    recent = [t for t in _reset_requests.get(client_key, []) if now - t < RESET_REQUEST_WINDOW]
    if len(recent) >= RESET_REQUEST_LIMIT:
        _reset_requests[client_key] = recent
        return True
    recent.append(now)
    _reset_requests[client_key] = recent
    return False


def _reset_token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class ForgotPasswordIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=40, max_length=100)
    new_password: str = Field(min_length=12, max_length=200)


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotPasswordIn, request: Request, db=Depends(get_db)):
    admin_email, base_url, host, port, username, password, sender = _password_reset_configuration()
    client_key = request.client.host if request.client else "unknown"
    response = {"message": "If that email is configured for the administrator, a reset link will be sent."}
    if _reset_request_is_limited(client_key):
        return response

    email = body.email.strip().lower()
    if email != admin_email:
        return response
    admin = db.execute(
        "SELECT id FROM users WHERE username = ? AND role = 'admin' AND is_active = 1",
        (os.environ.get("ADMIN_RESET_USERNAME", "admin").strip().lower(),),
    ).fetchone()
    if not admin:
        return response

    token = secrets.token_urlsafe(32)
    token_hash = _reset_token_hash(token)
    now = int(time.time())
    db.execute("DELETE FROM password_reset_tokens WHERE expires_at <= ?", (now,))
    db.execute("DELETE FROM password_reset_tokens WHERE user_id = ?", (admin["id"],))
    db.execute(
        "INSERT INTO password_reset_tokens (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash, admin["id"], iso_now(), now + RESET_TOKEN_SECONDS),
    )
    db.commit()
    reset_url = f"{base_url}/#reset_token={quote(token)}"
    try:
        _send_password_reset_email(
            email, reset_url, (host, port, username, password, sender)
        )
    except (OSError, smtplib.SMTPException) as exc:
        db.execute("DELETE FROM password_reset_tokens WHERE token_hash = ?", (token_hash,))
        db.commit()
        logger.exception("Could not send admin password reset email")
        raise HTTPException(503, "Could not send a password reset email. Try again later.") from exc
    return response


@router.post("/auth/reset-password")
def reset_password(body: ResetPasswordIn, db=Depends(get_db)):
    token_hash = _reset_token_hash(body.token)
    row = db.execute(
        "SELECT t.user_id FROM password_reset_tokens t "
        "JOIN users u ON u.id = t.user_id "
        "WHERE t.token_hash = ? AND t.expires_at > ? "
        "AND u.role = 'admin' AND u.is_active = 1",
        (token_hash, int(time.time())),
    ).fetchone()
    if not row:
        raise HTTPException(400, "This password reset link is invalid or has expired.")
    consumed = db.execute(
        "DELETE FROM password_reset_tokens WHERE token_hash = ? AND expires_at > ?",
        (token_hash, int(time.time())),
    )
    if consumed.rowcount != 1:
        raise HTTPException(400, "This password reset link is invalid or has expired.")
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), row["user_id"]))
    db.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))
    db.execute("DELETE FROM password_reset_tokens WHERE user_id = ?", (row["user_id"],))
    db.commit()
    return {"message": "Password reset. You can now sign in."}


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class LocalSetupIn(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=12, max_length=200)

    @field_validator("username")
    @classmethod
    def lower_username(cls, value):
        return value.strip().lower()

    @field_validator("full_name")
    @classmethod
    def tidy_name(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Full name must be at least 2 characters")
        return value


def _local_desktop_enabled():
    return os.environ.get("SITE_MANAGER_LOCAL_APP") == "1"


@router.get("/auth/setup-status")
def setup_status(db=Depends(get_db)):
    needs_setup = _local_desktop_enabled() and not db.execute(
        "SELECT 1 FROM users LIMIT 1"
    ).fetchone()
    return {"needs_setup": needs_setup}


@router.post("/auth/setup")
def setup_local_admin(body: LocalSetupIn, db=Depends(get_db)):
    if not _local_desktop_enabled():
        raise HTTPException(404, "Local setup is not enabled")
    try:
        db.execute("BEGIN" if db.is_postgres else "BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise HTTPException(409, "This local app has already been set up")
        cur = db.execute(
            "INSERT INTO users (username, full_name, password_hash, role, is_active, created_at) "
            "VALUES (?, ?, ?, 'admin', 1, ?)",
            (body.username, body.full_name, hash_password(body.password), iso_now()),
        )
        token = create_session(db, cur.lastrowid)
        db.commit()
        return {"token": token}
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "That username is already in use") from exc


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/auth/login")
def login(body: LoginIn, db=Depends(get_db)):
    username = body.username.strip().lower()
    throttle_check(username)
    row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not row or not row["is_active"] or not verify_password(body.password, row["password_hash"]):
        throttle_fail(username)
        raise HTTPException(401, "Wrong username or password")
    throttle_clear(username)
    token = create_session(db, row["id"])
    db.commit()
    return {"token": token}


@router.post("/auth/logout")
def logout(user=Depends(current_user), db=Depends(get_db)):
    end_session(db, user["token"])
    db.commit()
    return {"ok": True}


@router.get("/auth/me")
def me(user=Depends(current_user)):
    return {**{k: user[k] for k in ("id", "username", "full_name", "role", "site_ids")},
            "today": today().isoformat()}


@router.post("/auth/change-password")
def change_password(body: PasswordChange, user=Depends(current_user), db=Depends(get_db)):
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(422, "Current password is wrong")
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), user["id"]))
    audit.log(db, user, "change_password", "user", user["id"])
    db.commit()
    return {"ok": True}


# ---------- users (admin) ----------
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["admin", "site_manager"]
    site_ids: List[int] = []

    @field_validator("username")
    @classmethod
    def lower(cls, v):
        return v.lower()


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=100)
    password: Optional[str] = Field(None, min_length=8, max_length=200)
    role: Optional[Literal["admin", "site_manager"]] = None
    is_active: Optional[bool] = None
    site_ids: Optional[List[int]] = None


def _user_rows(db):
    users = [dict(r) for r in db.execute(
        "SELECT id, username, full_name, role, is_active FROM users ORDER BY username").fetchall()]
    links = db.execute("SELECT user_id, site_id FROM user_sites").fetchall()
    for u in users:
        u["is_active"] = bool(u["is_active"])
        u["site_ids"] = [l["site_id"] for l in links if l["user_id"] == u["id"]]
    return users


def _check_sites_exist(db, site_ids):
    found = db.execute(f"SELECT id FROM sites WHERE id IN {in_clause(site_ids)}", list(site_ids)).fetchall()
    if len(found) != len(set(site_ids)):
        raise HTTPException(422, "One of the selected sites does not exist")


@router.get("/users")
def list_users(user=Depends(admin_only), db=Depends(get_db)):
    return _user_rows(db)


@router.post("/users", status_code=201)
def create_user(body: UserIn, user=Depends(admin_only), db=Depends(get_db)):
    if body.role == "site_manager" and not body.site_ids:
        raise HTTPException(422, "Assign at least one site to a Site Manager")
    _check_sites_exist(db, body.site_ids)
    try:
        cur = db.execute(
            "INSERT INTO users (username, full_name, password_hash, role, is_active, created_at) VALUES (?,?,?,?,1,?)",
            (body.username, body.full_name.strip(), hash_password(body.password), body.role, iso_now()),
        )
    except IntegrityError:
        raise HTTPException(409, "That username is already taken")
    uid = cur.lastrowid
    if body.role == "site_manager":
        for sid in set(body.site_ids):
            db.execute("INSERT INTO user_sites (user_id, site_id) VALUES (?, ?)", (uid, sid))
    audit.log(db, user, "create", "user", uid, details={"username": body.username, "role": body.role, "site_ids": body.site_ids})
    db.commit()
    return {"id": uid}


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, user=Depends(admin_only), db=Depends(get_db)):
    row = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "User not found")
    if user_id == user["id"] and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(422, "You cannot deactivate or demote your own account")
    changes = {}
    if body.full_name is not None:
        db.execute("UPDATE users SET full_name = ? WHERE id = ?", (body.full_name.strip(), user_id))
        changes["full_name"] = body.full_name.strip()
    if body.password is not None:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.password), user_id))
        db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        changes["password"] = "reset"
    if body.role is not None:
        db.execute("UPDATE users SET role = ? WHERE id = ?", (body.role, user_id))
        changes["role"] = body.role
    if body.is_active is not None:
        db.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if body.is_active else 0, user_id))
        changes["is_active"] = body.is_active
        if not body.is_active:
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    if body.site_ids is not None:
        _check_sites_exist(db, body.site_ids)
        db.execute("DELETE FROM user_sites WHERE user_id = ?", (user_id,))
        for sid in set(body.site_ids):
            db.execute("INSERT INTO user_sites (user_id, site_id) VALUES (?, ?)", (user_id, sid))
        changes["site_ids"] = body.site_ids
    final = db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()["role"]
    if final == "site_manager" and not db.execute("SELECT 1 FROM user_sites WHERE user_id = ?", (user_id,)).fetchone():
        db.rollback()
        raise HTTPException(422, "A Site Manager needs at least one site")
    audit.log(db, user, "update", "user", user_id, details=changes)
    db.commit()
    return {"ok": True}


# ---------- settings (admin) ----------
class SettingsIn(BaseModel):
    overtime_multiplier: float = Field(gt=0, le=5)


class CompanySettingsIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=120)
    logo_data: Optional[str] = Field(None, max_length=1_400_000)

    @field_validator("company_name")
    @classmethod
    def tidy_company_name(cls, value):
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("company_name must have at least 2 characters")
        return value


def _setting(db, key, default=""):
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _logo_bytes(data_uri):
    prefix, separator, encoded = data_uri.partition(",")
    mime_types = {"data:image/png;base64": b"\x89PNG\r\n\x1a\n",
                  "data:image/jpeg;base64": b"\xff\xd8\xff"}
    if not separator or prefix not in mime_types:
        raise HTTPException(422, "Upload a PNG or JPEG logo")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "The logo file is not valid base64 image data")
    if not data.startswith(mime_types[prefix]) or len(data) > 1024 * 1024:
        raise HTTPException(422, "The logo must be a valid PNG or JPEG no larger than 1 MB")
    try:
        width, height = ImageReader(io.BytesIO(data)).getSize()
    except (OSError, ValueError, TypeError):
        raise HTTPException(422, "The uploaded logo image could not be read")
    if width < 1 or height < 1 or width > 4000 or height > 4000 or width * height > 12_000_000:
        raise HTTPException(422, "The logo image dimensions are too large")
    return data


@router.get("/settings")
def get_settings(user=Depends(current_user), db=Depends(get_db)):
    rows = db.execute("SELECT key, value FROM settings").fetchall()
    return {
        "overtime_multiplier": float(next((r["value"] for r in rows if r["key"] == "overtime_multiplier"), 1.5)),
        "company_name": next((r["value"] for r in rows if r["key"] == "company_name"), ""),
        "has_logo": any(r["key"] == "company_logo_data" for r in rows),
    }


@router.get("/settings/company")
def get_company_settings(user=Depends(admin_only), db=Depends(get_db)):
    return {"company_name": _setting(db, "company_name"),
            "logo_data": _setting(db, "company_logo_data") or None}


@router.put("/settings/company")
def put_company_settings(body: CompanySettingsIn, user=Depends(admin_only), db=Depends(get_db)):
    old_name = _setting(db, "company_name")
    db.execute(
        "INSERT INTO settings (key, value) VALUES ('company_name', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (body.company_name,),
    )
    logo_changed = "logo_data" in body.model_fields_set
    logo_action = "unchanged"
    if logo_changed:
        if body.logo_data:
            _logo_bytes(body.logo_data)
            db.execute(
                "INSERT INTO settings (key, value) VALUES ('company_logo_data', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (body.logo_data,),
            )
            logo_action = "uploaded"
        else:
            db.execute("DELETE FROM settings WHERE key = 'company_logo_data'")
            logo_action = "removed"
    audit.log(db, user, "update", "company_settings", details={
        "company_name": {"from": old_name, "to": body.company_name}, "logo": logo_action,
    })
    db.commit()
    return {"company_name": body.company_name, "has_logo": bool(_setting(db, "company_logo_data"))}


@router.put("/settings")
def put_settings(body: SettingsIn, user=Depends(admin_only), db=Depends(get_db)):
    old = db.execute("SELECT value FROM settings WHERE key = 'overtime_multiplier'").fetchone()
    db.execute(
        "INSERT INTO settings (key, value) VALUES ('overtime_multiplier', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(body.overtime_multiplier),),
    )
    audit.log(db, user, "update", "settings", None,
              details={"overtime_multiplier": {"from": old["value"] if old else None, "to": body.overtime_multiplier}})
    db.commit()
    return {"overtime_multiplier": body.overtime_multiplier}


# ---------- audit log (admin) ----------
@router.get("/audit")
def audit_log(entity: Optional[str] = None, username: Optional[str] = None, limit: int = 200,
              user=Depends(admin_only), db=Depends(get_db)):
    sql, params = "SELECT * FROM audit_log WHERE 1=1", []
    if entity:
        sql += " AND entity = ?"
        params.append(entity)
    if username:
        sql += " AND username = ?"
        params.append(username)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 1000)))
    return [dict(r) for r in db.execute(sql, params).fetchall()]
