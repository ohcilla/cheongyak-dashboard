# 청약 자동 매칭 대시보드 (MVP)

사회초년생이 청약 자격을 한 번만 입력하면, 지원 가능한 공고만 골라 지도·충족률·일정으로 보여주는 웹 대시보드입니다.
설계는 「제품 제안서 (개정판)」 v2를 따릅니다.

## 구성

| 폴더 | 스택 | 역할 |
| --- | --- | --- |
| `backend/` | FastAPI + SQLAlchemy + SQLite(PC) / PostgreSQL(배포) | 매칭 엔진, 공고 버전 관리, 알림 기록, REST API |
| `frontend/` | Next.js + TypeScript + Tailwind + Leaflet(OpenStreetMap) | 대시보드·온보딩·이력·설정 화면 |

제안서의 스택과 다른 점(MVP 단순화):

- PC에서는 **SQLite**, 웹 배포에서는 **PostgreSQL(Neon)** 을 씁니다. `DATABASE_URL` 환경변수로 바뀝니다(PostGIS는 아직 미사용).
- Celery/Redis 대신, 백엔드 안의 **백그라운드 스케줄러**(30분마다 수집, 1분마다 마감·알림 처리)를 씁니다.
- 지도는 **카카오맵**을 쓰고, 키가 없거나 불러오지 못하면 **OpenStreetMap(Leaflet)** 으로 자동 전환합니다.
- 이메일 알림은 **Resend**(HTTPS API)로 실제 발송합니다(`RESEND_API_KEY` 없으면 기록만). 웹 푸시는 기록만 남깁니다.
- 로그인 없이 **사용자 1명**을 가정합니다.
- 기본으로 **가상의 `[샘플]` 공고 4건**이 들어 있습니다(실행일 기준 날짜가 자동으로 맞춰짐). 청약홈 API 키를 넣으면 **실제 APT 분양 공고**를 가져올 수 있습니다(아래 4번).

## 실행 방법 (Windows)

준비물: Python 3.9 이상, Node.js 20 이상(LTS)

### 1) 백엔드

```bat
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

처음 실행하면 `cheongyak.db`가 생기고 샘플 공고가 들어갑니다. API 문서: http://localhost:8000/docs

### 2) 프론트엔드 (새 터미널)

```bat
cd frontend
npm install
npm run dev
```

http://localhost:3000 을 열면 온보딩 화면이 나옵니다. **"예시 페르소나로 채우기"** 를 누르면 제안서 2.2의 페르소나(만 28세, 서울 거주, 통장 36개월)가 채워집니다.

`run_backend.bat`, `run_frontend.bat`을 더블클릭해도 됩니다(첫 실행 시 설치 포함).

### 3) 카카오맵 연결 (선택)

1. 카카오디벨로퍼스에서 앱을 만들고 [앱] > [플랫폼 키] > [JavaScript 키] 값을 복사합니다.
2. 같은 화면의 [JavaScript SDK 도메인]에 `http://localhost:3000`을 등록하고, 카카오맵 사용 설정을 켭니다.
3. `frontend/env.example.txt`를 복사해 `frontend/.env.local`로 저장하고 `NEXT_PUBLIC_KAKAO_MAP_KEY=` 뒤에 키를 붙여 넣습니다.
4. `npm run dev`를 껐다 켭니다.

키·도메인 설정이 잘못되면 지도 왼쪽 아래에 "카카오맵을 불러오지 못해 OpenStreetMap으로 표시합니다" 안내가 뜹니다.

### 4) 실제 공고 가져오기 — 청약홈 API (선택)

1. 공공데이터포털에서 '한국부동산원_청약홈 분양정보 조회 서비스'를 활용신청하고, 마이페이지에서 **일반 인증키(Decoding)** 를 복사합니다.
2. `backend/env.example.txt`를 복사해 `backend/.env`로 저장하고 `DATA_GO_KR_SERVICE_KEY=` 뒤에 키를 붙여 넣습니다.
   - (선택) `KAKAO_REST_API_KEY=`에 카카오 REST API 키를 넣으면 정확한 좌표와 주변 시설(지하철역·학교·병원·마트·공원)을 자동으로 계산합니다.
   - 샘플 공고 없이 실제 공고만 쓰려면 `SEED_SAMPLES=false`.
3. 백엔드를 다시 켭니다.
4. 키가 동작하는지 먼저 확인(DB 저장 없음): `backend` 폴더에서 `.venv\Scripts\activate` 후 `python -m app.collectors.applyhome --dry-run`
5. 웹의 **데모 도구 → 실제 공고 가져오기 → [가져오기]** 를 누르면 저장과 매칭까지 진행됩니다.

청약홈 API는 일정·세대수·분양가는 주지만 소득·자산·통장 순위 같은 세부 자격 기준은 주지 않습니다. 그래서 거주 지역·무주택처럼 확실한 조건만 판정하고, 나머지는 **'원문 확인 필요'** 로 표시합니다.

### 5) 세부 자격 기준 입력

상단 메뉴 **[자격 기준 입력]** 에서 공고를 고르고, 공고문을 보며 공급 유형별 조건(나이·소득·자산·통장 등)을 넣은 뒤 확인한 '원문 확인 항목'을 지우고 저장하면, 그 공고가 전체 사용자에 대해 다시 판정됩니다(원문 확인 필요 → 적격/부적격).

- 직접 입력한 기준은 API 재수집으로 덮어써지지 않고, 접수 마감은 '마감 기준'으로 고른 API 공급 유형을 따라갑니다(정정으로 마감이 바뀌어도 반영).
- [템플릿으로 채우기]의 숫자는 예시입니다. 소득·자산 기준 금액은 매년 바뀌므로 공고문 숫자로 고쳐서 저장하세요.
- [API 기본값으로 되돌리기]로 직접 입력을 지울 수 있습니다.

### 6) 자동 수집 스케줄러

백엔드가 켜져 있는 동안 자동으로 동작합니다(별도 설치 없음).

| 작업 | 주기 | 내용 |
| --- | --- | --- |
| 공고 수집 | 30분 (`COLLECT_INTERVAL_MIN`) | 청약홈에서 최근 30일 공고를 가져와 신규·정정 감지, 재매칭, 알림 |
| 마감·알림 처리 | 1분 | 접수 마감 처리, 방해 금지 시간이 끝난 알림 발송, 정해진 시각의 하루 요약 발송 |

- 백엔드를 켜고 1분 뒤 첫 수집을 하고, 이후 설정한 간격마다 반복합니다.
- 수집이 3번 연속 실패하거나 마지막 성공 후 2시간이 지나면 대시보드 상단에 '최신이 아닐 수 있음' 경고가 뜹니다.
- **데모 도구 → 자동 수집 스케줄러**에서 켜기/끄기, [지금 수집], 다음 실행 시각, 최근 결과를 볼 수 있습니다.
- 백엔드 창을 닫으면 스케줄러도 멈춥니다. PC를 계속 켜 두지 않는 한, 항상 돌리려면 서버 배포가 필요합니다.

### 테스트

```bat
cd backend
pytest -q
```

매칭 엔진 경계값(공고일 기준 나이, 추정 납입 횟수 경계, 미정형 조건), API 전체 흐름(백필, 정정 배너, 판정 이력, 하루 요약 중복 방지, 취소·마감), 청약홈 수집기(응답 변환, 재수집 시 정정 오탐 방지, 지오코딩·주변 시설, 인증키 오류), 자격 기준 직접 입력(검증, 재판정, 정정 후 유지), 스케줄러(수집 상태 기록, 동시 실행 방지, 하루 요약 시각, 마감 처리, 스레드 동작)를 검사합니다.

## 시연 순서 (데모 도구 화면)

1. 온보딩 → 지원 가능 공고 3건(마곡·영등포·송파). 검단(신혼·생애최초)은 부적격이라 안 보입니다.
2. 영등포는 미정형 조건 때문에 **원문 확인 필요**(충족률 83%)로 표시됩니다.
3. 데모 도구 → 마곡 **접수일 연기** → 대시보드에 `정정` 뱃지, 상세에 "마지막으로 본 뒤 바뀐 내용" 배너.
4. 데모 도구 → 영등포 **소득 기준 강화** → 리스트에서 빠지고 알림 기록에 `부적격 전환` 긴급 알림.
5. 알림 설정 → 하루 1회 요약 → 데모 도구 → **새 공고 등록** 2번 → **하루 요약 발송** → 2건이 요약 1건으로 묶임.
6. 신청 예정 → 신청 완료 → 공고 취소 → 지난 공고 이력 '취소된 공고' 탭.

## 제안서 v2 수정 사항이 코드에 반영된 곳

| v2 수정 | 코드 |
| --- | --- |
| 0. 공고 버전 테이블 분리 | `models.py` `SubscriptionNotice` / `SubscriptionNoticeVersion`, `services.ingest_notice` |
| 1. 판정 이력 테이블 | `models.py` `MatchEvaluation`, `services.match_user_notice` |
| 2. 열람 버전 필드 | `UserNoticeMatch.viewed_notice_version` 외, `POST /api/matches/{id}/view`, `services.changes_since` |
| 3. 이벤트별 dedup_key, BATCHED | `notifications.dedup_key`, `notifications.run_daily_digest` |
| 4. 추정값 경계 규칙 | `matching.evaluate_rule` (`DEFAULT_ESTIMATE_MARGIN = 3`) |

## 웹 배포 (PC 없이 자동 실행)

무료 서비스 조합으로 배포합니다. 단계별 방법은 **[DEPLOY.md](DEPLOY.md)** 에 있습니다.

| 역할 | 서비스 | 설정 파일 |
| --- | --- | --- |
| 화면 | Vercel (`frontend/`) | Vercel 대시보드에서 Root Directory = `frontend` |
| 서버 | Render 무료 웹 서비스 | `render.yaml` |
| DB | Neon PostgreSQL | Render의 `DATABASE_URL` |
| 30분마다 수집 | GitHub Actions → `POST /api/cron` | `.github/workflows/cron.yml` |
| 테스트·빌드 | GitHub Actions (SQLite·PostgreSQL 둘 다) | `.github/workflows/ci.yml` |

- 배포 서버는 15분간 사용이 없으면 잠들기 때문에 내장 스케줄러를 끄고(`SCHEDULER_ENABLED=false`), GitHub Actions가 `/api/cron`(헤더 `X-Cron-Token`)을 불러 수집과 마감·알림 처리를 합니다.
- `ACCESS_CODE`를 설정하면 모든 API가 `X-Access-Code` 헤더를 요구하고, 웹은 처음 접속할 때 접근 코드 입력 화면을 보여 준 뒤 그 기기에 기억합니다. PC에서는 비워 두면 예전처럼 바로 열립니다.

## 다음 단계

- 공고문(PDF)에서 세부 자격 기준 자동 추출(입력 화면 초안 채우기)
- 웹 푸시 발송, PostGIS 기반 거리 계산
- 로그인과 다중 사용자, 민감 컬럼 암호화(AES-256)

> 매칭 결과와 충족률은 사전 스크리닝용 참고 자료입니다. 최종 자격 확인과 신청 책임은 공식 입주자모집공고문과 청약홈 기준에 있습니다.
