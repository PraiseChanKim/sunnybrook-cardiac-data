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

  const view = { steps, head, pick, memos, pager }[data.kind];
  if (view) view(root, data, ui, emit);
  return () => {};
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

function memos(root, d, ui, emit) {
  const own = (m) => m.own;
  const list = d.items.map((m) => `<div class="mrow" data-id="${esc(m.id)}">
      <div class="mt">${m.ai ? `<span class="v-badge" style="color:${esc(m.ai.color)}">AI ${esc(m.ai.label)}</span>` : ""}${esc(m.text)}${m.edited ? " <small>(수정됨)</small>" : ""}</div>
      <div class="mm by">commented by <b>${esc(m.by)}</b> at ${esc(m.at)}</div>
      <div class="mm">${m.where ? `<button class="where" title="이 메모를 쓸 때의 화면으로">${esc(m.where)} ↗</button>` : ""}</div>
      <div class="mm act">${own(m) ? '<button class="ed">수정</button><button class="del">삭제</button>' : ""}</div></div>`).join("")
    || `<div class="sub" style="font-size:13px;padding:10px 0">${esc(d.emptyText || "아직 메모가 없습니다.")}</div>`;
  root.innerHTML = `<div class="memo-strip ${d.plain ? "plain" : ""}"><div class="ms-head"><span class="work-title">${esc(d.title)}${d.items.length ? " " + d.items.length + "개" : ""}${d.note ? " " + esc(d.note) : ""}</span></div>`
    + (d.writable ? `<div class="quick">${d.quick.map((t) => `<button>+ ${esc(t)}</button>`).join("")}</div>
       <div class="ms-in"><input class="uline" id="in" placeholder="${esc(d.placeholder)}" value="${esc(ui.draft)}"><button class="text-btn" id="save">${esc(d.saveLabel)}</button></div>` : "")
    + `<div class="mlist">${list}</div></div>`;
  const input = root.querySelector("#in");
  if (input) {
    input.oninput = () => (ui.draft = input.value);
    root.querySelectorAll(".quick button").forEach((b) => (b.onclick = () => {
      input.value = (input.value ? input.value + " " : "") + b.textContent.replace(/^\+ /, "") + ".";
      ui.draft = input.value; input.focus();
    }));
    const save = () => { const text = input.value.trim(); if (!text) return input.focus(); ui.draft = ""; emit("memo_save", { text }); };
    root.querySelector("#save").onclick = save;
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) save(); };
  }
  root.querySelectorAll(".mrow").forEach((row) => {
    const id = row.dataset.id, m = d.items.find((x) => x.id === id);
    const where = row.querySelector(".where");
    if (where) where.onclick = () => emit("memo_jump", { memo_id: id });
    const ed = row.querySelector(".ed"), del = row.querySelector(".del");
    if (ed) ed.onclick = () => {
      const mt = row.querySelector(".mt");
      mt.innerHTML = `<input class="uline" value="${esc(m.text)}">`;
      const inp = mt.querySelector("input"); inp.focus(); inp.select();
      inp.onkeydown = (e) => {
        if (e.key === "Enter" && !e.isComposing) { const v = inp.value.trim(); if (v && v !== m.text) emit("memo_edit", { memo_id: id, text: v }); else memos(root, d, ui, emit); }
        if (e.key === "Escape") memos(root, d, ui, emit);
      };
    };
    if (del) del.onclick = () => {
      const act = row.querySelector(".mm.act");
      act.innerHTML = `<span>이 메모를 지울까요?</span><button class="del">지우기</button><button class="ed">취소</button>`;
      act.querySelector(".del").onclick = () => emit("memo_delete", { memo_id: id });
      act.querySelector(".ed").onclick = () => memos(root, d, ui, emit);
    };
  });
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
