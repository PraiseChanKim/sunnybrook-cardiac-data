// 케이스 화면의 틀: 화면을 그리고, 사용자가 누른 것을 Python으로 넘기기만 한다.
// 상태 바꾸기, 권한 확인, 저장은 모두 Python(src/ui/components/case_events.py)에서 한다.
const UI = new WeakMap();   // 이 컴포넌트에서만 쓰는 화면 상태 (검색어, 고치는 중인 메모 ...)
let seq = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const statusHtml = (s) => (s ? `<span style="color:${esc(s.color)};font-weight:600">${esc(s.label)}</span>` : "");

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;
  let ui = UI.get(host);
  if (!ui) { ui = { query: "", editing: null, deleting: null, draft: "", animate: true }; UI.set(host, ui); }

  // 같은 id를 두 번 처리하지 않도록 Python이 id를 기억한다
  const emit = (type, payload = {}) => setTriggerValue("event", { id: `${Date.now().toString(36)}-${++seq}`, type, payload });

  let root = host.querySelector(".cu");
  if (!root) { root = document.createElement("div"); root.className = "cu"; host.appendChild(root); }
  root.classList.toggle("narrow", !!data.narrow);

  const view = { steps, head, pick, memos, pager, rv_left, rv_center, rv_side, topbar, toast, guest_exit }[data.kind];
  if (view) view(root, data, ui, emit, host);
  return () => {};
}

// 알림: 화면 아래 가운데에 잠깐 보인다 (시안 toast). 컴포넌트는 늘 하나 두고 id가 바뀔 때마다 보여 준다
function showToast(host, text) {
  let t = [...host.children].find((c) => c.classList && c.classList.contains("toast"));
  if (!t) { t = document.createElement("div"); t.className = "toast"; host.appendChild(t); }
  t.textContent = text; t.classList.add("on");
  clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.remove("on"), 2600);
}
function toast(root, d, ui, emit, host) {
  root.innerHTML = "";
  if (d.id && d.text && ui.lastToast !== d.id) { ui.lastToast = d.id; showToast(host, d.text); }
}

// Guest 계정 버튼: 누르면 '로그아웃 →'로 바뀌고, 한 번 더 누르면 나간다. 바깥을 누르면 원래대로 (시안 .tool.account.armed)
const PERSON = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>';
function guest_exit(root, d, ui, emit, host) {
  root.innerHTML = `<button class="tool account ${ui.armed ? "armed" : ""}" type="button">${PERSON}<span class="who">${ui.armed ? "로그아웃 →" : "Guest"}</span></button>`;
  const btn = root.querySelector("button");
  const set = (on) => { ui.armed = on; btn.classList.toggle("armed", on); btn.querySelector(".who").textContent = on ? "로그아웃 →" : "Guest"; };
  btn.onclick = (e) => {
    e.stopPropagation();
    if (!ui.armed) { set(true); return; }
    set(false); showToast(host, "둘러보기를 마치고 로그인 화면으로 돌아갑니다"); emit("guest_logout");
  };
  ui.disarm = () => { if (ui.armed) set(false); };
  if (!ui.docBound) { ui.docBound = true; document.addEventListener("click", () => ui.disarm && ui.disarm()); }
}

function steps(root, d, ui, emit) {
  root.innerHTML = `<div class="steps">` + d.names.map((nm, i) => {
    const s = i + 1, cls = s === d.step ? "on" : s < d.step ? "done" : "";
    const ok = s === 1 || d.hasCase;
    return (i ? `<span class="ln ${s <= d.step ? "done" : ""}"></span>` : "")
      + `<button class="${cls}" data-s="${s}" ${ok ? "" : "disabled"}><i>${s < d.step ? "✓" : s}</i>${esc(nm)}</button>`;
  }).join("") + `</div>`;
  root.querySelectorAll("button").forEach((b) => (b.onclick = () => emit("step", { step: +b.dataset.s })));
}

function head(root, d, ui, emit) {
  root.innerHTML = `<div class="head"><div class="t" title="케이스만 바꿉니다 (단계는 그대로)"><button id="prev" ${d.prevId ? "" : "disabled"}>‹</button><b>${esc(d.caseId)}</b><button id="next" ${d.nextId ? "" : "disabled"}>›</button></div>`
    + (d.pos ? `<span class="pos">${esc(d.pos)}</span>` : "")
    + `<div class="line"><span class="meta">${esc(d.meta)}</span><span class="sep"></span><span class="st">${statusHtml(d.status)}</span>${d.todo ? `<span class="todo">${esc(d.todo)}</span>` : ""}</div></div>`;
  const go = (id) => id && emit("case_nav", { case_id: id });
  root.querySelector("#prev").onclick = () => go(d.prevId);
  root.querySelector("#next").onclick = () => go(d.nextId);
}

function pick(root, d, ui, emit) {
  root.innerHTML = `<div class="pick"><div class="hero"><h1>${esc(d.title)}</h1></div>
    <div class="pick-search"><input class="uline" id="q" placeholder="케이스 ID 또는 환자 그룹으로 찾기" value="${esc(ui.query)}"></div>
    <div class="table-area"><table>
      <colgroup><col style="width:19%"><col style="width:20%"><col style="width:19%"><col style="width:15%"><col style="width:15%"><col></colgroup>
      <thead><tr><th>케이스</th><th>환자 그룹</th><th>영상</th><th>상태</th><th>담당</th><th>EF</th></tr></thead>
      <tbody id="rows"></tbody></table></div></div>`;
  const body = root.querySelector("#rows");
  const draw = () => {
    const q = ui.query.trim().toLowerCase();
    const rows = d.rows.filter((r) => !q || r.id.toLowerCase().includes(q) || (r.group || "").toLowerCase().includes(q));
    body.classList.toggle("enter", ui.animate);
    body.innerHTML = rows.map((r, i) => `<tr class="row ${r.id === d.current ? "cur" : ""}" data-id="${esc(r.id)}" style="--i:${i}">
      <td class="id">${esc(r.id)}</td><td class="sub">${esc(r.group)}</td><td class="sub">${esc(r.images)}</td>
      <td>${statusHtml(r.status)}</td><td class="sub">${esc(r.who)}</td><td class="sub ef">${esc(r.ef)}</td></tr>`).join("")
      || `<tr><td colspan="6" class="empty">${q ? "찾는 케이스가 없습니다." : "볼 수 있는 케이스가 없습니다."}</td></tr>`;
    body.querySelectorAll("tr.row").forEach((tr) => (tr.onclick = () => emit("open_case", { case_id: tr.dataset.id })));
  };
  draw();
  ui.animate = false;
  root.querySelector("#q").oninput = (e) => { ui.query = e.target.value; draw(); };
}

// 메모 목록 (2단계 아래 메모 칸, 3단계 가운데 공통)
function mlistHtml(items, emptyText) {
  return `<div class="mlist">` + (items.map((m) => `<div class="mrow" data-id="${esc(m.id)}">
      <div class="mt">${m.ai ? `<span class="v-badge" style="color:${esc(m.ai.color)}">AI ${esc(m.ai.label)}</span>` : ""}${esc(m.text)}${m.edited ? " <small>(수정됨)</small>" : ""}${m.ai && m.ai.dice ? `<small class="v-dice">${esc(m.ai.dice)}</small>` : ""}</div>
      <div class="mm by">${m.practice ? "연습 메모" : `commented by <b>${esc(m.by)}</b>`} at ${esc(m.at)}</div>
      <div class="mm">${m.where ? `<button class="where" title="이 메모를 쓸 때의 화면으로">${esc(m.where)} ↗</button>` : ""}</div>
      <div class="mm act">${m.own ? '<button class="ed">수정</button><button class="del">삭제</button>' : ""}</div></div>`).join("")
    || `<div class="sub" style="font-size:13px;padding:10px 0">${esc(emptyText || "아직 메모가 없습니다.")}</div>`) + `</div>`;
}

function bindRows(scope, items, emit, rerender, editType = "memo_edit", delType = "memo_delete") {
  scope.querySelectorAll(".mrow").forEach((row) => {
    const id = row.dataset.id, m = items.find((x) => x.id === id);
    if (!m) return;
    const where = row.querySelector(".where");
    if (where) where.onclick = () => emit("memo_jump", { memo_id: id });
    const ed = row.querySelector(".ed"), del = row.querySelector(".del");
    if (ed) ed.onclick = () => {
      const mt = row.querySelector(".mt");
      mt.innerHTML = `<input class="uline" value="${esc(m.text)}">`;
      const inp = mt.querySelector("input"); inp.focus(); inp.select();
      inp.onkeydown = (e) => {
        if (e.key === "Enter" && !e.isComposing) { const v = inp.value.trim(); if (v && v !== m.text) emit(editType, { memo_id: id, text: v }); else rerender(); }
        if (e.key === "Escape") rerender();
      };
    };
    if (del) del.onclick = () => {
      const act = row.querySelector(".mm.act");
      act.innerHTML = `<span>이 메모를 지울까요?</span><button class="del">지우기</button><button class="ed">취소</button>`;
      act.querySelector(".del").onclick = () => emit(delType, { memo_id: id });
      act.querySelector(".ed").onclick = rerender;
    };
  });
}

function memos(root, d, ui, emit, host) {
  root.innerHTML = `<div class="memo-strip ${d.plain ? "plain" : ""}"><div class="ms-head"><span class="work-title">${esc(d.title)}${d.items.length ? " " + d.items.length + "개" : ""}${d.note ? " " + esc(d.note) : ""}</span></div>`
    + (d.writable ? `<div class="quick">${d.quick.map((t) => `<button>+ ${esc(t)}</button>`).join("")}</div>
       <div class="ms-in"><input class="uline" id="in" placeholder="${esc(d.placeholder)}" value="${esc(ui.draft)}"><button class="text-btn" id="save">${esc(d.saveLabel)}</button></div>` : "")
    + mlistHtml(d.items, d.emptyText) + `</div>`;
  const input = root.querySelector("#in");
  if (input) {
    input.oninput = () => (ui.draft = input.value);
    root.querySelectorAll(".quick button").forEach((b) => (b.onclick = () => {
      input.value = (input.value ? input.value + " " : "") + b.textContent.replace(/^\+ /, "") + ".";
      ui.draft = input.value; input.focus();
    }));
    const save = () => { const text = input.value.trim(); if (!text) { showToast(host, "메모를 먼저 적어 주세요"); return input.focus(); } ui.draft = ""; emit("memo_save", { text }); };
    root.querySelector("#save").onclick = save;
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) save(); };
  }
  bindRows(root, d.items, emit, () => memos(root, d, ui, emit, host));
}

// ── 3단계: 왼쪽(해당 영상, Guest 공개), 가운데, 오른쪽(이력, 리포트) ──
function rv_left(root, d, ui, emit) {
  const p = d.pub;
  const pub = !p ? "" : `<div class="pub"><div class="work-title">Guest 공개</div>` + (p.can
    ? `<label class="switch"><input type="checkbox" id="pubToggle" ${p.on ? "checked" : ""}><i></i><b>${p.on ? "공개" : "비공개"}</b></label>
       <div class="pub-note">${esc(p.note)}<br>${esc(p.note2)}</div>`
    : `<div class="pub-state">${p.on ? "공개" : "비공개"}</div><div class="pub-note">${esc(p.note)}</div>`) + `</div>`;
  root.innerHTML = `<aside class="snap"><div class="work-title">해당 영상</div>${d.img ? `<img src="${esc(d.img)}" alt="마지막으로 본 프레임">` : ""}
    <div class="cap">${esc(d.cap)}<small>${esc(d.proc)}</small></div><button class="text-btn" id="back">${esc(d.back)}</button>${pub}</aside>`;
  root.querySelector("#back").onclick = () => emit("step", { step: 2 });
  const t = root.querySelector("#pubToggle");
  if (t) t.onchange = () => emit("public", { on: t.checked });
}

const gapStyle = (b) => (b.gap ? ` style="margin-top:${b.gap}px"` : "");
function noticeHtml(b) {
  return `<div class="notice ${b.cls || ""}">${b.small ? `<small>${esc(b.small)}</small>` : ""}${(b.parts || []).map(([k, t]) => (k === "link" ? `<a class="lnk">${esc(t)}</a>` : esc(t))).join("")}</div>`;
}

function rv_center(root, d, ui, emit, host) {
  const html = d.blocks.map((b, i) => {
    switch (b.t) {
      case "notice": return noticeHtml(b);
      case "wt": return `<div class="work-title"${gapStyle(b)}>${esc(b.text)}</div>`;
      case "memos": return mlistHtml(b.items);
      case "synth":
        if (b.empty) return `<div class="synth"${gapStyle(b)}><div class="work-title">LLM 참고 모음</div><div class="sub" style="font-size:13px">받은 LLM 설명이 없습니다. 2단계의 영상, AI 분할, 성능 검증 탭에서 받을 수 있습니다.</div></div>`;
        return `<div class="synth"${gapStyle(b)}><div class="work-title">LLM 참고 모음<span class="cnt">${esc(b.count)}</span></div>`
          + b.items.map((it, k) => `<div class="sp-row ${it.checked ? "done" : ""}"><label class="chk"><input type="checkbox" data-pt="${k}" ${it.checked ? "checked" : ""} ${b.readOnly ? "disabled" : ""}> ${esc(it.text)}</label><span class="src">${esc(it.src)}</span>${it.go == null ? "<span></span>" : `<button class="text-btn" data-go="${it.go}">보기 ↗</button>`}</div>`).join("")
          + (b.raw.length ? `<details class="raw"><summary>받은 설명 원문 보기</summary>${b.raw.map((r) => `<div class="raw-one"><b>${esc(r.kind)}</b> <small>${esc(r.where)}</small><div>${esc(r.summary)}</div></div>`).join("")}</details>` : "") + `</div>`;
      case "verdict":
        if (b.locked) return "";
        if (b.empty) return `<div class="verdict"><div class="work-title">AI 분할 결과 판정</div><div class="v-ctx" style="margin:0">2단계 AI 분할 탭에서 AI 분석을 실행하면 여기서 그 프레임의 결과를 판정할 수 있습니다.</div></div>`;
        return `<div class="verdict"><div class="work-title">AI 분할 결과 판정</div><div class="v-ctx">${esc(b.ctx)}</div>
          <div class="v-opts">${b.options.map(([k, l]) => `<label class="v-opt ${ui.verdict === k ? "on" : ""}" data-v="${esc(k)}"><i></i>${esc(l)}</label>`).join("")}</div>
          <div class="v-in"><input class="uline" id="vReason" placeholder="이유 (수정 필요, 거절은 꼭 적어 주세요)" value="${esc(ui.vreason || "")}"><button class="text-btn" id="vSave">판정 저장</button></div></div>`;
      case "reason": return `<div class="reason-box ${b.open ? "open" : ""}" id="reasonBox"><textarea class="memo-in" id="reasonIn" placeholder="등록 담당자에게 보낼 사유 (예: 기저부 위상 3~6이 흐립니다)">${esc(ui.reason || "")}</textarea><div class="acts"><button id="aRevSend">재검토 요청 보내기</button></div></div>`;
      case "flow": return `<div class="flow">` + b.parts.map((p) => p.gap !== undefined
        ? `<div class="gap ${p.cls}"><span>${esc(p.gap)}</span></div>`
        : `<div class="node ${p.done ? "done" : ""}"><i></i><b>${esc(p.node)}</b><small>${esc(p.when)}</small></div>`).join("") + `</div>`;
      case "flags": return b.items.length ? b.items.map((f) => `<div class="flag ${f.go == null ? "" : "link"}" ${f.go == null ? "" : `data-go="${f.go}"`}><b>${esc(f.title)}</b><span>${esc(f.text)}</span>${f.go == null ? "" : "<em>보기 →</em>"}</div>`).join("")
        : `<div class="sub" style="font-size:13px;padding:8px 0">눈에 띄는 문제가 없습니다.</div>`;
      case "acts": return `<div class="acts">${b.buttons.map((x) => `<button data-act="${esc(x.id)}" class="${x.minor ? "minor" : ""}">${esc(x.label)}</button>`).join("")}</div>`;
      case "cmp2": return `<div class="cmp2"><div><div class="work-title">${esc(b.left.title)}</div>${mlistHtml(b.left.items)}</div>
        <div><div class="work-title">${esc(b.right.title)}</div>${b.right.items.length ? mlistHtml(b.right.items) : `<div class="sub" style="font-size:13px;padding:10px 0">${esc(b.right.empty)}<a class="lnk">${esc(b.right.link)}</a>${esc(b.right.after)}</div>`}</div></div>`;
      default: return "";
    }
  }).join("");
  root.innerHTML = `<div class="work"><div class="work-title wt3">${esc(d.title)}</div><div class="pane-in">${html}</div></div>`;
  const redraw = () => rv_center(root, d, ui, emit, host);
  root.querySelectorAll("[data-go]").forEach((b) => (b.onclick = () => emit("frame_jump", { i: +b.dataset.go })));
  root.querySelectorAll(".lnk").forEach((a) => (a.onclick = () => emit("step", { step: 2 })));
  d.blocks.forEach((b) => { if (b.t === "memos") bindRows(root, b.items, emit, redraw); if (b.t === "cmp2") bindRows(root, b.left.items.concat(b.right.items), emit, redraw); });
  const synth = d.blocks.find((x) => x.t === "synth" && x.items);
  root.querySelectorAll("[data-pt]").forEach((cb) => (cb.onchange = () => emit("llm_check", { key: synth.items[+cb.dataset.pt].key, on: cb.checked })));
  root.querySelectorAll(".v-opt").forEach((o) => (o.onclick = () => { ui.verdict = o.dataset.v; root.querySelectorAll(".v-opt").forEach((x) => x.classList.toggle("on", x === o)); }));
  const vr = root.querySelector("#vReason"); if (vr) vr.oninput = () => (ui.vreason = vr.value);
  const vs = root.querySelector("#vSave");
  if (vs) vs.onclick = () => {
    const verdict = ui.verdict, reason = vr.value.trim();
    if (!verdict) return showToast(host, "승인, 수정 필요, 거절 중에서 골라 주세요");
    const label = d.blocks.find((x) => x.t === "verdict").options.find((o) => o[0] === verdict)[1];
    if (verdict !== "approve" && !reason) return showToast(host, `'${label}'에는 이유를 적어 주세요`);
    ui.verdict = null; ui.vreason = ""; emit("ai_verdict", { verdict, reason });
  };
  const ri = root.querySelector("#reasonIn"); if (ri) ri.oninput = () => (ui.reason = ri.value);
  const rs = root.querySelector("#aRevSend"); if (rs) rs.onclick = () => { const reason = ri.value.trim(); if (!reason) return showToast(host, "사유를 적어 주세요"); ui.reason = ""; emit("revision_send", { reason }); };
  root.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => emit(b.dataset.act, {})));
}

function rv_side(root, d, ui, emit, host) {
  const dl = d.report ? `<div class="acts" style="justify-content:flex-start"><button id="dl">리포트 내려받기 (.md)</button></div>` : "";
  const rep = d.report ? `<div class="work-title" style="margin-top:${d.admin ? 34 : 30}px">리포트</div>` + (d.report.hidden ? `<div class="notice">요약 리포트는 검토가 끝나면 볼 수 있습니다.</div>`
    : `<div class="rep-nums">${d.report.nums.map(([v, l]) => `<div><b>${esc(v)}</b>${esc(l)}</div>`).join("")}</div>`
      + (d.report.vsum ? `<div class="v-sum"><b>AI 분할 결과 판정</b>${d.report.vsum.split("|").map(esc).join("<br>")}</div>` : "") + dl) : "";
  let top = "";
  const a = d.admin;
  if (a) {
    const opts = (a.options || []).map(([u, n]) => `<option value="${esc(u)}">${esc(n)}</option>`).join("");
    const now = a.now ? `<div class="who-now">${esc(a.label || "지금 담당")} <b>${esc(a.now.who)}</b><small>${esc(a.note || a.now.load)}</small></div>` : "";
    let act = "";
    if (a.mode === "assign") act = `<div class="act-line"><select class="text-select" id="admWho">${opts}</select><span class="sub">에게</span><button class="text-btn" id="admGo">배정하기</button></div><div class="load" id="admLoad"></div>`;
    else if (a.mode === "change") act = `${now}<div class="act-line"><select class="text-select" id="admWho">${opts}</select><span class="sub">로</span><button class="text-btn" id="admGo">변경하기</button></div><div class="load" id="admLoad"></div>`;
    else if (a.mode === "reopen") act = `${now}<div class="act-line"><button class="text-btn" id="admOpen">다시 열기…</button></div>
      <div class="reason-box ${ui.reopen ? "open" : ""}" id="admReason"><textarea class="memo-in" id="admReasonIn" placeholder="다시 여는 사유 (검토 담당자에게 보입니다)"></textarea><div class="act-line"><button class="text-btn" id="admReopen">다시 열기</button></div></div>`;
    else act = now;
    top = `<div class="work-title">관리</div>${act}`;
  } else {
    top = `<div class="work-title">이력</div>` + d.hist.map((r) => `<div class="hist"><span class="t">${esc(r.t)}</span><b>${esc(r.label)}</b><span>${esc(r.text)}</span>${r.reason ? `<div class="r">사유: ${esc(r.reason)}</div>` : ""}</div>`).join("")
      || `<div class="sub" style="font-size:13px;padding:8px 0">아직 상태 변경 기록이 없습니다.</div>`;
  }
  // 관리 담당자가 영상을 더할 수 있는 상태면 관리 칸과 리포트 사이에 올리기 칸(Streamlit)이 들어가므로 두 번에 나눠 그린다
  const topup = a && a.topup ? `<div class="act-line" style="margin-top:6px"><button class="text-btn" id="topup">영상 추가하기</button></div>` : "";
  const part = d.part || "all";
  root.innerHTML = `<div class="side"><div class="pane-in">${part === "bottom" ? topup + rep : part === "top" ? top : top + rep}</div></div>`;
  const $ = (id) => root.querySelector("#" + id);
  if ($("topup")) $("topup").onclick = () => emit("topup");
  const showLoad = () => { if ($("admLoad")) $("admLoad").textContent = (a.loads || {})[$("admWho").value] || ""; };
  if ($("admWho")) { $("admWho").onchange = showLoad; showLoad(); }
  if ($("admGo")) $("admGo").onclick = () => emit("admin", { action: a.mode === "assign" ? "assign" : "reassign", to: $("admWho").value });
  if ($("admOpen")) $("admOpen").onclick = () => { ui.reopen = !ui.reopen; $("admReason").classList.toggle("open"); };
  if ($("admReopen")) $("admReopen").onclick = () => { const reason = $("admReasonIn").value.trim(); if (!reason) return showToast(host, "다시 여는 사유를 적어 주세요"); ui.reopen = false; emit("admin", { action: "reopen", reason }); };
  if ($("dl")) $("dl").onclick = () => {
    const url = URL.createObjectURL(new Blob([d.report.md], { type: "text/markdown" }));
    const link = document.createElement("a"); link.href = url; link.download = d.report.file; link.click(); URL.revokeObjectURL(url);
  };
}

function pager(root, d, ui, emit) {
  const dec = d.decide;
  root.innerHTML = `<div class="pager-space"></div><div class="pager">
    <button class="prev ${d.step === 1 ? "hidden" : ""}" id="prev">${d.step > 1 ? "← " + esc(d.names[d.step - 2]) : "← 이전"}</button>
    <span class="pos">${d.step} / 3</span>
    <span class="nx">${dec
      ? `<button id="done" ${dec.canComplete ? "" : "disabled"} title="${dec.canComplete ? "" : esc(dec.hint || "")}">검토 완료</button><button class="minor" id="rev" ${dec.canRevision ? "" : "disabled"}>재검토 요청…</button>`
      : `<button class="next ${d.step === 3 ? "hidden" : ""}" id="next">${d.step < 3 ? esc(d.names[d.step]) + " →" : "다음 →"}</button>`}</span></div>`;
  const go = (n) => emit("step", { step: n });
  if (d.step > 1) root.querySelector("#prev").onclick = () => go(d.step - 1);
  const next = root.querySelector("#next"); if (next && d.step < 3) next.onclick = () => go(d.step + 1);
  const done = root.querySelector("#done"); if (done) done.onclick = () => emit("decide", { action: "complete" });
  const rev = root.querySelector("#rev"); if (rev) rev.onclick = () => emit("decide", { action: "revision_toggle" });
}

// ── 상단 바: 로고와 메뉴 탭 (도움말, 계정은 Streamlit 쪽). 메뉴를 바꾸면 밑줄이 미끄러진다 ──
const HEART = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#ff5a5f" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19.5 12.572 12 20l-7.5-7.428A5 5 0 1 1 12 6.006a5 5 0 1 1 7.5 6.572"/><path d="M5 12h3l2-3 3 6 2-3h4"/></svg>';
function topbar(root, d, ui, emit) {
  const sig = d.pages.join("|") + (d.guest ? "|g" : "");
  let bar = root.querySelector(".tb");
  if (!bar || bar.dataset.sig !== sig) {
    root.innerHTML = `<div class="tb ${d.guest ? "guest" : ""}" data-sig="${esc(sig)}"><div class="brand">${HEART}<span class="bt">Sunnybrook PACS</span></div>
      <nav><span class="nav-ind"></span>${d.pages.map((p, i) => `<a data-p="${esc(p)}" style="--tc:${["rgba(255,255,255,.3)", "var(--btn)", "var(--deep)", "var(--link)"][i % 4]}">${esc(p)}</a>`).join("")}</nav></div>`;
    bar = root.querySelector(".tb");
    bar.querySelector(".nav-ind").style.transition = "none";
    bar.querySelectorAll("nav a").forEach((a) => (a.onclick = () => { if (!a.classList.contains("on")) emit("nav", { page: a.dataset.p }); }));
    bar.querySelector(".brand").onclick = () => { if (d.guest) emit("nav", { page: d.pages[0] }); };
    requestAnimationFrame(() => requestAnimationFrame(() => { const i = bar.querySelector(".nav-ind"); if (i) i.style.transition = ""; }));
  }
  const links = [...bar.querySelectorAll("nav a")];
  links.forEach((a) => a.classList.toggle("on", a.dataset.p === d.current));
  const place = () => {
    const on = links.find((a) => a.classList.contains("on")), ind = bar.querySelector(".nav-ind");
    if (!on || !on.offsetWidth) return;
    const pad = parseFloat(getComputedStyle(on).paddingLeft) || 14;  // 좁은 화면에서는 메뉴 안쪽 여백이 줄어든다
    ind.style.width = (on.offsetWidth - pad * 2) + "px"; ind.style.transform = `translateX(${on.offsetLeft + pad}px)`;
  };
  place();
  // 창 폭이 바뀌면 밑줄 자리를 다시 맞춘다
  if (bar._ro) bar._ro.disconnect();
  bar._ro = new ResizeObserver(() => place()); bar._ro.observe(bar);
}
