// 케이스 화면이 아닌 페이지(배정, 내 업무, 케이스 접수, 둘러보기, 사용자)의 화면 틀.
// 화면을 그리고, 사용자가 누른 것을 Python으로 넘기기만 한다. 상태 변경, 권한 확인, 저장은 모두
// Python(src/ui/components/pages_events.py)에서 한다. 탭, 체크, 고른 검토자는 화면 안에서만 바뀌고
// 동작 버튼을 눌렀을 때만 {id, type, payload} 이벤트를 보낸다.
const UI = new WeakMap();
let seq = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;
  let ui = UI.get(host);
  if (!ui) { ui = { tab: null, picked: new Set(), target: "", reason: "", role: "", armed: false, toastSeen: null, fixed: false }; UI.set(host, ui); }
  const emit = (type, payload = {}) => setTriggerValue("event", { id: `${Date.now().toString(36)}-${++seq}`, type, payload });

  let root = host.querySelector(".pg");
  if (!root) { root = document.createElement("div"); root.className = "pg"; host.appendChild(root); }
  trimGap(host);
  if (data.kind === "hero") hero(root, data, emit);
  else page(root, data, ui, emit);
  toast(root, data, ui);
  return () => {};
}

// Streamlit이 상단 바와 화면 사이에 두는 칸 간격(1rem)을 지워 시안처럼 바로 이어 붙인다.
// 실제로 벌어진 만큼만 지우므로, 다른 곳에서 이미 지웠다면 건드리지 않는다.
function trimGap(host) {
  const wrap = (host.host || host).closest('[class*="st-key-page_"]');
  const bar = document.querySelector('[class*="st-key-top_bar"]');
  if (!wrap || !bar) return;
  if (!wrap.dataset.trim) {
    wrap.dataset.trim = "1";
    wrap.style.marginTop = "-" + (parseFloat(getComputedStyle(wrap.parentElement).rowGap) || 0) + "px";
    const fix = () => {
      const ty = new DOMMatrix(getComputedStyle(wrap).transform).m42;  // 나타나는 효과(위로 올라오기)는 빼고 잰다
      const gap = wrap.getBoundingClientRect().top - ty - bar.getBoundingClientRect().bottom;
      if (Math.abs(gap) > 1) wrap.style.marginTop = (parseFloat(wrap.style.marginTop) - gap) + "px";
    };
    setTimeout(fix, 120);
    setTimeout(fix, 600);
  }
}

function toast(root, d, ui) {
  if (!d.toast || d.toast.id === ui.toastSeen) return;
  ui.toastSeen = d.toast.id;
  // 화면 안쪽 요소는 위쪽 칸의 효과 때문에 fixed 위치가 틀어질 수 있어, 문서 맨 위 단계에 붙인다
  const doc = (root.getRootNode().host || root).ownerDocument;
  let el = doc.getElementById("pages-ui-toast");
  if (!el) {
    el = doc.createElement("div");
    el.id = "pages-ui-toast";
    el.style.cssText = "position:fixed;left:50%;bottom:28px;transform:translate(-50%,12px);opacity:0;pointer-events:none;"
      + "background:rgb(45,43,39);color:rgb(237,235,232);font:14px/1.55 'Pretendard Variable',Pretendard,-apple-system,'Apple SD Gothic Neo',sans-serif;"
      + "padding:10px 18px;border-radius:10px;border:1px solid rgba(74,71,66,.75);transition:opacity 200ms ease,transform 200ms ease;z-index:9999;max-width:min(640px,90vw)";
    doc.body.appendChild(el);
  }
  el.textContent = d.toast.text;
  el.style.borderColor = d.toast.kind === "error" ? "hsl(358 58% 40%)" : "rgba(74,71,66,.75)";
  el.style.opacity = "1"; el.style.transform = "translate(-50%,0)";
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.style.opacity = "0"; el.style.transform = "translate(-50%,12px)"; }, 3200);
}

// 가운데 큰 제목 (+ 새 케이스 등록 여는 글자)
function hero(root, d, emit) {
  root.innerHTML = `<div class="hero ${d.open ? "open" : ""}"><h1>${esc(d.title)}</h1>`
    + (d.toggle ? `<div class="center-act"><button class="text-btn" id="tg">${esc(d.open ? d.toggle.close : d.toggle.open)}</button></div>` : "")
    + `</div>`;
  const tg = root.querySelector("#tg");
  if (tg) tg.onclick = () => emit("reg_toggle");
}

function page(root, d, ui, emit) {
  const tabs = d.tabs;
  if (!tabs.some((t) => t.key === ui.tab)) ui.tab = d.tab || tabs[0].key;
  // 서버 데이터가 바뀌면(동작을 마쳤을 때) 고른 것을 비운다
  if (ui.version !== d.version) { ui.version = d.version; ui.picked.clear(); ui.reason = ""; ui.armed = false; }
  const gallery = !!d.gallery;
  const hasCheck = !!d.check;

  root.innerHTML = `${d.title ? `<div class="hero"><h1>${esc(d.title)}</h1>${d.team ? '<div class="team" id="team"></div>' : ""}</div>` : ""}
    <div class="card plain ${d.flush || !d.team ? "flush" : ""}">
      <div class="card-head center"><div class="seg"><span class="ind"></span>${tabs.map((t) =>
        `<button data-tab="${esc(t.key)}" data-dot="${esc(t.dot || "none")}" class="${t.key === ui.tab ? "on" : ""}">${esc(t.label)}<span class="n">${t.count}</span></button>`).join("")}</div></div>
      ${gallery ? `<div class="gal" id="gal"></div>` : `<div class="table-area"><table><colgroup>${hasCheck ? '<col style="width:56px">' : ""}${d.cols.map((c) =>
        `<col style="width:${esc(c.w || "auto")}">`).join("")}</colgroup>
        <thead><tr>${hasCheck ? '<th><input type="checkbox" class="all"></th>' : ""}${d.cols.map((c) => `<th>${esc(c.label)}</th>`).join("")}</tr></thead>
        <tbody></tbody></table></div>
      <div class="action-bar"><span class="left"></span><span class="arrow"></span><button class="text-btn act" disabled></button></div>`}
    </div>`;

  const seg = root.querySelector(".seg");
  const ind = seg.querySelector(".ind");
  const place = (animate = true) => {
    const on = seg.querySelector("button.on");
    if (!on || !on.offsetWidth) return;
    if (!animate) ind.style.transition = "none";
    ind.style.width = (on.offsetWidth - 28) + "px";
    ind.style.transform = `translateX(${on.offsetLeft + 14}px)`;
    if (!animate) requestAnimationFrame(() => requestAnimationFrame(() => (ind.style.transition = "")));
  };
  const pick = (key) => {
    ui.tab = key; ui.picked.clear(); ui.armed = false;
    seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x.dataset.tab === key));
    place();
    draw(true);
  };
  seg.querySelectorAll("button").forEach((b) => (b.onclick = () => { if (!b.classList.contains("on")) pick(b.dataset.tab); }));

  if (d.team) drawTeam(root, d, ui, (...a) => draw(...a));
  const draw = gallery ? galleryDraw(root, d, ui, emit) : tableDraw(root, d, ui, emit, hasCheck);
  draw();
  // 자리가 잡힌 뒤 밑줄과 표 높이를 맞춘다 (숨은 화면에서는 폭이 0이다)
  const settle = () => {
    place(false);
    if (gallery) return;
    const area = root.querySelector(".table-area");
    if (ui.fixed && ui.fixedFor === d.fixKey) { area.style.minHeight = ui.fixed + "px"; return; }
    if (!area.offsetHeight) return;
    // 가장 긴 탭 높이로 표 영역 고정 (탭을 바꿔도 아래 줄이 움직이지 않게)
    const keep = ui.tab; let max = 0;
    tabs.forEach((t) => { ui.tab = t.key; draw(); max = Math.max(max, area.offsetHeight); });
    ui.tab = keep; draw();
    area.style.minHeight = max + "px"; ui.fixed = max; ui.fixedFor = d.fixKey;
  };
  requestAnimationFrame(() => requestAnimationFrame(settle));
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => place(false));
}

// 검토 담당자 막대: 검토 중, 재검토 요청, 검토 완료 칸 (숫자는 칸 가운데 아래에 옅게)
function drawTeam(root, d, ui, onChange) {
  const box = root.querySelector("#team");
  if (!d.team.length) { box.innerHTML = `<span style="font-size:14px;color:var(--muted)">${esc(d.teamEmpty || "")}</span>`; return; }
  const scale = Math.max(...d.team.map((r) => r.counts.reduce((a, b) => a + b, 0)), 1);
  const colors = ["var(--btn)", "var(--deep)", "var(--link)"], labels = ["검토 중", "재검토 요청", "검토 완료"];
  box.innerHTML = d.team.map((r) => {
    let at = 0; const segs = [], nums = [];
    r.counts.forEach((c, i) => {
      if (!c) return;
      const w = c / scale * 100;
      segs.push(`<i style="width:${w}%;background:${colors[i]}" title="${labels[i]} ${c}건"></i>`);
      nums.push(`<span style="left:${at + w / 2}%" title="${labels[i]}">${c}</span>`);
      at += w;
    });
    return `<div class="rv ${r.uid === ui.target ? "pick" : ""}" data-n="${esc(r.uid)}"><b class="name">${esc(r.name)}</b><div class="bar">${segs.join("")}</div><div class="nums">${nums.join("")}</div></div>`;
  }).join("");
  if (!d.team.some((r) => r.uid === ui.target)) ui.target = "";
  box.classList.toggle("focus", !!ui.target);
  box.querySelectorAll(".rv").forEach((el) => (el.onclick = () => {
    ui.target = ui.target === el.dataset.n ? "" : el.dataset.n;
    box.classList.toggle("focus", !!ui.target);
    box.querySelectorAll(".rv").forEach((x) => x.classList.toggle("pick", x.dataset.n === ui.target));
    onChange(false, true);
  }));
}

function cellHtml(c) {
  if (c.st) return `<span class="badge b-${esc(c.st)}">${esc(c.t)}</span>`;
  return esc(c.t);
}

function tableDraw(root, d, ui, emit, hasCheck) {
  const body = root.querySelector("tbody");
  const area = root.querySelector(".table-area");
  const all = root.querySelector(".all");
  const left = root.querySelector(".action-bar .left");
  const mid = root.querySelector(".action-bar .arrow");
  const btn = root.querySelector(".action-bar .act");
  const rowsOf = () => d.rows[ui.tab] || [];

  const refreshAction = () => {
    const a = d.actions[ui.tab];
    const rows = rowsOf();
    const ready = !!a && ui.picked.size > 0
      && (!a.needTarget || !!ui.target)
      && (!a.needRole || !!ui.role)
      && (!a.needReason || ui.reason.trim().length > 0);
    btn.disabled = !ready;
    btn.classList.toggle("armed", ui.armed);
    btn.textContent = a ? (ui.armed && a.confirmRole === ui.role ? a.confirmText : a.verb) : (d.hint || "");
    // 주요 글자 줄에서 자리는 늘 남겨 글자가 옮겨 다니지 않게 한다
    const sel = left.querySelector("select");
    if (sel && a && a.lead === "select") { sel.value = a.needTarget ? ui.target : ui.role; }
    if (all) {
      all.disabled = !(a && a.pick);
      const ok = rows.filter((r) => r.pick !== false);
      all.checked = !!(a && a.pick) && ok.length > 0 && ok.every((r) => ui.picked.has(r.id));
    }
  };

  const drawAction = () => {
    const a = d.actions[ui.tab];
    left.className = "left"; left.innerHTML = ""; mid.textContent = ""; left.style.justifySelf = "end";
    mid.classList.remove("hidden-keep");
    if (a) {
      if (a.lead === "select") {
        const opts = a.needTarget ? [["", "검토 담당자"], ...(d.team || []).map((r) => [r.uid, r.name])] : a.options.map((o) => [o.value, o.label]);
        left.innerHTML = `<select class="text-select">${opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`;
        const sel = left.querySelector("select");
        if (!a.needTarget && !ui.role) ui.role = a.options[0].value;
        sel.value = a.needTarget ? ui.target : ui.role;
        sel.onchange = () => {
          if (a.needTarget) {
            ui.target = sel.value;
            root.querySelectorAll("#team .rv").forEach((x) => x.classList.toggle("pick", x.dataset.n === ui.target));
            const tm = root.querySelector("#team"); if (tm) tm.classList.toggle("focus", !!ui.target);
            applyFocus();
          } else { ui.role = sel.value; ui.armed = false; }
          refreshAction();
        };
      } else if (a.lead === "text") {
        left.innerHTML = `<span class="lead-text">${esc(a.leadText)}</span>`;
      } else if (a.lead === "input") {
        left.innerHTML = `<input class="lead-in" placeholder="${esc(a.placeholder)}" value="${esc(ui.reason)}">`;
        left.querySelector("input").oninput = (e) => { ui.reason = e.target.value; refreshAction(); };
      }
      mid.textContent = a.joiner || "";
    } else {
      left.classList.add("hidden-keep"); mid.classList.add("hidden-keep");
    }
    if (a && !a.lead) { left.classList.add("hidden-keep"); }
  };

  const applyFocus = () => {
    body.classList.toggle("focus", !!ui.target);
    body.querySelectorAll("tr.row").forEach((tr) => {
      tr.classList.toggle("mine", !!ui.target && tr.dataset.who === ui.target);
      tr.classList.toggle("other", !!ui.target && !!tr.dataset.who && tr.dataset.who !== ui.target);
    });
  };

  const draw = (animate = false, focusOnly = false) => {
    if (focusOnly) { applyFocus(); refreshAction(); const sel = left.querySelector("select"); if (sel && d.actions[ui.tab] && d.actions[ui.tab].needTarget) sel.value = ui.target; return; }
    const rows = rowsOf();
    const a = d.actions[ui.tab];
    const canPick = !!(a && a.pick);
    body.classList.toggle("enter", animate);
    if (animate) { void body.offsetWidth; setTimeout(() => body.classList.remove("enter"), 600); }
    body.innerHTML = rows.map((r, i) => {
      const det = r.detail;
      const detail = det ? `<div class="reason-line"><b>${esc(det.label)}</b>${esc(det.text)}${det.button ? `<span style="margin-left:12px"><button class="text-btn" style="font-size:13px" data-supp="${esc(r.id)}">${esc(det.button)}</button></span>` : ""}</div>` : "";
      return `<tr class="row ${ui.picked.has(r.id) ? "sel" : ""} ${det ? "has-detail" : ""}" data-id="${esc(r.id)}" data-who="${esc(r.who || "")}" style="--i:${i}">
        ${hasCheck ? `<td><input type="checkbox" ${ui.picked.has(r.id) ? "checked" : ""} ${canPick && r.pick !== false ? "" : "disabled"}></td>` : ""}
        ${r.cells.map((c, k) => `<td class="${esc(d.cols[k].cls || "")} ${esc(c.c || "")}">${cellHtml(c)}</td>`).join("")}</tr>`
        + (det ? `<tr class="detail ${ui.picked.has(r.id) ? "sel" : ""}" style="--i:${i}">${hasCheck ? "<td></td>" : ""}<td colspan="${d.cols.length}">${detail}</td></tr>` : "");
    }).join("") || `<tr><td class="empty" colspan="${d.cols.length + (hasCheck ? 1 : 0)}">${esc(d.empty || "이 상태의 케이스가 없습니다.")}</td></tr>`;
    body.querySelectorAll("tr.row").forEach((tr) => (tr.onclick = (e) => {
      const id = tr.dataset.id, row = rows.find((r) => r.id === id);
      if (e.target.closest("[data-supp]")) { e.stopPropagation(); emit("open_case", { case_id: id, step: 3 }); return; }
      if (canPick && row.pick !== false) { ui.picked.has(id) ? ui.picked.delete(id) : ui.picked.add(id); ui.armed = false; draw(); }
      else if (d.open) emit("open_case", { case_id: id, step: 2 });
    }));
    drawAction();
    applyFocus();
    refreshAction();
  };
  btn.onclick = () => {
    const a = d.actions[ui.tab];
    if (!a || btn.disabled) return;
    if (a.confirmRole && ui.role === a.confirmRole && !ui.armed) { ui.armed = true; refreshAction(); return; }
    emit("act", { action: a.event, ids: [...ui.picked], target: ui.target, reason: ui.reason, role: ui.role, confirm: ui.armed });
  };
  if (all) all.onclick = (e) => {
    rowsOf().forEach((r) => { if (r.pick === false) return; e.target.checked ? ui.picked.add(r.id) : ui.picked.delete(r.id); });
    draw();
  };
  return draw;
}

function galleryDraw(root, d, ui, emit) {
  const gal = root.querySelector("#gal");
  return (animate = false) => {
    const key = ui.tab;
    gal.innerHTML = d.cards.map((c) => `<div class="gc ${key !== "all" && c.group !== key ? "hide" : ""}" data-id="${esc(c.id)}">
      <div class="ph">${c.thumb ? `<img src="data:image/png;base64,${c.thumb}" alt="${esc(c.id)}">` : ""}</div>
      <div class="t"><b>${esc(c.id)}</b><span>${esc(c.ef)}</span></div><div class="m">${esc(c.meta)}</div></div>`).join("");
    gal.classList.remove("enter");
    if (animate) { void gal.offsetWidth; gal.classList.add("enter"); }
    gal.querySelectorAll(".gc").forEach((c) => (c.onclick = () => emit("open_case", { case_id: c.dataset.id, step: 2 })));
  };
}
