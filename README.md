# vuln-hospital-booking

자동화 SOC 플랫폼 실습을 위한 취약 병원 예약 웹 애플리케이션입니다.

## 프로젝트 구조

```
app/
  routes/                 auth.py · api.py · admin_api.py · user_pages.py (Blueprint)
  models.py                SQLAlchemy ORM 모델
  db.py / config.py        DB 연결 및 앱 설정
  storage.py                로컬/S3 문서 저장소 추상화
  pdf.py                     PDF 생성 (ReportLab)
  auth.py                    인증/세션 처리
  request_logging.py         요청 로그 기록
  security_events.py         보안 이벤트 기록
  seed.py / cli.py           초기 데이터 시드, CLI 커맨드
case-study/                공격 시나리오 문서
waf/                       ModSecurity/CRS 설정
tests/                     pytest 테스트
```

nginx(WAF) → Gunicorn → Flask(`app/`) → PostgreSQL / (로컬 또는 S3) 문서 저장소 순으로 요청이 처리됩니다.

## 개발 서버 실행

로컬에서 실행하려면 PostgreSQL이 먼저 실행 중이어야 합니다.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL="postgresql+psycopg://hospital:hospital@localhost:5433/hospital"
python run.py
```

브라우저에서 `http://localhost:5000`으로 접속합니다.

## Docker로 실행

```bash
docker compose up --build
```

브라우저에서 `http://localhost:5001`으로 접속합니다.

Docker 환경의 웹 컨테이너는 Gunicorn으로 Flask 앱을 실행하며, HTTP access log는 Apache combined 형식으로 stdout에 출력합니다. Wazuh에서 Docker stdout 로그를 수집하면 기본 웹 룰의 URL 기반 SQLi/XSS 탐지에 활용할 수 있습니다. 로컬 `python run.py` 실행에서는 앱의 파일 access log가 `ACCESS_LOG_PATH` 설정으로 기록됩니다.

## WAF 포함 Docker 실행

ModSecurity + OWASP Core Rule Set(CRS)를 애플리케이션 앞단 reverse proxy로 실행할 수 있습니다.
기본 앱 실행 경로는 그대로 유지하고, WAF 실습이 필요할 때만 compose override를 함께 사용합니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.waf.yml up --build
```

접속 경로:

| 경로 | 설명 |
| --- | --- |
| `http://localhost:5001` | 기존 Flask 앱 직접 접근 |
| `http://localhost:8080` | WAF를 거친 접근 |

기본 WAF 모드는 차단 모드(`On`)입니다. 이 모드에서는 CRS가 SQLi/XSS 등 의심 요청을 탐지하고 기준 점수를 넘는 요청을 백엔드 Flask 앱에 전달하기 전에 차단합니다.
차단된 요청에는 기본 Nginx 403 화면 대신 프로젝트 커스텀 차단 페이지가 표시됩니다. 페이지에는 로그 추적에 사용할 요청 ID가 함께 표시됩니다.

취약점 재현 실습처럼 공격 요청이 앱까지 도달해야 하는 경우에는 탐지 전용 모드(`DetectionOnly`)로 낮춰 실행합니다.

```bash
MODSEC_RULE_ENGINE=DetectionOnly docker compose -f docker-compose.yml -f docker-compose.waf.yml up --build
```

EC2나 발표 환경에서는 사용자가 직접 접근하는 포트를 WAF로 제한하고, Flask `web` 컨테이너 포트는 외부에 직접 노출하지 않는 구성이 권장됩니다.

EC2 운영 환경에서는 운영용 override를 함께 사용합니다. 이 구성은 `web`과 `db`의 직접 노출 포트를 제거하고 WAF만 외부에 노출합니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.waf.yml -f docker-compose.prod.yml up -d --build
```

운영 기본 포트는 `80`입니다. 다른 포트로 열어야 하면 `WAF_HTTP_PORT`를 지정합니다.

```bash
WAF_HTTP_PORT=8080 docker compose -f docker-compose.yml -f docker-compose.waf.yml -f docker-compose.prod.yml up -d --build
```

## 데이터베이스 초기화

Docker 환경에서 테이블을 생성합니다.

```bash
docker compose exec web flask --app run init-db
```

초기 실습 데이터를 삽입합니다.

```bash
docker compose exec web flask --app run seed-db
```

`seed-db`는 기존 사용자 데이터가 있으면 중복 삽입하지 않고 건너뜁니다.

로컬 Flask 실행 환경에서는 다음 명령을 사용합니다.

```bash
flask --app run init-db
flask --app run seed-db
```

## 초기 계정

`seed-db` 실행 후 다음 계정으로 로그인할 수 있습니다.

| 역할 | 아이디 | 비밀번호 |
| --- | --- | --- |
| 관리자 | `admin` | `AdminPass123!` |
| 직원 | `staff` | `StaffPass123!` |
| 환자 | `alice` | `PatientPass123!` |
| 환자 | `bob` | `PatientPass123!` |
| 의사 | `dr.kim` | `DoctorPass123!` |
| 의사 | `dr.lee` | `DoctorPass123!` |
| 의사 | `dr.park` | `DoctorPass123!` |

## 관리자 API

다음 관리자 기능은 관리자 계정으로 로그인한 세션에서만 사용할 수 있습니다.
브라우저에서는 관리자 화면으로 표시되고, JSON 요청에서는 API 응답을 반환합니다.

| 엔드포인트 | 메서드 | 설명 |
| --- | --- | --- |
| `/admin` | `GET` | 관리자 대시보드 요약 |
| `/admin/appointments` | `GET` | 전체 예약 조회 |
| `/admin/documents` | `GET` | 전체 문서 조회 |

## 상태 확인

```bash
curl http://localhost:5000/health/live
```

DB 연결까지 확인하려면 다음 주소를 확인합니다.

```bash
curl http://localhost:5000/health/ready
```

Docker로 실행 중이라면 다음 주소로 확인합니다.

```bash
curl http://localhost:5001/health/live
curl http://localhost:5001/health/ready
```

정상 응답:

```json
{
  "status": "live"
}
```

Readiness 정상 응답:

```json
{
  "checks": {
    "database": "ok",
    "storage": "ok"
  },
  "status": "ready"
}
```
