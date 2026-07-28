import os


def env_flag(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
    APP_NAME = os.environ.get("APP_NAME", "Vulnerable Hospital Booking")
    DOCUMENT_STORAGE_ROOT = os.environ.get("DOCUMENT_STORAGE_ROOT", "storage")
    STORAGE_HEALTHCHECK_PATH = os.environ.get("STORAGE_HEALTHCHECK_PATH", ".healthcheck")
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local")
    DOCUMENT_STORAGE_BUCKET = os.environ.get("DOCUMENT_STORAGE_BUCKET", "")
    AWS_REGION = os.environ.get("AWS_REGION", "ap-northeast-2")
    APP_LOG_FILE = os.environ.get("APP_LOG_FILE", "")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://hospital:hospital@localhost:5432/hospital",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    BULK_DOWNLOAD_WINDOW_SECONDS = int(os.environ.get("BULK_DOWNLOAD_WINDOW_SECONDS", "60"))
    BULK_DOWNLOAD_THRESHOLD = int(os.environ.get("BULK_DOWNLOAD_THRESHOLD", "5"))
    APP_ACCESS_LOG_ENABLED = env_flag("APP_ACCESS_LOG_ENABLED", True)
    ACCESS_LOG_PATH = os.environ.get("ACCESS_LOG_PATH", "/var/log/app/access.log")
    ACCESS_LOG_MAX_BYTES = int(os.environ.get("ACCESS_LOG_MAX_BYTES", str(10 * 1024 * 1024)))
    ACCESS_LOG_BACKUP_COUNT = int(os.environ.get("ACCESS_LOG_BACKUP_COUNT", "5"))
