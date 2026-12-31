/* vx/music.js — «Музика»: a quiet track under the speech
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.music = (K) => {
  const ctx = K.ctx;
  const { st, save, escapeText, $ } = K;
  // ─── «Музика»: a quiet track under the speech ───────────────────────────────
  const MZ_DEF = { on: false, track: null, vol: 25, speed: 100, start: 0, duck: true };
  const mzOf = (o) => ({ ...MZ_DEF, ...((o && o.music) || {}) });
  const mz = { lib: [], mine: [], loaded: false, audio: null, sample: null, mood: "" };
  const MZ_MINE = "Мої";
  const mzMood = (t) => (t.id.startsWith("up:") ? MZ_MINE : t.mood || "");
  /** Changes the clip's music through fn(m), then saves. */
  function setMusic(fn) {
    const m = mzOf(st.opts);
    fn(m);
    st.opts.music = m;
    renderMusic();
    save();
  }
  async function loadMusic() {
    try {
      const r = await Api.fetch("/api/music");
      const j = await r.json();
      mz.lib = j.library || [];
      mz.mine = j.mine || [];
      mz.loaded = true;
    } catch (e) { mz.loaded = false; Api.note("Music did not load", e); }
    renderMusic();
  }
  const mzName = (id) => ((mz.lib.concat(mz.mine)).find((t) => t.id === id) || {}).name || "";
  const mzTile = (t) => {
    const id = escapeText(t.id), playing = mz.sample && mz.sample.dataset.id === t.id;
    return `<button type="button" class="mz-t" role="radio" data-id="${id}" aria-checked="false" title="${escapeText(t.name)} · ${escapeText(mzMood(t))}${t.author ? ` · ${escapeText(t.author)}` : ""}${t.seconds ? ` · ${mzLabel("start", t.seconds)}` : ""}"><span class="mz-play" data-play="${id}" title="Послухати" aria-label="Послухати">${playing ? "❚❚" : "▶"}</span><b>${escapeText(t.name)}</b></button>`;
  };
  const MZ_NONE = '<button type="button" class="mz-t none" role="radio" data-id="" aria-checked="false"><span class="mz-no" aria-hidden="true">⊘</span><b>Без музики</b></button>';
  const mzUrl = (id) => `/api/music/file?id=${encodeURIComponent(id)}`;
  function stopSample() {
    if (mz.sample) { mz.sample.pause(); mz.sample = null; }
    document.querySelectorAll(".mz-play").forEach((e) => { e.textContent = "▶"; });
  }
  function playSample(id) {
    const same = mz.sample && mz.sample.dataset.id === id;
    stopSample();
    if (same) return;
    ctx.video().pause();
    const a = new Audio(mzUrl(id));
    a.dataset.id = id;
    a.volume = Math.max(0.2, mzOf(st.opts).vol / 100);
    a.addEventListener("ended", stopSample);
    a.play().catch(() => ctx.toast("Не вдалося увімкнути трек.", true));
    mz.sample = a;
    const b = document.querySelector(`.mz-play[data-play="${CSS.escape(id)}"]`);
    if (b) b.textContent = "❚❚";
  }
  /** The track under the preview: follows the clip's video (the finished clip also ducks it under speech, here it does not). */
  function syncMusic(force = false) {
    const m = mzOf(st.opts), v = ctx.video();
    const on = m.on && m.track && !$("edVx").hidden;
    if (!on) { if (mz.audio) { mz.audio.pause(); } return; }
    if (!mz.audio || mz.audio.dataset.id !== m.track) {
      if (mz.audio) mz.audio.pause();
      mz.audio = new Audio(mzUrl(m.track));
      mz.audio.dataset.id = m.track;
      mz.audio.loop = true;
      force = true;
    }
    const a = mz.audio;
    a.volume = Math.max(0, Math.min(1, m.vol / 100));
    a.playbackRate = Math.max(0.5, Math.min(2, m.speed / 100));
    if (v.paused) { a.pause(); return; }
    const want = m.start + Math.max(0, v.currentTime - ctx.clip().start_sec) * (m.speed / 100);
    const dur = a.duration || 0;
    const target = dur ? want % dur : want;
    if (force || Math.abs(a.currentTime - target) > 0.6) { try { a.currentTime = target; } catch (_) { /* media not ready yet */ } }
    if (a.paused) a.play().catch(() => { /* stopped before it began */ });
  }
  /** The moods over the list, in the library's order; «Мої» only when there are own tracks. */
  function renderMoods(all) {
    const moods = [...new Set(all.map(mzMood).filter(Boolean))];
    if (!moods.includes(mz.mood)) mz.mood = "";
    $("mzMoods").hidden = moods.length < 2;
    $("mzMoods").innerHTML = ["", ...moods].map((g) => `<button type="button" data-mood="${escapeText(g)}" aria-pressed="${g === mz.mood}">${escapeText(g || "Усі")}</button>`).join("");
  }
  function buildMusic() {
    $("mzMoods").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      mz.mood = b.dataset.mood;
      stopSample();
      renderMusic();
      $("mzMoods").querySelector('[aria-pressed="true"]').focus();
    });
    $("mzTracks").addEventListener("click", (e) => {
      const play = e.target.closest(".mz-play");
      if (play) { e.stopPropagation(); playSample(play.dataset.play); return; }
      const t = e.target.closest(".mz-t");
      if (t) { stopSample(); setMusic((m) => { m.on = !!t.dataset.id; if (m.on) m.track = t.dataset.id; }); }
    });
    const sl = (id, key) => {
      const r = $(id), n = $(`${id}V`);
      r.addEventListener("input", () => setMusic((m) => { m[key] = Number(r.value); }));
      n.addEventListener("focus", () => n.select());
      n.addEventListener("keydown", (e) => { if (e.key === "Enter") n.blur(); });
      n.addEventListener("change", () => {  // typed: «40», «0,85» or «1:20», as the box shows it
        const v = mzParse(key, n.value);
        if (Number.isFinite(v)) { r.value = v; r.dispatchEvent(new Event("input")); }
        n.value = mzLabel(key, Number(r.value));
      });
    };
    sl("mzVol", "vol"); sl("mzSpeed", "speed"); sl("mzStart", "start");
    $("mzDuck").addEventListener("change", (e) => setMusic((m) => { m.duck = e.target.checked; }));
    $("mzPick").addEventListener("click", () => $("mzFile").click());
    $("mzFile").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await Api.fetch("/api/music/upload", { method: "POST", body: fd });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || r.statusText);
        if (mz.mood) mz.mood = MZ_MINE;  // the new track must be in sight
        await loadMusic();
        setMusic((m) => { m.track = j.id; m.on = true; });
      } catch (err) { ctx.toast("Не вдалося додати трек: " + err.message, true); }
    });
    $("mzDel").addEventListener("click", async () => {
      const id = mzOf(st.opts).track;
      if (!id || !id.startsWith("up:")) return;
      if (!(await askConfirm(`Видалити твій трек «${mzName(id)}»? Кліпи, де він обраний, лишаться без музики.`, { ok: "Видалити", danger: true }))) return;
      try {
        const r = await Api.fetch("/api/music/" + encodeURIComponent(id), { method: "DELETE" });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || r.statusText);
        await loadMusic();
        setMusic((m) => { m.track = null; m.on = false; });
      } catch (err) { ctx.toast("Не вдалося видалити: " + err.message, true); }
    });
    ["play", "pause", "seeked", "timeupdate"].forEach((ev) => ctx.video().addEventListener(ev, () => syncMusic(ev === "seeked")));
    loadMusic();
  }
  const mzLabel = (key, v) => (key === "vol" ? `${v}%` : key === "speed" ? `${(v / 100).toFixed(2).replace(".", ",")}×` : `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`);
  function mzParse(key, text) {
    const [a, b] = text.replace(",", ".").split(":").map(parseFloat);
    if (key === "start") return b === undefined ? a : a * 60 + b;
    return key === "speed" && a <= 5 ? Math.round(a * 100) : a;
  }
  function renderMusic() {
    if (!st.opts || !$("mzTracks")) return;
    const m = mzOf(st.opts);
    const on = !!(m.on && m.track);
    const all = mz.lib.concat(mz.mine);
    renderMoods(all);
    $("mzTracks").innerHTML = all.length ? MZ_NONE + all.filter((t) => !mz.mood || mzMood(t) === mz.mood).map(mzTile).join("") : `<div class="mz-empty">${mz.loaded ? "Немає треків. Додай свій кнопкою нижче." : "Завантажую треки…"}</div>`;
    document.querySelectorAll(".mz-t").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.id === (on ? m.track : ""))));
    // another clip or track: bring the chosen one into the list's window (only the list moves, not the page)
    const box = $("mzTracks"), cur = box.querySelector('[aria-checked="true"]'), key = `${ctx.clip().start_sec}|${m.track}|${mz.mood}`;
    if (cur && box.clientHeight && mz.shown !== key) {
      mz.shown = key;
      if (cur.offsetTop < box.scrollTop || cur.offsetTop + cur.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTop = cur.offsetTop - (box.clientHeight - cur.offsetHeight) / 2;
    }
    $("mzSet").hidden = !on;
    const set = (id, key) => { const r = $(id), n = $(`${id}V`); if (document.activeElement !== r) r.value = m[key]; if (document.activeElement !== n) n.value = mzLabel(key, Number(m[key])); };
    set("mzVol", "vol"); set("mzSpeed", "speed"); set("mzStart", "start");
    $("mzDuck").checked = m.duck !== false;
    $("mzDel").hidden = !on || !(m.track || "").startsWith("up:");
    const badge = $("vxMusicBadge");
    badge.hidden = !(m.on && m.track);
    badge.textContent = `♪ ${mzName(m.track) || "музика"} · ${m.vol}%`;
    syncMusic();
  }

  return { buildMusic, renderMusic };
};
