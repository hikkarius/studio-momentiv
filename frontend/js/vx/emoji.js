/* vx/emoji.js — «Заголовок»: colour emoji (the same pictures the render draws) and the emoji picker
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K.
 * Twin of emoji_plate.py: same emoji pattern, same set (frontend/emoji/index.json), emoji outside the set are dropped.
 * Pictures come from /emoji/<code points>.png (Twemoji, see THIRD_PARTY_NOTICES.md). */
window.VxParts = window.VxParts || {};
VxParts.emoji = (K) => {
  const { $, escapeText } = K;
  const SYM = "\\u203c\\u2049\\u231a-\\u23ff\\u24c2\\u25aa-\\u25fe\\u2600-\\u27bf\\u2934\\u2935\\u2b05-\\u2b55\\u3030\\u303d\\u3297\\u3299\\u{1F000}-\\u{1FAFF}";
  const ONE = `[${SYM}](?:\\uFE0F|[\\u{1F3FB}-\\u{1F3FF}])?\\u20E3?`;
  const RE = new RegExp(`[\\u{1F1E6}-\\u{1F1FF}]{2}|${ONE}(?:\\u200D${ONE})*`, "gu");
  const STRAY = /[\uFE0F\u200D\u20E3]/g;
  const MAX = 24;
  let items = [];   // [{c, k, w}] from index.json
  let known = new Set();
  const key = (cluster) => [...cluster].filter((ch) => ch !== "\uFE0F").map((ch) => ch.codePointAt(0).toString(16)).join("-");
  const pic = (k) => `<img class="vx-emo" src="/emoji/${k}.png" alt="" draggable="false">`;

  /** Title text → HTML: known emoji as pictures (glued to the word before, as in the render), other emoji dropped. */
  function emojiHtml(text) {
    text = String(text ?? "");
    let out = "", last = 0, n = 0, prevPic = false;
    const chunk = (s) => { s = s.replace(STRAY, ""); if (s) { out += escapeText(s); prevPic = false; } };
    for (const m of text.matchAll(RE)) {
      chunk(text.slice(last, m.index));
      last = m.index + m[0].length;
      const k = key(m[0]);
      if (!known.has(k) || n >= MAX) continue;
      n++;
      out = out.replace(/[ \t]+$/, "");
      if (out && !out.endsWith("\n")) out += "\u00a0";
      out += pic(k);
      prevPic = true;
    }
    chunk(text.slice(last));
    out = out.replace(/(<img[^>]*>)(?=[^\s<\n\u00a0])/g, "$1 ");
    // the word and its emoji never part at a line break (the render keeps them together too)
    return out.replace(/([^\s<>\u00a0]+)((?:\u00a0<img[^>]*>)+)/g, '<span class="vx-glue">$1$2</span>');
  }

  // ─── The picker: a compact panel with search, next to the title text ───
  function grid(q) {
    q = q.trim().toLowerCase();
    const list = q ? items.filter((it) => it.c === q || it.w.toLowerCase().includes(q)) : items;
    $("vxEmoGrid").innerHTML = list.length
      ? list.map((it) => `<button type="button" class="vx-emo-b" role="option" data-c="${it.c}" title="${escapeText(it.w.split(" ")[0])}">${pic(it.k)}</button>`).join("")
      : `<span class="vx-emo-none">Нічого не знайшов</span>`;
  }
  function insert(ch) {
    const ta = $("vxHookText");
    if (ta.value.length + ch.length > Number(ta.maxLength || 120)) return;
    const a = ta.selectionStart ?? ta.value.length, b = ta.selectionEnd ?? a;
    const before = ta.value.slice(0, a);
    const pad = before && !/\s$/.test(before) ? " " : "";
    ta.setRangeText(pad + ch, a, b, "end");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    ta.dispatchEvent(new Event("change", { bubbles: true }));
    ta.focus();
  }
  function toggle(open) {
    const panel = $("vxEmoPanel"), btn = $("vxEmoBtn");
    if (!panel) return;
    panel.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) { $("vxEmoQ").value = ""; grid(""); $("vxEmoQ").focus(); }
  }
  async function init() {
    try {
      items = await (await Api.fetch("/emoji/index.json", { cache: "force-cache" })).json();
      known = new Set(items.map((it) => it.k));
    } catch { items = []; known = new Set(); }
    if (!$("vxEmoBtn")) return;
    $("vxEmoBtn").addEventListener("click", () => toggle($("vxEmoPanel").hidden));
    $("vxEmoQ").addEventListener("input", (e) => grid(e.target.value));
    $("vxEmoQ").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); toggle(false); $("vxEmoBtn").focus(); } else e.stopPropagation(); });
    $("vxEmoGrid").addEventListener("click", (e) => { const b = e.target.closest("button[data-c]"); if (b) insert(b.dataset.c); });
    document.addEventListener("click", (e) => { if (!$("vxEmoPanel").hidden && !e.target.closest(".vx-emo-row")) toggle(false); });
    K.repaintHook && K.repaintHook(); // the set is loaded: pictures instead of nothing
    if (K.st && K.st.opts && K.renderFx) K.renderFx(); // and on the plate
  }
  init();
  return { emojiHtml, key };
};
