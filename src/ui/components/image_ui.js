// 2단계 영상 탭과 좌심실 기능 탭 (시안 personal/han/design/ia-redesign.html의 renderImg, renderLoc, renderLv).
// 영상 재생, 확대와 이동, 밝기 조절의 표시, ROI 상자 끌기는 브라우저에서 바로 처리하고,
// 값이 바뀌어야 하는 것은 Python(src/ui/components/image_events.py)으로 이벤트를 보낸다.
const UI = new WeakMap();   // 이 컴포넌트에서만 쓰는 화면 상태 (재생, 확대, 지금 위상 ...)
let seq = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v, f = 1) => Number(v).toLocaleString("en-US", { minimumFractionDigits: f, maximumFractionDigits: f });
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;
  let ui = UI.get(host);
  if (!ui) { ui = { host, built: null, hot: false, zoom: { s: 1, fx: 0, fy: 0 }, ph: null, playing: null, open: false }; UI.set(host, ui); }
  ui.emit = (type, payload = {}) => setTriggerValue("event", { id: `${Date.now().toString(36)}-${++seq}`, type, payload });

  let root = host.querySelector(".iu");
  if (!root) { root = document.createElement("div"); root.className = "iu"; host.appendChild(root); ui.built = null; }
  if (data.kind === "lv") { lv(root, data, ui); ui.built = "lv"; } else { stage(root, data, ui); }
  return () => {};
}

// ───────────────────────── 영상 탭 ─────────────────────────
const SKELETON = `<div class="ana pane-in"><div class="stage2"><div class="views">
  <div class="imgs">
    <figure class="fr" id="frA"><div class="ib" id="ibA"><div class="layer"><canvas id="cvA"></canvas><svg class="ov" id="ovA" viewBox="0 0 100 100" preserveAspectRatio="none"></svg><div class="roi" id="roiA" hidden><i class="h nw" data-h="nw"></i><i class="h ne" data-h="ne"></i><i class="h sw" data-h="sw"></i><i class="h se" data-h="se"></i></div></div></div><figcaption id="capA" hidden></figcaption></figure>
    <figure class="fr" id="frB" hidden><div class="ib" id="ibB"><div class="layer"><canvas id="cvB"></canvas><svg class="ov" id="ovB" viewBox="0 0 100 100" preserveAspectRatio="none"></svg><div class="roi" id="roiB" hidden><i class="h nw" data-h="nw"></i><i class="h ne" data-h="ne"></i><i class="h sw" data-h="sw"></i><i class="h se" data-h="se"></i></div></div></div><figcaption id="capB"></figcaption></figure>
  </div>
  <div class="pctl"><button class="play" id="play">▶</button><div class="track" id="track"><div class="fill" id="fill"></div></div><span class="ph" id="ph"></span></div>
  <div class="under"><span class="sub">Space 재생, ←/→ 위상, ↑/↓ 단면</span><span class="sp"></span><button class="text-btn" id="zoomReset" hidden>확대 초기화</button><button class="text-btn" id="pngBtn">PNG 저장</button><button class="text-btn" id="dcmBtn">DICOM 정보 ▾</button></div>
  <div class="dcm" id="dcm"></div>
</div><div class="loc" id="loc"></div></div></div>`;

function stage(root, d, ui) {
  if (ui.built !== "stage") {
    root.innerHTML = SKELETON; ui.built = "stage"; ui.sig = null; ui.procSig = null;
    bindStage(root, ui);
  }
  ui.d = d;
  ui.win = ui.winDrag || { level: d.view.level, width: d.view.width };
  if (d.sig !== ui.sig) { ui.sig = d.sig; ui.orig = (d.frames || []).map(loadImg(ui)); }
  const procSig = d.processed ? d.procSig : null;
  if (procSig !== ui.procSig) { ui.procSig = procSig; ui.proc = d.processed ? (d.proc || []).map(loadImg(ui)) : null; }
  if (!ui.playing) ui.ph = d.phase;
  ui.roi = ui.roiDrag || { ...d.roi };
  const n = (d.frames || []).length;
  ui.ph = clamp(ui.ph || 1, 1, n || 1);
  renderAll(root, ui);
}

const loadImg = (ui) => (src) => { const im = new Image(); im.onload = () => ui.d && ui.built === "stage" && paintAll(ui); im.src = src; return im; };

function paint(cv, im, win) {
  if (!im || !im.complete || !im.naturalWidth) return;
  cv.width = im.naturalWidth; cv.height = im.naturalHeight;
  const g = cv.getContext("2d", { willReadFrequently: true });
  g.drawImage(im, 0, 0);
  if (Math.abs(win.level - 127.5) < 1e-6 && win.width === 255) return;
  const data = g.getImageData(0, 0, cv.width, cv.height), px = data.data, lut = new Uint8ClampedArray(256), low = win.level - win.width / 2;
  for (let i = 0; i < 256; i++) lut[i] = Math.round((i - low) / win.width * 255);
  for (let p = 0; p < px.length; p += 4) { const v = lut[px[p]]; px[p] = px[p + 1] = px[p + 2] = v; }
  g.putImageData(data, 0, 0);
}

function procText(d) {
  if (!d.processed) return "원본";
  const p = Object.fromEntries((d.params || []).map((x) => [x.key, x.value]));
  const f1 = (v) => Number(v).toFixed(1);
  if (d.algo === "CLAHE") return `CLAHE (clip ${f1(p.clip_limit)}, tile ${p.tile_size})`;
  if (d.algo === "Gaussian Blur") return `Gaussian Blur (σ ${f1(p.sigma)}, kernel ${p.kernel_size})`;
  return `Canny (${p.low} / ${p.high})`;
}

const pair = (d) => d.processed && d.view.cmp;
const phLabel = (d, ph) => `위상 ${ph} / ${d.frames.length}${ph === d.ed ? " (ED)" : ph === d.es ? " (ES)" : ""}`;

function paintAll(ui) {
  const d = ui.d, root = ui.host.querySelector(".iu");
  if (!d || !root || ui.built !== "stage") return;
  const ph = ui.ph, two = pair(d);
  const main = !d.processed ? ui.orig : two ? ui.orig : ui.proc;
  paint(root.querySelector("#cvA"), main && main[ph - 1], ui.win);
  if (two && ui.proc) paint(root.querySelector("#cvB"), ui.proc[ph - 1], ui.win);
}

function polys(list, cls) {
  return (list || []).map((pts) => `<polygon class="${cls}" points="${pts.map((p) => p[0].toFixed(2) + "," + p[1].toFixed(2)).join(" ")}"/>`).join("");
}

function placeRoi(root, ui) {
  const d = ui.d, r = ui.roi, W = d.imgW, H = d.imgH, two = pair(d);
  const boxOn = d.view.roi && (d.roiMode || "box") === "box";   // 윤곽 안쪽을 고른 동안에는 점선 상자를 숨긴다
  [["roiA", !(boxOn && !two)], ["roiB", !(boxOn && two)]].forEach(([id, hid]) => {
    const el = root.querySelector("#" + id);
    el.hidden = hid;
    el.style.left = r.x / W * 100 + "%"; el.style.top = r.y / H * 100 + "%";
    el.style.width = r.w / W * 100 + "%"; el.style.height = r.h / H * 100 + "%";
  });
}

function applyZoom(root, ui) {
  const z = ui.zoom;
  root.querySelectorAll(".ib").forEach((ib) => {
    ib.querySelector(".layer").style.transform = z.s === 1 ? "" : `translate(${z.fx * 100}%, ${z.fy * 100}%) scale(${z.s})`;
    ib.classList.toggle("zoomed", z.s > 1);
  });
  root.querySelector("#zoomReset").hidden = z.s <= 1;
}

function renderAll(root, ui) {
  const d = ui.d, ph = ui.ph, two = pair(d);
  root.querySelector("#frB").hidden = !two;
  const capA = root.querySelector("#capA");
  capA.hidden = !d.processed; capA.textContent = two ? "원본" : procText(d);
  root.querySelector("#capB").textContent = procText(d);
  paintAll(ui);
  // 윤곽선: 전문가 윤곽은 있는 위상에만, AI 윤곽은 계산된 위상에만
  const exp = d.view.exp && d.exp ? d.exp[ph - 1] : null, ai = d.view.ai && d.ai ? d.ai[ph - 1] : null;
  const svg = polys(exp, "exp") + polys(ai, "ai");
  root.querySelector("#ovA").innerHTML = svg; root.querySelector("#ovB").innerHTML = svg;
  placeRoi(root, ui);
  applyZoom(root, ui);
  // 재생 줄
  const n = d.frames.length;
  root.querySelector("#fill").style.width = (n > 1 ? (ph - 1) / (n - 1) * 100 : 0) + "%";
  root.querySelector("#ph").textContent = phLabel(d, ph);
  root.querySelector("#play").textContent = ui.playing ? "❚❚" : "▶";
  const track = root.querySelector("#track");
  track.querySelectorAll(".mk").forEach((m) => m.remove());
  [["ED", d.ed], ["ES", d.es]].forEach(([nm, p]) => { if (p) track.insertAdjacentHTML("beforeend", `<span class="mk" style="left:${n > 1 ? (p - 1) / (n - 1) * 100 : 0}%">${nm}</span>`); });
  root.querySelector("#dcm").innerHTML = (d.dcm || []).map(([k, v]) => `<div><span>${esc(k)}</span>${esc(v)}</div>`).join("") + `<div class="note">환자를 알아볼 수 있는 태그는 보여 주지 않습니다.</div>`;
  root.querySelector("#dcm").classList.toggle("open", ui.open);
  root.querySelector("#dcmBtn").textContent = ui.open ? "DICOM 정보 ▴" : "DICOM 정보 ▾";
  renderLoc(root, ui);
}

// 위상만 바뀔 때는 오른쪽 옵션을 다시 그리지 않고 필요한 곳만 고친다
function setPhase(root, ui, ph) {
  ui.ph = ph;
  const d = ui.d, n = d.frames.length;
  paintAll(ui);
  const exp = d.view.exp && d.exp ? d.exp[ph - 1] : null, ai = d.view.ai && d.ai ? d.ai[ph - 1] : null;
  const svg = polys(exp, "exp") + polys(ai, "ai");
  root.querySelector("#ovA").innerHTML = svg; root.querySelector("#ovB").innerHTML = svg;
  root.querySelector("#fill").style.width = (n > 1 ? (ph - 1) / (n - 1) * 100 : 0) + "%";
  root.querySelector("#ph").textContent = phLabel(d, ph);
  const lb = root.querySelector("#locPhB"); if (lb) lb.textContent = phLabel(d, ph);
  const ls = root.querySelector("#locPh"); if (ls && +ls.value !== ph) ls.value = ph;
}

function renderLoc(root, ui) {
  const d = ui.d, ph = ui.ph, v = d.view, total = d.sliceCount;
  const i = d.slices.indexOf(d.slice), prev = d.slices[i - 1], next = d.slices[i + 1];
  const bars = (d.roiStats && d.roiStats.hist) || [];
  const html = (d.flash ? `<div class="flash">${esc(d.flash)}</div>` : "") + `
    <div class="loc-cols"><div class="loc-col">
    <div class="sec">위치</div>
    <div class="row"><span>단면</span><span><button data-d="${prev ?? ""}" ${prev === undefined ? "disabled" : ""}>‹</button><b>${d.slice} / ${total}</b><button data-d="${next ?? ""}" ${next === undefined ? "disabled" : ""}>›</button></span></div>
    <div class="opt"><label>위상<b id="locPhB">${phLabel(d, ph)}</b></label><input type="range" min="1" max="${d.frames.length}" value="${ph}" id="locPh"></div>
    <div class="sec">표시</div>
    <div class="chks"><label class="chk"><input type="checkbox" data-k="exp" ${v.exp ? "checked" : ""}> 전문가 윤곽</label><label class="chk"><input type="checkbox" data-k="ai" ${v.ai ? "checked" : ""}> AI 윤곽</label></div>
    <div class="opt"><label>밝기 (level)<b>${Math.round(ui.win.level)}</b></label><input type="range" min="0" max="255" step="1" value="${Math.round(ui.win.level)}" data-t="level"></div>
    <div class="opt"><label>대비 (width)<b>${Math.round(ui.win.width)}</b></label><input type="range" min="20" max="255" step="1" value="${Math.round(ui.win.width)}" data-t="width"></div>
    <button class="text-btn" id="autoWin">자동 맞춤</button>
    </div><div class="loc-col">
    <div class="sec">영상처리</div>
    <div class="opt" style="border:0"><div class="algos">${d.algos.map((a) => `<button class="${a.key === d.algo ? "on" : ""}" data-a="${esc(a.key)}">${esc(a.label)}</button>`).join("")}</div></div>
    ${d.processed ? (d.params || []).map((p) => `<div class="opt"><label>${esc(p.label)}<b>${p.value}</b></label><input type="range" min="${p.min}" max="${p.max}" step="${p.step}" value="${p.value}" data-p="${esc(p.key)}"></div>`).join("")
      + `<label class="chk"><input type="checkbox" data-k="cmp" ${v.cmp ? "checked" : ""}> 원본 / 결과 나란히</label>` : ""}
    <div class="sec">ROI</div>
    <label class="chk"><input type="checkbox" data-k="roi" ${v.roi ? "checked" : ""}> 영역 고르기</label>
    ${v.roi && (d.roiModes || []).length ? `<div class="opt" style="border:0;padding-top:2px"><div class="algos">${d.roiModes.map((m) => `<button class="${m.key === d.roiMode ? "on" : ""}" data-m="${esc(m.key)}">${esc(m.label)}</button>`).join("")}</div></div>` : ""}
    ${v.roi && d.roiStats ? `<div class="roi-stats">평균 <b>${esc(d.roiStats.mean)}</b>, 표준편차 <b>${esc(d.roiStats.std)}</b>, 면적 <b>${esc(d.roiStats.area)}</b></div>
      <div class="roi-box">${esc(d.roiStats.box)}</div>
      <div class="hist-bars">${bars.map((h) => `<i style="height:${h}px"></i>`).join("")}</div>` : ""}
    </div></div>`;
  const box = root.querySelector("#loc");
  box.innerHTML = html;
  const emit = ui.emit;
  box.querySelectorAll("[data-d]").forEach((b) => (b.onclick = () => b.dataset.d !== "" && emit("slice", { slice: +b.dataset.d })));
  box.querySelectorAll("[data-m]").forEach((b) => (b.onclick = () => b.dataset.m !== d.roiMode && emit("roi_mode", { mode: b.dataset.m })));
  box.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => b.dataset.a !== d.algo && emit("algo", { algo: b.dataset.a })));
  const ls = box.querySelector("#locPh");
  ls.oninput = (e) => setPhase(root, ui, +e.target.value);
  ls.onchange = () => emit("phase", { phase: ui.ph });
  box.querySelectorAll("[data-t]").forEach((r) => {
    r.oninput = (e) => { const t = r.dataset.t; ui.winDrag = { ...ui.win, [t]: +e.target.value }; ui.win = ui.winDrag; r.previousElementSibling.querySelector("b").textContent = e.target.value; paintAll(ui); };
    r.onchange = () => { const w = ui.winDrag || ui.win; ui.winDrag = null; emit("window", { level: w.level, width: w.width }); };
  });
  box.querySelector("#autoWin").onclick = () => emit("auto_window");
  box.querySelectorAll("[data-p]").forEach((r) => {
    r.oninput = (e) => { r.previousElementSibling.querySelector("b").textContent = e.target.value; };
    r.onchange = (e) => emit("param", { key: r.dataset.p, value: +e.target.value });
  });
  box.querySelectorAll("[data-k]").forEach((c) => (c.onchange = (e) => emit("toggle", { key: c.dataset.k, value: e.target.checked })));
}

function bindStage(root, ui) {
  const emit = (...a) => ui.emit(...a);
  root.addEventListener("mouseenter", () => (ui.hot = true));
  root.addEventListener("mouseleave", () => (ui.hot = false));
  root.querySelector("#play").onclick = () => togglePlay(root, ui);
  root.querySelector("#track").onclick = (e) => {
    const d = ui.d, r = e.currentTarget.getBoundingClientRect(), n = d.frames.length;
    stopPlay(root, ui, false);
    setPhase(root, ui, clamp(Math.round((e.clientX - r.left) / r.width * (n - 1)) + 1, 1, n));
    emit("phase", { phase: ui.ph });
  };
  root.querySelector("#dcmBtn").onclick = () => { ui.open = !ui.open; root.querySelector("#dcm").classList.toggle("open", ui.open); root.querySelector("#dcmBtn").textContent = ui.open ? "DICOM 정보 ▴" : "DICOM 정보 ▾"; };
  root.querySelector("#pngBtn").onclick = () => savePng(root, ui);
  root.querySelector("#zoomReset").onclick = () => { ui.zoom = { s: 1, fx: 0, fy: 0 }; applyZoom(root, ui); };

  // 확대(휠), 이동(끌기), 초기화(두 번 누르기). 원본과 결과는 같이 움직인다
  root.querySelectorAll(".ib").forEach((ib) => {
    ib.title = "Ctrl(Mac은 ⌘) + 휠: 확대와 축소, 끌기: 이동, 두 번 누르기: 처음 크기";
    ib.addEventListener("wheel", (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;   // 그냥 휠은 페이지를 내리는 데 쓴다
      e.preventDefault();
      const r = ib.getBoundingClientRect(), mx = (e.clientX - r.left) / r.width, my = (e.clientY - r.top) / r.height, z = ui.zoom;
      const s = clamp(z.s * (e.deltaY < 0 ? 1.2 : 1 / 1.2), 1, 8);
      ui.zoom = s === 1 ? { s: 1, fx: 0, fy: 0 } : { s, fx: clamp(mx - (mx - z.fx) * (s / z.s), 1 - s, 0), fy: clamp(my - (my - z.fy) * (s / z.s), 1 - s, 0) };
      applyZoom(root, ui);
    }, { passive: false });
    ib.addEventListener("dblclick", (e) => { if (e.target.closest(".roi")) return; ui.zoom = { s: 1, fx: 0, fy: 0 }; applyZoom(root, ui); });
    ib.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".roi") || ui.zoom.s <= 1) return;
      const r = ib.getBoundingClientRect(), z0 = { ...ui.zoom }, sx = e.clientX, sy = e.clientY;
      ib.setPointerCapture(e.pointerId); ib.classList.add("panning");
      const move = (ev) => { const s = z0.s; ui.zoom = { s, fx: clamp(z0.fx + (ev.clientX - sx) / r.width, 1 - s, 0), fy: clamp(z0.fy + (ev.clientY - sy) / r.height, 1 - s, 0) }; applyZoom(root, ui); };
      const up = () => { ib.classList.remove("panning"); ib.removeEventListener("pointermove", move); ib.removeEventListener("pointerup", up); ib.removeEventListener("pointercancel", up); };
      ib.addEventListener("pointermove", move); ib.addEventListener("pointerup", up); ib.addEventListener("pointercancel", up);
    });
  });

  // ROI 점선 상자: 끌면 움직이고, 모서리를 끌면 크기가 바뀐다. 손을 떼면 Python에 좌표를 보낸다
  root.querySelectorAll(".roi").forEach((el) => {
    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      const d = ui.d, layer = el.parentElement, rect = layer.getBoundingClientRect(), handle = e.target.dataset.h || "";
      const r0 = { ...ui.roi }, W = d.imgW, H = d.imgH, kx = W / rect.width, ky = H / rect.height, sx = e.clientX, sy = e.clientY, MIN = 4;
      el.setPointerCapture(e.pointerId); el.classList.add("drag");
      const move = (ev) => {
        const dx = (ev.clientX - sx) * kx, dy = (ev.clientY - sy) * ky;
        let { x, y, w, h } = r0;
        if (!handle) { x = clamp(r0.x + dx, 0, W - w); y = clamp(r0.y + dy, 0, H - h); }
        else {
          if (handle.includes("w")) { x = clamp(r0.x + dx, 0, r0.x + r0.w - MIN); w = r0.x + r0.w - x; }
          if (handle.includes("e")) w = clamp(r0.w + dx, MIN, W - r0.x);
          if (handle.includes("n")) { y = clamp(r0.y + dy, 0, r0.y + r0.h - MIN); h = r0.y + r0.h - y; }
          if (handle.includes("s")) h = clamp(r0.h + dy, MIN, H - r0.y);
        }
        ui.roiDrag = ui.roi = { x, y, w, h }; placeRoi(root, ui);
      };
      const up = () => {
        el.classList.remove("drag");
        el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up);
        const r = ui.roi; ui.roiDrag = null;
        emit("roi", { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) });
      };
      el.addEventListener("pointermove", move); el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
    });
  });

  // 키보드: 영상 위에 마우스가 있을 때만 받는다 (메모 입력 중에는 건드리지 않음)
  if (!ui.keyBound) {
    ui.keyBound = true;
    ui.onKey = (e) => {
      if (!ui.host.isConnected) { window.removeEventListener("keydown", ui.onKey); ui.keyBound = false; stopPlay(null, ui, false); return; }
      const t = e.target, tag = t && t.tagName;
      if (!ui.hot || ui.built !== "stage" || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable) || e.metaKey || e.ctrlKey || e.altKey) return;
      const r = ui.host.querySelector(".iu"), d = ui.d, n = d.frames.length;
      if (e.key === " ") { e.preventDefault(); togglePlay(r, ui); }
      else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault(); stopPlay(r, ui, false);
        setPhase(r, ui, ((ui.ph - 1 + (e.key === "ArrowRight" ? 1 : -1) + n) % n) + 1);
        clearTimeout(ui.phT); ui.phT = setTimeout(() => ui.emit("phase", { phase: ui.ph }), 250);
      } else if (e.key === "+" || e.key === "=" || e.key === "-" || e.key === "0") {
        e.preventDefault();
        const z = ui.zoom, s = e.key === "0" ? 1 : clamp(z.s * (e.key === "-" ? 1 / 1.25 : 1.25), 1, 8);
        ui.zoom = s === 1 ? { s: 1, fx: 0, fy: 0 } : { s, fx: clamp(0.5 - (0.5 - z.fx) * (s / z.s), 1 - s, 0), fy: clamp(0.5 - (0.5 - z.fy) * (s / z.s), 1 - s, 0) };
        applyZoom(r, ui);
      } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        const i = d.slices.indexOf(d.slice), to = d.slices[i + (e.key === "ArrowDown" ? 1 : -1)];
        e.preventDefault(); if (to !== undefined) ui.emit("slice", { slice: to });
      }
    };
    window.addEventListener("keydown", ui.onKey);
  }
}

function togglePlay(root, ui) { ui.playing ? stopPlay(root, ui, true) : startPlay(root, ui); }

function startPlay(root, ui) {
  const n = ui.d.frames.length;
  if (n < 2) return;
  root.querySelector("#play").textContent = "❚❚";
  ui.playing = setInterval(() => {
    const r = ui.host.querySelector(".iu");
    if (!ui.host.isConnected || !r || ui.built !== "stage") return stopPlay(null, ui, false);
    setPhase(r, ui, ui.ph % n + 1);
  }, 140);
}

function stopPlay(root, ui, send) {
  if (!ui.playing) return;
  clearInterval(ui.playing); ui.playing = null;
  const r = root || ui.host.querySelector(".iu");
  if (r && ui.built === "stage") r.querySelector("#play").textContent = "▶";
  if (send && ui.d && ui.ph !== ui.d.phase) ui.emit("phase", { phase: ui.ph });
}

// 지금 보이는 영상(밝기 조절과 윤곽선 포함)을 PNG로 내려받는다
function savePng(root, ui) {
  const d = ui.d, src = root.querySelector("#cvA"), out = document.createElement("canvas");
  out.width = src.width; out.height = src.height;
  const g = out.getContext("2d");
  g.drawImage(src, 0, 0);
  const ph = ui.ph, draw = (list, color, dash) => (list || []).forEach((pts) => {
    g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x / 100 * out.width, y / 100 * out.height) : g.moveTo(x / 100 * out.width, y / 100 * out.height)));
    g.closePath(); g.strokeStyle = color; g.lineWidth = 1.2; g.setLineDash(dash); g.stroke();
  });
  if (d.view.exp && d.exp) draw(d.exp[ph - 1], "#ff999c", []);
  if (d.view.ai && d.ai) draw(d.ai[ph - 1], "#ffe0e1", [3, 2]);
  out.toBlob((blob) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = d.fileName; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    ui.emit("png", { name: d.fileName });
  }, "image/png");
}

// ───────────────────────── 좌심실 기능 탭 ─────────────────────────
const MATH = `<math display="block"><mi>V</mi><mo>=</mo><munderover><mo largeop="true" movablelimits="false" style="font-size:1.25em">∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>N</mi></munderover><msub><mi>A</mi><mi>i</mi></msub><mspace width="0.2em"/><mi>Δ</mi><mi>z</mi></math>
  <math display="block"><mtext>EF</mtext><mo>=</mo><mfrac><mrow><mtext>EDV</mtext><mo>−</mo><mtext>ESV</mtext></mrow><mtext>EDV</mtext></mfrac><mo>×</mo><mn>100</mn><mo>%</mo></math>`;

function lv(root, d, ui) {
  if (d.error) { root.innerHTML = `<div class="sub" style="font-size:14px;padding:10px 0">${esc(d.error)}</div>`; return; }
  const max = Math.max(...d.rows.map((r) => r.ed || 0), 1);
  const first = ui.lvBuilt !== d.sig;
  root.innerHTML = `<div class="${first ? "pane-in" : ""}"><div class="lv-top">
      <div class="ef-big"><b>${esc(d.ef)}</b><span>박출률 (EF)</span></div>
      <div class="lv-n"><b>${esc(d.edv)}</b>EDV mL</div><div class="lv-n"><b>${esc(d.esv)}</b>ESV mL</div><div class="lv-n"><b>${esc(d.sv)}</b>SV mL</div>
    </div>
    <div class="lv-grid"><div>
      <div class="work-title">단면별 좌심실 면적 (mm²)&nbsp;&nbsp; <span style="color:var(--link)">■</span> ED&nbsp; <span style="color:var(--deep)">■</span> ES</div>
      <div class="bars2">${d.rows.map((r) => `<div class="s ${r.slice === d.slice ? "cur" : ""}" data-s="${r.slice}" title="${r.none ? `단면 ${r.slice}, 전문가 윤곽 없음` : `단면 ${r.slice}, ED ${Math.round(r.ed || 0)} mm², ES ${Math.round(r.es || 0)} mm²`}"><div class="pr"><i class="ed" style="height:${(r.ed || 0) / max * 100}%"></i><i class="es" style="height:${(r.es || 0) / max * 100}%"></i></div></div>`).join("")}</div>
      <div class="bars2-l">${d.rows.map((r) => `<span>${r.slice}</span>`).join("")}</div>
    </div><div>
      <div class="work-title">ED, ES 위상</div>
      <div class="edes">${[["ed", "ED", d.edImg, d.edLines, d.edPhase], ["es", "ES", d.esImg, d.esLines, d.esPhase]].map(([k, nm, img, lines, ph]) => `<figure><div class="ib2">${img ? `<img src="${esc(img)}">` : ""}<svg class="ov" viewBox="0 0 100 100" preserveAspectRatio="none">${polys(lines, "exp")}</svg></div><figcaption>${nm} 위상 ${ph}</figcaption></figure>`).join("")}</div>
      <div class="formula">${MATH}<div class="where"><i>A<sub>i</sub></i> 단면 <i>i</i>의 좌심실 면적, <i>Δz</i> 단면 간격 (${esc(d.dz)} mm)${d.used ? `, 계산에 쓴 단면 ${d.used}개` : ""}</div></div>
    </div></div></div>`;
  ui.lvBuilt = d.sig;
  root.querySelectorAll(".bars2 .s").forEach((s) => (s.onclick = () => ui.emit("lv_slice", { slice: +s.dataset.s })));
}
