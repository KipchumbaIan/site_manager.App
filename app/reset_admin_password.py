"""Reset an administrator password in the configured database."""
import getpass
import re

from . import db
from .security import hash_password


def reset_admin_password(username: str, password: str) -> None:
    username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,40}", username):
        raise ValueError("Username must be 3-40 letters, numbers, dots, underscores or hyphens.")
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")

    conn = db.connect()
    try:
        user = conn.execute(
            "SELECT id FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()
        if not user:
            raise ValueError(f"No administrator account named {username!r} exists in this database.")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user["id"]),
        )
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        conn.commit()
    finally:
        conn.close()


def main():
    if db.POSTGRES:
        target = "the configured PostgreSQL database"
    else:
        target = f"the local SQLite database at {db.DB_PATH}"
    print(f"Target: {target}")
    if input("Continue with this database? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return
    username = input("Admin username [admin]: ").strip() or "admin"
    password = getpass.getpass("New admin password (12+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match.")
    reset_admin_password(username, password)
    print(f"Password reset for administrator {username.strip().lower()}.")


if __name__ == "__main__":
    main()
