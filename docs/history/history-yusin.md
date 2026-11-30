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
- 완료된 케이스 메모 수정 차단, 빈 메모·2000자 초과 거절
- 처리 기록 연결: 알고리즘·설정값·영상 정보를 메모에 복사 저장, 다른 케이스 기록 연결 거절
- `personal/yu/test_review_memo.py` 테스트 18개 작성, 전체 통과
- 관련 Issue: #19 (PR에서 `Closes #19`로 연결)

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

