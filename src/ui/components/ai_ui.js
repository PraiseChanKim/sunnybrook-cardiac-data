// 케이스 2단계 'AI 분할', '성능 검증' 탭: 화면을 그리고, 사용자가 누른 것을 Python으로 넘기기만 한다.
// 상태 바꾸기, 권한 확인, LLM 호출과 저장은 모두 Python(src/ui/components/ai_events.py, step2_ai.py)에서 한다.
let seq = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const OVERLAP = { high: "var(--link)", medium: "var(--brand)", low: "var(--deep)", none: "var(--muted)" };
const fmt = (n) => Math.round(n).toLocaleString("en-US");

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;
  // 같은 id를 두 번 처리하지 않도록 Python이 id를 기억한다
  const emit = (type, payload = {}) => setTriggerValue("event", { id: `${Date.now().toString(36)}-${++seq}`, type, payload });

  let root = host.querySelector(".au");
  if (!root) { root = document.createElement("div"); root.className = "au"; host.appendChild(root); }
  const view = { ai, val }[data.kind];
  if (view) view(root, data, emit);
  return () => {};
}

function shapes(list) {
  return (list || []).map((s) => `<polygon class="${esc(s.cls)}" points="${s.pts.map((p) => p[0] + "," + p[1]).join(" ")}"/>`).join("");
}

// ---------- LLM 참고 코멘트 (시안 renderLlm, llmPanel) ----------
function llm(p) {
  if (!p || p.mode === "none") return "";
  const head = `<div class="llm-head"><span class="work-title">LLM 참고 코멘트</span><span class="disc">${esc(p.disclaimer)}</span></div>`;
  if (p.mode === "guest") return head + `<div class="sub">${esc(p.text)}</div>`;
  const dash = '<i class="sub">—</i>';
  const val = p.columns === "val";
  const rows = p.rows.map((r) => val
    ? `<div class="lr lr2"><b>${esc(r.name)}</b><span class="num">${esc(r.num)}</span><span class="txt">${r.txt ? esc(r.txt) : dash}</span></div>`
    : `<div class="lr"><b>${esc(r.name)}</b>
        <span class="num">${esc(r.num)}${r.small.length ? `<small>${r.small.map(esc).join("<br>")}</small>` : ""}</span>
        <span style="color:${OVERLAP[r.overlap.level]}">${esc(r.overlap.label)}</span>
        <span class="txt">${r.txt ? esc(r.txt) : dash}</span></div>`).join("");
  const a = p.after;
  let after = "";
  if (a && a.kind === "note") after = `<div class="sub" style="margin-top:12px">${esc(a.text)}</div>`;
  else if (a && a.kind === "text") {
    after = `<div class="sum"><b>요약</b>${esc(a.summary)}</div>`
      + (a.poss.length ? `<div class="cp"><b>이 수치로 생각할 수 있는 것</b>${a.poss.map(([t, b]) => `<div>+ ${esc(t)}<small>근거: ${esc(b)}</small></div>`).join("")}</div>` : "")
      + (a.points.length ? `<div class="cp"><b>영상에서 확인해 볼 것</b>${a.points.map((t) => `<div>+ ${esc(t)}</div>`).join("")}</div>` : "")
      + `<div class="foot">한계: ${esc(a.limit)}</div>`;
  }
  const btn = p.button ? `<button class="text-btn" data-ask>${esc(p.button.label)}</button>` : (p.hint ? `<span class="sub">${esc(p.hint)}</span>` : "");
  const header = val
    ? `<div class="lr lr2 lr-h"><span>항목</span><span>앱이 계산한 수치</span><span>LLM 설명</span></div>`
    : `<div class="lr lr-h"><span>부위</span><span>앱이 계산한 수치</span><span>겹침</span><span>LLM 설명</span></div>`;
  return head + header + rows + after + `<div class="llm-foot"><span></span>${btn}</div>`;
}

function bindLlm(box, p, emit) {
  const ask = box.querySelector("[data-ask]");
  if (ask && p && p.ask) ask.onclick = () => emit(p.ask, {});
}

// ---------- AI 분할 (시안 renderAi) ----------
function ai(root, d, emit) {
  const c = d.loc;
  const chip = (nm) => `<button class="text-btn" data-ph="${nm}" ${c.phase === nm ? 'style="color:var(--text)"' : ""}>${nm}</button>`;
  const dice = c.dice == null ? "-" : c.dice.toFixed(2), iou = c.iou == null ? "-" : c.iou.toFixed(2);
  const caption = d.diff
    ? `<span style="color:rgb(54,211,107)">■</span> 일치 &nbsp; <span style="color:rgb(255,132,54)">■</span> AI만 &nbsp; <span style="color:rgb(73,150,255)">■</span> 전문가만`
    : `<span style="color:var(--link)">━</span> 전문가 윤곽 &nbsp; <span style="color:var(--pale)">┅</span> <span>${esc(d.methodName)}</span>`;
  const classes = (c.classes || []).length
    ? `<details class="raw"><summary>AI 클래스별 수치 (Dice는 전문가 내강 윤곽 기준)</summary>
        <div class="cls h"><span>AI 클래스</span><span>Dice</span><span>AI 면적</span></div>
        ${c.classes.map((r) => `<div class="cls"><span>${esc(r.name)}</span><span>${r.dice == null ? "-" : r.dice.toFixed(2)}</span><span>${esc(r.area)}</span></div>`).join("")}
        <div class="fine">${esc(c.classNote)}</div></details>` : "";
  root.innerHTML = `
    <div class="stage2">
      <div class="views"><div class="imgs"><figure class="fr"><div class="ib"><img alt="AI 분할" src="${esc(d.diff ? d.diffImage : d.image)}">${d.diff ? "" : `<svg class="ov" viewBox="0 0 100 100">${shapes(d.shapes)}</svg>`}</div>
        <figcaption>${caption}</figcaption></figure></div></div>
      <div class="loc" id="aiLoc">
        <div class="chks">${chip("ED")}${chip("ES")}<span class="sp"></span><button class="text-btn" data-d="-1">‹ 단면</button><button class="text-btn" data-d="1">단면 ›</button></div>
        <div class="mrow"><span>Dice</span><b>${dice}</b></div>
        <div class="mrow"><span>IoU</span><b>${iou}</b></div>
        <div class="mrow"><span>면적 (전문가 / 분할)</span><b>${esc(c.area)}</b></div>
        <div style="height:18px"></div>
        ${c.methods.map((m, i) => `<div class="method ${i === c.method ? "on" : ""}" data-m="${i}"><span>${esc(m.name)}</span><b>${m.dice == null ? "-" : m.dice.toFixed(2)}</b></div>`).join("")}
        <div class="note">AI 결과는 참고용입니다.</div>
        ${c.noExpert ? `<div class="note">이 프레임에는 전문가 윤곽이 없어 비교할 수 없습니다.</div>` : ""}
        <label class="chk" style="margin-top:6px"><input type="checkbox" id="diffChk" ${d.diff ? "checked" : ""}> 픽셀 일치 보기</label>
        ${classes}
      </div>
    </div>
    <div class="llm" id="llmBox">${llm(d.llm)}</div>`;
  root.querySelectorAll("[data-ph]").forEach((b) => (b.onclick = () => emit("ai_phase", { name: b.dataset.ph })));
  root.querySelectorAll("[data-d]").forEach((b) => (b.onclick = () => emit("ai_slice", { delta: +b.dataset.d })));
  root.querySelectorAll("[data-m]").forEach((b) => (b.onclick = () => emit("ai_method", { method: +b.dataset.m })));
  root.querySelector("#diffChk").onchange = (e) => emit("ai_diff", { on: e.target.checked });
  bindLlm(root.querySelector("#llmBox"), d.llm, emit);
}

// ---------- 성능 검증 (시안 renderVal, renderLlmVal) ----------
function csvText(csv) {
  const cell = (v) => { const s = String(v ?? ""); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return "﻿" + [csv.header, ...csv.rows].map((r) => r.map(cell).join(",")).join("\n") + "\n";
}

function val(root, d, emit) {
  const v = d.val;
  const top = v.top ? v.top.map((t) => `<div class="lv-n"><b>${esc(t.value)}</b>${esc(t.label)}</div>`).join("") : "";
  let heat = "";
  if (v.heat) {
    const h = v.heat;
    const alpha = (dv) => Math.max(0, (dv - 0.5) / 0.47 * 0.85 + 0.08).toFixed(2);
    heat = `<div class="work-title">단면 × 위상 Dice</div>
      <div class="heat" style="grid-template-columns:40px repeat(${h.n}, minmax(0, 1fr))">`
      + h.rows.map((r) => `<div class="lab">${esc(r.lab)}</div>` + r.cells.map((c) => c.dice == null
        ? `<div class="c none" title="단면 ${c.s}, ${esc(r.lab)}, 전문가 윤곽 없음"></div>`
        : `<div class="c ${c.cur ? "cur" : ""}" data-s="${c.s}" data-p="${c.p}" style="background:hsl(358 100% 68% / ${alpha(c.dice)})" title="단면 ${c.s}, ${esc(r.lab)}, Dice ${c.dice.toFixed(2)}">${c.dice.toFixed(2)}</div>`).join("")).join("")
      + `<div></div>` + Array.from({ length: h.n }, (_, i) => `<div class="lab">${i + 1}</div>`).join("") + `</div>`;
  }
  const regions = (v.regions || []).length
    ? `<span class="region">${v.regions.map((r) => `<button class="text-btn" data-region="${esc(r.key)}" ${r.on ? 'style="color:var(--text)"' : ""}>${esc(r.label)}</button>`).join("")}</span>` : "";
  const under = `<div class="under" style="max-width:none"><span class="sub">${esc(v.sum)}</span>${regions}<span class="sp"></span>`
    + (v.csv ? `<button class="text-btn" id="csvBtn">평가 수치 CSV 저장</button>` : "")
    + `<button class="text-btn" id="recalc">케이스 전체 다시 계산</button></div>`;
  const prev = v.previews && v.previews.length
    ? `<div class="work-title" style="margin-top:26px">Dice 낮은 영상, 높은 영상</div>
       <div class="prev-note">${esc(v.previewNote)}</div>
       <div class="prev">${v.previews.map((p) => `<figure data-s="${p.s}" data-p="${p.p}"><div class="ib"><img alt="" src="${esc(p.image)}"><svg class="ov" viewBox="0 0 100 100">${shapes(p.shapes)}</svg></div><figcaption>${esc(p.title)}</figcaption></figure>`).join("")}</div>` : "";
  const raw = v.table && v.table.rows.length
    ? `<details class="vraw"><summary>프레임별 수치 보기 (Dice 낮은 순)</summary>
        <table><thead><tr>${v.table.header.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
        <tbody>${v.table.rows.map((r) => `<tr>${r.map((x) => `<td>${esc(x)}</td>`).join("")}</tr>`).join("")}</tbody></table>
        ${v.errors && v.errors.length ? `<div class="fine">검증하지 못한 프레임 ${v.errors.length}장: ${v.errors.map((e) => esc(e.file + " (" + e.error + ")")).join(", ")}</div>` : ""}
        <div class="fine">${esc(v.note)}</div></details>` : (v.note ? `<div class="vraw"><div class="fine">${esc(v.note)}</div></div>` : "");
  root.innerHTML = `<div class="lv-top">${top}</div>${heat}${under}${prev}${raw}<div class="llm" id="llmBox">${llm(d.llm)}</div>`;
  root.querySelectorAll(".heat .c[data-s]").forEach((el) => (el.onclick = () => emit("ai_goto", { slice: +el.dataset.s, phase: +el.dataset.p })));
  root.querySelectorAll(".prev figure").forEach((el) => (el.onclick = () => emit("ai_goto", { slice: +el.dataset.s, phase: +el.dataset.p })));
  root.querySelectorAll("[data-region]").forEach((b) => (b.onclick = () => emit("val_region", { region: b.dataset.region })));
  root.querySelector("#recalc").onclick = () => emit("val_recalc", {});
  const csvBtn = root.querySelector("#csvBtn");
  if (csvBtn) csvBtn.onclick = () => {   // 영상 없이 수치만 담은 파일을 이 화면에서 바로 만든다
    const url = URL.createObjectURL(new Blob([csvText(v.csv)], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a"); a.href = url; a.download = v.csv.name; a.click(); URL.revokeObjectURL(url);
  };
  bindLlm(root.querySelector("#llmBox"), d.llm, emit);
}
