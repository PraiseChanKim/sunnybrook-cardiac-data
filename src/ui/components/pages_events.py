"""페이지 컴포넌트(pages_ui)가 보낸 이벤트를 처리한다.

화면(JS)은 눌린 것을 {id, type, payload}로 알려 주기만 하고, 상태 변경, 권한 확인, 저장은 모두 여기
(Python)에서 한다. 같은 id는 두 번 처리하지 않는다 (컴포넌트 값은 rerun 후에도 남아 있을 수 있다).
화면에서 버튼을 막아 두었더라도 서버 쪽 규칙(apply_action, check_role, users.set_role)이 다시 막는다.

state는 st.session_state 또는 같은 방식으로 쓰는 dict다 (테스트에서 직접 넘긴다).
ctx: {"uid", "role", "case_ids"(이 화면에서 보인 케이스), "labels"(uid -> 계정 이름, 사용자 화면만)}
"""

from __future__ import annotations

from src.backend import users
from src.backend.review_store import Change, ReviewStoreError
from src.review import review_page
from src.review.review_status import TransitionError, apply_action

from src.ui.auth_view import ROLE_CACHE_SECONDS, ROLE_LABELS

from . import case_events

MSG_KEY = "pages_msg"
SEEN_KEY = "pages_ui_seen"
REG_OPEN_KEY = "intake_register_open"
ROLE_CHOICES = (users.REGISTRAR, users.REVIEWER, users.ADMIN)
CASE_PAGE = "케이스"
VERBS = {"assign": "배정", "reassign": "변경", "reopen": "다시 열기"}


def _get(state, key, default=None):
    return state[key] if key in state else default


def say(state, kind: str, text: str) -> None:
    state[MSG_KEY] = (kind, text)


def already_seen(state, event_id) -> bool:
    """같은 이벤트 id를 두 번 처리하지 않는다 (최근 100개를 기억)."""
    seen = list(_get(state, SEEN_KEY, []))
    if not event_id or event_id in seen:
        return True
    state[SEEN_KEY] = (seen + [event_id])[-100:]
    return False


def _only_known(ids, ctx) -> list[str]:
    known = set(ctx.get("case_ids", []))
    return [i for i in (ids or []) if isinstance(i, str) and i in known]


# ── 케이스 열기 ──────────────────────────────────────
def open_case(state, ctx, case_id, step) -> None:
    """케이스 작업 공간으로 이동해 그 케이스의 step 단계를 연다 (보이는 케이스만)."""
    if case_id not in set(ctx.get("case_ids", [])):
        return
    step = step if step in (2, 3) else 2
    case_events.open_case(state, case_id, step)
    state[case_events.NAV_KEY] = CASE_PAGE


# ── 상태 바꾸기 (배정 · 다시 열기 · 재제출) ─────────────
def change_status(state, ctx, action: str, ids, *, target: str | None = None, reason: str = "") -> None:
    uid = ctx.get("uid")
    # 동작마다 할 수 있는 역할 (review_page.ACTION_ROLES). 화면의 역할이 그중 하나일 때만 진행한다.
    allowed = review_page.ACTION_ROLES.get(action, ())
    role = ctx.get("role")
    if role not in allowed:
        say(state, "error", "이 작업을 할 권한이 없습니다.")
        return
    try:
        review_page.check_role(uid, role)  # 화면과 별개로 서버 역할 재확인
    except review_page.AccessDenied as error:
        say(state, "error", str(error))
        return
    ids = _only_known(ids, ctx)
    if not ids:
        say(state, "error", "고른 케이스가 없습니다.")
        return
    done, failed = [], []
    for cid in ids:
        def change(case):
            if action == "resubmit":
                r = apply_action(case, "resubmit", uid, role)
            else:
                r = apply_action(case, action, uid, role, assignee=target, reason=reason)
            return Change(r.new_status, r.assignee, history=[r.history_entry])
        try:
            review_page.get_store().apply(cid, uid, change)
            done.append(cid)
        except (TransitionError, ReviewStoreError) as error:
            failed.append(f"{cid}: {error}")
    if failed:
        say(state, "error", " / ".join(failed))
    elif action == "resubmit":
        say(state, "success", f"{len(done)}건을 재제출했습니다. 검토 담당자에게 다시 넘어갑니다.")
    else:
        say(state, "success", f"{len(done)}건 {VERBS[action]} 완료")


# ── 역할 바꾸기 (사용자 관리) ───────────────────────────
def change_roles(state, ctx, uids, role: str, *, confirm: bool = False) -> None:
    actor = ctx.get("uid")
    labels = ctx.get("labels", {})
    targets = [u for u in (uids or []) if isinstance(u, str) and u in labels]
    if role not in ROLE_CHOICES:
        say(state, "error", "바꿀 역할을 고르세요.")
        return
    if not targets:
        say(state, "error", "역할을 바꿀 계정을 고르세요.")
        return
    if role == users.ADMIN and not confirm:
        say(state, "error", "관리 담당자 권한을 주려면 한 번 더 눌러 확인하세요.")
        return
    changed, failed = [], []
    for target in targets:
        try:
            users.set_role(actor, target, role)  # 관리자 확인과 자기 변경 금지는 여기서 다시 검사
            changed.append(labels[target])
        except users.UserError as error:
            failed.append(f"{labels[target]}: {error}")
    if failed:
        say(state, "error", " / ".join(failed))
    else:
        say(state, "success", f"{', '.join(changed)}의 역할을 '{ROLE_LABELS[role]}'(으)로 바꿨습니다. "
                              f"해당 사용자 화면에는 최대 {ROLE_CACHE_SECONDS}초 뒤에 반영됩니다.")
    if "admin_accounts" in state:  # 목록 새로 읽기
        del state["admin_accounts"]


def handle(event, ctx: dict, state) -> bool:
    """이벤트 하나를 처리한다. 처리했으면 True."""
    if not isinstance(event, dict) or already_seen(state, event.get("id")):
        return False
    payload = event.get("payload") or {}
    kind = event.get("type")
    if kind == "open_case":
        open_case(state, ctx, payload.get("case_id"), payload.get("step"))
    elif kind == "reg_toggle":
        state[REG_OPEN_KEY] = not _get(state, REG_OPEN_KEY, False)
    elif kind == "act":
        action = payload.get("action")
        if action in ("assign", "reassign"):
            target = payload.get("target")
            if not target:
                say(state, "error", "검토 담당자를 고르세요.")
            else:
                change_status(state, ctx, action, payload.get("ids"), target=target)
        elif action == "reopen":
            change_status(state, ctx, "reopen", payload.get("ids"), reason=str(payload.get("reason") or ""))
        elif action == "resubmit":
            change_status(state, ctx, "resubmit", payload.get("ids"))
        elif action == "set_role":
            change_roles(state, ctx, payload.get("ids"), payload.get("role"), confirm=payload.get("confirm") is True)
        else:
            return False
    else:
        return False
    return True
