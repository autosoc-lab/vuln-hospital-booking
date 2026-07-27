import json

from flask import current_app, g, request


def source_ip_from_request():
    return request.headers.get("X-Forwarded-For", request.remote_addr)


def record_security_event(event_type, severity="INFO", details=None):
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
