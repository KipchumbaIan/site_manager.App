"""Passwords, sessions and role / site access rules."""
import hashlib
import hmac
import os
import secrets
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .db import get_db, in_clause
from .utils import iso_now

SESSION_SECONDS = int(os.environ.get("SESSION_DAYS", "7")) * 86400
_bearer = HTTPBearer(auto_error=False)


# ---------- passwords (PBKDF2, standard library only) ----------
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200_000)
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ---------- sessions ----------
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (_hash_token(token), user_id, iso_now(), int(time.time()) + SESSION_SECONDS),
    )
    db.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    return token


def end_session(db, token: str):
    db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


def current_user(creds: HTTPAuthorizationCredentials = Depends(_bearer), db=Depends(get_db)) -> dict:
    if not creds:
        raise HTTPException(401, "Please sign in")
    row = db.execute(
        "SELECT u.id, u.username, u.full_name, u.role, u.is_active, s.expires_at "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (_hash_token(creds.credentials),),
    ).fetchone()
    if not row or row["expires_at"] < time.time() or not row["is_active"]:
        raise HTTPException(401, "Your session has expired. Please sign in again")
    user = {k: row[k] for k in ("id", "username", "full_name", "role")}
    if user["role"] == "admin":
        site_rows = db.execute("SELECT id FROM sites").fetchall()
    else:
        site_rows = db.execute("SELECT site_id AS id FROM user_sites WHERE user_id = ?", (user["id"],)).fetchall()
    user["site_ids"] = [r["id"] for r in site_rows]
    user["token"] = creds.credentials
    return user


def admin_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Only an Admin can do this")
    return user


# ---------- site scoping ----------
def check_site(user: dict, site_id: int) -> int:
    """Raise unless the user may work with this site."""
    if site_id not in user["site_ids"]:
        if user["role"] == "admin":
            raise HTTPException(404, "Site not found")
        raise HTTPException(403, "You do not have access to this site")
    return site_id


def check_site_active(db, user: dict, site_id: int) -> int:
    """Raise unless the user may write new records for this active site."""
    check_site(user, site_id)
    row = db.execute("SELECT name, is_active FROM sites WHERE id = ?", (site_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Site not found")
    if not row["is_active"]:
        raise HTTPException(409, f"{row['name']} is deactivated. Activate the site before adding or editing records.")
    return site_id


def check_sites_active(db, user: dict, site_ids) -> list:
    ids = list(site_ids)
    for site_id in ids:
        check_site(user, site_id)
    inactive = db.execute(
        f"SELECT name FROM sites WHERE id IN {in_clause(ids)} AND is_active = ?",
        [*ids, False],
    ).fetchall()
    if inactive:
        names = ", ".join(row["name"] for row in inactive)
        raise HTTPException(409, f"{names} is deactivated. Activate the site before adding or editing records.")
    return ids


def scope_sites(user: dict, site_id=None) -> list:
    """Site ids a request may cover: the requested one (if allowed) or everything the user can see."""
    if site_id is not None:
        return [check_site(user, site_id)]
    return list(user["site_ids"])


# ---------- login throttle (in memory, per username) ----------
_failures: dict = {}
MAX_FAILURES, WINDOW = 5, 300


def throttle_check(username: str):
    now = time.time()
    recent = [t for t in _failures.get(username, []) if now - t < WINDOW]
    _failures[username] = recent
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes")


def throttle_fail(username: str):
    _failures.setdefault(username, []).append(time.time())


def throttle_clear(username: str):
    _failures.pop(username, None)
