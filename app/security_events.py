import json
from datetime import timedelta

from flask import current_app, g, request

from app.auth import ensure_aware_utc
from app.db import db
from app.models import utc_now

download_counts = {}


def source_ip_from_request():
    return request.headers.get("X-Forwarded-For", request.remote_addr)


def record_security_event(event_type, severity="INFO", details=None, commit=True):
    current_user = getattr(g, "current_user", None)
    current_session = getattr(g, "current_session", None)
    source_ip = source_ip_from_request()
    details = details or {}
    current_app.logger.info(
        "security_event %s",
        json.dumps(
            {
                "event": "security_event",
                "event_type": event_type,
                "severity": severity,
                "source_ip": source_ip,
                "remote_addr": source_ip,
                "path": request.path,
                "user_id": current_user.public_id if current_user else None,
                "user_role": current_user.role if current_user else None,
                "session_id": current_session.id if current_session else None,
                "details": details,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    )
    if commit:
        db.session.commit()


def update_session_download_count(current_session):
    now = utc_now()
    counter = download_counts.get(current_session.id)
    window_seconds = current_app.config["BULK_DOWNLOAD_WINDOW_SECONDS"]
    if (
        not counter
        or ensure_aware_utc(counter["window_started_at"])
        < now - timedelta(seconds=window_seconds)
    ):
        download_counts[current_session.id] = {
            "window_started_at": now,
            "count": 1,
        }
        return 1

    counter["count"] += 1
    return counter["count"]


def detect_bulk_document_download(document):
    current_session = getattr(g, "current_session", None)
    if not current_session:
        return

    record_security_event(
        "DOCUMENT_DOWNLOAD",
        details={
            "document_id": document.public_id,
            "classification": document.classification,
            "title": document.title,
        },
        commit=False,
    )
    download_count = update_session_download_count(current_session)
    if download_count < current_app.config["BULK_DOWNLOAD_THRESHOLD"]:
        db.session.commit()
        return

    current_session.revoked_at = utc_now()
    record_security_event(
        "BULK_DOCUMENT_DOWNLOAD",
        severity="HIGH",
        details={
            "download_count": download_count,
            "window_seconds": current_app.config["BULK_DOWNLOAD_WINDOW_SECONDS"],
        },
        commit=False,
    )
    db.session.commit()
