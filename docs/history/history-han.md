# Sunnybrook Cardiac Data - Development History

프로젝트 개발 과정과 팀원별 작업 내역을 기록합니다.


### 프로젝트 환경 설정
- 팀원별 개인 작업 폴더(`personal/`) 구성
- GitHub 협업 환경 정리
- 개발 이력 관리용 각자의 `history.md` 파일 생성 (완료)

## 2026-11-23

**2026-11-23 | 팀원 han**

**프로젝트 문서와 협업 환경 정리**

- 과제 기준 요약(`docs/project-guide.md`), 데이터 준비 안내(`docs/data.md`) 작성
- 개발 규칙(`docs/conventions.md`), Issue·PR 템플릿 추가
- `.gitignore`에 Firebase 서비스 계정 키, `.streamlit/secrets.toml` 제외 규칙 추가
- `requirements.txt` 정리

## 2026-11-24

**2026-11-24 | 팀원 han**

**history.md 수정**

- /history.md는 폐기하고, docs/history/에 각자 작업 기록을 추가하도록 하게 파일을 쪼갬
- history-han.md, history-yechan.md, history-yusin.md로 각자 알맞게 수정해서 관리하면 됨
- 관련 PR: #11

**data/ 폴더 추적 정리**

- 중첩된 `data/` 아래 `.gitkeep` 추적을 중단해 팀원 `git status`에 삭제 파일이 뜨는 문제 해결
- 관련 PR: #16

**Firebase 연결 (사용자 인증·DB 담당 시작)**

- Firebase 프로젝트 생성, Authentication(이메일/비밀번호), Cloud Firestore 설정
- `src/backend/firebase_client.py`: Admin SDK 초기화, Firestore 클라이언트, 웹 API 키 로딩
- `.streamlit/secrets.toml.example` 추가 (설정 형식 공유, 실제 키는 커밋하지 않음)
- `tests/test_firebase_client.py`: 설정 오류 2건, Firestore 쓰기·읽기·삭제 연결 테스트 1건 작성, 3개 통과
- `requirements.txt`에 `firebase-admin`, `requests`, `pytest` 추가
- 관련 PR: #18

## 2026-11-26

**2026-11-26 | 팀원 han**

**Firebase 이메일/비밀번호 로그인·로그아웃**

- `src/backend/auth.py`: Firebase Authentication REST API로 로그인, 세션에 사용자 저장·조회·삭제(로그아웃)
- 빈 입력 검사, Firebase 오류 코드와 서버 연결 실패를 한국어 안내로 변환
- `tests/test_auth.py`: 가짜 응답을 사용하는 테스트 14건 작성 (입력 검사, 오류 변환, 로그인·로그아웃 상태)
- `app.py` 로그인 화면 연결은 추후 작업
- 커밋: bf85a97
- 관련 PR: #23

## 2026-11-30

**2026-11-30 | 팀원 han**

**사용자 역할 저장·조회와 권한 검사**

- `src/backend/users.py`: Firestore `users` 컬렉션에서 역할 조회, 허용 역할 검사, 역할 변경
- 역할은 `registrar`, `reviewer`, `admin` (검토 상태 규칙과 같은 이름)
- 역할 변경은 `admin`만 가능하고 자신의 역할은 바꿀 수 없음. 권한 확인과 저장은 한 트랜잭션에서 처리
- 미등록 사용자, 잘못된 역할·사용자 ID 거절
- `tests/test_users.py`: 테스트 25건 작성 (가짜 DB 24건, 실제 Firestore 1건)
- 화면 연결은 추후 작업
- 커밋: 87c2e0f
- 관련 Issue: #24
- 관련 PR: #25, #31 (#25는 로그인 브랜치에 병합되어, #31로 `main`에 반영)

## 2026-12-01

**2026-12-01 | 팀원 han**

**로그인 화면과 역할별 메뉴**

- `src/ui/auth_view.py`: 이메일/비밀번호 로그인 화면, 로그아웃, 역할별 메뉴
- 비로그인 사용자, 역할이 없는 사용자, 역할 조회에 실패한 경우 화면 접근 차단
- 역할은 60초 동안 보관한 뒤 다시 조회. 로그아웃하면 세션 값을 모두 삭제
- 메뉴: 공통(대시보드, MRI 뷰어), 등록 담당자(케이스 관리), 검토 담당자(검토 관리), 관리 담당자(전체)
- `app.py`: 로그인 확인과 역할별 메뉴 연결
- `tests/test_auth_view.py`: Streamlit AppTest 테스트 14건 작성, 통과 (로그인 응답과 역할 조회는 가짜 값 사용)
- Firebase에 역할별 시험 계정을 등록하고, 관리 담당자·등록 담당자 계정의 실제 로그인 확인
- 사용자 관리 화면과 검토 담당자 계정 확인은 추후 작업
- 커밋: 993626b
- 관련 Issue: #26
- 관련 PR: #27, #31 (#27은 역할 브랜치에 병합되어, #31로 `main`에 반영)

**JCloud 배포**

- `deploy/upload.sh`: 데이터와 설정 파일을 서버로 전송
- `deploy/setup.sh`, `deploy/pacs.service.template`: 라이브러리 설치, systemd 서비스 `pacs` 등록, 상태 검사
- `docs/deploy.md`: 배포 안내 작성
- Ubuntu 24.04 인스턴스에 배포, swap 2GB 추가, SSH 터널로 접속 확인
- 병합 후 서버를 `main`(4a6a17b)으로 전환하고, 재부팅 후 서비스 자동 실행 확인
- 외부 접속 주소 확인은 추후 작업
- 커밋: 202d8a5
- 관련 Issue: #28
- 관련 PR: #29

**라이브러리 버전 고정**

- `requirements.txt`의 라이브러리 10개 버전 고정
- README와 `deploy/setup.sh`에 Python 3.12 이상 조건 반영
- 병합 후 `main`에서 테스트 90개 통과 (실제 DB 쓰기 2건 제외)
- 커밋: 71be87e
- 관련 Issue: #30
- 관련 PR: #29

**케이스 등록·조회·검색**

- `src/backend/cases.py`: 케이스 등록, 조회, 검색과 상태 필터
- 등록은 `registrar`, `admin`만 가능. `reviewer`는 담당 케이스만 조회
- 같은 케이스 ID는 덮어쓰지 않고 거절
- `tests/test_cases.py`: 테스트 37건 통과 (실제 Firestore 1건 포함)
- 화면 연결은 추후 작업
- 커밋: 9b3ba22
- 관련 Issue: #34
- 관련 PR: #35

## 2026-12-08

**2026-12-08 | 팀원 han**

**LLM 참고 의견 요청**

- `src/backend/llm.py`: Google AI Studio(Interactions API)에 PNG 영상과 수치를 보내고 정해진 JSON 형식으로 받기
- 형식 오류, 연결 실패, 호출 한도 초과, 서버 오류는 최대 3번 시도. 키·요청 오류는 재호출하지 않음
- 요청 문구는 계산된 결과의 해석과 짧은 코멘트로 제한 (진단 판단 제외)
- `.streamlit/secrets.toml.example`에 `[gemini]` 설정 추가
- 직접 그린 시험용 도형으로 `gemini-3.5-flash-lite` 실제 호출 확인. 실제 MRI로는 미확인
- 커밋: d5ef846, 50ea499

**분할 결과 비교와 저장**

- 처음에는 AI 분할과 알고리즘 분할 비교용으로 `comparison.py`, `analysis.py`를 작성 (PR #39 초안)
- 커밋: ca34aa9, 636d04e

**검토 기록의 Firestore 저장**

- 검토 상태·메모·이력을 서버 메모리에서 Firestore로 변경 (`src/backend/review_store.py`)
- 상태 변경, 메모, 이력은 한 트랜잭션으로 저장
- 실제 Firestore에서 배정, 메모 저장·수정, 이력 조회 테스트 통과
- 커밋: d4a18f4

## 2026-12-09

**2026-12-09 | 팀원 han**

**AI와 전문가 윤곽 비교, LLM 코멘트 화면 연결**

- 알고리즘 분할이 없어 비교 대상을 AI 분할과 전문가 윤곽으로 변경하고 PR #39를 대체
- 전문가 윤곽이 없는 부위는 AI 결과만 설명하고 일치도는 '비교 기준 없음'으로 처리
- `src/ui/ai_comment_view.py`: AI 분석 영역에 코멘트 생성·저장·재조회 화면 (생성은 담당 검토자만)
- 팀원 yechan의 AI 분할(PR #40) 위에 연결
- 전체 테스트 215개 통과 (실제 DB 쓰기 4건 제외, 로컬에 `onnxruntime`이 없어 대체 모듈로 실행)
- 직접 그린 시험용 도형으로 LLM 실제 호출 확인. 실제 AI 분석 결과로 화면 동작은 미확인
- 관련 Issue: #41
- 관련 PR: #42

**2026-12-10 | 팀원 han**

**역할별 케이스 접근 범위 적용**

- `docs/access-policy.md`: 검토가 끝난 케이스만 공개하고, 미완료 케이스는 담당자만 보는 기준 작성 (Guest 기준 포함)
- `src/backend/access.py`: 역할별로 볼 수 있는지 판단하는 함수 (관리·등록 전체, 검토는 배정+완료, Guest는 완료만)
- `src/backend/cases.py`: 검토 담당자 조회·검색에 완료 케이스 추가
- MRI 뷰어와 검토 관리 목록에 같은 기준을 적용하고, 영상·메모를 읽기 직전에 다시 검사
- 연결이 끊긴 세션을 30분까지 유지하도록 설정 (`.streamlit/config.toml`, 로그인이 빨리 풀리던 문제)
- 전체 테스트 252개 통과 (실제 DB 쓰기 제외), 로컬 테스트 앱에서 rev1 5개, rev2 0개, reg1 15개 표시 확인
- JCloud 서버에 이 브랜치를 배포해 동작 확인
- 관련 Issue: #48
- 관련 PR: #49

**2026-12-10 | 팀원 han**

**역할별 화면 개편 (상단 메뉴·작업 화면·대시보드·케이스 관리·Guest)**

- 로그인 화면: 확정 시안대로 다시 만듦 (하트 로고, 버튼 아래 오류 띠, 퍼스널 컬러 테마, Guest로 둘러보기)
- `src/backend/worklist.py`: 역할별 업무 목록·상태 집계·검토자 업무량·Guest 이름 가리기
- cine 재생(원래 yechan 담당)을 이어받아 `src/imaging/cine.py`, `src/ui/cine_view.py` 추가: DICOM 헤더로 단면·위상을 묶고 브라우저에서 재생 (서브 에이전트로 구현 후 검토·통합)
- `src/backend/storage.py`: 등록 담당자가 올린 DICOM을 서버 data/에 안전하게 저장 (전부 검사 후 저장, 덮어쓰기 금지)
- 사이드바 대신 상단 메뉴 (`src/ui/layout.py`), MRI 뷰어를 업무 목록 + 단면·위상 + [영상(재생/분석)·AI 분할·케이스 성능 검증] 탭 구조로 바꿈
- 대시보드: 상태별 개수, 관리 담당자 배정 보드, 역할별 목록 (`src/ui/dashboard_view.py`)
- 케이스 관리: 새 케이스 접수 + 영상 업로드, 케이스 검색 (`src/ui/case_admin_view.py`)
- Guest: 검토가 끝난 케이스만 읽기, 담당자 이름 가림, 연습 메모는 세션에만 (`src/ui/guest_view.py`)
- 전체 테스트 316개 통과 (실제 DB 쓰기 제외), 단계마다 JCloud에 배포해 확인
- 관련 Issue: #51
- 관련 PR: #50, #52, #53, #54, #55, #56, #57, #58

**2026-12-10 | 팀원 han**

**역할별 메뉴 개편 2차, 케이스 3단계 시안, LLM 수치 전송, Guest 공개 여부**

- 메뉴를 역할별 첫 화면 + 공통 `케이스`로 정리: 관리(배정·케이스·접수·사용자), 검토(내 업무·케이스), 등록(접수·케이스), Guest(둘러보기·케이스). 검토 관리 화면은 케이스 화면 옆 탭(검토·이력·리포트)으로 합침 (`src/ui/ui_kit.py`, `assign_view.py`, `home_view.py`, `app.py`)
- 관리 담당자 재배정 규칙 추가 (`src/review/review_status.py`, yusin 파일에 표시해 둠)
- 케이스 화면 시안을 1 케이스 고르기 → 2 영상 분석(+보면서 메모) → 3 검토하기로 다시 설계 (`personal/han/design/ia-redesign.html`). 역할별 3단계(검토·보완·기록·연습), 관리 담당자 기록 화면(진행 흐름·확인할 점·배정/변경/다시 열기), 메모 수정·삭제, 메모 → 그 시점 이동, AI 분할 결과 판정 위치 이동, 서체 Pretendard
- 기준 검토: 안내문 7쪽 "진단·임상 성능처럼 표현하지 않는다"에 맞춰 정상 범위 표시와 진단성 문구 제거
- **LLM에 영상을 보내지 않고 수치만 보냄** (`src/backend/llm.py`, `comparison.py`, `analysis.py`, `src/ui/ai_comment_view.py`). 실제 병원 영상은 외부로 보낼 수 없다는 기준. 보내는 수치는 yechan의 `ai_evaluation.compare_masks`(Dice·IoU·면적·면적 오차·TP/FP/FN), 프레임 위치, 케이스 검증 요약. LLM은 설명과 "~일 수 있다"까지만, 판정어가 있으면 다시 요청. 겹침 구분은 앱이 Dice 기준값으로 정함
- 영상·성능 검증 탭 LLM 요청 문구 초안과 검토하기의 "LLM 참고 모음" 설계 (`personal/han/design/llm-prompts.md`)
- **Guest 공개 여부:** Guest는 검토 완료 + 담당 검토자가 공개한 케이스만 본다. 기본은 비공개 (`src/backend/access.py`, `review_store.py`의 `set_public`, 케이스 화면 검토 탭의 'Guest 공개' 토글). AI 분할 결과 판정 메모는 Guest에게 숨김
- yusin PR #62(AI 결과 판정) 머지 후 충돌 정리, 이름을 'AI 분할 결과 판정'으로 바꿈
- 전체 테스트 452개 통과 (실제 DB 쓰기 제외)
- **시안을 실제 앱으로 옮김:** 케이스 화면 3단계(`src/ui/case_steps.py`: 단계 표시, 아래 이동 줄, 1단계 고르기 표, 가운데 케이스 머리글, 2단계 아래 메모 칸, 3단계 검토하기·보완·기록·연습), 서체 Pretendard, 메뉴 점 디자인, Guest 상단 바(로고 가운데, 'Guest'를 누르면 '로그아웃 →'), 좌심실 기능 탭(정상 범위 문구 삭제, 식은 LaTeX), 관리 담당자 기록(진행 흐름·확인할 점·관리 동작), 가운뎃점 정리
- 원본으로 보고 쓴 메모도 프레임을 남기게 함 (`review_page._viewing_record`, yusin 파일에 표시)
- 영상·성능 검증 탭 LLM 참고 코멘트 (`src/backend/llm_payloads.py`, `src/ui/llm_tab_view.py`, 서브 에이전트로 구현 후 검토·연결)와 3단계 'LLM 참고 모음'
- 전체 테스트 493개 통과
- 관련 PR: #59(시안), #60

**2026-12-10 | han**
- 케이스 화면의 단계 표시, 머리글, 1단계 표(줄 클릭, 검색, EF), 메모 목록과 입력 줄(수정, 삭제, 프레임 이동), 아래 이동 줄을 시안 그대로 그리는 custom component로 교체
- 이벤트는 Python(`src/ui/components/case_events.py`)에서만 처리하고 같은 id는 한 번만 처리
- 메모 삭제를 백엔드에 추가(작성자만), 상단 바 높이와 위쪽 여백을 시안에 맞춤

- 3단계 검토 화면을 역할별(검토, 관리, 등록, Guest)로 시안 배치 그대로 component로 교체: 왼쪽 해당 영상과 Guest 공개, 가운데 LLM 참고 모음, 메모, AI 분할 결과 판정, 재검토 사유, 진행 흐름, 오른쪽 이력, 관리, 리포트 (`src/ui/review_data.py`, `case_ui.js`). 판정 저장, 배정, 공개, 재제출은 Python 이벤트에서 처리
- 상단 바의 로고와 메뉴 탭(밑줄이 미끄러짐)을 시안 그대로 component로 교체하고, 도움말과 계정 버튼(높이 34, 화살표 없음, 이메일과 역할)과 Guest 헤더(가운데 로고, Guest를 누르면 "로그아웃 →")를 시안 모양으로 맞춤. 메뉴 값과 로그아웃은 Python에 그대로 둠
- 2단계 분석 탭을 시안 모양으로(가운데, 14px, 짧은 밑줄)와 두 칸 폭(오른쪽 320px, 칸 사이 40px) 맞춤, 빠른 문구를 열린 탭마다 다르게(영상, 좌심실 기능, AI 분할, 성능 검증), Guest 연습 메모 수정과 삭제, 메모 삭제를 이력에 "메모 삭제"로 남김(Guest 이력에는 숨김)

- 남은 화면 전체를 시안대로 이식(네 갈래로 나눠 작업 후 `feature/ui-port-all`로 합침)
  - 2단계 영상 탭과 좌심실 기능 탭을 component(`image_ui`, `src/ui/step2_image.py`)로 교체: 재생과 분석을 한 화면으로 합치고, ROI 점선 상자 끌기와 윤곽 영역 선택, 확대·이동·초기화, 밝기·대비, PNG 저장, DICOM 정보 글자 버튼을 시안 모양으로 맞춤
  - 2단계 AI 분할 탭과 성능 검증 탭을 component(`ai_ui`, `src/ui/step2_ai.py`)로 교체: 분할 방법 고르기(AI 모델, Otsu + 형태학, 영역 확장), 부위별 수치와 LLM 칸, Dice 요약과 단면 × 위상 표, 낮은/높은 Dice 미리보기. 고전 분할 2종(`src/imaging/classic_segmentation.py`)은 새로 넣음
  - 배정, 내 업무, 케이스 접수, 둘러보기, 사용자 화면을 component(`pages_ui`)로 교체하고 로그인과 도움말에 시안 디자인 규칙 적용. 상태 변경과 권한은 `pages_events.py`가 기존 규칙으로 처리
  - 케이스 틀 다듬기: 시안 모양 알림, Guest 로그아웃(바깥 클릭 시 되돌림), AI 분할 결과 판정 항상 표시, 확인할 점의 AI Dice 낮은 단면, LLM 참고 모음 "보기 ↗", 메모에서 프레임과 탭으로 한 번에 이동, 등록 점선 상자, 좁은 폭 상단 바
  - 계산(ROI 통계, 영상처리, 윤곽 면적, AI 추론, Dice)은 기존 함수를 호출만 함. 테스트 515 → 581 passed
  - 마무리 점검: 좌심실 그래프 막대를 누르면 단면과 함께 영상 탭까지 이동, 3단계 가운데 칸을 시안처럼 640px로 제한(오른쪽 칸 자리는 그대로), 안 쓰는 함수·import 정리, 틀 이식 테스트(`tests/test_frame_port.py`) 추가. 테스트 581 → 592 passed
  - 시안 대비 조정: LLM 코멘트 글자를 14px, 밝기 86%로 키워 잘 보이게, 영상 탭 오른쪽 옵션을 가로 두 칸(위치·표시 | 영상처리·ROI)으로 나눠 세로 스크롤을 줄임
- LLM 호출을 "될 때까지" 부르게 바꿈(`src/backend/llm.py`): `gemini-3.1-flash-lite`와 `gemini-3.5-flash-lite`를 번갈아 부르고 모델마다 최대 30번(`MAX_ATTEMPTS`). 한도 초과·서버 오류 뒤 기다리는 시간은 최대 8초, 쓸 수 없는 모델(400, 404)은 빼고, 키 오류(401, 403)는 바로 멈춤. 실제 호출에서 3.1 lite가 503(수요 과다)일 때 3.5 lite가 두 번째 시도에 답하는 것 확인. 테스트 595 passed
- PR 정리: #59, #60, #63~#67로 나눠 올렸던 화면 개편을 #68 하나로 모아 main에 올림(나머지 PR은 #68로 옮긴다는 설명과 함께 닫음)
- 관련 PR: #68

**2026-12-14 | han**
- 작성 규칙을 파일 맨 아래로 옮겨 기록이 규칙 위에 이어지게 정리
- 병합이 끝난 Issue 4개를 근거 PR을 적어 닫음: #28(배포, PR #29), #43(사용자 관리, PR #44), #51(화면 개편, PR #50~#58·#68), #61(AI 결과 판정, PR #62)
- 열린 Issue 없음, 서버(JCloud)는 main(8a91180)과 같은 커밋으로 실행 중이고 자동화 테스트 595개 통과 (실제 DB 쓰기 4건 제외)
- 관련 Issue: #28, #43, #51, #61


**2026-12-15 | han**
- 등록 담당자도 케이스 배정과 담당자 변경을 할 수 있게 함: `review_status.RULES`의 assign·reassign에 등록 담당자 추가(다시 열기는 관리 담당자만), 서버 재확인 `review_page.ACTION_ROLES`와 `pages_events.change_status`가 실제 역할로 검사, 등록 담당자 메뉴에 `배정` 추가(`auth_view.PAGES_BY_ROLE`), 배정 화면은 역할별로 맨 아래 동작을 다르게(`assign_view.actions_for`), 도움말 안내 추가
- 테스트: 등록 담당자 배정·재배정 허용, 다시 열기 거절, 검토 담당자 배정 거절 추가. 전체 606 passed (실제 DB 쓰기 제외)
- 보고서 최종 정리: 5.6 AI 활용 내역, 6.3.3·6.4.3·6.5.3 김한울 항목 작성, 대괄호·라이선스 표기 정리


## 작성 규칙

작업을 완료한 팀원은 다음 내용을 추가합니다.

- **날짜:** YYYY-MM-DD
- **작업자:** 팀원 이름
- **작업 내용:** 추가하거나 수정한 기능
- **관련 PR:** PR 번호 또는 링크 (있는 경우)

### 작성 예시

**2026-11-22 | 팀원 A**
- DICOM 영상 로딩 기능 구현
- 영상 출력 테스트 완료
- 관련 PR: #1
