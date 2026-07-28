from datetime import timedelta

from flask import current_app, g

from app.auth import ensure_aware_utc
from app.db import db
from app.models import utc_now
from app.request_logging import format_current_request_log_line

download_counts = {}


def log_security_request(commit=True):
    current_app.logger.info(format_current_request_log_line())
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

    log_security_request(commit=False)
    download_count = update_session_download_count(current_session)
    if download_count < current_app.config["BULK_DOWNLOAD_THRESHOLD"]:
        db.session.commit()
        return

    current_session.revoked_at = utc_now()
    log_security_request(commit=False)
    db.session.commit()
