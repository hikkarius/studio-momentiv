/**
 * clip_check.js — the tab «Перевірка» on step 2: is the clip ready to be published?
 * The AI's «Ризик бану», and the checks made here without the AI: swear and delicate words with sound and in the title, text under the
 * buttons of the social app, a silent start, the length. Nothing is changed without a click.
 */
function ClipCheck(E) {
  const { $, st, clip, pid, api, esc, toast, fmtS } = E;
  const NET = { tiktok: "TikTok", reels: "Reels", shorts: "Shorts", fb: "Facebook" };
  const SLOW_START = 1.5; // seconds of silence before the first word
  const MAX_LEN = 180;    // Reels and Shorts take up to 3 minutes
  let more = null;        // are the reasons open: {key, open}, else by the level
  let zone = { key: "", hit: null }; // a frame with covered text stays noticed until the clip or its look changes
  let title = { key: "", words: [], text: "" }; // what is wrong with the title on the video, and how it looks starred out
  let drawn = "";

  const shown = () => !document.querySelector('#edVx .vx-pane[data-t="post"]').hidden && !$("edVx").hidden;
  const sec = (s) => s.toFixed(1).replace(".", ",");
  const btn = (a, label, title = "") => `<button type="button" class="ed-btn" data-a="${a}"${title ? ` title="${title}"` : ""}>${label}</button>`;
  const icon = (id) => `<svg class="i" aria-hidden="true"><use href="#${id}"/></svg>`;

  // ─── «Ризик бану» ───
  const vxOpts = (c) => (typeof Vertical !== "undefined" && Vertical.state().opts) || c.vertical_opts || {};
  /** The title the viewer sees on the video, "" when it is switched off. */
  const shownTitle = (c) => { const o = vxOpts(c); return o.hook ? o.hook_text || c.title || "" : ""; };
  /** A fingerprint of everything the AI reads: with another one the saved score is about an older clip. */
  function stateOf(c) {
    const r = (list) => list.map(([a, b]) => [Number(a).toFixed(2), Number(b).toFixed(2)]);
    const text = JSON.stringify([r([[c.start_sec, c.end_sec]]), r(E.cutsOf(c)), r(E.mutesOf(c)), shownTitle(c), c.caption || "", c.hashtags || [],
      Object.entries(vxOpts(c).edits || {}).filter(([, e]) => e && ("w" in e || e.s)).map(([id, e]) => [id, e.w, !!e.s]).sort()]);
    let h = 5381;
    for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
    return `${h.toString(36)}-${text.length}`;
  }
  const outdated = (c) => !!(c.ban_risk && c.ban_risk.score != null && c.ban_risk.state && c.ban_risk.state !== stateOf(c));
  const WHERE = { subtitles: "у субтитрах", title: "у заголовку", post: "в описі" };
  let riskDrawn = "";   // the clip and whether its score is outdated, as drawn
  const asking = new Set(); // clips the AI is reading now: the button stays busy after leaving the tab and coming back
  const askKey = (c) => `${pid()}:${c.clip_index}`;
  function renderRisk() {
    drawRisk();
    const c = clip(), b = c && asking.has(askKey(c)) && $("vxRisk") && $("vxRisk").querySelector("[data-a='risk']");
    if (b) { b.disabled = true; b.textContent = "ШІ читає…"; }
  }
  function drawRisk() {
    const c = clip(), el = $("vxRisk");
    if (!c || !el) return;
    const r = c.ban_risk && c.ban_risk.score != null ? c.ban_risk : null;
    const old = outdated(c), again = icon("i-refresh") + (r && !old ? "Ще раз" : "Оцінити");
    riskDrawn = `${c.clip_index}:${old}`;
    if (old) {
      const s = Math.max(0, Math.min(100, Number(r.score) || 0));
      el.innerHTML = `<div class="vx-risk-h"><div class="vx-dial old" style="--v:${Math.max(3, s)}" role="img" aria-label="Стара оцінка ${s} зі 100"><span>${s}</span></div><div><b>Кліп змінено</b><p>Ця оцінка була до змін. Натисни «Оцінити», щоб побачити нову.</p></div>${btn("risk", again)}</div>`;
      return;
    }
    if (!r) {
      el.innerHTML = `<div class="vx-risk-h"><div class="vx-dial">${icon("i-shield")}</div><div><b>Ризик бану</b><p>ШІ прочитає текст кліпу, заголовок і хештеги та скаже, чи не різатимуть охоплення.</p></div>${btn("risk", again)}</div>`;
      return;
    }
    const score = Math.max(0, Math.min(100, Number(r.score) || 0));
    const reasons = (r.reasons || []).map((x) => `<li><b>${esc(x.topic)}</b>${WHERE[x.where] ? ` ${WHERE[x.where]}` : ""}${x.quote ? ` «${esc(x.quote)}»` : ""}: ${esc(x.why)}${x.fix ? ` <i>→ ${esc(x.fix)}</i>` : ""}</li>`).join("");
    const key = `${c.clip_index}:${score}`, open = more && more.key === key ? more.open : r.level !== "low";
    const has = reasons || r.advice;
    el.innerHTML = `<div class="vx-risk-h"><div class="vx-dial ${esc(r.level)}" style="--v:${Math.max(3, score)}" role="img" aria-label="Ризик ${score} зі 100"><span>${score}</span></div>
        <div><b>Ризик бану ${esc(String(r.label || r.level).toLowerCase())}</b>${r.before != null && r.before !== r.score ? `<small>було ${esc(String(r.before))}</small>` : ""}${r.summary ? `<p>${esc(r.summary)}</p>` : ""}</div>${btn("risk", again)}</div>`
      + (has ? `<button type="button" class="vx-fold-b" data-a="more" aria-expanded="${open}"><span class="vx-chev" aria-hidden="true">${icon("i-chev")}</span><span><b>Чому і що зробити</b></span></button>` : "")
      + (has && open ? `${reasons ? `<ul>${reasons}</ul>` : ""}${r.advice ? `<p class="adv"><b>Що зробити:</b> ${esc(r.advice)}</p>` : ""}<div class="ed-small">Це порада, не гарантія: правила платформ змінюються.</div>` : "");
  }

  async function assess() {
    const c = clip(), key = c && askKey(c);
    if (!c || asking.has(key)) return;
    asking.add(key);
    renderRisk();
    try {
      await E.settled(); // the server must already have the last edits
      const state = stateOf(c);
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/ban-risk`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: shownTitle(c), state }),
      });
      c.ban_risk = d.risk;
    } catch (e) { toast(e.message, true); }
    asking.delete(key);
    if (clip() === c) renderRisk();
  }

  // ─── The checks ───
  const mid = (w) => (w.start + w.end) / 2;
  const inside = (list, t) => list.some(([a, b]) => t >= a && t <= b);
  /** The clip's words that stay in it (not in a cut piece). */
  const words = (c) => { const cuts = E.cutsOf(c); return st.words.filter((w) => mid(w) >= c.start_sec && mid(w) <= c.end_sec && !inside(cuts, mid(w))); };
  /** A moment of the source video as a moment of the finished clip. */
  const at = (c, t) => Math.max(0, E.cutsOf(c).reduce((s, [a, b]) => s - Math.max(0, Math.min(t, b) - a), t - c.start_sec));
  const loud = (c) => { const m = E.mutesOf(c), on = E.muteTopics(); return words(c).filter((w) => w.flag && (!w.topic || on.includes(w.topic)) && !inside(m, mid(w))); };

  function wordsRow(c) {
    const L = st.wordsLang;
    if (!L) return ["", "Шукаю небезпечні слова…", ""];
    if (!L.any || !st.words.length) return ["", "Слова не перевірено", "Для цього відео немає тексту"];
    const bad = loud(c);
    if (bad.length) {
      const list = bad.slice(0, 3).map((w) => `«${esc(w.word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, ""))}» на ${fmtS(at(c, w.start))}`).join(", ");
      const n = bad.length, d = n % 10, h = n % 100;
      const t = d === 1 && h !== 11 ? "небезпечне слово" : d >= 2 && d <= 4 && (h < 12 || h > 14) ? "небезпечні слова" : "небезпечних слів";
      return ["bad", `${n} ${t} зі звуком`, list + (n > 3 ? ` і ще ${n - 3}` : ""), btn("mute", "Заглушити", "Звук цих слів зникне, картинка лишиться. Повернути: Ctrl+Z")];
    }
    if (!L.known) return ["", "Слова цією мовою не перевіряю", "Мат і заборонене шукає «Ризик бану» вище"];
    const cut = E.cutsOf(c), m = E.mutesOf(c).filter(([a, b]) => !cut.some(([x, y]) => x <= (a + b) / 2 && y >= (a + b) / 2)).length;
    return ["ok", "Небезпечних слів зі звуком немає", m ? `Без звуку: ${m}` : "Мату й заборонених слів не знайдено"];
  }

  /** The title on the video is asked about once for every new text; no row while it has nothing to star out. */
  function titleRow(c) {
    const text = shownTitle(c);
    if (!text || !st.wordsLang) return null;
    const ask = { text, lang: st.wordsLang.lang, topics: E.muteTopics() }, key = JSON.stringify(ask);
    if (title.key !== key) {
      title = { key, words: [], text };
      api("/api/swear-text", { method: "POST", headers: { "Content-Type": "application/json" }, body: key })
        .then((d) => { if (title.key === key) { title = { key, ...d }; renderChecks(); } })
        .catch((e) => Api.note("The title was not checked", e));
    }
    if (!title.words.length) return null;
    return ["bad", "Небезпечне в заголовку", title.words.slice(0, 3).map((w) => `«${esc(w)}»`).join(", "), btn("star", "Зірочками", `Стане: ${esc(title.text)}`)];
  }

  function zoneRow(c) {
    const own = window.VxSafe.get(), net = own || "tiktok", o = (typeof Vertical !== "undefined" && Vertical.state().opts) || {};
    const key = JSON.stringify([c.clip_index, net, own, o]);
    if (zone.key !== key) zone = { key, hit: null };
    const now = window.VxSafe.covered(net);
    if (now !== null) zone.hit = zone.hit || now;
    if (zone.hit === null) return ["", `Кнопки ${NET[net]}`, "Увімкни відео: на цьому кадрі тексту немає"];
    if (!zone.hit) return ["ok", `Кнопки ${NET[net]} нічого не закривають`, "Перевірено на кадрах, які були на телефоні"];
    return ["bad", `Текст заходить під кнопки ${NET[net]}`, own ? "Посунь субтитри чи заголовок або зменш їх" : "Увімкни безпечну зону, щоб бачити де саме", own ? "" : btn("zone", "Показати")];
  }

  function startRow(c) {
    const w = words(c)[0];
    if (!st.wordsLang || !w) return null;
    const t = at(c, w.start);
    return t <= SLOW_START ? ["ok", "Починається одразу", `Перше слово на ${sec(t)} с`]
      : ["bad", `Тиша на початку ${sec(t)} с`, "За цей час глядач може погортати далі", btn("cut", "Підрізати", "Відкриє цей кліп на монтажному столі")];
  }

  function lengthRow(c) {
    const s = E.playLen(c), t = `Довжина ${E.durLabel(s)}`;
    return s <= MAX_LEN ? ["ok", t, "Підходить для TikTok, Reels і Shorts"] : ["bad", t, "Reels і Shorts беруть до 3 хвилин"];
  }

  function renderChecks() {
    const c = clip(), el = $("vxChecks");
    if (!c || !el || !shown()) return;
    if (riskDrawn && riskDrawn !== `${c.clip_index}:${outdated(c)}` && !$("vxRisk").querySelector("button:disabled")) renderRisk();
    const html = [wordsRow(c), titleRow(c), zoneRow(c), startRow(c), lengthRow(c)].filter(Boolean).map(([s, t, d, b]) =>
      `<div class="vx-ck ${s}" role="listitem"><i aria-hidden="true">${s === "ok" ? "✓" : s === "bad" ? "!" : "·"}</i><div><b>${t}</b>${d ? `<small>${d}</small>` : ""}</div>${b || ""}</div>`).join("");
    if (html === drawn && el.childElementCount) return; // a button under the mouse must not be replaced for nothing
    drawn = html;
    el.innerHTML = html;
  }

  async function mute() {
    const c = clip(), bad = loud(c);
    if (!bad.length) return;
    const add = bad.map((w) => { const [a, b] = E.wordCore(w); return [Math.max(c.start_sec, a), Math.min(c.end_sec, b), w.flag]; });
    st.mutedOn2 = `${pid()}:${c.clip_index}`; // Ctrl+Z here brings the sound back (Editor.muteKey)
    const kept = E.savedMutes(c).filter(([a, b]) => !add.some(([x, y]) => x < b && y > a)); // saved marks stay (saving switches them on)
    await E.saveMutes(c, [...kept, ...add].sort((x, y) => x[0] - y[0]), bad.length === 1 ? "Слово без звуку" : `Без звуку: ${bad.length}`);
    renderChecks();
  }

  function init() {
    $("vxRisk").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-a]");
      if (!b) return;
      if (b.dataset.a === "risk") { assess(); return; }
      more = { key: `${clip().clip_index}:${Math.max(0, Math.min(100, Number(clip().ban_risk.score) || 0))}`, open: b.getAttribute("aria-expanded") !== "true" };
      renderRisk();
      $("vxRisk").querySelector("[data-a='more']").focus({ preventScroll: true });
    });
    $("vxChecks").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-a]");
      if (!b) return;
      if (b.dataset.a === "mute") mute();
      if (b.dataset.a === "star") { Vertical.setTitle(title.text); renderChecks(); }
      if (b.dataset.a === "zone") { window.VxSafe.set("tiktok"); renderChecks(); }
      if (b.dataset.a === "cut") E.setMode("table");
    });
    const fold = $("vxPostFold"), KEY = "studio-vx-post-open";
    const open = (on) => { fold.setAttribute("aria-expanded", String(on)); $("vxPostBody").hidden = !on; };
    try { open(localStorage.getItem(KEY) === "1"); } catch (_) { open(false); }
    fold.addEventListener("click", () => {
      const on = fold.getAttribute("aria-expanded") !== "true";
      open(on);
      try { localStorage.setItem(KEY, on ? "1" : "0"); } catch (_) { /* no storage */ }
    });
    setInterval(renderChecks, 600); // the text on the phone changes while the clip plays
  }

  return { init, render() { renderRisk(); renderChecks(); } };
}
