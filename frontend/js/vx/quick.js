/* vx/quick.js — «Швидко»: ready looks beside the phone, one click sets the framing, the subtitles and the title
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It only sets keys that the tabs already have; the title text, word edits,
 * effects, music and the framing by hand stay as they are. */
window.VxParts = window.VxParts || {};
VxParts.quick = (K) => {
  const { ctx, $, TILE, st, setOpt } = K;
  // the plain look: a font or colours left from another style would break a ready one
  const PLAIN = { pos: null, size: 1, color: null, text: null, round: false, stroke: null, font: null, caps: null, ital: false, under: false, light: false,
    preset: null, plate_bg: null, hook: true, hook_style: "white", hook_size: 1, hook_round: true, hook_stroke: null, hook_pos: null, hook_font: null,
    hook_caps: null, hook_ital: false, hook_under: false, hook_light: false, hook_preset: null, hook_lh: null, hook_color: null, hook_fg: null, hook_plate: null };
  // no `frame` = the clip keeps its own
  const LOOKS = [
    { id: "talk", name: "Інтерв’ю", frame: "auto", set: { style: "hl", hook_preset: "wbk" }, tip: "Кадр за обличчям, субтитри «Хайлайт», заголовок на білій плашці" },
    { id: "standup", name: "Стендап", frame: "auto", set: { style: "yellow", hook_preset: "yel" }, tip: "Кадр за обличчям, субтитри «Жовте слово», заголовок на жовтій плашці" },
    { id: "stream", name: "Стрім", frame: "stream", set: { style: "kar", hook_preset: "pur" }, tip: "Вебка + гра, субтитри «Караоке», заголовок на фіолетовій плашці" },
    { id: "clean", name: "Чисто", set: { style: "min", hook: false }, tip: "Спокійні субтитри «Мінімал», без заголовка. Кадр лишається як є" },
  ];
  const family = (frame) => (["blur", "center"].includes(frame) ? "blur" : frame === "stream" ? "stream" : "auto");
  const DEFAULTS = { size: 1, hook_size: 1, hook_style: "white" };
  function isOn(q, o) {
    if (q.frame && q.frame !== family(o.frame)) return false;
    const want = { ...PLAIN, ...q.set };
    return Object.keys(want).every((k) => {
      if (!want.hook && k.startsWith("hook_")) return true;  // no title: its look does not matter
      return (o[k] || DEFAULTS[k] || null) === (want[k] || null);  // an absent key, null and false all mean «not set»
    });
  }

  /** «Стрім» is offered only where there is a webcam (or the clip is already a stream): on a talk it would cut out a wrong face. */
  const cams = new Map();  // video → true / false, asked once
  function hasCam() {
    const pid = ctx.pid();
    if (family(st.opts.frame) === "stream") cams.set(pid, true);
    if (!cams.has(pid)) {
      cams.set(pid, false);
      ctx.api(`/api/projects/${pid}/stream?detect=false`).then((s) => { if (s.cam) { cams.set(pid, true); if (st.opts) renderQuick(); } })
        .catch((e) => { cams.delete(pid); Api.note("Webcam of the video is unknown", e); });
    }
    return cams.get(pid);
  }

  function renderQuick() {
    $("vxQuick").querySelector("[data-q='stream']").hidden = !hasCam();
    $("vxQuick").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(isOn(LOOKS.find((q) => q.id === b.dataset.q), st.opts))));
  }
  function apply(id) {
    const q = LOOKS.find((x) => x.id === id);
    if (!q || !st.opts || isOn(q, st.opts)) return;
    Object.assign(st.opts, PLAIN, q.set);
    if (q.frame && q.frame !== family(st.opts.frame)) setOpt("frame", q.frame);
    else setOpt("style", q.set.style);
  }
  function wireQuick() {
    $("vxQuick").innerHTML = "<span>Швидко</span>" + LOOKS.map((q) => `<button type="button" data-q="${q.id}" aria-pressed="false" title="${q.tip}">` +
      `<i class="vx-qpic q-${q.id}" aria-hidden="true">${q.set.hook === false ? "" : "<em>Заголовок</em>"}<span class="vx-tile vx-t-${q.set.style}">${TILE[q.set.style]}</span></i><b>${q.name}</b></button>`).join("");
    $("vxQuick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) apply(b.dataset.q); });
  }
  return { renderQuick, wireQuick };
};
