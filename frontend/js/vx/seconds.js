/* vx/seconds.js — «Кадр по секундах»: who is shown, second by second
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.seconds = (K) => {
  const ctx = K.ctx;
  const { st, save, loadPlan, renderControls, uhNote, uhQueue, uhGo, $, stripSync, fmtLine, fmtT, cropX, stripSeek, setPlayhead } = K;
  const { focusAt, composeHalf, setFocusList, renderHist, halfKey, oneOf, oneCrop, commitHalves, resetHalves } = K;  // built before this part
  // this tab's own state: lastT, secHere, secDraw, secLive, secOneOnly, capTimer
  // ─── «Кадр по секундах»: who is shown, second by second ────────────────────
  // The data stay the marks of opts.focus ([[t, who], ...], each one until the next). A segment is what lies
  // between two marks (or two cuts the user made); editing a segment writes the marks that give exactly that.
  const SEC_MIN = 0.3;
  const r1 = (x) => Math.round(x * 10) / 10;
  const WHO_NEED = { p1: 1, p2: 2 };  // people beyond two a choice needs in the shot
  const SEC_NAMES = { auto: "Авто", left: "Лівий", p1: "Середній", p2: "Третій", right: "Правий", both: "Обидва", swap: "Обидва ⇅" };
  function normMarks(list) {
    const sorted = list.map(([t, w]) => [t < SEC_MIN ? 0 : r1(t), w]).sort((a, b) => a[0] - b[0]);
    const uniq = [];
    for (const m of sorted) { if (uniq.length && Math.abs(uniq[uniq.length - 1][0] - m[0]) < 0.05) uniq[uniq.length - 1] = m; else uniq.push(m); }
    const out = [];
    for (const m of uniq) if (focusAt(out, m[0]) !== m[1]) out.push(m);
    return out;
  }
  /** Marks that show `who` from a to b and leave everything after b as it was. */
  function paintRange(list, a, b, who, dur) {
    const after = b < dur - 0.05 ? focusAt(list, b) : null;
    const keep = list.filter(([t]) => t < a - 0.05 || t > b + 0.05);
    keep.push([a, who]);
    if (after !== null) keep.push([b, after]);
    return normMarks(keep);
  }
  /** Segments [{t0, t1, who}] from the marks and the cuts the user made inside one choice. */
  function secSegs(list, dur, cuts, frames = []) {
    const pts = [0];
    for (const t of [...list.map((m) => m[0]), ...cuts, ...frames.flatMap((f) => [f.t0, f.t1])]) if (t > 0.05 && t < dur - 0.05) pts.push(t);
    pts.sort((a, b) => a - b);
    const bounds = pts.filter((t, i) => i === 0 || t - pts[i - 1] >= 0.05);
    return bounds.map((t0, i) => ({ t0, t1: i + 1 < bounds.length ? bounds[i + 1] : dur, who: focusAt(list, t0 + 1e-3) }));
  }
  const secDur = () => { const c = ctx.clip(); return c.end_sec - c.start_sec; };
  const secList = () => (st.opts && st.opts.focus) || [];
  const secCuts = () => st.secCuts || (st.secCuts = []);
  const secFrames = () => ((st.opts && st.opts.seg_frames) || []).map((f) => ({ t0: f.t0, t1: f.t1, halves: JSON.parse(JSON.stringify(f.halves)) }));
  const frameOf = (frames, s) => frames.find((f) => Math.abs(f.t0 - s.t0) < 0.06 && Math.abs(f.t1 - s.t1) < 0.06);
  function secCurSegs() { return secSegs(secList(), secDur(), secCuts(), (st.opts && st.opts.seg_frames) || []); }
  const r4s = (n) => Math.round(n * 10000) / 10000;
  /** The frame the stretch under the red line shows: moved/zoomed on the whole frame or on the phone → this stretch only. */
  async function commitSegHalves(live) {
    const segs = secCurSegs();
    let i = segs.findIndex((x) => st.lastT >= x.t0 && st.lastT < x.t1);
    if (i < 0) i = secSel(segs);
    const s = segs[i], frames = secFrames();
    let e = frameOf(frames, s);
    if (!e) { e = { t0: Math.round(s.t0 * 100) / 100, t1: Math.round(s.t1 * 100) / 100, halves: {} }; frames.push(e); }
    for (const k of Object.keys(live)) e.halves[k] = composeHalf(e.halves[k] || (st.opts.halves && st.opts.halves[k]) || [0, 0, 1], live[k]).map(r4s);
    frames.sort((a, b) => a.t0 - b.t0);
    st.opts.seg_frames = frames;
    st.secSel = i;
    st.secKey = "";
    save();
    await loadPlan(true);
    st.half = {};
    renderControls();
  }
  function secSel(segs) {
    if (st.secSel == null || st.secSel >= segs.length) st.secSel = Math.max(0, segs.findIndex((s) => st.lastT >= s.t0 && st.lastT < s.t1));
    return segs[st.secSel] ? st.secSel : 0;
  }

  const secPush = () => { uhNote(); uhQueue(); };
  const secUndo = uhGo;
  function secCommit(list, cuts, frames) {
    secPush();
    if (frames) { if (frames.length) st.opts.seg_frames = frames; else delete st.opts.seg_frames; }
    st.secCuts = cuts;
    st.secKey = "";
    setFocusList(list);
  }
  /** A person picked for t0..t1: a frame moved sideways by hand there aimed at whoever was on screen before
   *  (the shift is counted from the automatic crop), so it is dropped; its height and zoom stay.
   *  Returns the frames to save, or undefined when nothing changes. */
  function dropShift(t0, t1, who) {
    if (who === "swap") return undefined;  // only turned over: the same people
    let changed = false;
    const frames = secFrames().map((f) => {
      if (f.t1 <= t0 + 0.05 || f.t0 >= t1 - 0.05) return f;
      for (const k of Object.keys(f.halves)) if (f.halves[k][0]) { f.halves[k][0] = 0; changed = true; }
      return f;
    }).filter((f) => Object.values(f.halves).some(([dx, dy, z]) => dx || dy || z !== 1));
    return changed ? frames : undefined;
  }
  function secSetWho(i, who) {
    const segs = secCurSegs(), s = segs[i];
    if (!s) return;
    const cuts = secCuts().filter((t) => Math.abs(t - s.t0) > 0.05 && Math.abs(t - s.t1) > 0.05);
    if (s.t0 > 0.05) cuts.push(s.t0);
    if (s.t1 < secDur() - 0.05) cuts.push(s.t1);
    secCommit(paintRange(secList(), s.t0, s.t1, who, secDur()), cuts, dropShift(s.t0, s.t1, who));
  }
  /** Moves the border between segment i and the next. */
  function secMoveBorder(i, tNew) {
    const segs = secCurSegs(), a = segs[i], b = segs[i + 1];
    if (!a || !b) return;
    const t = r1(Math.min(b.t1 - SEC_MIN, Math.max(a.t0 + SEC_MIN, tNew)));
    if (Math.abs(t - a.t1) < 0.05) return;
    const cuts = secCuts().filter((c) => Math.abs(c - a.t1) > 0.05);
    cuts.push(t);
    const frames = secFrames().map((f) => ({ ...f, t0: Math.abs(f.t0 - a.t1) < 0.06 ? t : f.t0, t1: Math.abs(f.t1 - a.t1) < 0.06 ? t : f.t1 }));
    const hadFrames = frames.some((f, k) => f.t0 !== secFrames()[k].t0 || f.t1 !== secFrames()[k].t1);
    if (a.who === b.who) {
      if (hadFrames) { secCommit(secList(), cuts, frames); return; }
      secPush(); st.secCuts = cuts; st.secKey = ""; return;
    }
    secCommit(t > a.t1 ? paintRange(secList(), a.t1, t, a.who, secDur()) : paintRange(secList(), t, a.t1, b.who, secDur()), cuts, hadFrames ? frames : undefined);
  }
  function secSplit(t) {
    const segs = secCurSegs(), i = segs.findIndex((s) => t > s.t0 + SEC_MIN && t < s.t1 - SEC_MIN);
    if (i < 0) { ctx.toast("Постав червону лінію всередину відрізка, не ближче ніж за 0,3 с до краю.", true); return; }
    secPush();
    st.secCuts = [...secCuts(), r1(t)];
    const frames = secFrames(), own = frameOf(frames, segs[i]);
    if (own) {  // both pieces keep the frame the stretch had
      const at = r1(t);
      st.opts.seg_frames = [...frames.filter((f) => f !== own), { ...own, t1: at, halves: JSON.parse(JSON.stringify(own.halves)) },
        { ...own, t0: at, halves: JSON.parse(JSON.stringify(own.halves)) }].sort((x, y) => x.t0 - y.t0);
      save();
      loadPlan(true);
    }
    st.secSel = i + 1;
    st.secKey = "";
  }
  function secRemove(i) {
    const segs = secCurSegs(), s = segs[i];
    if (!s || segs.length < 2) return;
    const who = i > 0 ? segs[i - 1].who : segs[i + 1].who;
    const cuts = secCuts().filter((t) => t < s.t0 - 0.05 || t > s.t1 + 0.05);
    st.secSel = Math.max(0, i - 1);
    secCommit(paintRange(secList(), s.t0, s.t1, who, secDur()), cuts, secFrames().filter((f) => !(f.t0 >= s.t0 - 0.06 && f.t1 <= s.t1 + 0.06)));
  }
  function secOpen(on) {
    st.sec = on;
    st.secKey = "";
    $("vxSecSrc").hidden = !on;
    $("vxSecEd").hidden = !on;
    laneClose();
    $("vxSecOpen").setAttribute("aria-expanded", String(on));
    document.querySelector(".vx-screen").classList.toggle("sec", on);
    $("edVx").classList.toggle("sec-open", on); // hides «Скачати … ▾» until «Готово»
    $("vxLane").hidden = on || $("vxLane").hidden;
    if (on) { st.secSel = null; st.secHere = null; st.secDraw = ""; }
    else { $("vxLane").dataset.key = ""; stripSync(); }
  }
  /** What the plan really shows at clip time t: one | split | blur. */
  function layKindAt(t) {
    const plan = st.plan && st.plan.layout;
    if (!plan) return "one";
    if (plan.kind === "mix") return (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]).kind;
    return { split: "split", blur: "blur" }[plan.kind] || "one";
  }
  /** Parts [a, b] of a segment where its choice changes nothing: the shot has only one person on screen. */
  function secGaps(s) {
    if (s.who === "auto" || !st.plan) return [];
    const runs = [];
    let from = null;
    for (let t = s.t0; t < s.t1 - 1e-6; t += 0.25) {
      const np = peopleAt(t).length, two = np >= 2 + (WHO_NEED[s.who] || 0);
      const ok = s.who === "both" || s.who === "swap" ? layKindAt(t + 0.01) === "split" || two : two;
      if (!ok && from === null) from = t;
      if (ok && from !== null) { runs.push([from, t]); from = null; }
    }
    if (from !== null) runs.push([from, s.t1]);
    return runs;
  }
  const fmtDur = (x) => `${x.toFixed(1).replace(".", ",")} с`;
  function renderRuler(dur) {
    const box = $("vxSecRuler");
    if (box.dataset.dur === String(dur)) return;
    box.dataset.dur = String(dur);
    const step = [1, 2, 5, 10, 15, 30, 60].find((x) => dur / x <= 8) || 60;
    let html = "";
    for (let x = 0; x <= dur + 1e-6; x += step) html += `<i style="left:${(x / dur) * 100}%">${fmtLine(x)}</i>`;
    box.innerHTML = html;
  }
  function renderSec(t) {
    if (!st.sec) return;
    if (!st.opts || st.opts.frame !== "auto") { secOpen(false); return; }
    st.lastT = t;
    const dur = secDur(), segs = secCurSegs();
    const here = segs.findIndex((x, i) => t >= x.t0 - 0.06 && (t < x.t1 - 0.06 || i === segs.length - 1));  // the selection follows the red line (a click on a stretch seeks to it)
    if (here >= 0 && here !== st.secHere) { st.secHere = here; st.secSel = here; }
    const sel = secSel(segs);
    const frames0 = (st.opts.seg_frames || []);
    const moved = !!(st.opts.halves && Object.keys(st.opts.halves).length) || frames0.length > 0;
    if ($("vxSecReset").disabled === moved) $("vxSecReset").disabled = !moved;
    const live = st.secLive;
    const shown = live ? segs.map((s, i) => i === live.i ? { ...s, t1: live.t } : i === live.i + 1 ? { ...s, t0: live.t } : s) : segs;
    const phEl = $("vxSecLane").querySelector(".ph");
    if (phEl) { phEl.style.left = `${Math.min(100, (t / dur) * 100)}%`; phEl.dataset.t = fmtT(t); }
    renderHist();
    renderRuler(dur);
    {
      const n = peopleAt(t).length, kind = layKindAt(t + 0.01);
      const text = n >= 4 ? "В кадрі четверо" : n === 3 ? "В кадрі троє" : n === 2 ? "В кадрі двоє" : n === 1 ? "Тут одна людина: кадр стежить за нею" : kind === "blur" ? "Облич не видно: показую весь кадр" : "Облич не видно";
      const badge = $("vxSecBadge");
      if (badge.textContent !== text) { badge.textContent = text; badge.dataset.n = String(Math.min(2, n)); }
      const p1 = document.querySelector("#vxSecTiles button[data-v=p1]");  // «Другий» with four people on screen now, «Середній» with three
      tileSlots($("vxSecTiles"), n);
      if (p1 && !p1.hidden && n >= 3) { const lbl = n >= 4 ? "Другий" : "Середній"; if (p1.lastChild.textContent !== lbl) p1.lastChild.textContent = lbl; }
      const here = segs.find((x) => t >= x.t0 && t < x.t1) || segs[segs.length - 1];
      const ok = t > here.t0 + SEC_MIN && t < here.t1 - SEC_MIN;
      const sp = $("vxSecSplit");
      if (sp.disabled === ok) { sp.disabled = !ok; sp.title = ok ? "Розрізати відрізок там, де стоїть лінія" : "Постав червону лінію всередину відрізка"; }
      const frames = (st.opts.seg_frames || []).length;
      const steps = frames ? "1 Постав лінію й розріж · 2 Обери, кого показати · 3 Готово · ✋ свій кадр" : "1 Постав лінію й розріж · 2 Обери, кого показати · 3 Готово";
      if ($("vxSecSteps").textContent !== steps) $("vxSecSteps").textContent = steps;
    }
    const frames = secFrames();
    const key = JSON.stringify([shown.map((s) => [s.t0, s.t1, s.who]), sel, dur, st.planKey, st.plan && st.plan.layout.two, frames]);
    if (st.secKey === key) return;
    st.secKey = key;
    const lane = $("vxSecLane");
    lane.innerHTML = shown.map((s, i) => `<button type="button" class="seg w-${s.who}${i === sel ? " sel" : ""}${frameOf(frames, s) ? " own" : ""}" data-i="${i}" style="flex:${Math.max(0.01, s.t1 - s.t0)}" title="${SEC_NAMES[s.who]} з ${fmtT(s.t0)} по ${fmtT(s.t1)}${frameOf(frames, s) ? " · свій кадр" : ""}">${s.t1 - s.t0 > 3.2 ? `${SEC_NAMES[s.who]} · ${fmtDur(s.t1 - s.t0)}` : s.t1 - s.t0 > 1.6 ? SEC_NAMES[s.who] : ""}</button>`).join("")
      + (live ? "" : shown.map((s) => secGaps(s).map(([a, b]) => `<i class="gap" style="left:${(a / dur) * 100}%;width:${((b - a) / dur) * 100}%" title="Тут в кадрі одна людина"></i>`).join("")).join(""))
      + shown.slice(0, -1).map((s, i) => `<i class="hd" data-i="${i}" style="left:${(s.t1 / dur) * 100}%" role="separator" aria-label="Межа між відрізками"></i>`).join("")
      + `<i class="ph" style="left:${Math.min(100, (t / dur) * 100)}%"></i>`;
    const s = shown[sel];
    $("vxSecWho").textContent = `Хто на екрані з ${fmtT(s.t0)} по ${fmtT(s.t1)}`;
    document.querySelectorAll("#vxSecTiles button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === (s.who === "swap" ? "both" : s.who))));
    if (!live) {
      const f = $("vxSecFrom"), to = $("vxSecTo");
      if (document.activeElement !== f) f.value = fmtT(s.t0);
      if (document.activeElement !== to) to.value = fmtT(s.t1);
    }
    $("vxSecFrom").disabled = sel === 0;
    $("vxSecTo").disabled = sel === shown.length - 1;
    $("vxSecDel").disabled = shown.length < 2;
    const gaps = secGaps(s), lost = gaps.reduce((x, [a, b]) => x + (b - a), 0), len = s.t1 - s.t0;
    const nm = s.who === "both" || s.who === "swap" ? "«Обидва»" : "вибір";
    let most = 0;
    for (let x = s.t0; x < s.t1 - 1e-6; x += 0.25) most = Math.max(most, peopleAt(x).length);
    const twoAny = most >= 2;
    showMany($("vxSecTiles"), most, peopleAt(t).length);
    st.secOneOnly = !twoAny;  // nobody to choose between in this stretch: Лівий / Правий / Обидва are off
    document.querySelectorAll("#vxSecTiles button").forEach((b) => {
      const off = !twoAny && b.dataset.v !== "auto";
      b.classList.toggle("off", off);
      b.setAttribute("aria-disabled", String(off));
      b.title = off ? "Тут одна людина: вибір недоступний" : "";
    });
    $("vxSecNote").textContent = !twoAny ? "Тут одна людина, тому Лівий/Правий/Обидва недоступні. Щоб зсунути кадр, перетягни жовту рамку на кадрі."
      : !gaps.length || lost < 0.3 ? ""
        : lost >= len - 0.3 ? `Тут я бачу одну людину, тому ${nm} нічого не змінить.`
          : `Тут ${nm} діє не скрізь: ${fmtDur(lost)} з ${fmtDur(len)} у кадрі одна людина (смужки на доріжці).`;
    $("vxSecNote").hidden = !$("vxSecNote").textContent;
  }
  /** The crop the phone shows at clip time t, as rectangles in fractions of the source frame (twin of paintFrame). */
  function cropRects(t, vw, vh) {
    const plan = st.plan ? st.plan.layout : null;
    if (!plan) return [];
    const part = plan.kind === "mix" ? (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]) : null;
    const lay = part ? { kind: part.kind === "one" ? "track" : part.kind, split: part.split, swapped: part.swapped, keyframes: plan.keyframes } : plan;
    const cv = $("vxCanvas"), W = cv.width, H = cv.height;
    if (lay.kind === "blur") return [[0, 0, 1, 1]];
    if (lay.kind === "split" && lay.split.length === 2) {
      return lay.split.map(([cx0, cy0, hf0], k) => {
        const [ddx, ddy, dz] = st.half[halfKey(lay, k)] || [0, 0, 1];
        const cx = cx0 + ddx, cy = cy0 + ddy, hf = Math.max(0.08, hf0 / dz);
        let ch = vh * hf, cw = Math.min(vw, ch * (W / (H / 2)));
        ch = Math.min(ch, cw * (H / 2) / W);
        const sx = Math.max(0, Math.min(vw - cw, cx * vw - cw / 2)), sy = Math.max(0, Math.min(vh - ch, cy * vh - ch * 0.42));
        return [sx / vw, sy / vh, cw / vw, ch / vh, halfKey(lay, k)];
      });
    }
    if (lay.kind === "stream") return [];
    const [dx, dy, z] = oneOf(t);
    const { cw, ch } = oneCrop(vw, vh, z);
    const sx = Math.max(0, Math.min(vw - cw, (cropX(lay.keyframes, t) + dx) * vw - cw / 2));
    const sy = Math.max(0, Math.min(vh - ch, (0.5 + dy) * vh - ch / 2));
    return [[sx / vw, sy / vh, cw / vw, ch / vh, "one"]];
  }
  /** Person i of n (left to right) as a «Кого показувати» choice: left, p1, p2, right. */
  const sideOf = (i, n) => (i === 0 ? "left" : i === n - 1 ? "right" : `p${i}`);
  /** The label on a face: with four people the 2nd from the left is «Другий», not «Середній». */
  const sideName = (side, n) => (side === "p1" && n >= 4 ? "Другий" : SEC_NAMES[side]);
  const SLOTS = { 2: { left: 5, right: 13 }, 3: { left: 4.5, p1: 9, right: 13.5 }, 4: { left: 4, p1: 7.3, p2: 10.7, right: 14 } };
  /** The little phone in each tile shows where that person stands: slots follow how many people are on screen now. */
  function tileSlots(box, count) {
    const slots = SLOTS[Math.max(2, Math.min(4, count))];
    for (const k of ["left", "p1", "p2", "right"]) {
      const c = box.querySelector(`button[data-v=${k}] svg circle`);
      if (c && slots[k] != null && c.getAttribute("cx") !== String(slots[k])) c.setAttribute("cx", String(slots[k]));
    }
  }
  /** The 2nd/3rd-person buttons are there only when the stretch has three / four people; the 2nd one is
   *  «Другий» when four people are on screen right now (now), «Середній» with three. */
  function showMany(box, most, now) {
    box.querySelectorAll("button[data-v=p1], button[data-v=p2]").forEach((b) => {
      const off = most < 2 + WHO_NEED[b.dataset.v];
      if (b.hidden !== off) b.hidden = off;
      if (b.dataset.v === "p1") b.lastChild.textContent = (now || most) >= 4 ? "Другий" : "Середній";
    });
    tileSlots(box, now || most);
  }
  /** Faces at clip time t from the plan's samples: left to right. */
  function peopleAt(t) {
    const list = (st.plan && st.plan.people) || [];
    let best = null;
    for (const s of list) if (!best || Math.abs(s[0] - t) < Math.abs(best[0] - t)) best = s;
    return best && Math.abs(best[0] - t) < 1 ? [...best[1]].sort((a, b) => a[0] - b[0]) : [];
  }
  function drawSec() {
    const v = ctx.video(), cv = $("vxSecCv");
    if (!v.videoWidth || v.readyState < 2) return;
    const pv = K.pix(v);  // trimmed clip: the boxes below are in the kept part's fractions
    const want = K.cropOf() ? [pv.videoWidth, pv.videoHeight] : [640, Math.round((640 * v.videoHeight) / v.videoWidth)];
    if (cv.width !== want[0] || cv.height !== want[1]) { cv.width = want[0]; cv.height = want[1]; }
    // the picture keeps the shape of the video, also of a vertical one, and never grows out of its place
    $("vxSecSrc").style.aspectRatio = `${pv.videoWidth} / ${pv.videoHeight}`;
    $("vxSecSrc").style.setProperty("--ar", (pv.videoWidth / pv.videoHeight).toFixed(4));
    const t = Math.max(0, v.currentTime - ctx.clip().start_sec);
    const key = `${v.currentTime}|${st.secKey}|${st.plan && st.plan.layout.kind}|${JSON.stringify(st.half)}|${JSON.stringify(st.opts.crop)}`;
    if (st.secDraw === key) return;
    st.secDraw = key;
    cv.getContext("2d").drawImage(pv, 0, 0, cv.width, cv.height);
    const box = (r, cls, label, i) => `<${i == null ? "div" : "button type=\"button\" data-p=\"" + i + "\""} class="${cls}" style="left:${r[0] * 100}%;top:${r[1] * 100}%;width:${r[2] * 100}%;height:${r[3] * 100}%">${label ? `<span>${label}</span>` : ""}</${i == null ? "div" : "button"}>`;
    const people = peopleAt(t), two = people.length >= 2;
    const segs = secCurSegs(), s = segs[secSel(segs)];
    const html = cropRects(t, pv.videoWidth, pv.videoHeight).map((r) => box(r, "crop").replace("class=\"crop\"", `class="crop${r[4] ? " drag" : ""}" data-k="${r[4] || ""}"`).replace("</div>", r[4] ? "<i data-h=\"se\"></i></div>" : "</div>")).join("")
      + people.map(([cx, cy, w, h], i) => {
        const side = two ? sideOf(i, people.length) : "one";
        const r = [Math.max(0, cx - w / 2), Math.max(0, cy - h / 2), w, h];
        const nm = two ? sideName(side, people.length) : "Людина";
        return box(r, `person ${side}${s && s.who === side ? " on" : ""}`, nm, two ? side : null).replace("<button", `<button aria-label="${nm}"`);
      }).join("");
    $("vxSecBx").innerHTML = html;
  }
  /** The yellow rectangle is the phone's crop: move it (the picture shifts) or pull its corner (zoom), as on the phone. */
  function secCropDown(e) {
    const el = e.target.closest(".crop.drag");
    if (!el || !el.dataset.k || e.button) return;
    e.preventDefault();
    const key = el.dataset.k, corner = !!e.target.closest("i[data-h]");
    const src = $("vxSecSrc"), sr = src.getBoundingClientRect(), er = el.getBoundingClientRect();
    const x0 = e.clientX, y0 = e.clientY, start = st.half[key] ? [...st.half[key]] : [0, 0, 1];
    const segsNow = secCurSegs(), segNow = segsNow.find((x) => st.lastT >= x.t0 && st.lastT < x.t1), ownNow = segNow && frameOf(secFrames(), segNow);
    const saved = (ownNow && ownNow.halves[key]) || (st.opts.halves && st.opts.halves[key]) || [0, 0, 1];
    const cap = $("vxSecCap");
    cap.hidden = false;
    clearTimeout(st.capTimer);
    try { src.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const move = (ev) => {
      if (corner) {
        const s = 1 + ((ev.clientX - x0) / Math.max(1, er.width) + (ev.clientY - y0) / Math.max(1, er.height)) / 2;
        const z = Math.min(3 / saved[2], Math.max(1 / saved[2], start[2] / Math.max(0.2, s)));
        st.half[key] = [start[0], start[1], Math.round(z * 1000) / 1000];
      } else st.half[key] = [start[0] + (ev.clientX - x0) / sr.width, start[1] + (ev.clientY - y0) / sr.height, start[2]];
    };
    const up = () => {
      src.removeEventListener("pointermove", move);
      src.removeEventListener("pointerup", up);
      src.removeEventListener("pointercancel", up);
      if (JSON.stringify(st.half[key] || null) !== JSON.stringify(start)) secPush();
      st.capTimer = setTimeout(() => { $("vxSecCap").hidden = true; }, 2500);
      commitHalves();
    };
    src.addEventListener("pointermove", move);
    src.addEventListener("pointerup", up);
    src.addEventListener("pointercancel", up);
  }
  function wireSec() {
    $("vxSecSrc").addEventListener("pointerdown", secCropDown);
    $("vxSecReset").addEventListener("click", () => {
      const segs = secCurSegs(), s = segs[secSel(segs)], frames = secFrames(), own = s && frameOf(frames, s);
      if (own) {  // this stretch goes back to the whole clip's frame
        secPush();
        st.opts.seg_frames = frames.filter((f) => f !== own);
        if (!st.opts.seg_frames.length) delete st.opts.seg_frames;
        st.half = {};
        st.secKey = "";
        save();
        loadPlan(true).then(() => renderControls());
      } else { secPush(); resetHalves(); }
    });
    $("vxSecOpen").addEventListener("click", () => secOpen(!st.sec));
    $("vxSecDone").addEventListener("click", () => { secOpen(false); $("vxSecOpen").focus(); });
    $("vxSecAuto").addEventListener("click", () => { st.secSel = 0; secCommit([], []); });
    $("vxSecUndo").addEventListener("click", () => secUndo(true));
    $("vxSecRedo").addEventListener("click", () => secUndo(false));
    $("vxSecTiles").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.getAttribute("aria-disabled") === "true") {  // nobody to choose here: show what can be done instead
        const bx = $("vxSecBx");
        bx.classList.remove("pulse");
        void bx.offsetWidth;
        bx.classList.add("pulse");
        return;
      }
      secSetWho(secSel(secCurSegs()), b.dataset.v);
    });
    $("vxSecBx").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-p]");
      if (b) secSetWho(secSel(secCurSegs()), b.dataset.p);
    });
    $("vxSecSplit").addEventListener("click", () => secSplit(Math.max(0, ctx.video().currentTime - ctx.clip().start_sec)));
    $("vxSecDel").addEventListener("click", () => secRemove(secSel(secCurSegs())));
    const lane = $("vxSecLane");
    const timeAt = (e) => { const r = lane.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width))) * secDur(); };
    lane.addEventListener("click", (e) => {
      const b = e.target.closest("button.seg");
      if (!b) return;
      const s = secCurSegs()[Number(b.dataset.i)];
      st.secSel = Number(b.dataset.i);
      st.secKey = "";
      ctx.seek(ctx.clip().start_sec + s.t0);  // only goes there: nothing is changed
    });
    lane.addEventListener("pointerdown", (e) => {
      const h = e.target.closest(".hd");
      if (!h) return;
      e.preventDefault();
      st.secLive = { i: Number(h.dataset.i), t: secCurSegs()[Number(h.dataset.i)].t1 };
      try { h.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    });
    lane.addEventListener("pointermove", (e) => {
      if (!st.secLive) return;
      const segs = secCurSegs(), i = st.secLive.i;
      st.secLive.t = Math.min(segs[i + 1].t1 - SEC_MIN, Math.max(segs[i].t0 + SEC_MIN, timeAt(e)));
      st.secKey = "";
    });
    const up = () => {
      const l = st.secLive;
      if (!l) return;
      st.secLive = null;
      secMoveBorder(l.i, l.t);
      st.secKey = "";
    };
    lane.addEventListener("pointerup", up);
    lane.addEventListener("pointercancel", up);
    const parse = (s) => { const m = String(s).trim().replace(",", ".").match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/); return m ? (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]) : NaN; };
    const field = (id, which) => $(id).addEventListener("change", () => {
      const v = parse($(id).value), i = secSel(secCurSegs());
      if (Number.isNaN(v)) { st.secKey = ""; return; }
      secMoveBorder(which === "from" ? i - 1 : i, v);
      st.secKey = "";
    });
    field("vxSecFrom", "from");
    field("vxSecTo", "to");
    document.querySelector(".vx-secrow").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-n]");
      if (!b) return;
      const segs = secCurSegs(), i = secSel(segs), d = b.dataset.n.endsWith("+") ? 0.1 : -0.1;
      if (b.dataset.n.startsWith("from")) { if (i > 0) secMoveBorder(i - 1, segs[i].t0 + d); }
      else if (i < segs.length - 1) secMoveBorder(i, segs[i].t1 + d);
    });
  }

  // ─── The stretches under the filmstrip: a click picks who is shown in that one ───
  let laneSeg = null;  // the stretch the menu is open for
  /** The «focus» mark for a border of the lane: the plan says which mark makes the picture change exactly there
   * (lane borders inside a one-crop part are found in 0.2 s steps, so the true one may be a little earlier). */
  function laneMark(t, dur) {
    if (t <= 0.05) return 0;
    if (t >= dur - 0.05) return dur;
    let best = null;
    for (const e of (st.plan && st.plan.layout.edges) || []) if (e[0] > t - 0.4 && e[0] < t + 0.1 && (!best || Math.abs(e[0] - t) < Math.abs(best[0] - t))) best = e;
    return best ? best[1] : r1(t);
  }
  function laneClose() {
    if (!laneSeg) return;
    laneSeg = null;
    $("vxLanePop").hidden = true;
    $("vxLane").querySelectorAll(".on").forEach((b) => b.classList.remove("on"));
  }
  function laneOpen(btn) {
    const s = (st.laneSegs || [])[Number(btn.dataset.i)];
    if (!s) return;
    if (laneSeg === s) { laneClose(); return; }
    laneClose();
    laneSeg = s;
    btn.classList.add("on");
    ctx.seek(ctx.clip().start_sec + s.t0 + Math.min(0.1, (s.t1 - s.t0) / 2));  // the phone shows the stretch being changed
    let n = 0, two = 0, most = 0;
    for (let t = s.t0 + 0.1; t < s.t1; t += 0.25) { n++; const np = peopleAt(t).length; most = Math.max(most, np); if (np >= 2) two++; }
    showMany($("vxLaneTiles"), most, peopleAt(s.t0 + 0.1).length);
    const split = s.who === "both" || s.who === "swap";
    const now = s.pick === "swap" ? "both" : s.pick;
    const pop = $("vxLanePop");
    $("vxLaneWho").textContent = `Хто на екрані з ${fmtT(s.t0)} по ${fmtT(s.t1)}`;
    $("vxLaneTiles").querySelectorAll("button").forEach((b) => {
      const off = !two && b.dataset.v !== "auto";
      b.setAttribute("aria-pressed", String(b.dataset.v === now));
      b.classList.toggle("off", off);
      b.disabled = off;
    });
    $("vxLaneSwap").hidden = !split;
    const note = !two ? "Тут у кадрі одна людина, обирати нема з кого." : two < n * 0.85 ? "Частину цього відрізка в кадрі одна людина: там вибір нічого не змінить." : "";
    $("vxLaneNote").textContent = note;
    $("vxLaneNote").hidden = !note;
    pop.classList.remove("up");
    pop.hidden = false;
    if (pop.getBoundingClientRect().bottom > pop.closest(".vx-stage").getBoundingClientRect().bottom - 4) pop.classList.add("up");
    const row = pop.parentElement.getBoundingClientRect(), r = btn.getBoundingClientRect();
    const left = r.left + r.width / 2 - row.left - pop.offsetWidth / 2;
    pop.style.left = `${Math.max(0, Math.min(row.width - pop.offsetWidth, left))}px`;
  }
  function lanePick(who) {
    const s = laneSeg, dur = secDur();
    if (!s) return;
    laneClose();
    secCommit(paintRange(secList(), laneMark(s.t0, dur), laneMark(s.t1, dur), who, dur), secCuts(), dropShift(s.t0, s.t1, who));
  }
  function wireLane() {
    $("vxLaneTiles").innerHTML = $("vxSecTiles").innerHTML;  // the same four choices as in «Кадр по секундах»
    $("vxLane").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) laneOpen(b); });
    $("vxLaneTiles").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && !b.disabled) lanePick(b.dataset.v); });
    $("vxLaneSwap").addEventListener("click", () => { if (laneSeg) lanePick(laneSeg.who === "swap" ? "both" : "swap"); });
    document.addEventListener("pointerdown", (e) => { if (laneSeg && !e.target.closest("#vxLanePop, #vxLane")) laneClose(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && laneSeg) laneClose(); });
  }

  function wireStrip() {
    const el = $("vxStrip");
    let laneX = null;  // pressed on a stretch: a click opens its menu, a drag scrubs as anywhere on the strip
    wireLane();
    el.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      laneX = e.target.closest("#vxLane button") ? e.clientX : null;
      if (laneX !== null) return;
      st.scrubbing = true;
      try { el.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
      stripSeek(e);
    });
    el.addEventListener("pointermove", (e) => {
      if (laneX !== null && !(e.buttons & 1)) laneX = null;
      if (laneX !== null && Math.abs(e.clientX - laneX) > 5) {
        laneX = null;
        laneClose();
        st.scrubbing = true;
        try { el.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
      }
      if (st.scrubbing) stripSeek(e);
    });
    const end = () => { st.scrubbing = false; laneX = null; };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
    el.addEventListener("keydown", (e) => {
      const c = ctx.clip();
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1 }[e.key];
      const cur = Math.max(0, ctx.video().currentTime - c.start_sec), dur = c.end_sec - c.start_sec;
      let t = null;
      if (step) t = cur + step * (e.shiftKey ? 5 : 1);
      else if (e.key === "Home") t = 0;
      else if (e.key === "End") t = dur;
      if (t === null) return;
      e.preventDefault(); e.stopPropagation();
      t = Math.min(dur, Math.max(0, t));
      setPlayhead(t, dur);
      ctx.seek(c.start_sec + t);
    });
  }

  return { normMarks, paintRange, secSegs, secCuts, secCurSegs, commitSegHalves, secOpen, renderSec, drawSec, wireSec, wireStrip, peopleAt, laneClose };
};
