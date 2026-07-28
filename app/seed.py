import os
from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app.db import db
from app.models import (
    APPOINTMENT_STATUS_SCHEDULED,
    CLASSIFICATION_ADMIN_ONLY,
    CLASSIFICATION_INTERNAL,
    CLASSIFICATION_PUBLIC,
    CLASSIFICATION_SENSITIVE,
    Appointment,
    AppointmentStatusHistory,
    Department,
    Doctor,
    DoctorAvailabilitySlot,
    GeneratedPdf,
    MedicalDocument,
    ROLE_ADMIN,
    ROLE_DOCTOR,
    ROLE_PATIENT,
    ROLE_STAFF,
    User,
)

ADMIN_ONLY_DOCUMENT_TITLE = "관리자 전용 의료문서 반출 감사자료"
ADMIN_ONLY_DOCUMENT_PATH = "documents/admin/audit-export-summary.pdf"
ADMIN_ONLY_DOCUMENT_BYTES = b"""%PDF-1.1
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>
endobj
4 0 obj
<< /Length 101 >>
stream
BT
/F1 18 Tf
72 720 Td
(Administrator-only medical document audit export) Tj
0 -28 Td
(Access: ADMIN_ONLY) Tj
ET
endstream
endobj
5 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
trailer
<< /Root 1 0 R >>
%%EOF
"""


def ensure_admin_only_document_file():
    storage_root = os.path.abspath(current_app.config["DOCUMENT_STORAGE_ROOT"])
    absolute_path = os.path.join(storage_root, ADMIN_ONLY_DOCUMENT_PATH)
    if os.path.isfile(absolute_path):
        return False

    os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
    with open(absolute_path, "wb") as handle:
        handle.write(ADMIN_ONLY_DOCUMENT_BYTES)
    return True


def seed_admin_only_document():
    file_created = ensure_admin_only_document_file()
    existing_document = db.session.scalar(
        select(MedicalDocument).where(MedicalDocument.title == ADMIN_ONLY_DOCUMENT_TITLE)
    )
    if existing_document:
        return file_created

    owner = db.session.scalar(select(User).where(User.username == "alice"))
    if not owner:
        return file_created

    document = MedicalDocument(
        owner_patient=owner,
        title=ADMIN_ONLY_DOCUMENT_TITLE,
        document_type="감사자료",
        classification=CLASSIFICATION_ADMIN_ONLY,
        file_path=ADMIN_ONLY_DOCUMENT_PATH,
        file_size=len(ADMIN_ONLY_DOCUMENT_BYTES),
    )
    db.session.add(document)
    db.session.commit()
    return True


def ensure_default_user(username, password, role, full_name, email):
    user = db.session.scalar(select(User).where(User.username == username))
    if not user:
        user = User(
            username=username,
            password_hash=generate_password_hash(password),
            role=role,
            full_name=full_name,
            email=email,
        )
        db.session.add(user)
        return user, True

    changed = False
    if user.role != role:
        user.role = role
        changed = True
    if user.full_name != full_name:
        user.full_name = full_name
        changed = True
    if user.email != email:
        user.email = email
        changed = True
    if not check_password_hash(user.password_hash, password):
        user.password_hash = generate_password_hash(password)
        changed = True
    return user, changed


def ensure_department(name, description):
    department = db.session.scalar(select(Department).where(Department.name == name))
    if not department:
        department = Department(name=name, description=description)
        db.session.add(department)
        return department, True

    if department.description != description:
        department.description = description
        return department, True
    return department, False


def ensure_doctor(user, department, name, specialty, bio):
    doctor = db.session.scalar(select(Doctor).where(Doctor.user_id == user.id))
    if not doctor:
        doctor = Doctor(
            user=user,
            department=department,
            name=name,
            specialty=specialty,
            bio=bio,
        )
        db.session.add(doctor)
        return doctor, True

    changed = False
    if doctor.department != department:
        doctor.department = department
        changed = True
    if doctor.name != name:
        doctor.name = name
        changed = True
    if doctor.specialty != specialty:
        doctor.specialty = specialty
        changed = True
    if doctor.bio != bio:
        doctor.bio = bio
        changed = True
    return doctor, changed


def seed_database():
    changed = False
    users = {}
    for key, values in {
        "admin": ("admin", "AdminPass123!", ROLE_ADMIN, "관리자", "admin@hospital.local"),
        "staff": ("staff", "StaffPass123!", ROLE_STAFF, "원무과 직원", "staff@hospital.local"),
        "patient_alice": (
            "alice",
            "PatientPass123!",
            ROLE_PATIENT,
            "김민지",
            "alice@example.local",
        ),
        "patient_bob": (
            "bob",
            "PatientPass123!",
            ROLE_PATIENT,
            "박준호",
            "bob@example.local",
        ),
        "doctor_kim": (
            "dr.kim",
            "DoctorPass123!",
            ROLE_DOCTOR,
            "김도현",
            "dr.kim@hospital.local",
        ),
        "doctor_lee": (
            "dr.lee",
            "DoctorPass123!",
            ROLE_DOCTOR,
            "이서연",
            "dr.lee@hospital.local",
        ),
        "doctor_park": (
            "dr.park",
            "DoctorPass123!",
            ROLE_DOCTOR,
            "박지훈",
            "dr.park@hospital.local",
        ),
    }.items():
        users[key], user_changed = ensure_default_user(*values)
        changed = changed or user_changed
    db.session.flush()

    departments = {}
    for key, values in {
        "internal": ("내과", "일반 내과 진료와 만성질환 상담"),
        "orthopedics": ("정형외과", "관절, 척추, 근골격계 진료"),
        "dermatology": ("피부과", "피부 질환과 알레르기 진료"),
    }.items():
        departments[key], department_changed = ensure_department(*values)
        changed = changed or department_changed
    db.session.flush()

    doctors = {}
    for key, values in {
        "kim": (
            users["doctor_kim"],
            departments["internal"],
            "김도현",
            "소화기내과",
            "위장관 질환과 건강검진 상담을 담당합니다.",
        ),
        "lee": (
            users["doctor_lee"],
            departments["orthopedics"],
            "이서연",
            "무릎 관절",
            "스포츠 손상과 관절 통증 진료를 담당합니다.",
        ),
        "park": (
            users["doctor_park"],
            departments["dermatology"],
            "박지훈",
            "아토피 피부염",
            "만성 피부질환과 알레르기성 피부염 진료를 담당합니다.",
        ),
    }.items():
        doctors[key], doctor_changed = ensure_doctor(*values)
        changed = changed or doctor_changed
    db.session.flush()

    base_day = (datetime.now(timezone.utc) + timedelta(days=7)).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    slots = {}
    if not db.session.scalar(select(func.count()).select_from(DoctorAvailabilitySlot)):
        slots = {
            "kim_0900": DoctorAvailabilitySlot(
                doctor=doctors["kim"],
                starts_at=base_day.replace(hour=9),
                ends_at=base_day.replace(hour=9, minute=30),
                is_available=False,
            ),
            "kim_1000": DoctorAvailabilitySlot(
                doctor=doctors["kim"],
                starts_at=base_day.replace(hour=10),
                ends_at=base_day.replace(hour=10, minute=30),
            ),
            "lee_1100": DoctorAvailabilitySlot(
                doctor=doctors["lee"],
                starts_at=base_day.replace(hour=11),
                ends_at=base_day.replace(hour=11, minute=30),
                is_available=False,
            ),
            "park_1400": DoctorAvailabilitySlot(
                doctor=doctors["park"],
                starts_at=base_day.replace(hour=14),
                ends_at=base_day.replace(hour=14, minute=30),
            ),
        }
        db.session.add_all(slots.values())
        db.session.flush()
        changed = True
    else:
        doctor_slots = {
            doctor_key: db.session.scalars(
                select(DoctorAvailabilitySlot)
                .where(DoctorAvailabilitySlot.doctor_id == doctors[doctor_key].id)
                .order_by(DoctorAvailabilitySlot.starts_at.asc())
            ).all()
            for doctor_key in ("kim", "lee", "park")
        }
        slots = {
            "kim_0900": doctor_slots["kim"][0] if doctor_slots["kim"] else None,
            "lee_1100": doctor_slots["lee"][0] if doctor_slots["lee"] else None,
        }

    appointments = {}
    if not db.session.scalar(select(func.count()).select_from(Appointment)):
        appointments = {
            "alice_kim": Appointment(
                user=users["patient_alice"],
                availability_slot=slots["kim_0900"],
                reason="복통 및 소화불량 상담",
                notes="최근 2주간 증상이 반복됨",
                status=APPOINTMENT_STATUS_SCHEDULED,
            ),
            "bob_lee": Appointment(
                user=users["patient_bob"],
                availability_slot=slots["lee_1100"],
                reason="무릎 통증 상담",
                notes="운동 후 통증 증가",
                status=APPOINTMENT_STATUS_SCHEDULED,
            ),
        }
        status_history = [
            AppointmentStatusHistory(
                appointment=appointments["alice_kim"],
                changed_by_user=users["patient_alice"],
                from_status=None,
                to_status=APPOINTMENT_STATUS_SCHEDULED,
                reason="초기 예약 생성",
            ),
            AppointmentStatusHistory(
                appointment=appointments["bob_lee"],
                changed_by_user=users["patient_bob"],
                from_status=None,
                to_status=APPOINTMENT_STATUS_SCHEDULED,
                reason="초기 예약 생성",
            ),
        ]
        db.session.add_all(appointments.values())
        db.session.add_all(status_history)
        changed = True

    documents = {
        "alice_referral": MedicalDocument(
            owner_patient=users["patient_alice"],
            author_doctor=doctors["kim"],
            title="소화기내과 진료의뢰서",
            document_type="진료의뢰서",
            classification=CLASSIFICATION_SENSITIVE,
            file_path="documents/patient-alice/referral-gi.pdf",
            file_size=245760,
        ),
        "alice_intake": MedicalDocument(
            owner_patient=users["patient_alice"],
            title="초진 문진표",
            document_type="문진표",
            classification=CLASSIFICATION_INTERNAL,
            file_path="documents/patient-alice/intake-form.pdf",
            file_size=98304,
        ),
        "bob_notice": MedicalDocument(
            owner_patient=users["patient_bob"],
            author_doctor=doctors["lee"],
            title="정형외과 안내문",
            document_type="안내문",
            classification=CLASSIFICATION_PUBLIC,
            file_path="documents/patient-bob/orthopedics-guide.pdf",
            file_size=65536,
        ),
        "admin_audit_export": MedicalDocument(
            owner_patient=users["patient_alice"],
            title=ADMIN_ONLY_DOCUMENT_TITLE,
            document_type="감사자료",
            classification=CLASSIFICATION_ADMIN_ONLY,
            file_path=ADMIN_ONLY_DOCUMENT_PATH,
            file_size=len(ADMIN_ONLY_DOCUMENT_BYTES),
        ),
    }
    for document in documents.values():
        with db.session.no_autoflush:
            exists = db.session.scalar(
                select(MedicalDocument).where(MedicalDocument.title == document.title)
            )
        if not exists:
            db.session.add(document)
            changed = True
    db.session.flush()

    alice_appointment = db.session.scalar(
        select(Appointment).where(Appointment.patient_user_id == users["patient_alice"].id)
    )
    alice_referral = db.session.scalar(
        select(MedicalDocument).where(MedicalDocument.title == "소화기내과 진료의뢰서")
    )
    generated_pdfs = {
        "alice-appointment-confirmation.pdf": GeneratedPdf(
            generated_by_user=users["patient_alice"],
            appointment=alice_appointment,
            filename="alice-appointment-confirmation.pdf",
            storage_path="generated_pdfs/alice/appointment-confirmation.pdf",
        ),
        "alice-referral-copy.pdf": GeneratedPdf(
            generated_by_user=users["staff"],
            medical_document=alice_referral,
            filename="alice-referral-copy.pdf",
            storage_path="generated_pdfs/staff/alice-referral-copy.pdf",
        ),
    }
    for filename, generated_pdf in generated_pdfs.items():
        with db.session.no_autoflush:
            exists = db.session.scalar(select(GeneratedPdf).where(GeneratedPdf.filename == filename))
        if not exists:
            db.session.add(generated_pdf)
            changed = True

    db.session.commit()
    file_created = ensure_admin_only_document_file()

    return changed or file_created
