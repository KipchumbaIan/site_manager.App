"""Replay-safe handling for client mutations that may be retried after offline sync."""
import hashlib
import re
import time

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .db import connect
from .utils import iso_now

_OPERATION_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I)


def _find_record(token_hash, operation_id):
    db = connect()
    try:
        session = db.execute(
            "SELECT s.user_id FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at >= ? AND u.is_active = 1",
            (token_hash, int(time.time())),
        ).fetchone()
        if not session:
            return None, None
        user_id = session["user_id"]
        record = db.execute(
            "SELECT fingerprint, status_code, content_type, response_body FROM idempotency_records "
            "WHERE user_id = ? AND operation_id = ?",
            (user_id, operation_id),
        ).fetchone()
        return user_id, dict(record) if record else None
    finally:
        db.close()


def _save_record(user_id, operation_id, fingerprint, status_code, content_type, response_body):
    db = connect()
    try:
        db.execute(
            "INSERT INTO idempotency_records "
            "(user_id, operation_id, fingerprint, status_code, content_type, response_body, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, operation_id) DO NOTHING",
            (user_id, operation_id, fingerprint, status_code, content_type, response_body, iso_now()),
        )
        db.commit()
    finally:
        db.close()


async def idempotent_request(request: Request, call_next):
    operation_id = request.headers.get("Idempotency-Key")
    if not operation_id:
        return await call_next(request)
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"} or not _OPERATION_ID.fullmatch(operation_id):
        return JSONResponse({"detail": "Invalid idempotency key"}, status_code=400)

    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return await call_next(request)

    body = await request.body()
    fingerprint = hashlib.sha256(
        b"\n".join((
            request.method.encode(),
            request.url.path.encode(),
            request.url.query.encode(),
            body,
        ))
    ).hexdigest()
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    user_id, record = await run_in_threadpool(_find_record, token_hash, operation_id)
    if user_id is None:
        return await call_next(request)
    if record:
        if record["fingerprint"] != fingerprint:
            return JSONResponse(
                {"detail": "This idempotency key was already used for a different request"},
                status_code=409,
            )
        return Response(
            content=record["response_body"],
            status_code=record["status_code"],
            media_type=record["content_type"],
        )

    response = await call_next(request)
    if not 200 <= response.status_code < 300:
        return response

    chunks = [chunk async for chunk in response.body_iterator]
    response_body = b"".join(chunks).decode("utf-8")
    content_type = response.headers.get("content-type", "application/json")
    await run_in_threadpool(
        _save_record, user_id, operation_id, fingerprint, response.status_code, content_type, response_body
    )
    return Response(
        content=response_body,
        status_code=response.status_code,
        headers={k: v for k, v in response.headers.items() if k.lower() not in {"content-length", "content-type"}},
        media_type=content_type,
    )
