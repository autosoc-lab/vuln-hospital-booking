import json
import re
import time
from hashlib import sha256
from urllib.parse import unquote_plus

from flask import current_app, g, request


IGNORED_EVENT_PATH_PREFIXES = ("/static/",)
MAX_INSPECTED_BODY_BYTES = 128 * 1024
SQLI_PATTERNS = (
    re.compile(r"(?i)(?:'|%27)?\s*(?:\)|%29)?\s+(?:or|and)\s+\d+\s*=\s*\d+"),
    re.compile(r"(?i)\bunion\s+(?:all\s+)?select\b"),
    re.compile(r"(?i)\b(?:information_schema|pg_catalog|user_sessions|session_token)\b"),
    re.compile(r"(?i)\b(?:sleep|pg_sleep|benchmark)\s*\("),
)


def should_log_app_event(path):
    return not path.startswith(IGNORED_EVENT_PATH_PREFIXES)


def contains_sqli_probe(value):
    return any(pattern.search(value) for pattern in SQLI_PATTERNS)


def inspect_request_for_sqli():
    query = unquote_plus(request.query_string.decode("utf-8", errors="replace"))
    candidates = [query]

    content_type = (request.content_type or "").lower()
    content_length = request.content_length or 0
    inspectable_body = any(
        allowed in content_type
        for allowed in (
            "application/json",
            "application/x-www-form-urlencoded",
            "text/",
        )
    )
    if inspectable_body and content_length <= MAX_INSPECTED_BODY_BYTES:
        candidates.append(request.get_data(cache=True, as_text=True))

    return any(contains_sqli_probe(value) for value in candidates if value)


def start_app_event_timer():
    if should_log_app_event(request.path):
        g.app_event_started_at = time.perf_counter()
        g.app_event_sqli_probe = inspect_request_for_sqli()


def log_app_event(response):
    if not should_log_app_event(request.path):
        return response

    started_at = getattr(g, "app_event_started_at", None)
    duration_ms = None
    if started_at is not None:
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)

    current_user = getattr(g, "current_user", None)
    current_session = getattr(g, "current_session", None)
    remote_addr = request.headers.get("X-Forwarded-For", request.remote_addr)
    user_agent_hash = sha256(
        request.headers.get("User-Agent", "").encode("utf-8")
    ).hexdigest()
    event = {
        "event": "app_request",
        "method": request.method,
        "path": request.path,
        "endpoint": request.endpoint,
        "status_code": response.status_code,
        "duration_ms": duration_ms,
        "remote_addr": remote_addr,
        "user_id": current_user.public_id if current_user else None,
        "user_role": current_user.role if current_user else None,
        "session_id": current_session.id if current_session else None,
        "session_origin_ip": current_session.source_ip if current_session else None,
        "session_ip_mismatch": bool(
            current_session and current_session.source_ip != remote_addr
        ),
        "session_user_agent_mismatch": bool(
            current_session
            and current_session.user_agent_hash
            and current_session.user_agent_hash != user_agent_hash
        ),
        "sqli_probe": bool(getattr(g, "app_event_sqli_probe", False)),
        "content_length": request.content_length,
    }

    request_id = request.headers.get("X-Request-ID")
    if request_id:
        event["request_id"] = request_id

    query_string = request.query_string.decode("utf-8", errors="replace")
    if query_string:
        event["query_string"] = query_string

    current_app.logger.info(
        "app_event %s",
        json.dumps(event, ensure_ascii=False, sort_keys=True),
    )
    return response


def register_request_event_logging(app):
    app.before_request(start_app_event_timer)
    app.after_request(log_app_event)
