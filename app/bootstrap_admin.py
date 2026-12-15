"""Create the first administrator for a fresh database."""
import getpass
import re

from . import db
from .security import hash_password
from .utils import iso_now


def create_admin(username: str, full_name: str, password: str) -> int:
    username = username.strip().lower()
    full_name = full_name.strip()
    if not re.fullmatch(r"[a-z0-9._-]{3,40}", username):
        raise ValueError("Username must be 3-40 letters, numbers, dots, underscores or hyphens.")
    if len(full_name) < 2 or len(full_name) > 100:
        raise ValueError("Full name must be between 2 and 100 characters.")
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")

    db.init_db()
    conn = db.connect()
    try:
        existing = conn.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
        if existing:
            raise ValueError("An administrator already exists in this database.")
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            raise ValueError("That username is already in use.")
        cur = conn.execute(
            "INSERT INTO users (username, full_name, password_hash, role, is_active, created_at) "
            "VALUES (?, ?, ?, 'admin', 1, ?)",
            (username, full_name, hash_password(password), iso_now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def main():
    username = input("Admin username: ")
    full_name = input("Admin full name: ")
    password = getpass.getpass("Admin password (12+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match.")
    user_id = create_admin(username, full_name, password)
    print(f"Created administrator {username.strip().lower()} (user id {user_id}).")


if __name__ == "__main__":
    main()
