import io
import json
import os
import shutil
import tempfile
import unittest

from flask import request
from sqlalchemy import select

from app import create_app
from app.db import db
from app.models import (
    Appointment,
    CLASSIFICATION_ADMIN_ONLY,
    DoctorAvailabilitySlot,
    GeneratedPdf,
    MedicalDocument,
    SecurityEvent,
    User,
    UserSession,
)
from app.pdf import KOREAN_FONT_NAME
from app.request_logging import format_access_log_line
from app.seed import seed_database


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    APP_NAME = "Test Hospital"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    DOCUMENT_STORAGE_ROOT = ""
    STORAGE_HEALTHCHECK_PATH = ".healthcheck"
    BULK_DOWNLOAD_WINDOW_SECONDS = 60
    BULK_DOWNLOAD_THRESHOLD = 3
    ACCESS_LOG_PATH = None
    ACCESS_LOG_MAX_BYTES = 10 * 1024 * 1024
    ACCESS_LOG_BACKUP_COUNT = 5


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.storage_dir = tempfile.mkdtemp()
        TestConfig.DOCUMENT_STORAGE_ROOT = self.storage_dir
        self.app = create_app(TestConfig)
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
            seed_database()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()
        shutil.rmtree(self.storage_dir, ignore_errors=True)

    def login(self, username, password):
        return self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=False,
        )

    def register(self, username, full_name, email, password, password_confirm=None):
        return self.client.post(
            "/register",
            data={
                "username": username,
                "full_name": full_name,
                "email": email,
                "password": password,
                "password_confirm": password_confirm or password,
            },
            follow_redirects=False,
        )

    def test_register_page_renders_signup_form(self):
        response = self.client.get("/register")

        self.assertEqual(response.status_code, 200)
        self.assertIn("회원가입".encode(), response.data)
        self.assertIn("가입하기".encode(), response.data)

    def test_register_creates_patient_account_and_logs_in(self):
        response = self.register(
            "charlie",
            "최지우",
            "charlie@example.local",
            "Pass12",
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")
        with self.app.app_context():
            user = db.session.scalar(select(User).where(User.username == "charlie"))
            self.assertIsNotNone(user)
            self.assertEqual(user.full_name, "최지우")
            self.assertEqual(user.email, "charlie@example.local")
            self.assertEqual(user.role, "PATIENT")
            self.assertEqual(UserSession.query.filter_by(user_id=user.id).count(), 1)

        profile_response = self.client.get("/api/profile")
        self.assertEqual(profile_response.status_code, 200)
        self.assertEqual(profile_response.get_json()["profile"]["username"], "charlie")

    def test_register_rejects_password_confirmation_mismatch(self):
        response = self.register(
            "charlie",
            "최지우",
            "charlie@example.local",
            "PatientPass456!",
            password_confirm="different-password",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("비밀번호 확인이 일치하지 않습니다".encode(), response.data)
        with self.app.app_context():
            user = db.session.scalar(select(User).where(User.username == "charlie"))
            self.assertIsNone(user)

    def test_register_rejects_invalid_email_format(self):
        response = self.register(
            "charlie",
            "최지우",
            "not-an-email",
            "PatientPass456!",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("이메일 형식이 올바르지 않습니다".encode(), response.data)
        with self.app.app_context():
            user = db.session.scalar(select(User).where(User.username == "charlie"))
            self.assertIsNone(user)

    def test_register_rejects_username_with_non_english_or_leading_number(self):
        korean_response = self.register(
            "홍길동",
            "최지우",
            "charlie@example.local",
            "Pass12",
        )
        leading_number_response = self.register(
            "1charlie",
            "최지우",
            "charlie2@example.local",
            "Pass12",
        )

        self.assertEqual(korean_response.status_code, 400)
        self.assertIn(
            "아이디는 영문으로 시작하고 영문 또는 숫자만 사용할 수 있습니다".encode(),
            korean_response.data,
        )
        self.assertEqual(leading_number_response.status_code, 400)
        self.assertIn(
            "아이디는 영문으로 시작하고 영문 또는 숫자만 사용할 수 있습니다".encode(),
            leading_number_response.data,
        )

    def test_register_rejects_password_shorter_than_six_characters(self):
        response = self.register(
            "charlie",
            "최지우",
            "charlie@example.local",
            "Pass1",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("비밀번호는 6자 이상이어야 합니다".encode(), response.data)
        with self.app.app_context():
            user = db.session.scalar(select(User).where(User.username == "charlie"))
            self.assertIsNone(user)

    def test_register_rejects_duplicate_username_or_email(self):
        username_response = self.register(
            "alice",
            "최지우",
            "charlie@example.local",
            "PatientPass456!",
        )
        email_response = self.register(
            "charlie",
            "최지우",
            "alice@example.local",
            "PatientPass456!",
        )

        self.assertEqual(username_response.status_code, 409)
        self.assertIn("이미 사용 중인 아이디 또는 이메일입니다".encode(), username_response.data)
        self.assertEqual(email_response.status_code, 409)
        self.assertIn("이미 사용 중인 아이디 또는 이메일입니다".encode(), email_response.data)

    def test_profile_returns_current_user(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/api/profile")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["profile"]["username"], "alice")
        self.assertEqual(payload["profile"]["role"], "PATIENT")

    def test_plaintext_database_session_token_grants_account_access(self):
        self.login("admin", "AdminPass123!")
        with self.app.app_context():
            session_record = db.session.scalar(
                select(UserSession)
                .join(User)
                .where(User.username == "admin")
                .order_by(UserSession.created_at.desc())
            )
            stolen_token = session_record.session_token

        attacker_client = self.app.test_client()
        attacker_client.set_cookie("hospital_session", stolen_token)

        response = attacker_client.get("/admin")

        self.assertEqual(response.status_code, 200)

    def test_app_requests_emit_structured_event_log(self):
        self.login("alice", "PatientPass123!")

        with self.assertLogs(self.app.logger.name, level="INFO") as captured:
            response = self.client.get(
                "/api/profile",
                headers={"X-Request-ID": "test-request-1"},
            )

        self.assertEqual(response.status_code, 200)
        log_line = next(line for line in captured.output if "app_event " in line)
        event = json.loads(log_line.split("app_event ", 1)[1])
        self.assertEqual(event["event"], "app_request")
        self.assertEqual(event["method"], "GET")
        self.assertEqual(event["path"], "/api/profile")
        self.assertEqual(event["endpoint"], "api.profile")
        self.assertEqual(event["status_code"], 200)
        self.assertEqual(event["user_role"], "PATIENT")
        self.assertEqual(event["request_id"], "test-request-1")
        self.assertIsInstance(event["session_id"], int)
        self.assertFalse(event["session_ip_mismatch"])
        self.assertFalse(event["session_user_agent_mismatch"])
        self.assertIsInstance(event["duration_ms"], float)

    def test_app_request_log_flags_reused_session_from_different_client(self):
        self.client.post(
            "/login",
            data={"username": "dr.kim", "password": "DoctorPass123!"},
            headers={"X-Forwarded-For": "10.0.0.10", "User-Agent": "doctor-browser"},
            follow_redirects=False,
        )
        with self.app.app_context():
            session_record = db.session.scalar(
                select(UserSession).order_by(UserSession.created_at.desc())
            )
            stolen_token = session_record.session_token

        attacker_client = self.app.test_client()
        attacker_client.set_cookie("hospital_session", stolen_token)

        with self.assertLogs(self.app.logger.name, level="INFO") as captured:
            response = attacker_client.post(
                "/api/pdf/render",
                json={"title": "attack", "body": "test"},
                headers={"X-Forwarded-For": "203.0.113.10", "User-Agent": "curl/8.0"},
            )

        self.assertEqual(response.status_code, 201)
        log_line = next(line for line in captured.output if "app_event " in line)
        event = json.loads(log_line.split("app_event ", 1)[1])
        self.assertEqual(event["user_role"], "DOCTOR")
        self.assertEqual(event["session_id"], session_record.id)
        self.assertTrue(event["session_ip_mismatch"])
        self.assertTrue(event["session_user_agent_mismatch"])

    def test_page_requests_emit_structured_event_log(self):
        self.login("alice", "PatientPass123!")

        with self.assertLogs(self.app.logger.name, level="INFO") as captured:
            response = self.client.get("/profile")

        self.assertEqual(response.status_code, 200)
        log_line = next(line for line in captured.output if "app_event " in line)
        event = json.loads(log_line.split("app_event ", 1)[1])
        self.assertEqual(event["event"], "app_request")
        self.assertEqual(event["path"], "/profile")
        self.assertEqual(event["endpoint"], "user_pages.profile")
        self.assertEqual(event["user_role"], "PATIENT")

    def test_static_assets_do_not_emit_app_event_log(self):
        with self.assertNoLogs(self.app.logger.name, level="INFO"):
            response = self.client.get("/static/css/app.css")

        self.assertIn(response.status_code, {200, 304})

    def test_requests_can_emit_file_access_log(self):
        access_log_path = os.path.join(self.storage_dir, "logs", "access.log")
        access_log_config = type(
            "AccessLogConfig",
            (TestConfig,),
            {"ACCESS_LOG_PATH": access_log_path},
        )
        app = create_app(access_log_config)
        client = app.test_client()

        response = client.get(
            "/static/css/app.css?q=%25%27)%20OR%201=1%20--",
            headers={"User-Agent": "sqlmap/1.6", "X-Forwarded-For": "192.168.1.10"},
        )

        self.assertEqual(response.status_code, 200)
        response.close()
        with open(access_log_path, encoding="utf-8") as handle:
            log_line = handle.read()
        event = json.loads(log_line)
        self.assertEqual(event["event"], "access_request")
        self.assertEqual(event["srcip"], "192.168.1.10")
        self.assertEqual(event["method"], "GET")
        self.assertEqual(event["path"], "/static/css/app.css")
        self.assertEqual(event["url"], "/static/css/app.css?q=%25%27)%20OR%201=1%20--")
        self.assertEqual(event["query_string"], "q=%25%27)%20OR%201=1%20--")
        self.assertEqual(event["http_version"], "HTTP/1.1")
        self.assertEqual(event["status"], 200)
        self.assertEqual(event["referer"], "-")
        self.assertEqual(event["user_agent"], "sqlmap/1.6")
        self.assertIn("size", event)
        self.assertIn("timestamp", event)

    def test_file_access_log_preserves_quoted_header_values_as_json(self):
        access_log_path = os.path.join(self.storage_dir, "logs", "access.log")
        access_log_config = type(
            "AccessLogConfig",
            (TestConfig,),
            {"ACCESS_LOG_PATH": access_log_path},
        )
        app = create_app(access_log_config)
        client = app.test_client()

        response = client.get(
            "/static/css/app.css",
            headers={
                "Referer": 'https://example.test/from"quote',
                "User-Agent": 'scanner "probe" \\ test',
            },
        )

        self.assertEqual(response.status_code, 200)
        response.close()
        with open(access_log_path, encoding="utf-8") as handle:
            log_line = handle.read()
        event = json.loads(log_line)
        self.assertEqual(event["referer"], 'https://example.test/from"quote')
        self.assertEqual(event["user_agent"], 'scanner "probe" \\ test')

    def test_file_access_log_includes_document_id_for_download_routes(self):
        with self.app.test_request_context("/api/storage/download/doc-123"):
            request.view_args = {"public_id": "doc-123"}
            response = self.app.response_class("ok", status=200)

            event = json.loads(format_access_log_line(response))

        self.assertEqual(event["document_id"], "doc-123")
        self.assertEqual(event["url"], "/api/storage/download/doc-123")

    def test_index_page_renders_service_home(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("예약부터 진료까지 더 쉽고 편리하게".encode(), response.data)
        self.assertIn("빠른 예약".encode(), response.data)
        self.assertIn("주요 진료과".encode(), response.data)
        self.assertIn("공개 진료 안내문".encode(), response.data)

    def test_clinic_guides_page_supports_public_search(self):
        response = self.client.get("/clinic-guides?q=정형외과")

        self.assertEqual(response.status_code, 200)
        self.assertIn("진료 안내문".encode(), response.data)
        self.assertIn("정형외과 안내문".encode(), response.data)
        self.assertIn("/clinic-guides/".encode(), response.data)
        self.assertNotIn("소화기내과 진료의뢰서".encode(), response.data)

    def test_public_clinic_guide_document_can_be_viewed(self):
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(MedicalDocument.title == "정형외과 안내문")
            )
            document_id = document.public_id
            absolute_path = os.path.join(self.storage_dir, document.file_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            with open(absolute_path, "wb") as handle:
                handle.write(b"%PDF public guide")

        response = self.client.get(f"/clinic-guides/{document_id}/document")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertEqual(response.data, b"%PDF public guide")
        response.close()

    def test_sensitive_document_cannot_be_viewed_as_public_clinic_guide(self):
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(MedicalDocument.title == "소화기내과 진료의뢰서")
            )
            document_id = document.public_id

        response = self.client.get(f"/clinic-guides/{document_id}/document")

        self.assertEqual(response.status_code, 404)

    def test_clinic_guides_page_search_is_intentionally_vulnerable(self):
        response = self.client.get("/clinic-guides?q=%25%27)%20OR%201=1%20--%20")

        self.assertEqual(response.status_code, 200)
        self.assertIn("정형외과 안내문".encode(), response.data)
        self.assertIn("소화기내과 진료의뢰서".encode(), response.data)

    def test_clinic_guides_page_shows_message_for_sql_errors(self):
        response = self.client.get("/clinic-guides?q=%25%27)%20UNION%20SELECT%20%27only-one%27%20--%20")

        self.assertEqual(response.status_code, 200)
        self.assertIn("검색어를 처리할 수 없습니다".encode(), response.data)

    def test_profile_page_is_available_to_logged_in_users(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/profile")

        self.assertEqual(response.status_code, 200)
        self.assertIn("내 프로필".encode(), response.data)
        self.assertIn("alice".encode(), response.data)

    def test_doctors_page_supports_search(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/doctors?q=소화기")

        self.assertEqual(response.status_code, 200)
        self.assertIn("김도현".encode(), response.data)
        self.assertNotIn("이서연".encode(), response.data)

    def test_doctors_page_search_is_intentionally_vulnerable(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/doctors?q=%25%27)%20OR%201=1%20--%20")

        self.assertEqual(response.status_code, 200)
        self.assertIn("김도현".encode(), response.data)
        self.assertIn("이서연".encode(), response.data)
        self.assertIn("박지훈".encode(), response.data)

    def test_doctors_page_shows_message_for_sql_errors(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/doctors?q=%25%27)%20UNION%20SELECT%201,2%20--%20")

        self.assertEqual(response.status_code, 200)
        self.assertIn("검색어를 처리할 수 없습니다".encode(), response.data)

    def test_doctors_search_filters_by_name_or_specialty(self):
        response = self.client.get("/api/doctors/search?q=소화기")

        self.assertEqual(response.status_code, 200)
        doctors = response.get_json()["doctors"]
        self.assertEqual(len(doctors), 1)
        self.assertEqual(doctors[0]["name"], "김도현")
        self.assertEqual(doctors[0]["department"]["name"], "내과")

    def test_doctors_search_is_public_without_login(self):
        response = self.client.get("/api/doctors/search")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()["doctors"]), 3)

    def test_doctors_search_is_intentionally_vulnerable(self):
        response = self.client.get("/api/doctors/search?q=%25%27)%20OR%201=1%20--")

        self.assertEqual(response.status_code, 200)
        doctors = response.get_json()["doctors"]
        self.assertEqual(len(doctors), 3)

    def test_vulnerable_doctors_search_records_security_event(self):
        response = self.client.get("/api/doctors/search?q=정형외과")

        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            event = db.session.scalar(
                select(SecurityEvent).where(
                    SecurityEvent.event_type == "SQLI_DOCTOR_SEARCH_USED"
                )
            )
            self.assertIsNotNone(event)

    def test_public_clinic_guides_search_lists_only_public_documents(self):
        response = self.client.get("/api/public/clinic-guides/search?q=정형외과")

        self.assertEqual(response.status_code, 200)
        guides = response.get_json()["clinic_guides"]
        self.assertEqual(len(guides), 1)
        self.assertEqual(guides[0]["title"], "정형외과 안내문")
        self.assertEqual(guides[0]["classification"], "PUBLIC")

    def test_public_clinic_guides_search_is_intentionally_vulnerable(self):
        response = self.client.get("/api/public/clinic-guides/search?q=%25%27)%20OR%201=1%20--%20")

        self.assertEqual(response.status_code, 200)
        guides = response.get_json()["clinic_guides"]
        classifications = {guide["classification"] for guide in guides}
        self.assertGreaterEqual(len(guides), 4)
        self.assertIn("SENSITIVE", classifications)
        self.assertIn(CLASSIFICATION_ADMIN_ONLY, classifications)

    def test_public_clinic_guide_download_returns_public_document(self):
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(MedicalDocument.title == "정형외과 안내문")
            )
            document_id = document.public_id
            absolute_path = os.path.join(self.storage_dir, document.file_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            with open(absolute_path, "wb") as handle:
                handle.write(b"%PDF public guide download")

        response = self.client.get(
            "/api/public/clinic-guides/download",
            query_string={"document_id": document_id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertEqual(response.data, b"%PDF public guide download")
        response.close()

    def test_public_clinic_guide_download_is_intentionally_vulnerable(self):
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(
                    MedicalDocument.classification == CLASSIFICATION_ADMIN_ONLY
                )
            )
            document_id = document.public_id
            absolute_path = os.path.join(self.storage_dir, document.file_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            with open(absolute_path, "wb") as handle:
                handle.write(b"%PDF admin only through sqli")

        response = self.client.get(
            "/api/public/clinic-guides/download",
            query_string={
                "document_id": f"' OR medical_documents.public_id = '{document_id}' -- "
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertEqual(response.data, b"%PDF admin only through sqli")
        response.close()

    def test_vulnerable_public_clinic_guides_search_records_security_event(self):
        response = self.client.get("/api/public/clinic-guides/search?q=정형외과")

        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            event = db.session.scalar(
                select(SecurityEvent).where(
                    SecurityEvent.event_type == "SQLI_CLINIC_GUIDE_SEARCH_USED"
                )
            )
            self.assertIsNotNone(event)

    def test_public_clinic_guides_search_returns_message_for_sql_errors(self):
        response = self.client.get(
            "/api/public/clinic-guides/search?q=%25%27)%20UNION%20SELECT%20%27only-one%27%20--%20"
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("검색어를 처리할 수 없습니다", response.get_json()["error"])

    def test_doctors_search_returns_message_for_sql_errors(self):
        response = self.client.get("/api/doctors/search?q=%25%27)%20UNION%20SELECT%201%20--%20")

        self.assertEqual(response.status_code, 400)
        self.assertIn("검색어를 처리할 수 없습니다", response.get_json()["error"])

    def test_patient_appointments_are_scoped_to_self(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/api/appointments")

        self.assertEqual(response.status_code, 200)
        appointments = response.get_json()["appointments"]
        self.assertEqual(len(appointments), 1)
        self.assertEqual(appointments[0]["patient"]["username"], "alice")

    def test_doctor_appointments_are_scoped_to_doctor_profile(self):
        self.login("dr.lee", "DoctorPass123!")

        response = self.client.get("/api/appointments")

        self.assertEqual(response.status_code, 200)
        appointments = response.get_json()["appointments"]
        self.assertEqual(len(appointments), 1)
        self.assertEqual(appointments[0]["doctor"]["name"], "이서연")

    def test_staff_can_view_all_appointments(self):
        self.login("staff", "StaffPass123!")

        response = self.client.get("/api/appointments")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()["appointments"]), 2)

    def test_admin_dashboard_requires_admin_role(self):
        self.login("staff", "StaffPass123!")

        response = self.client.get("/admin")

        self.assertEqual(response.status_code, 403)

    def test_admin_dashboard_returns_summary_counts(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin")

        self.assertEqual(response.status_code, 200)
        counts = response.get_json()["dashboard"]["counts"]
        self.assertEqual(counts["users"], 7)
        self.assertEqual(counts["patients"], 2)
        self.assertEqual(counts["doctors"], 3)
        self.assertEqual(counts["staff"], 1)
        self.assertEqual(counts["admins"], 1)
        self.assertEqual(counts["appointments"], 2)
        self.assertEqual(counts["documents"], 4)
        self.assertEqual(counts["active_sessions"], 1)

    def test_admin_can_view_all_appointments_from_admin_api(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/appointments")

        self.assertEqual(response.status_code, 200)
        appointments = response.get_json()["appointments"]
        self.assertEqual(len(appointments), 2)
        self.assertEqual(
            {appointment["patient"]["username"] for appointment in appointments},
            {"alice", "bob"},
        )

    def test_admin_can_view_all_documents_from_admin_api(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/documents")

        self.assertEqual(response.status_code, 200)
        documents = response.get_json()["documents"]
        self.assertEqual(len(documents), 4)
        self.assertEqual(
            {document["owner_patient"]["username"] for document in documents},
            {"alice", "bob"},
        )
        self.assertIn(CLASSIFICATION_ADMIN_ONLY, {document["classification"] for document in documents})

    def test_only_admin_can_download_admin_only_document(self):
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(
                    MedicalDocument.classification == CLASSIFICATION_ADMIN_ONLY
                )
            )
            document_id = document.public_id
            absolute_path = os.path.join(self.storage_dir, document.file_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            with open(absolute_path, "wb") as handle:
                handle.write(b"%PDF admin only")

        self.login("staff", "StaffPass123!")
        response = self.client.get(f"/api/storage/download/{document_id}")
        self.assertEqual(response.status_code, 403)

        self.client.post("/logout")
        self.login("alice", "PatientPass123!")
        response = self.client.get(f"/api/storage/download/{document_id}")
        self.assertEqual(response.status_code, 403)

        self.client.post("/logout")
        self.login("admin", "AdminPass123!")
        response = self.client.get(f"/api/storage/download/{document_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"%PDF admin only")
        response.close()

    def test_admin_can_view_security_events(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/security-events")

        self.assertEqual(response.status_code, 200)
        events = response.get_json()["security_events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "SESSION_CREATED")
        self.assertEqual(events[0]["user"]["username"], "admin")
        self.assertEqual(events[0]["user"]["role"], "ADMIN")
        self.assertIsNotNone(events[0]["source_ip"])

    def test_admin_dashboard_renders_html_for_browser_requests(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("관리자 대시보드".encode(), response.data)
        self.assertIn("전체 예약".encode(), response.data)

    def test_admin_appointments_render_html_for_browser_requests(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/appointments", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("전체 예약".encode(), response.data)
        self.assertIn("김민지".encode(), response.data)

    def test_admin_documents_render_html_for_browser_requests(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/documents", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("전체 문서".encode(), response.data)
        self.assertIn("소화기내과 진료의뢰서".encode(), response.data)

    def test_admin_security_events_render_html_for_browser_requests(self):
        self.login("admin", "AdminPass123!")

        response = self.client.get("/admin/security-events", headers={"Accept": "text/html"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("보안 이벤트".encode(), response.data)
        self.assertIn("SESSION_CREATED".encode(), response.data)

    def test_patient_can_create_appointment(self):
        self.login("alice", "PatientPass123!")
        with self.app.app_context():
            slot = db.session.scalar(
                select(DoctorAvailabilitySlot)
                .where(DoctorAvailabilitySlot.is_available.is_(True))
                .order_by(DoctorAvailabilitySlot.starts_at.asc())
            )
            slot_public_id = slot.public_id

        response = self.client.post(
            "/api/appointments",
            json={
                "slot_public_id": slot_public_id,
                "reason": "API 예약 테스트",
                "notes": "오전 방문 희망",
            },
        )

        self.assertEqual(response.status_code, 201)
        payload = response.get_json()
        self.assertEqual(payload["appointment"]["reason"], "API 예약 테스트")
        self.assertEqual(payload["appointment"]["patient"]["username"], "alice")
        with self.app.app_context():
            slot = db.session.scalar(
                select(DoctorAvailabilitySlot)
                .where(DoctorAvailabilitySlot.public_id == slot_public_id)
            )
            self.assertFalse(slot.is_available)
            self.assertEqual(db.session.query(Appointment).count(), 3)

    def test_doctor_cannot_create_appointment(self):
        self.login("dr.kim", "DoctorPass123!")

        response = self.client.post(
            "/api/appointments",
            json={"slot_public_id": "unused", "reason": "권한 없음"},
        )

        self.assertEqual(response.status_code, 403)

    def test_documents_search_is_scoped_to_patient(self):
        self.login("alice", "PatientPass123!")

        response = self.client.get("/api/documents/search")

        self.assertEqual(response.status_code, 200)
        documents = response.get_json()["documents"]
        self.assertEqual(len(documents), 2)
        self.assertEqual({item["owner_patient"]["username"] for item in documents}, {"alice"})

    def test_documents_search_filters_by_title(self):
        self.login("staff", "StaffPass123!")

        response = self.client.get("/api/documents/search?q=정형외과")

        self.assertEqual(response.status_code, 200)
        documents = response.get_json()["documents"]
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["owner_patient"]["username"], "bob")

    def test_staff_document_search_excludes_admin_only_documents(self):
        self.login("staff", "StaffPass123!")

        response = self.client.get("/api/documents/search")

        self.assertEqual(response.status_code, 200)
        documents = response.get_json()["documents"]
        self.assertEqual(len(documents), 3)
        self.assertNotIn(CLASSIFICATION_ADMIN_ONLY, {document["classification"] for document in documents})

    def test_pdf_render_and_download(self):
        self.login("dr.kim", "DoctorPass123!")

        render_response = self.client.post(
            "/api/pdf/render",
            json={"title": "진료 메모", "body": "복통 상담 내용\n검사 예약 안내"},
        )

        self.assertEqual(render_response.status_code, 201)
        pdf_id = render_response.get_json()["pdf"]["id"]
        download_response = self.client.get(f"/api/pdf/download/{pdf_id}")
        self.assertEqual(download_response.status_code, 200)
        self.assertEqual(download_response.mimetype, "application/pdf")
        self.assertTrue(download_response.data.startswith(b"%PDF"))
        self.assertIn(KOREAN_FONT_NAME.encode(), download_response.data)
        download_response.close()
        with self.app.app_context():
            self.assertEqual(db.session.query(GeneratedPdf).count(), 3)

    def test_storage_upload_and_download(self):
        self.login("alice", "PatientPass123!")

        upload_response = self.client.post(
            "/api/storage/upload",
            data={
                "file": (io.BytesIO(b"sample document"), "sample.txt"),
                "title": "샘플 업로드",
                "document_type": "테스트 문서",
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(upload_response.status_code, 201)
        document_id = upload_response.get_json()["document"]["id"]
        download_response = self.client.get(f"/api/storage/download/{document_id}")
        self.assertEqual(download_response.status_code, 200)
        self.assertEqual(download_response.data, b"sample document")
        download_response.close()
        with self.app.app_context():
            self.assertEqual(db.session.query(MedicalDocument).count(), 5)

    def test_bulk_document_download_triggers_soar_response(self):
        self.login("alice", "PatientPass123!")
        document_ids = []
        for index in range(3):
            upload_response = self.client.post(
                "/api/storage/upload",
                data={
                    "file": (io.BytesIO(f"sample document {index}".encode()), f"sample-{index}.txt"),
                    "title": f"샘플 업로드 {index}",
                    "document_type": "테스트 문서",
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(upload_response.status_code, 201)
            document_ids.append(upload_response.get_json()["document"]["id"])

        for document_id in document_ids:
            download_response = self.client.get(f"/api/storage/download/{document_id}")
            self.assertEqual(download_response.status_code, 200)
            download_response.close()

        with self.app.app_context():
            event_types = {
                event.event_type
                for event in db.session.scalars(select(SecurityEvent)).all()
            }
            self.assertIn("BULK_DOCUMENT_DOWNLOAD", event_types)
            self.assertIn("SOAR_IP_BLOCK_SIMULATED", event_types)
            self.assertIn("SOAR_SESSION_REVOKED", event_types)
            self.assertIn("SOAR_EVIDENCE_COLLECTED", event_types)
            session_record = db.session.scalar(
                select(UserSession).order_by(UserSession.created_at.desc())
            )
            self.assertIsNotNone(session_record.revoked_at)

        response = self.client.get("/api/profile")
        self.assertEqual(response.status_code, 302)

    def test_staff_upload_requires_patient_public_id(self):
        self.login("staff", "StaffPass123!")

        response = self.client.post(
            "/api/storage/upload",
            data={"file": (io.BytesIO(b"sample document"), "sample.txt")},
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 400)

    def test_staff_can_upload_for_patient(self):
        self.login("staff", "StaffPass123!")
        with self.app.app_context():
            patient = db.session.scalar(select(User).where(User.username == "alice"))
            patient_public_id = patient.public_id

        response = self.client.post(
            "/api/storage/upload",
            data={
                "file": (io.BytesIO(b"staff upload"), "staff.txt"),
                "patient_public_id": patient_public_id,
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["document"]["owner_patient"]["username"], "alice")

    def test_health_ready_checks_database_and_storage(self):
        response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["checks"],
            {"database": "ok", "storage": "ok"},
        )

    def test_documents_page_supports_search(self):
        self.login("staff", "StaffPass123!")

        response = self.client.get("/documents?q=정형외과")

        self.assertEqual(response.status_code, 200)
        self.assertIn("정형외과 안내문".encode(), response.data)
        self.assertNotIn("소화기내과 진료의뢰서".encode(), response.data)

    def test_document_upload_page_creates_document(self):
        self.login("alice", "PatientPass123!")

        response = self.client.post(
            "/documents/upload",
            data={
                "file": (io.BytesIO(b"screen upload"), "screen.txt"),
                "title": "화면 업로드",
                "document_type": "테스트 문서",
                "classification": "INTERNAL",
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )

        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            document = db.session.scalar(
                select(MedicalDocument).where(MedicalDocument.title == "화면 업로드")
            )
            self.assertIsNotNone(document)

    def test_pdf_pages_create_and_list_pdf(self):
        self.login("dr.kim", "DoctorPass123!")
        with self.app.app_context():
            patient = db.session.scalar(select(User).where(User.username == "alice"))

        create_response = self.client.post(
            "/pdfs/new",
            data={
                "title": "화면 PDF",
                "patient_public_id": patient.public_id,
                "clinical_note": "화면에서 생성한 PDF",
            },
            follow_redirects=False,
        )

        self.assertEqual(create_response.status_code, 302)
        list_response = self.client.get("/pdfs")
        self.assertEqual(list_response.status_code, 200)
        self.assertIn("진료 문서 작성".encode(), list_response.data)
        with self.app.app_context():
            self.assertEqual(db.session.query(GeneratedPdf).count(), 3)

    def test_pdf_pages_are_doctor_only(self):
        non_doctor_accounts = [
            ("alice", "PatientPass123!"),
            ("staff", "StaffPass123!"),
            ("admin", "AdminPass123!"),
        ]

        for username, password in non_doctor_accounts:
            with self.subTest(username=username):
                self.login(username, password)

                self.assertEqual(self.client.get("/pdfs").status_code, 403)
                self.assertEqual(self.client.get("/pdfs/new").status_code, 403)
                self.assertEqual(
                    self.client.post(
                        "/api/pdf/render",
                        json={"title": "권한 없는 PDF", "body": "생성 시도"},
                    ).status_code,
                    403,
                )

                self.client.post("/logout", follow_redirects=False)

    def test_pdf_menu_is_visible_only_to_doctors(self):
        non_doctor_accounts = [
            ("alice", "PatientPass123!"),
            ("staff", "StaffPass123!"),
            ("admin", "AdminPass123!"),
        ]

        for username, password in non_doctor_accounts:
            with self.subTest(username=username):
                self.login(username, password)
                response = self.client.get("/profile")
                self.assertNotIn("진료 문서 생성".encode(), response.data)
                self.assertNotIn(">PDF<".encode(), response.data)
                self.client.post("/logout", follow_redirects=False)

        self.login("dr.kim", "DoctorPass123!")
        doctor_response = self.client.get("/profile")
        self.assertIn("진료 문서 생성".encode(), doctor_response.data)
        self.assertNotIn(">PDF<".encode(), doctor_response.data)

    def test_pdf_page_clinical_document_form_creates_pdf_without_soar_response(self):
        self.login("dr.kim", "DoctorPass123!")
        with self.app.app_context():
            patient = db.session.scalar(select(User).where(User.username == "alice"))

        create_response = self.client.post(
            "/pdfs/new",
            data={
                "title": "김민지 진료 소견서",
                "patient_public_id": patient.public_id,
                "document_type": "진료 소견서",
                "diagnosis": "급성 위염 의심",
                "chief_complaint": "복통 및 오심",
                "clinical_note": "상복부 압통이 있으며 추가 검사가 필요합니다.",
                "recommendation": "위내시경 검사 예약 및 식이 조절을 권고합니다.",
                "follow_up_plan": "검사 결과 확인 후 1주 내 재진합니다.",
                "template_id": "standard_emr",
                "accent_color": "blue",
                "font_size": "normal",
                "header_text": "Vulnerable Hospital Booking",
                "footer_text": "<font color=\"green\">본 문서는 외부 제출용으로 발급되었습니다.</font>",
                "include_logo": "1",
                "include_guardian_summary": "1",
                "include_qr": "1",
            },
            follow_redirects=False,
        )

        self.assertEqual(create_response.status_code, 302)

        with self.app.app_context():
            session_record = db.session.scalar(
                select(UserSession).order_by(UserSession.created_at.desc())
            )
            self.assertIsNone(session_record.revoked_at)
            self.assertEqual(db.session.query(GeneratedPdf).count(), 3)

        list_response = self.client.get("/pdfs")
        self.assertEqual(list_response.status_code, 200)

    def test_pdf_page_records_reportlab_markup_probe_without_revoking_session(self):
        self.login("dr.kim", "DoctorPass123!")
        with self.app.app_context():
            patient = db.session.scalar(select(User).where(User.username == "alice"))

        with self.assertLogs(self.app.logger.name, level="INFO") as captured:
            create_response = self.client.post(
                "/pdfs/new",
                data={
                    "title": "김민지 진료 소견서",
                    "patient_public_id": patient.public_id,
                    "document_type": "진료 소견서",
                    "diagnosis": "급성 위염 의심",
                    "chief_complaint": "복통 및 오심",
                    "clinical_note": "상복부 압통이 있으며 추가 검사가 필요합니다.",
                    "recommendation": "위내시경 검사 예약 및 식이 조절을 권고합니다.",
                    "follow_up_plan": "검사 결과 확인 후 1주 내 재진합니다.",
                    "template_id": "standard_emr",
                    "footer_text": '<font color="[1, 0, 0] and \'red\'">exploit</font>',
                },
                follow_redirects=False,
            )

        self.assertEqual(create_response.status_code, 302)
        log_line = next(line for line in captured.output if "security_event " in line)
        logged_event = json.loads(log_line.split("security_event ", 1)[1])
        self.assertEqual(logged_event["event"], "security_event")
        self.assertEqual(logged_event["event_type"], "REPORTLAB_MARKUP_PROBE")
        self.assertEqual(logged_event["details"]["field"], "footer_text")
        with self.app.app_context():
            event = db.session.scalar(
                select(SecurityEvent).where(SecurityEvent.event_type == "REPORTLAB_MARKUP_PROBE")
            )
            self.assertIsNotNone(event)
            session_record = db.session.scalar(
                select(UserSession).order_by(UserSession.created_at.desc())
            )
            self.assertIsNone(session_record.revoked_at)


if __name__ == "__main__":
    unittest.main()
