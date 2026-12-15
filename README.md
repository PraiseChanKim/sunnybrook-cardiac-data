# sunnybrook-cardiac-data

[Term_Project] Sunnybrook 심장 cine MRI(DICOM)를 이용해 좌심실 윤곽을 시각화하고 수축/이완을 비교하는 Python·Streamlit 기반 교육용 웹 PACS 프로젝트.

> 교육용이며 실제 의료 진단용이 아닙니다.

## 빠른 시작
**Python 3.12 이상**이 필요합니다. 라이브러리 버전은 `requirements.txt`에 고정되어 있으며, 바꿀 때는 테스트를 통과시킨 뒤 팀에 알립니다.

### 1. 설치
```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 데이터 준비
데이터는 [docs/data.md](docs/data.md)를 따라 받습니다. 앱은 다음 위치를 읽습니다.

```text
data/
├── Sunnybrook Cardiac MR Database DICOMPart3/
│   └── Sunnybrook Cardiac MR Database DICOMPart3/
│       └── TrainingDataDICOM/<케이스>/DICOM/*.dcm
└── Sunnybrook Cardiac MR Database ContoursPart3/
    └── Sunnybrook Cardiac MR Database ContoursPart3/
        └── TrainingDataContours/<케이스>/contours-manual/IRCCI-expert/*.txt
```

### 3. Firebase 설정
로그인해야 앱을 사용할 수 있으므로 [Firebase 설정](#firebase-설정)을 먼저 합니다.

### 4. 실행
```bash
streamlit run app.py
```

## Firebase 설정
로그인은 Firebase Authentication, 사용자 역할은 Cloud Firestore를 사용합니다.

### 설정 파일
팀원은 팀의 Firebase 프로젝트 설정값을 **저장소 밖에서** 전달받습니다. 새 프로젝트로 시작한다면 Firebase 콘솔에서 Authentication의 **이메일/비밀번호** 로그인을 켜고 **Firestore Database**를 만듭니다.

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

| 항목 | Firebase 콘솔에서 찾는 곳 |
|---|---|
| `[firebase]`의 `api_key` | 프로젝트 설정 → 일반 → 웹 API 키 |
| `[firebase.service_account]` | 프로젝트 설정 → 서비스 계정 → 새 비공개 키 생성 (JSON의 값을 항목별로 옮김) |

`secrets.toml`과 서비스 계정 키는 커밋하거나 공개된 곳에 올리지 않습니다.

### 계정과 역할
1. **Authentication → 사용자 → 사용자 추가**로 계정을 만들고 사용자 UID를 복사합니다.
2. **Firestore Database**의 `users` 컬렉션에 문서를 추가합니다. 첫 계정이라면 컬렉션부터 만듭니다.

| 칸 | 값 |
|---|---|
| 문서 ID | 사용자 UID |
| 필드 | `role` (string) |

| `role` 값 | 담당 | 메뉴 |
|---|---|---|
| `registrar` | 등록 담당자 | 접수, 배정, 케이스 |
| `reviewer` | 검토 담당자 | 내 업무, 케이스 |
| `admin` | 관리 담당자 | 배정, 케이스, 접수, 사용자 |
| (Guest) | 로그인 없이 둘러보기 | 둘러보기, 케이스 |

역할별로 볼 수 있는 케이스의 범위와 Guest(로그인 없이 둘러보기) 기준은 [docs/access-policy.md](docs/access-policy.md)를 따릅니다. 역할이 없는 계정은 로그인해도 화면을 사용할 수 없습니다. 첫 메뉴는 역할별 첫 화면이고, `케이스`는 모든 역할이 같이 쓰는 작업 공간(영상 · 검토 · 이력 · 리포트)입니다. 화면 시안은 `personal/han/design/ia-redesign.html`에 있습니다. 검토 상태·메모·이력은 Firestore에 저장됩니다. 케이스는 `cases`, 메모와 이력은 그 아래 `memos`, `history`, 화면 표시 이름은 `profiles`를 사용합니다.

## LLM 참고 의견 설정
AI 분할 결과에 대한 참고 코멘트는 Google AI Studio API를 사용합니다. AI Studio에서 키를 발급받아 `secrets.toml`의 `[gemini]`에 **따옴표로 감싸** 넣습니다.

```toml
[gemini]
api_key = "발급받은 키"
model = "gemini-3.5-flash-lite"
```

앱은 `gemini-3.1-flash-lite`와 `gemini-3.5-flash-lite`(그리고 `model`에 적은 모델)를 번갈아 부르며, 답을 받을 때까지 모델마다 최대 30번 다시 부릅니다(`llm.DEFAULT_MODELS`, `llm.MAX_ATTEMPTS`). 무료 등급은 모델마다 분당 호출 수가 정해져 있어, 한 모델이 몰려 있거나 한도에 걸리면 다른 모델이 대신 답합니다.

케이스 작업 공간의 **AI 분할** 탭에서 AI 분석을 실행하면 아래에 **LLM 참고 코멘트**가 나옵니다. 앱이 계산한 비교 수치(Dice, IoU, 면적, 면적 오차, 겹침 구분)를 먼저 보여 주고, 담당 검토자가 버튼을 누르면 그 수치를 저장한 뒤 LLM 설명을 받아 저장합니다. 저장된 설명이 있으면 다시 호출하지 않습니다.

- **영상은 보내지 않습니다. 수치만 보냅니다.** 실제 병원의 비공개 영상은 외부 서비스로 보낼 수 없으므로, 공개 데이터로 만드는 지금도 같은 기준으로 설계했습니다. 보내는 수치: 부위별 비교 수치(`comparison.compare_masks`, 화면 'AI vs Expert'와 같은 계산), 프레임 위치(단면·위상, ED/ES), 같은 케이스의 성능 검증 요약(돌려 본 경우).
- LLM은 수치 설명과 "이 수치라면 ~일 수 있습니다"는 가능성까지만 씁니다. 정상 여부·질병·AI가 정확한지 같은 판정은 하지 않으며, 그런 말이 응답에 있으면 앱이 형식 오류로 보고 다시 요청합니다 (`llm.JUDGMENT_WORDS`).
- 겹침 구분(큼·보통·작음)은 LLM이 아니라 앱이 Dice 기준값으로 정합니다 (`comparison.OVERLAP_HIGH`, `OVERLAP_LOW`, 잠정값).
- AI 분석에는 `models/cine_model.onnx` 파일이 필요합니다. git에 올리지 않으며 따로 전달받습니다.

설명은 교육용 참고이며 진단이 아닙니다.

## 화면 틀 (custom component)

모든 화면(케이스 화면의 단계 표시, 머리글, 표, 메모, 2단계 영상·좌심실 기능·AI 분할·성능 검증 탭, 3단계 검토, 상단 바, 배정·내 업무·접수·둘러보기·사용자 페이지)은 시안(`personal/han/design/ia-redesign.html`)과 똑같이 보이게 Streamlit custom component(v2, 빌드 없는 HTML/CSS/JS)로 그립니다 (`src/ui/components/`). JS는 화면을 그리고 누른 것을 `{id, type, payload}` 이벤트로 넘기기만 하고, 상태 변경, 권한 확인, 저장은 모두 Python(`case_events.py`, `image_events.py`, `ai_events.py`, `pages_events.py`, `src/review/`)에서 합니다. 영상처리, ROI 통계, AI 추론, Dice 같은 계산도 Python의 기존 함수를 그대로 부릅니다. 앱은 계속 Python과 Streamlit 앱입니다.

## 테스트
저장소 루트에서 가상환경을 켠 상태로 실행합니다.

실제 Firestore에 쓰지 않는 테스트:
```bash
python -m pytest tests personal/yu -k "not live and not firestore_write"
```

전체 테스트:
```bash
python -m pytest tests personal/yu
```

전체 테스트는 `secrets.toml`이 있으면 실제 Firestore의 시험용 컬렉션(`_healthcheck`, `_pytest_users`)과 `cases`의 `_pytest_` 문서를 쓰고 지웁니다. 파일이 없으면 해당 테스트는 건너뜁니다.

## 배포
JCloud 서버에 설치하고 항상 실행되게 하는 방법은 [docs/deploy.md](docs/deploy.md)를 따릅니다.

## 문서
작업 전에 아래 문서를 먼저 확인하세요.

| 문서 | 내용 |
|---|---|
| [docs/project-guide.md](docs/project-guide.md) | 과제 기준 (구현 요구사항, 제출 방법, 평가 관련) |
| [docs/access-policy.md](docs/access-policy.md) | 역할별 접근 범위와 Guest 기준 |
| [docs/data.md](docs/data.md) | 데이터 다운로드와 폴더 구조 |
| [docs/deploy.md](docs/deploy.md) | JCloud 배포 |
| [docs/conventions.md](docs/conventions.md) | 브랜치, 커밋, PR 규칙 |
| [docs/history/](docs/history/) | 팀원별 개발 이력 (`history-<이름>.md`, 본인 파일만 수정) |

## 폴더 구조
- `app.py`: 앱 진입점
- `src/`: 공통 모듈 (`imaging` 영상처리, `backend` 로그인·역할·케이스·분할 비교·LLM 의견, `ui` 로그인 화면, `review` 검토 화면·메모·상태)
- `tests/`: 공통 모듈 테스트
- `deploy/`: 배포 스크립트
- `personal/`: 팀원별 개인 작업 폴더
- `docs/`: 프로젝트 기준과 문서
