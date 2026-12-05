# 웹 배포 가이드 (무료) — 내 PC를 꺼도 돌아가게 만들기

완성되면 이렇게 동작합니다.

```
[브라우저] ──> Vercel (화면, Next.js) ──> Render (서버, FastAPI) ──> Neon (DB, PostgreSQL)
                                               ↑
                     GitHub Actions가 30분마다 /api/cron 호출 → 청약홈 수집 + 마감·알림 처리
```

| 서비스 | 하는 일 | 비용 |
|---|---|---|
| GitHub | 코드 보관, 테스트 자동 실행(CI), 30분마다 수집 실행 | 무료 |
| Neon | 데이터베이스 (내 자격 정보, 공고, 이력) | 무료 (0.5 GB) |
| Render | 백엔드 서버 | 무료 (15분 동안 아무도 안 쓰면 잠들고, 다음 접속 때 1분쯤 걸려 깨어남) |
| Vercel | 웹 화면 | 무료 |

순서대로 하면 30~40분 걸립니다. **키 값은 채팅에 붙여 넣지 말고, 각 사이트의 입력칸에만 넣으세요.**

---

## 0. 준비물

- PC의 `backend/.env` 에 이미 넣어 둔 값 2개: `DATA_GO_KR_SERVICE_KEY`, `KAKAO_REST_API_KEY`
- PC의 `frontend/.env.local` 에 넣어 둔 값 1개: `NEXT_PUBLIC_KAKAO_MAP_KEY` (카카오 JavaScript 키)
- 직접 정할 **접근 코드** 하나 (예: 영문+숫자 8자 이상). 사이트에 처음 들어갈 때 입력하는 비밀번호입니다.

메모장에 위 4개를 잠깐 모아 두면 편합니다. 다 끝나면 메모장은 저장하지 말고 닫으세요.

---

## 1. GitHub에 코드 올리기 (GitHub Desktop 사용)

**먼저 폴더 이름 하나 바꾸기** — 자동 실행 설정 파일은 `.github` 라는 폴더에 있어야 GitHub이 알아봅니다.

1. 파일 탐색기에서 `C:\Users\ksh16\PycharmProjects\cheongyak-dashboard` 를 엽니다.
2. `github` 폴더를 오른쪽 클릭 → **이름 바꾸기** → 앞에 점을 붙여 `.github` 로 바꾸고 Enter.
3. `.github` → `workflows` 안에 `ci.yml`, `cron.yml` 두 파일이 있으면 됩니다.

1. https://github.com 에서 회원가입·로그인합니다.
2. https://desktop.github.com 에서 **GitHub Desktop**을 내려받아 설치하고, 첫 화면에서 **Sign in to GitHub.com**으로 같은 계정에 로그인합니다.
3. GitHub Desktop 메뉴 **File > Add local repository...** 를 누릅니다.
4. **Choose...** 를 눌러 `C:\Users\ksh16\PycharmProjects\cheongyak-dashboard` 폴더를 고릅니다.
5. "This directory does not appear to be a Git repository" 문구 아래의 파란 글씨 **create a repository** 를 누릅니다.
6. 창이 뜨면:
   - Name: `cheongyak-dashboard`
   - **Git ignore: None** (폴더에 이미 `.gitignore`가 있습니다)
   - License: None
   - **Create repository** 클릭
7. 왼쪽 **Changes** 탭의 파일 목록을 훑어보고 **아래 파일이 없는지** 확인합니다. 하나라도 보이면 멈추고 알려 주세요.
   - `backend/.env`
   - `frontend/.env.local`
   - `backend/cheongyak.db`
   - `node_modules` 로 시작하는 파일
   (`backend/env.example.txt`, `frontend/env.example.txt` 는 키가 없는 예시라 올라가도 됩니다.)
8. 왼쪽 아래 Summary 칸에 `첫 배포 준비` 라고 적고 **Commit to main** 을 누릅니다.
9. 위쪽의 **Publish repository** 버튼을 누릅니다.
   - **Keep this code private 체크를 해제(공개)하는 것을 권장합니다.** 공개 저장소는 GitHub Actions를 무제한 무료로 쓸 수 있고, 비공개는 월 2,000분 한도라 30분마다 수집하면 빠듯합니다. 키는 코드에 들어 있지 않으니 공개해도 안전합니다.
   - **Publish repository** 클릭
10. 브라우저에서 `https://github.com/<내 아이디>/cheongyak-dashboard` 를 열어 파일이 올라갔는지 보고, 위쪽 **Actions** 탭에서 **CI** 가 초록 체크(✓)가 되는지 봅니다 (3~5분).

> 나중에 코드를 고치면: GitHub Desktop에서 Summary 적고 **Commit to main** → **Push origin**. 그러면 테스트가 돌고, 통과하면 Render·Vercel이 자동으로 새 버전을 배포합니다.

---

## 2. Neon — 데이터베이스 만들기

1. https://neon.tech 에서 **Sign up** → **Continue with GitHub** 로 가입합니다.
2. 프로젝트 만들기 화면에서:
   - Project name: `cheongyak`
   - Postgres version: 기본값 그대로
   - **Region: AWS Asia Pacific (Singapore)** ← 서버와 같은 지역이어야 빠릅니다
   - **Create project**
3. 대시보드의 **Connect** 버튼을 누릅니다.
4. 창에서 **Connection pooling** 스위치를 **끕니다(Off)**.
5. 아래에 보이는 `postgresql://...neon.tech/neondb?sslmode=require...` 주소 오른쪽의 **복사(Copy snippet)** 를 눌러 메모장에 붙여 둡니다. 이것이 `DATABASE_URL` 입니다.

---

## 3. Render — 백엔드 서버 만들기

1. https://render.com 에서 **Get Started** → **GitHub** 으로 가입합니다.
2. 대시보드 오른쪽 위 **+ New** → **Blueprint** 를 누릅니다.
3. GitHub 연결을 묻는다면 **Connect GitHub** → `cheongyak-dashboard` 저장소에 접근을 허용합니다.
4. 목록에서 `cheongyak-dashboard` 옆 **Connect** 를 누릅니다.
5. Blueprint Name에 `cheongyak` 을 적습니다. 아래에 `cheongyak-api` 서비스가 보이고, 값을 넣으라는 칸 4개가 나옵니다.
   | 칸 | 넣을 값 |
   |---|---|
   | `DATABASE_URL` | 2단계에서 복사한 Neon 주소 |
   | `DATA_GO_KR_SERVICE_KEY` | `backend/.env` 의 같은 이름 값 |
   | `KAKAO_REST_API_KEY` | `backend/.env` 의 같은 이름 값 |
   | `ACCESS_CODE` | 직접 정한 접근 코드 |
6. **Deploy Blueprint** (또는 **Apply**) 를 누릅니다. 5분쯤 걸립니다.
7. 왼쪽 **Dashboard** → `cheongyak-api` 를 누르고, 위쪽에 **Live** (초록) 표시가 뜨면 성공입니다.
8. 서비스 이름 아래 `https://cheongyak-api-xxxx.onrender.com` 형태의 주소를 복사해 메모장에 둡니다. 이것이 **백엔드 주소**입니다.
9. 확인: 브라우저 새 탭에 `백엔드 주소/api/health` 를 열면 `{"ok":true ...}` 같은 글자가 보여야 합니다.
10. 왼쪽 메뉴 **Environment** 를 눌러 `CRON_TOKEN` 줄의 값을 눈 아이콘으로 보고 복사해 메모장에 둡니다 (Render가 자동으로 만든 값).

---

## 4. Vercel — 웹 화면 만들기

1. https://vercel.com 에서 **Sign Up** → **Continue with GitHub** 로 가입합니다 (Hobby 플랜).
2. **Add New...** → **Project** 를 누릅니다.
3. `cheongyak-dashboard` 옆 **Import** 를 누릅니다.
4. 설정 화면에서:
   - **Root Directory** 옆 **Edit** → `frontend` 선택 → **Continue**
   - Framework Preset: **Next.js** 로 자동 선택된 것 확인
   - **Environment Variables** 를 펼쳐 2개 추가:
     | Key | Value |
     |---|---|
     | `NEXT_PUBLIC_API_URL` | 3단계의 백엔드 주소 (끝에 `/` 없이) |
     | `NEXT_PUBLIC_KAKAO_MAP_KEY` | `frontend/.env.local` 의 같은 이름 값 |
5. **Deploy** 를 누릅니다. 2~3분 뒤 축하 화면이 나오면 **Continue to Dashboard** 를 누릅니다.
6. **Domains** 에 보이는 `https://cheongyak-dashboard-xxxx.vercel.app` 이 **최종 웹 주소**입니다. 메모장에 둡니다.

> 환경 변수를 나중에 바꾸면 Vercel은 자동으로 다시 빌드하지 않습니다. 프로젝트 → **Deployments** → 맨 위 배포의 **⋯** → **Redeploy** 를 눌러야 반영됩니다.

---

## 5. 카카오 — 새 웹 주소 허용하기 (지도가 뜨게)

1. https://developers.kakao.com → **내 애플리케이션** → 청약 앱을 누릅니다.
2. 예전에 `http://localhost:3000` 을 등록했던 곳(**[앱] > [플랫폼 키] > JavaScript 키**의 **JavaScript SDK 도메인**, 또는 **[플랫폼] > Web > 사이트 도메인**)으로 갑니다.
3. 4단계의 Vercel 주소(`https://...vercel.app`)를 **한 줄 추가**하고 저장합니다. `localhost:3000` 은 PC 실행용으로 남겨 둡니다.

---

## 6. GitHub — 30분마다 자동 수집 켜기

1. `https://github.com/<내 아이디>/cheongyak-dashboard` → 위쪽 **Settings** 탭.
2. 왼쪽 **Secrets and variables** → **Actions** → **New repository secret**.
3. 2개 만듭니다.
   | Name | Secret |
   |---|---|
   | `BACKEND_URL` | 3단계의 백엔드 주소 |
   | `CRON_TOKEN` | 3단계 10번에서 복사한 값 |
4. 위쪽 **Actions** 탭 → 왼쪽 **공고 자동 수집** → 오른쪽 **Run workflow** → 초록 **Run workflow**.
5. 1~3분 뒤 생긴 실행 줄을 눌러 **collect** → **/api/cron 호출** 단계를 펼칩니다. `HTTP 200` 과 `"fetched": ...` 숫자가 보이면 성공입니다. (`HTTP 000` 이 한두 번 나오는 건 서버가 깨어나는 중이라 괜찮습니다.)

이제부터는 30분마다 자동으로 실행됩니다.

---

## 7. 처음 사용하기

1. 4단계의 Vercel 주소를 엽니다. "불러오는 중…"이 1분쯤 보일 수 있습니다 (서버 깨어나는 중).
2. **접근 코드 입력** 화면에 3단계에서 정한 코드를 넣고 **들어가기**. (이 기기에서는 다음부터 묻지 않습니다.)
3. **자격 정보 등록**을 끝까지 입력합니다. 이 정보는 Neon DB에 저장되므로 PC를 꺼도 유지됩니다.
4. **대시보드**에 실제 청약홈 공고가 매칭되어 보이면 완료입니다. 비어 있다면 6단계 4번(Run workflow)을 한 번 더 실행하세요.
5. 휴대폰에서도 같은 주소로 접속할 수 있습니다 (처음 한 번 접근 코드 입력).

> ⚠️ 배포 사이트의 **데모 도구 > 초기화** 버튼은 DB의 모든 데이터를 지웁니다. 시연할 때만 쓰세요.

---

## 8. (선택) 보안 한 단계 더

Render → `cheongyak-api` → **Environment** → `CORS_ORIGINS` 값을 `*` 에서 Vercel 주소(`https://...vercel.app`)로 바꾸고 **Save, rebuild, and deploy**. 그러면 다른 사이트에서 이 서버를 부를 수 없게 됩니다.

---

## 9. 이메일 알림 켜기 (Resend, 무료)

Render 무료 서버는 Gmail 같은 메일 서버(SMTP) 연결을 막기 때문에, 웹 요청으로 메일을 보내는 **Resend**를 씁니다.
무료 플랜은 하루 100통·월 3,000통이고, 한도를 넘으면 결제 없이 발송만 멈춥니다.
도메인을 따로 등록하지 않으면 **Resend 가입 이메일 주소로만** 보낼 수 있으니, 알림 받을 이메일로 가입하세요.

1. https://resend.com → **Sign up** → 알림 받을 이메일로 가입하고 인증 메일의 링크를 누릅니다.
2. 왼쪽 메뉴 **API Keys** → **Create API Key**
   - Name: `cheongyak`, Permission: **Sending access** → **Add**
   - `re_` 로 시작하는 키가 **한 번만** 보입니다. 복사해서 메모장에 둡니다.
3. Render → `cheongyak-api` → **Environment** → **Edit** → **+ Add** 로 2개 추가 후 **Save, rebuild, and deploy**
   | Key | Value |
   |---|---|
   | `RESEND_API_KEY` | 2번에서 복사한 키 |
   | `APP_URL` | Vercel 웹 주소 (`https://...vercel.app`, 끝에 `/` 없이) |
4. 배포가 **Live** 가 되면 웹 → **알림 설정**
   - **이메일** 체크 → 1번에서 가입한 이메일 입력 → **테스트 메일 보내기**
   - 초록 글씨 "○○ 로 보냈어요"가 나오면 메일함을 확인합니다. **스팸함**에 있으면 "스팸 아님"으로 표시하세요.
   - 아래 **저장** 을 누릅니다.

보내는 메일
- 새로 지원 가능한 공고, 정정 공고, 부적격 전환, 공고 취소
- **접수 마감 3일 전부터 한 번** "마감 임박" (아침 8시 이후, 방해 금지 시간대에는 끝난 뒤). 일수는 Render `DEADLINE_ALERT_DAYS` 로 바꿀 수 있음
- '하루 1회 요약'을 고르면 새 공고·정정은 그 시각에 한 통으로 묶어서
- 실패한 메일은 30분마다 최대 3번 다시 보냄

| 증상 | 해결 |
|---|---|
| "RESEND_API_KEY가 설정되지 않아…" | Render Environment에 키를 넣고 Save, rebuild, and deploy 했는지 확인 |
| "Resend 오류 403: You can only send testing emails to your own email address" | 입력한 주소가 Resend 가입 이메일과 다름. 같은 주소로 바꾸기 |
| "Resend 오류 401" / "API key is invalid" | 키를 다시 만들어 붙여 넣기 (앞뒤 빈칸 주의) |
| 메일이 안 보임 | 스팸함·프로모션함 확인 |

---

## 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| "불러오는 중…"이 1분 넘게 계속 | Render 서버가 깨어나는 중. 2분 기다려도 그대로면 Render → **Logs** 에 빨간 오류가 있는지 확인 |
| "서버에 연결할 수 없습니다" | Vercel의 `NEXT_PUBLIC_API_URL` 오타(끝의 `/`, `https` 빠짐). 고친 뒤 **Redeploy** |
| 지도 자리가 회색이거나 OSM 지도로 나옴 | 5단계 카카오 도메인 등록 누락, 또는 Vercel의 `NEXT_PUBLIC_KAKAO_MAP_KEY` 누락 |
| Render Logs에 `could not connect` / `password authentication failed` | `DATABASE_URL` 을 Neon에서 다시 복사해 Render **Environment** 에 붙여 넣고 저장 |
| Actions 수집이 `HTTP 401` | GitHub `CRON_TOKEN` 과 Render `CRON_TOKEN` 값이 다름. Render 값을 다시 복사 |
| 코드를 올렸는데 Render가 새로 배포 안 함 | GitHub **Actions** 의 **CI** 가 빨간 X. 테스트가 통과해야 배포됩니다. 로그를 캡처해서 알려 주세요 |
| 며칠 뒤 수집이 멈춤 | GitHub 예약 실행은 저장소에 60일간 커밋이 없으면 꺼집니다. **Actions** → **공고 자동 수집** → **Enable workflow** |
| 접근 코드를 바꾸고 싶음 | Render **Environment** 에서 `ACCESS_CODE` 수정 → 저장. 각 기기에서 새 코드를 한 번 다시 입력 |
