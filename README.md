# vuln-hospital-booking

자동화 SOC 플랫폼 실습을 위한 취약 병원 예약 웹 애플리케이션입니다.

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

## SQL Injection 실습 모드

의사 검색 API와 진료 안내문 검색 화면/API는 인증 없이 호출할 수 있는 공개 검색 기능입니다.

| 엔드포인트 | 메서드 | 설명 |
| --- | --- | --- |
| `/clinic-guides` | `GET` | 공개 진료 안내문 검색 화면 |
| `/api/doctors/search` | `GET` | 공개 의사 검색 |
| `/api/public/clinic-guides/search` | `GET` | 공개 진료 안내문 검색 |

현재 브랜치의 공개 검색 API들은 SQL Injection 공격 시나리오 재현을 위해 의도적으로 취약한 SQL 문자열 조합을 사용합니다. 공개 검색 API 호출 흔적은 Apache combined 형식의 요청 로그로 기록됩니다.

대응 단계에서는 이 취약 SQL 문자열 조합 코드를 제거하고 파라미터 바인딩 쿼리로 교체해 차단 효과를 보여주면 됩니다.

로그인 세션은 실습용으로 DB의 `user_sessions.session_token`에 평문 저장됩니다. 클라이언트는 `hospital_session` 쿠키에 이 토큰만 보관하며, 서버는 매 요청마다 DB에서 토큰을 조회해 계정을 식별합니다. 따라서 SQL Injection으로 관리자 활성 세션 토큰을 탈취하면 해당 토큰만으로 관리자 세션을 재사용할 수 있습니다.

보호된 문서 다운로드가 짧은 시간에 반복되면 현재 세션이 폐기됩니다.

다운로드 상관분석 임계값은 다음 환경 변수로 조정할 수 있습니다.

```bash
export BULK_DOWNLOAD_WINDOW_SECONDS=60
export BULK_DOWNLOAD_THRESHOLD=5
```

이와 별도로, 표준 요청 로그(`app/request_logging.py`)가 CloudWatch 등으로 전달되고 Wazuh가 그 로그를 분석해 SQLi/대량 다운로드 패턴을 판단하는 탐지 경로도 함께 동작합니다(`detection-rules/vuln_hospital_rules.xml`).

## 인증 기능 확인

Docker 환경에서 서버와 DB를 실행한 뒤 DB를 초기화합니다.

```bash
docker compose up -d --build
docker compose exec web flask --app run init-db
docker compose exec web flask --app run seed-db
```

브라우저에서 로그인 화면을 확인합니다.

```text
http://localhost:5001/login
```

로그아웃은 로그인 후 상단의 로그아웃 버튼으로 실행합니다.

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
    "database": "ok"
  },
  "status": "ready"
}
```
