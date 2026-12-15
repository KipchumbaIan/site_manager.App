"""Audit log: who changed what, and when. Written in the same transaction as the change."""
from .utils import iso_now, to_json


def log(db, user, action: str, entity: str, entity_id=None, site_id=None, details=None):
    db.execute(
        "INSERT INTO audit_log (ts, user_id, username, action, entity, entity_id, site_id, details) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            iso_now(),
            user["id"] if user else None,
            user["username"] if user else "system",
            action,
            entity,
            entity_id,
            site_id,
            to_json(details) if details is not None else None,
        ),
    )
