/* vx/focus.js — «Авто»: «Кого показувати» when two people share a shot
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.focus = (K) => {
  const ctx = K.ctx;
  const { $, st, fmtT, save, loadPlan } = K;
  const renderSec = (...a) => K.renderSec(...a);  // built after this part
  // ─── «Кого показувати» (Авто, two people in a shot) ─────────────────────────
  const FOCUS_NAMES = { auto: "Хто говорить", left: "Лівого", p1: "Середнього", p2: "Третього", right: "Правого", both: "Обох навпіл", swap: "Обох навпіл ⇅" };
  const focusAt = (list, t) => { let w = "auto"; for (const [ft, fw] of list) { if (ft <= t + 1e-6) w = fw; else break; } return w; };
  /** The choices row: shown for «Авто» when some shot has two people; the pressed button is what plays now. */
  function renderHand() {
    const box = $("vxHand");
    const on = !!(st.opts && st.opts.frame === "auto" && st.plan);
    if (box.hidden === on) box.hidden = !on;
    const acts = $("vxFrameActs");
    if (acts.hidden === on) acts.hidden = !on;
    if (!on) return;
    const hv =!!(st.opts.halves && Object.keys(st.opts.halves).length);
    K.renderSwap();
    if ($("vxHalvesReset").disabled === hv) $("vxHalvesReset").disabled = !hv;
  }
  function renderFocus(t) {
    renderHand();
    renderSec(t);
    const box = $("vxFocus");
    const on = !!(st.opts && st.opts.frame === "auto" && st.plan);
    if (box.hidden === on) box.hidden = !on;
    if (!on) return;
    const two = !!st.plan.layout.two;
    const nt = $("vxFocusNone");
    if (nt.hidden !== two) nt.hidden = two;  // the hint is for ONE person in the clip
    $("vxFocusPick").classList.toggle("quiet", !two);
    const list = st.opts.focus || [];
    const now = focusAt(list, t);
    const at = `з ${fmtT(t)}`;
    if ($("vxFocusAt").textContent !== at) $("vxFocusAt").textContent = at;
    const dur = Math.max(0.1, ctx.clip().end_sec - ctx.clip().start_sec);
    $("vxTlPh").style.left = `${Math.min(100, (t / dur) * 100)}%`;
    const key = now + JSON.stringify(list) + dur.toFixed(1) + two;
    if (st.focusKey === key) return;
    st.focusKey = key;
    $("vxTlEnd").textContent = fmtT(dur);
    const segs = [[0, "auto"], ...list.filter(([ft]) => ft > 0.05)];
    if (list.length && list[0][0] <= 0.05) segs[0] = [0, list[0][1]];
    $("vxTl").innerHTML = segs.map(([ft, fw], i) => {
      const end = i + 1 < segs.length ? segs[i + 1][0] : dur;
      return `<i class="w-${fw}" style="flex:${Math.max(0.01, end - ft)}" title="${FOCUS_NAMES[fw]} з ${fmtT(ft)}">${FOCUS_NAMES[fw]}</i>`;
    }).join("");
    document.querySelectorAll("#vxFocusPick button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === now)));
    $("vxFocusList").innerHTML = list.map(([ft, fw], i) =>
      `<button type="button" data-i="${i}" title="Прибрати цю позначку">${fmtT(ft)} · ${FOCUS_NAMES[fw]} ✕</button>`).join("");
  }
  /** From the playhead on, show who (until the next mark). Marks that change nothing are dropped. */
  function setFocus(who) {
    const c = ctx.clip();
    const t = Math.round(Math.max(0, ctx.video().currentTime - c.start_sec) * 10) / 10;
    let list = (st.opts.focus || []).filter(([ft]) => Math.abs(ft - t) > 0.3);
    list.push([t < 0.3 ? 0 : t, who]);
    list.sort((a, b) => a[0] - b[0]);
    const out = [];
    for (const m of list) if (focusAt(out, m[0]) !== m[1]) out.push(m);
    setFocusList(out);
  }
  function setFocusList(list) {
    st.opts.focus = list;
    st.focusKey = "";
    save();
    loadPlan(true);
  }

  return { focusAt, renderFocus, setFocus, setFocusList };
};
