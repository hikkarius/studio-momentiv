/* vx/srt.js — «Слова»: replace the clip's subtitle text with the author's own SRT
 * Pure part (window.SrtImport): parse the file, match cues to words by time, make the edits.
 * UI part (VxParts.srt): the drop strip under the lead line and the «Було → Буде» dialog.
 * «Почистити субтитри» (backend subtitle_cleaner.py: Gemini listens to the clip) shows its result in the same dialog.
 * The text goes through the same per-word `edits` as a hand correction, so Ctrl+Z and «Як було» work. */
window.VxParts = window.VxParts || {};
window.SrtImport = (() => {
  const toSec = (h, m, s, ms) => (+h) * 3600 + (+m) * 60 + (+s) + (+String(ms).padEnd(3, "0")) / 1000;

  /** SRT text → [{start, end, text}] (seconds, tags removed). Tolerates BOM, CRLF, "." instead of ",", missing numbers. */
  function parseSrt(raw) {
    const text = String(raw || "").replace(/^﻿/, "").replace(/\r\n?/g, "\n");
    const cues = [];
    const re = /(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})[^\n]*\n([\s\S]*?)(?=\n\s*\n|$)/g;
    let m;
    while ((m = re.exec(text))) {
      const t = m[9].replace(/<[^>]*>/g, "").replace(/\{[^}]*\}/g, "").replace(/\s+/g, " ").trim();
      if (t) cues.push({ start: toSec(m[1], m[2], m[3], m[4]), end: toSec(m[5], m[6], m[7], m[8]), text: t });
    }
    return cues;
  }

  /** The numbers in the file are either from the clip start (what «Скачати SRT» gives) or from the video start. */
  function detectOffset(cues, clipStart, clipLen) {
    if (!cues.length) return 0;
    const lo = Math.min(...cues.map((c) => c.start)), hi = Math.max(...cues.map((c) => c.end));
    return hi > clipLen + 1.5 && lo >= clipStart - 1 ? clipStart : 0;
  }

  /** Split `m` tokens over `n` words in order: more tokens → words take several; fewer → some words go empty (removed). */
  function spread(tokens, n) {
    const m = tokens.length, out = Array.from({ length: n }, () => "");
    if (!n) return out;
    if (m >= n) { for (let k = 0; k < n; k++) out[k] = tokens.slice(Math.floor(k * m / n), Math.floor((k + 1) * m / n)).join(" "); }
    else { for (let j = 0; j < m; j++) out[Math.min(n - 1, Math.round((j + 0.5) * n / m - 0.5))] = tokens[j]; }
    return out;
  }

  /** words: [{id, start, end, word, orig}] (seconds from the clip start). Returns the new text per word id and a summary. */
  function plan(words, cues, offset = 0) {
    const slots = new Map();   // cue index → [word indexes]
    const used = new Set();
    words.forEach((w, i) => {
      const mid = (w.start + (w.end > w.start ? w.end : w.start + 0.2)) / 2;
      let hit = cues.findIndex((c) => mid >= c.start - offset && mid < c.end - offset);
      if (hit < 0) hit = cues.findIndex((c) => mid >= c.start - offset - 0.2 && mid < c.end - offset + 0.2);
      if (hit >= 0) { if (!slots.has(hit)) slots.set(hit, []); slots.get(hit).push(i); used.add(i); }
    });
    const next = {};
    for (const [ci, idx] of slots) {
      const toks = cues[ci].text.split(" ").filter(Boolean);
      spread(toks, idx.length).forEach((t, k) => { next[words[idx[k]].id] = t; });
    }
    const rows = [];
    for (const [ci, idx] of [...slots].sort((a, b) => a[1][0] - b[1][0])) {
      const was = idx.map((i) => words[i].word).filter(Boolean).join(" ");
      rows.push({ t: words[idx[0]].start, was, now: cues[ci].text });
    }
    const changed = words.filter((w) => w.id in next && next[w.id] !== (w.word || "")).length;
    return { next, rows, cues: cues.length, used: slots.size, changed, words: used.size };
  }

  /** Merge the new text into the clip's edits: a word equal to the original gets no edit, an empty one is «removed». */
  function applyTo(edits, words, next) {
    const out = { ...edits };
    for (const w of words) {
      if (!(w.id in next)) continue;
      const t = next[w.id], old = out[w.id] || {};
      if (t === "") out[w.id] = { ...old, w: "", orig: w.orig };
      else if (t === w.orig && old.k === undefined) delete out[w.id];
      else out[w.id] = { ...old, w: t };
    }
    return out;
  }
  return { parseSrt, detectOffset, spread, plan, applyTo };
})();

VxParts.srt = (K) => {
  const { ctx, st, $, escapeText, save } = K;
  let pending = null;   // {name, cues, offset, plan}

  const fmt = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const clipLen = () => { const c = ctx.clip(); return Math.max(0, (c.end_sec || 0) - (c.start_sec || 0)); };

  function show(name, raw) {
    const cues = SrtImport.parseSrt(raw);
    const c = ctx.clip();
    const offset = SrtImport.detectOffset(cues, c.start_sec || 0, clipLen());
    const p = SrtImport.plan(st.words, cues, offset);
    pending = { name, cues, offset, plan: p };
    const sum = $("vxSrtSum"), ok = p.used > 0;
    sum.className = "vx-srt-sum " + (ok ? "ok" : "bad");
    sum.textContent = !cues.length ? "У файлі не знайшов субтитрів. Це точно .srt?"
      : !ok ? `У файлі ${cues.length} рядків, але жоден не потрапляє в цей кліп (0:00 – ${fmt(clipLen())}).`
      : `Знайдено ${cues.length} ${cues.length === 1 ? "рядок" : "рядків"}, у кліп потрапило ${p.used}${offset ? " · час із початку відео" : ""}`;
    $("vxSrtTitle").textContent = `Свої субтитри · ${name}`;
    $("vxSrtRows").innerHTML = ok ? `<div class="h">БУЛО</div><div></div><div class="h">БУДЕ</div>` + p.rows.slice(0, 6).map((r) =>
      `<div class="o">${escapeText(r.was || "—")}</div><div class="ar">→</div><div class="n">${escapeText(r.now)}</div>`).join("")
      + (p.rows.length > 6 ? `<div class="more">…і ще ${p.rows.length - 6}</div>` : "") : "";
    $("vxSrtOk").disabled = !ok || !p.changed;
    $("vxSrtNote").textContent = ok ? (p.changed ? "Слова й стиль лишаються. Змінюється текст. Повернути: Ctrl+Z." : "Текст уже такий самий, міняти нічого.") : "";
    $("vxSrtModal").hidden = false;
    $("vxSrtOk").focus();
  }
  function close() { $("vxSrtModal").hidden = true; pending = null; renderAgain(); }

  /** «Почистити субтитри»: one Gemini request for this clip; the answer is shown as «Було → Буде» before anything changes. */
  const SLOW_SEC = 15;   // an answer usually takes 2–15 s; the server gives up by itself in about a minute
  let cleaning = null;   // the request on its way: { key, n, t0 }
  const failed = new Map();   // why the last cleaning of a clip did not work, until it is asked again
  // Gemini's answer that was closed without «Замінити» stays here (per clip) and opens again with «Правки Gemini», no new request
  const kept = new Map();
  const keptKey = () => { const c = ctx.clip(); return c ? `${ctx.pid()}:${c.clip_index}` : ""; };
  const wordsNow = () => st.words.filter((w) => w.word).map((w) => ({ id: w.id, start: w.start, end: w.end, word: w.raw !== undefined ? w.raw : w.word }));
  function renderAgain() {
    const k = kept.get(keptKey()), b = $("vxCleanAgain");
    b.hidden = !k;
    if (k) b.textContent = `Правки Gemini (${k.r.changed})`;
  }
  function openAgain() {
    const key = keptKey(), k = kept.get(key);
    if (!k) return renderAgain();
    if (JSON.stringify(wordsNow()) !== k.wkey) {
      kept.delete(key);
      renderAgain();
      cleanNote("Субтитри вже змінились, тому ці правки застаріли. Почисть ще раз.", true);
      return;
    }
    showClean(k.r, key);
  }
  const cleanNote = (text, bad) => { const n = $("vxCleanNote"); n.textContent = text; n.classList.toggle("bad", !!bad); };
  const plural = (n, one, few, many) => {
    const d = n % 10, h = n % 100;
    return d === 1 && h !== 11 ? one : d >= 2 && d <= 4 && (h < 12 || h > 14) ? few : many;
  };
  const cleanLabel = (retry) => { $("vxCleanLabel").textContent = retry ? "Спробувати ще раз" : "Почистити субтитри"; };
  function cleanTick() {
    if (!cleaning) return;
    const sec = Math.round((Date.now() - cleaning.t0) / 1000);
    if (cleaning.key !== keptKey()) cleanNote(`Gemini ще слухає кліп №${cleaning.n}…`);
    else cleanNote(`${sec > SLOW_SEC ? "Довше, ніж зазвичай…" : "Gemini слухає кліп…"}${sec ? ` ${sec}\u00a0с` : ""}`);
  }
  async function clean() {
    const c = ctx.clip();
    if (!c || cleaning) return;
    const words = wordsNow(), key = keptKey();
    if (!words.length) { cleanNote("У кліпі немає субтитрів, чистити нічого.", true); return; }
    failed.delete(key);
    cleaning = { key, n: c.clip_index, t0: Date.now() };
    $("vxClean").disabled = true;
    cleanLabel(false);
    cleanTick();
    const tick = setInterval(cleanTick, 1000);
    let r = null;
    try {
      r = await ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/clean-subtitles`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ words }),
      });
      // another clip is open by now: the answer waits under «Правки Gemini» of its own clip
      if (r.changed) kept.set(key, { r, wkey: JSON.stringify(words) });
    } catch (e) {
      failed.set(key, e.message);
    } finally {
      clearInterval(tick);
      cleaning = null;
      $("vxClean").disabled = false;
    }
    if (key !== keptKey() || !r) { resetClean(); return; }
    cleanNote(r.changed ? `Gemini пропонує змінити ${r.changed} ${plural(r.changed, "слово", "слова", "слів")}` : "Gemini не знайшов, що виправити");
    if (r.changed) showClean(r, key);
  }
  /** The line under the button for the clip that is open now: a request on its way, why the last one failed, or the hint. */
  function resetClean() {
    const why = failed.get(keptKey());
    cleanLabel(!!why && !cleaning);
    if (cleaning) cleanTick();
    else cleanNote(why || "ШІ звірить текст зі звуком кліпу", !!why);
    renderAgain();
  }
  function showClean(r, key) {
    pending = { plan: { next: r.next, changed: r.changed }, cleanKey: key };
    const sum = $("vxSrtSum");
    sum.className = "vx-srt-sum ok";
    sum.textContent = `Виправлено ${r.rows.length} ${plural(r.rows.length, "рядок", "рядки", "рядків")} із ${r.words} слів`;
    $("vxSrtTitle").textContent = "Почистити субтитри · за звуком";
    $("vxSrtRows").innerHTML = `<div class="h">БУЛО</div><div></div><div class="h">БУДЕ</div>` + r.rows.slice(0, 8).map((row) =>
      `<div class="o">${escapeText(row.was || "—")}</div><div class="ar">→</div><div class="n">${escapeText(row.now || "— (прибрати)")}</div>`).join("")
      + (r.rows.length > 8 ? `<div class="more">…і ще ${r.rows.length - 8}</div>` : "");
    $("vxSrtOk").disabled = false;
    $("vxSrtNote").textContent = "Таймінг слів і стиль лишаються. Повернути: Ctrl+Z.";
    $("vxSrtModal").hidden = false;
    $("vxSrtOk").focus();
  }
  async function load(file) {
    if (!file) return;
    if (file.size > 2e6) { show(file.name, ""); return; }
    show(file.name, await file.text());
  }
  function apply() {
    if (!pending || !pending.plan.changed) return close();
    if (pending.cleanKey) kept.delete(pending.cleanKey);   // applied: nothing left to reopen
    st.opts.edits = SrtImport.applyTo(st.opts.edits || {}, st.words, pending.plan.next);
    for (const w of st.words) {
      if (!(w.id in pending.plan.next)) continue;
      const e = st.opts.edits[w.id];
      w.word = !e ? w.orig : e.w === "" ? "" : e.w;
      delete w.raw;   // the shown text is the new one now (Ctrl+Z compares with it)
    }
    st.capKey = "";
    close();
    save();
    K.renderWordChips();
  }
  function wireSrt() {
    const drop = $("vxSrtDrop"), file = $("vxSrtFile");
    $("vxSrtPick").addEventListener("click", () => file.click());
    file.addEventListener("change", () => { const f = file.files[0]; file.value = ""; load(f); });
    for (const ev of ["dragenter", "dragover"]) drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); });
    for (const ev of ["dragleave", "drop"]) drop.addEventListener(ev, () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); load(e.dataTransfer.files[0]); });
    $("vxSrtOk").addEventListener("click", apply);
    $("vxClean").addEventListener("click", clean);
    $("vxCleanAgain").addEventListener("click", openAgain);
    $("vxSrtCancel").addEventListener("click", close);
    $("vxSrtX").addEventListener("click", close);
    $("vxSrtModal").addEventListener("pointerdown", (e) => { if (e.target === $("vxSrtModal")) close(); });
    $("vxSrtModal").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } });
  }
  return { wireSrt, resetClean };
};
