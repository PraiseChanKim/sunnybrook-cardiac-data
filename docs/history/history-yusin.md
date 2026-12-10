# Sunnybrook Cardiac Data - Development History

프로젝트 개발 과정과 팀원별 작업 내역을 기록합니다.


## 2026-11-23

**2026-11-23 | 팀원 yusin**

**검토(review) 기능 개발**

- `personal/yu/review_status.py` 구현
- 검토 상태 전이 규칙 및 역할별 권한 검사
- 업무 목록 분리 및 메모 작성 가능 여부 함수 추가
- `personal/yu/test_review_status.py` 테스트 15개 작성, 전체 통과
- 관련 PR: #3

## 2026-11-30

**2026-11-30 | 팀원 yusin**

**검토 메모 기능 개발**

- `personal/yu/review_memo.py` 구현
- 메모 작성: 검토 중인 케이스의 담당 검토자만 가능 (`review_status.can_edit_memo` 규칙 사용)
- 메모 수정: 작성자 본인만 가능, 이전 내용을 수정 이력(`edits`)으로 저장
- 완료된 케이스도 담당 검토자는 메모 추가·수정 가능 (`after_completion`으로 '완료 후' 기록 표시), 빈 메모·2000자 초과 거절
- 처리 기록 연결: 알고리즘·설정값·영상 정보를 메모에 복사 저장, 다른 케이스 기록 연결 거절
- `personal/yu/test_review_memo.py` 테스트 21개 작성, 전체 통과
- 리뷰 전 수정: 완료 후 메모 잠금 → 완료 후에도 작성하되 기록에 표시하도록 변경 (평가 기준 "완료 후 수정 시 변경 이력 기록" 반영)
- 관련 Issue: #19 (PR에서 `Closes #19`로 연결)

## 2026-12-03

**2026-12-03 | 팀원 yusin**

**검토 화면 연결 (MRI 뷰어 검토 패널·검토 관리 페이지)**

- `src/review/` 추가: `personal/yu`에서 검증한 상태·메모 규칙과 원클릭 검토, 요약 리포트, 화면 코드
- MRI 뷰어 Analysis Tools 아래 검토 패널: 보고 있는 영상·처리 설정을 메모에 자동 연결, 첫 메모 저장 시 자동 검토 시작
- 검토 관리 페이지: 배정, 내 업무 목록, 메모 작성·수정, 상태 이력, 요약 리포트 조회·내려받기
- 로그인 사용자·역할로 동작, 기록 저장 직전 `users.require_role()`로 서버 역할 재확인
- 등록 담당자는 MRI 뷰어 패널에서 보완 요청 케이스 재제출
- 기록은 서버 메모리 공용 저장소에 보관 (재시작 시 초기화, Firestore 저장은 후속 작업)
- `app.py` 변경 6줄 (import, 검토 패널, 검토 관리 연결)
- `tests/test_review_page.py` 화면 통합 테스트 5개, `tests/test_review_report.py` 7개 작성, 전체 통과
- 관련 Issue: #36

**2026-12-03 | 팀원 yusin**

**로컬 테스트 실행 도구**

- `personal/yu/run_app_local.py` 추가: Firebase 로그인 없이 팀 `app.py`를 내 컴퓨터에서 실행
- 사이드바에서 테스트 사용자(admin/reviewer/registrar)를 바꿔 역할별 메뉴·검토 흐름 확인
- 시작 시 케이스 5개를 rev1에게 배정해 검토자 화면부터 바로 확인, 검토 기록 초기화 버튼
- 로그인·서버 역할 재확인만 흉내 내고 `app.py`와 배포 서버에는 영향 없음 (테스트 전용)

**2026-12-08 | 팀원 yusin**

**사용자 관리 (역할 할당 화면)**

- `src/backend/user_directory.py` 추가: Firebase 로그인 계정 목록과 Firestore `users` 역할을 합쳐 보여 줌
- `src/ui/user_admin_view.py` 추가: 관리 담당자가 팀원 계정에 역할(검토·등록·관리)을 지정하는 화면
- 서버에서 관리 역할을 다시 확인하고, 자기 자신의 역할은 바꿀 수 없음, 관리 권한 부여는 확인 체크 필요
- 저장은 한울의 `users.set_role()`을 그대로 사용 (변경자·변경 시각 기록)
- `app.py` 사용자 관리 메뉴에 화면 연결, `tests/test_user_admin.py` 테스트 4개 추가

**2026-12-10 | 팀원 yusin**

**AI 결과 판정 (LLM 코멘트 아래)**

- `src/review/review_ai.py` 추가: AI 분할 결과를 승인 / 수정 필요 / 거절로 판정하는 규칙
  - 수정 필요·거절은 이유 필수, 다른 케이스의 AI 결과나 잘못된 형식은 저장 전에 거절
  - 전문가 윤곽과 비교한 부위별 Dice를 판정과 함께 메모에 저장
- `review_page.render_ai_verdict()` 추가: 담당 검토자만 판정 칸이 보이고, 판정은 검토 메모로 저장 (배정 상태면 자동으로 검토 시작)
- 팀원 han의 `ai_comment_view.py` LLM 코멘트 아래에 판정 칸 연결 (호출 1줄)
- 메모 목록에 AI 판정 표시, 요약 리포트에 판정별 건수·Dice 평균·수정 필요·거절 사례 추가
- `tests/test_review_ai.py`, `tests/test_ai_verdict.py` 테스트 추가 (전체 232 passed)

---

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

