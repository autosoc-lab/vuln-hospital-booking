import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from flask import current_app, g, has_request_context, request

from app.auth import hash_value


IGNORED_EVENT_PATH_PREFIXES = ("/static/",)
APACHE_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def should_log_app_event(path):
    return not path.startswith(IGNORED_EVENT_PATH_PREFIXES)


def log_app_event(response):
    if not should_log_app_event(request.path):
        return response

    current_app.logger.info("app_event %s", format_app_event_json(response))
    return response


def format_app_event_json(response):
    current_user = getattr(g, "current_user", None)
    current_session = getattr(g, "current_session", None)
    remote_addr = access_log_remote_addr()
    user_agent_hash = hash_value(request.headers.get("User-Agent", ""))
    content_length = response.calculate_content_length()
    event = {
        "event": "app_request",
        "method": request.method,
        "path": request.path,
        "endpoint": request.endpoint,
        "status_code": response.status_code,
        "remote_addr": remote_addr,
        "source_ip": remote_addr,
        "user_id": current_user.public_id if current_user else None,
        "user_role": current_user.role if current_user else None,
        "content_length": content_length,
    }

    if current_session:
        event["session_id"] = current_session.id
        event["session_ip_mismatch"] = (
            bool(current_session.source_ip)
            and bool(remote_addr)
            and current_session.source_ip != remote_addr
        )
        event["session_user_agent_mismatch"] = (
            bool(current_session.user_agent_hash)
            and current_session.user_agent_hash != user_agent_hash
        )

    query_string = request.query_string.decode("utf-8", errors="replace")
    if query_string:
        event["query_string"] = query_string

    request_id = request.headers.get("X-Request-ID")
    if request_id:
        event["request_id"] = request_id

    return json.dumps(event, ensure_ascii=False, sort_keys=True)


def register_file_logging(app):
    log_file = app.config.get("APP_LOG_FILE")
    if not log_file:
        return

    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    handler = logging.FileHandler(log_file)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.setLevel(logging.INFO)
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def format_access_log_line(response):
    content_length = response.calculate_content_length()
    response_size = content_length if content_length is not None else "-"
    return format_current_request_log_line(
        status=response.status_code,
        size=response_size,
    )


def format_current_request_log_line(status=0, size="-"):
    if has_request_context():
        query_string = request.query_string.decode("utf-8", errors="replace")
        url = request.path
        if query_string:
            url = f"{url}?{query_string}"
        return format_apache_combined_log_line(
            remote_addr=access_log_remote_addr(),
            method=request.method,
            url=url,
            protocol=request.environ.get("SERVER_PROTOCOL", "HTTP/1.1"),
            status=status,
            size=size,
            referer=request.referrer or "-",
            user_agent=request.user_agent.string or "-",
        )

    return format_apache_combined_log_line(
        method="APP",
        url="/",
        status=status,
        size=size,
    )


def format_apache_combined_log_line(
    remote_addr="-",
    method="APP",
    url="/",
    protocol="HTTP/1.1",
    status=0,
    size="-",
    referer="-",
    user_agent="-",
):
    now = datetime.now(timezone.utc).astimezone()
    timestamp = (
        f"{now.day:02d}/{APACHE_MONTHS[now.month - 1]}/{now.year}:"
        f"{now.hour:02d}:{now.minute:02d}:{now.second:02d} {now.strftime('%z')}"
    )
    request_line = escape_apache_log_value(f"{method} {url} {protocol}")
    referer = escape_apache_log_value(referer)
    user_agent = escape_apache_log_value(user_agent)

    return (
        f'{remote_addr} - - [{timestamp}] "{request_line}" '
        f'{status} {size} "{referer}" "{user_agent}"'
    )


def escape_apache_log_value(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def access_log_remote_addr():
    remote_addr = request.headers.get("X-Forwarded-For", request.remote_addr) or "-"
    return remote_addr.split(",", 1)[0].strip() or "-"


def register_file_access_logging(app):
    access_log_path = app.config.get("ACCESS_LOG_PATH")
    if not access_log_path:
        return

    access_log_dir = os.path.dirname(access_log_path)
    if access_log_dir:
        os.makedirs(access_log_dir, exist_ok=True)
    access_logger = logging.getLogger("access")
    access_logger.setLevel(logging.INFO)
    access_logger.propagate = False

    if not any(
        isinstance(handler, RotatingFileHandler)
        and getattr(handler, "baseFilename", None) == os.path.abspath(access_log_path)
        for handler in access_logger.handlers
    ):
        handler = RotatingFileHandler(
            access_log_path,
            maxBytes=app.config.get("ACCESS_LOG_MAX_BYTES", 10 * 1024 * 1024),
            backupCount=app.config.get("ACCESS_LOG_BACKUP_COUNT", 5),
        )
        handler.setFormatter(logging.Formatter("%(message)s"))
        access_logger.addHandler(handler)

    @app.after_request
    def log_access_request(response):
        access_logger.info(format_access_log_line(response))
        return response


def configure_app_log_format(app):
    for handler in app.logger.handlers:
        handler.setFormatter(logging.Formatter("%(message)s"))


def register_request_event_logging(app):
    register_file_logging(app)
    configure_app_log_format(app)
    if app.config.get("APP_ACCESS_LOG_ENABLED", True):
        app.after_request(log_app_event)
    register_file_access_logging(app)
