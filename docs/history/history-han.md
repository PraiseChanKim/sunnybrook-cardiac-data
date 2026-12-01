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
- 관련 Issue: #24
- 관련 PR: #25

## 2026-12-01

**2026-12-01 | 팀원 han**

**로그인 화면과 역할별 메뉴**

- `src/ui/auth_view.py`: 이메일/비밀번호 로그인 화면, 로그아웃, 역할별 메뉴
- 비로그인 사용자, 역할이 없는 사용자, 역할 조회에 실패한 경우 화면 접근 차단
- 역할은 60초 동안 보관한 뒤 다시 조회. 로그아웃하면 세션 값을 모두 삭제
- 메뉴: 공통(대시보드, MRI 뷰어), 등록 담당자(케이스 관리), 검토 담당자(검토 관리), 관리 담당자(전체)
- `app.py`: 로그인 확인과 역할별 메뉴 연결
- `tests/test_auth_view.py`: Streamlit AppTest 테스트 14건 작성, 통과 (로그인 응답과 역할 조회는 가짜 값 사용)
- Firebase에 첫 관리자 계정을 등록하고 실제 계정 로그인 확인
- 사용자 관리 화면과 검토·등록 담당자 계정 확인은 추후 작업
- 관련 PR: 추후 수정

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

