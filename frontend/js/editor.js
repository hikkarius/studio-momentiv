/**
 * editor.js — «Монтажний стіл»: step rail on the left (Крок 1 / Крок 2), player and side panel, clip strip at the bottom.
 * Watch a clip, set its status (Нове → В роботі → Виконано, or Не беру) from the status menu, move on.
 * The four status tiles at the top count the clips and choose which «shelf» the strip at the bottom shows. Right under the video sits the clip track:
 * the words laid out on time, draggable bracket edges, drag anywhere else to scrub, and a word menu
 * (start / end / listen). The playhead never leaves the clip: to hear more, move a bracket.
 * Clips are numbered by their place in the video (№1 = earliest), the same in the list and the strip.
 * Depends on app.js globals: resetStudioState, loadRecentProjects, retryAnalysisForCurrentProject,
 * escapeHtml; and on theme.js (StudioTheme).
 */
const Editor = (() => {
  const $ = (id) => document.getElementById(id);
  const st = {
    project: null, clips: [], cur: -1, filter: "new", vxFilter: "keep", anchor: 0, tab: "text", sort: "score", mode: "table",
    words: [], wordsFor: null, tr: { foreign: false, titles: {}, clips: {} }, stopAt: null, backToStart: false, trim: null,
    zoom: { lo: 0, hi: 1 }, zoomManual: false, levels: null, restored: [], cutMode: false, muteMode: false, newcut: null, cdrag: null, mdrag: null, drag: null, scrub: null, mapDrag: null, pop: null,
  };
  const MIN_LEN = 3;

  // ─── Helpers ───────────────────────────────────────────────────────────────
  const fmt = (s) => { s = Math.max(0, s); const m = Math.floor(s / 60); const x = s - m * 60; return `${m}:${x < 10 ? "0" : ""}${x.toFixed(1).replace(".", ",")}`; }; // Ukrainian decimal comma
  const fmtS = (s) => { s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const esc = (s) => (typeof escapeHtml === "function" ? escapeHtml(String(s ?? "")) : String(s ?? ""));
  const pid = () => encodeURIComponent(st.project.id);
  const clip = () => st.clips[st.cur];
  const video = () => $("edVideo");
  const len = (c) => c.end_sec - c.start_sec;
  /** Ukrainian plural: plural(21, "пауза", "паузи", "пауз"). */
  const plural = (n, one, few, many) => (n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many);
  const isStory = (c) => !!c && c.kind === "story";
  const inParts = (c) => isStory(c) && c.story_view === "parts";
  const durLabel = (s) => (s >= 60 ? fmtS(s) : `${Math.round(s)} с`);
  const clipsWord = (n) => plural(n, "кліп", "кліпи", "кліпів");
  /** Where «Частина 2» of a story starts: the saved cut, or the middle until the studio sends one. */
  const splitOf = (c) => {
    const s = Number(c.split_sec);
    return Number.isFinite(s) && s > c.start_sec + 1 && s < c.end_sec - 1 ? s : (c.start_sec + c.end_sec) / 2;
  };
  const STORY_PART_MIN = 15;
  const overlapSec = (a, b) => Math.max(0, Math.min(a.end_sec, b.end_sec) - Math.max(a.start_sec, b.start_sec));
  /** A short clip counts as «inside» a long story when at least half of it plays there. */
  const isInside = (c, s) => !isStory(c) && isStory(s) && c.review_status !== "drop" && s.review_status !== "drop" && overlapSec(c, s) >= len(c) / 2;
  const storyOf = (c) => (c && !isStory(c) ? st.clips.find((s) => isInside(c, s)) || null : null);
  const insideOf = (s) => (isStory(s) ? st.clips.filter((c) => isInside(c, s)) : []);
  /** The pieces of one cut-up story (same story_group), by time; [] when the clip is alone. */
  const groupOf = (c) => (c && c.story_group ? st.clips.filter((o) => o.story_group === c.story_group).sort((a, b) => a.start_sec - b.start_sec) : []);
  const partOf = (c) => { const m = groupOf(c); return m.length > 1 ? { k: m.indexOf(c) + 1, n: m.length, m } : null; };
  const MERGE_MAX_GAP = 10, MERGE_MAX_LEN = 240; // twin of db.merge_neighbour
  /** The clip next in time (forward) or before it that can be glued to c: close enough, and not too long together. */
  function mergeNeighbour(c, forward) {
    const rest = st.clips.filter((o) => o !== c && (forward ? o.start_sec >= c.start_sec : o.start_sec < c.start_sec));
    rest.sort((x, y) => (forward ? x.start_sec - y.start_sec : y.start_sec - x.start_sec));
    const n = rest[0];
    if (!n) return null;
    const [a, b] = forward ? [c, n] : [n, c];
    if (b.start_sec - a.end_sec > MERGE_MAX_GAP || glueLayout(a, b).reduce((t, [x, y]) => t + y - x, 0) > MERGE_MAX_LEN) return null;
    return n;
  }
  /** Twin of db.glue_layout: the pieces two clips (each maybe glued already) play once glued; gaps up to 10 s play too. */
  function glueLayout(a, b) {
    const own = (c) => { const p = gluePieces(c); return p.length ? p.map((x) => [x.start, x.end]) : [[c.start_sec, c.end_sec]]; };
    const out = [];
    [...own(a), ...own(b)].sort((x, y) => x[0] - y[0] || x[1] - y[1]).forEach(([x, y]) => {
      if (out.length && x <= out[out.length - 1][1] + MERGE_MAX_GAP) out[out.length - 1][1] = Math.max(out[out.length - 1][1], y);
      else out.push([x, y]);
    });
    return out;
  }
  const MERGE_MAX_SPAN = 1800; // twin of db.merge_problem
  /** Why c and o cannot be glued (any two clips of the video), in Ukrainian; null when they can. */
  function mergeProblem(c, o) {
    const pcs = glueLayout(c, o);
    if (pcs[pcs.length - 1][1] - pcs[0][0] > MERGE_MAX_SPAN) return "забагато відео між ними";
    if (pcs.reduce((t, [x, y]) => t + y - x, 0) > MERGE_MAX_LEN) return "разом понад 4 хв";
    return null;
  }
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  /** «Склеїти з іншим кліпом…»: a list of the video's other clips by time; a click glues. Opens where the state menu was. */
  function openMergePick(target, box, all = false) {
    const m = $("edMergePick");
    m.replaceChildren();
    const h = document.createElement("h4");
    const rest = st.clips.filter((o) => o !== target);
    const same = all ? rest : rest.filter((o) => shelfOf(o) === shelfOf(target)); // by default: the clips on the same shelf («В роботі» with «В роботі»)
    const shelf = { keep: "В роботі", "": "Нові", reserve: "Запас", done: "Виконані", drop: "Не беру" }[shelfOf(target) === "new" ? "" : shelfOf(target)];
    h.textContent = all ? `Склеїти №${target.num} з… (усі кліпи відео)` : `Склеїти №${target.num} з… (${shelf})`;
    m.append(h);
    same.sort((x, y) => x.start_sec - y.start_sec).forEach((o) => {
      const why = mergeProblem(target, o);
      const gap = o.start_sec >= target.end_sec ? o.start_sec - target.end_sec : target.start_sec >= o.end_sec ? target.start_sec - o.end_sec : 0;
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("role", "menuitem");
      b.dataset.i = String(o.clip_index);
      b.disabled = !!why;
      const n = document.createElement("span"); n.className = "mp-n"; n.textContent = `№${o.num}`;
      const t = document.createElement("span"); t.className = "mp-t";
      const tt = document.createElement("b"); tt.textContent = o.title || "Без назви";
      const sm = document.createElement("small");
      sm.textContent = `${clock(o.start_sec)}–${clock(o.end_sec)} · ${why ? "не вийде: " + why : gap > MERGE_MAX_GAP ? `проміжок ${Math.round(gap)} с вирізається` : "поруч"}`;
      t.append(tt, sm);
      b.append(n, t);
      m.append(b);
    });
    if (!all && same.length < rest.length) {
      const more = document.createElement("button");
      more.type = "button";
      more.dataset.all = "1";
      more.setAttribute("role", "menuitem");
      const mt = document.createElement("span"); mt.className = "mp-t";
      const mb = document.createElement("b"); mb.textContent = same.length ? "Показати всі кліпи відео" : `Немає інших кліпів зі статусом «${shelf}» — показати всі`;
      const ms = document.createElement("small"); ms.textContent = `ще ${rest.length - same.length} з іншими статусами`;
      mt.append(mb, ms);
      more.append(mt);
      m.append(more);
    }
    m.hidden = false;
    st.mergeBox = box;
    const w = m.offsetWidth, hh = m.offsetHeight;
    m.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - w - 8))}px`;
    m.style.top = `${Math.max(8, Math.min(box.top, window.innerHeight - hh - 8))}px`;
    st.mergeFrom = target;
    (m.querySelector("button:not(:disabled)") || m).focus?.({ preventScroll: true });
  }
  function closeMergePick() { const m = $("edMergePick"); if (m) { m.hidden = true; st.mergeFrom = null; } }
  /** Split or glue a clip, then reload the video's clips and open the first piece. */
  async function reshape(url, body, msg, pick = null) {
    DropReason.cancel();
    closeStatusMenu();
    leaveTitle();
    flushTrim();
    try {
      await Promise.all([st.histSave, st.patching, st.muteSave, st.marking]); // the server splits what is on the screen, not what was there before the last edit
      const opened = clip()?.clip_index;
      const before = (await api(`/api/projects/${pid()}/clip-rows`)).rows; // for «Повернути» / Ctrl+Z
      const d = await api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const idx = pick ?? (d.clip || d.clips[0]).clip_index;
      const after = (await api(`/api/projects/${pid()}/clip-rows`)).rows;
      const r = await api(`/api/projects/${pid()}`);
      open(r.project, r.clips, { mode: st.mode, clip: idx, same: true });
      const entry = { shape: true, pid: pid(), before, after, opened, idx, label: msg, tick: ++tick };
      sLog.push(entry);
      sRedo.length = 0;
      toastUndo(msg, () => { const k = sLog.indexOf(entry); if (k >= 0) { sLog.splice(k, 1); sRedo.push(entry); } shapeGo(entry, true); });
    } catch (e) {
      toast("Не вдалося: " + e.message, true);
    }
  }
  const MIN_PIECE = 5; // twin of db.MIN_PIECE
  /** A cut moment pulled to the end of the nearest sentence (within 1.5 s), in the middle of its pause; Alt = exact. */
  function snapCut(t) {
    let best = null;
    st.words.forEach((w, j) => {
      if (!/[.!?…]["»”)]*$/.test(String(w.word || "").trim())) return;
      const nx = st.words[j + 1];
      const at = nx ? w.end + Math.min(0.6, Math.max(0, nx.start - w.end)) / 2 : w.end;
      if (Math.abs(at - t) <= 1.5 && (!best || Math.abs(at - t) < Math.abs(best - t))) best = at;
    });
    return Math.round((best ?? t) * 100) / 100;
  }
  /** «Розділити на частини»: the open clip becomes two clips of one story (Ч1 | Ч2) at time t. Only from a menu, never by S. */
  function cutAt(t, exact = false) {
    const c = clip();
    if (!c) return;
    const at = exact ? Math.round(t * 100) / 100 : snapCut(t);
    if (at - c.start_sec < MIN_PIECE || c.end_sec - at < MIN_PIECE) { toast(`Розріз має бути не ближче ${MIN_PIECE} с до краю кліпу.`, true); return; }
    reshape(`/api/projects/${pid()}/clips/${c.clip_index}/split`, { at: [at] }, `✂ Розрізано на ${fmt(at)}`, c.clip_index);
  }

  // ─── Pieces of a clip, like in CapCut: S cuts, a click picks a piece, Del deletes it. The clip stays one clip ───
  // c.splits: moments of the cuts (they take nothing out); c.removed: deleted pieces [[a, b], ...]. Both are kept apart
  // from the pauses (c.cuts), so no tempo and no switch ever brings a deleted piece back.
  const MIN_BIT = 0.3; // the shortest piece S can make
  /** The deleted pieces inside the clip's bounds (twin of db.removed_pieces). */
  const removedPieces = (c) => (c?.removed || []).map(([a, b]) => [Math.max(a, c.start_sec), Math.min(b, c.end_sec)]).filter(([a, b]) => b > a).sort((x, y) => x[0] - y[0]);
  /** What is out of the clip for good: the seams of a glued clip and the deleted pieces, joined when they touch. */
  const goneOf = (c) => mergeCuts([...seamsOf(c), ...removedPieces(c)]);
  /** The pieces that stay, in time order: [{ a, b }]. One piece = the clip was never cut. */
  function piecesOf(c) {
    const out = [];
    let from = c.start_sec;
    for (const [a, b] of [...goneOf(c), [c.end_sec, c.end_sec]]) {
      if (a - from > 0.05) {
        for (const t of [...(c.splits || [])].sort((x, y) => x - y)) if (t > from + 0.05 && t < a - 0.05) { out.push({ a: from, b: t }); from = t; }
        out.push({ a: from, b: a });
      }
      from = b;
    }
    return out;
  }
  const marksOf = (c) => { const p = piecesOf(c); return p.slice(1).filter((x, k) => Math.abs(p[k].b - x.a) < 0.01).map((x) => x.a); };
  /** The picked piece, or null. */
  function pickedPiece(c = clip()) {
    if (!c || !st.piece || st.piece.c !== c) return null;
    const p = piecesOf(c);
    return p.length > 1 ? p.find((x) => st.piece.at >= x.a && st.piece.at < x.b) || null : null;
  }
  function pickPiece(t) {
    const c = clip();
    const hit = c && t != null && piecesOf(c).length > 1 && t >= c.start_sec && t < c.end_sec;
    if (!hit && !st.piece) return;
    st.piece = hit ? { c, at: t } : null;
    renderTrack();
  }
  /** Where S cuts: never through a word, and at the end of a sentence when one ends within 0.6 s. Silence stays exact. */
  function snapPiece(t) {
    const gap = (j) => { const w = st.words[j], nx = st.words[j + 1]; return nx ? w.end + Math.min(0.6, Math.max(0, nx.start - w.end)) / 2 : w.end; };
    let best = null;
    st.words.forEach((w, j) => { if (/[.!?…]["»”)]*$/.test(String(w.word || "").trim()) && Math.abs(gap(j) - t) <= 0.6 && (best == null || Math.abs(gap(j) - t) < Math.abs(best - t))) best = gap(j); });
    const j = st.words.findIndex((w) => t > w.start && t < w.end);
    if (best == null && j >= 0) best = j > 0 && t - st.words[j].start < st.words[j].end - t ? gap(j - 1) : gap(j);
    return Math.round((best ?? t) * 100) / 100;
  }
  function cutPiece(t, exact = false) {
    const c = clip();
    if (!c) return;
    if (t <= c.start_sec || t >= c.end_sec) { toast("Постав плеєр усередині кліпу, де розрізати.", true); return; }
    const fits = (x) => piecesOf(c).some((p) => x - p.a >= MIN_BIT && p.b - x >= MIN_BIT);
    const raw = Math.round(t * 100) / 100, at = exact || !fits(snapPiece(t)) ? raw : snapPiece(t);
    if (!fits(at)) { toast("Тут уже є розріз або край кліпу.", true); return; }
    st.piece = null;
    savePieces(c, { splits: [...(c.splits || []), at].sort((x, y) => x - y) }, "розріз", `✂ Розрізано на ${fmt(at)} · клік по шматку вибирає його`);
  }
  const cutHere = (exact = false) => cutPiece(video().currentTime, exact);
  /** Saves the cuts and deleted pieces; `undo` shows «↶ Повернути» in the message. */
  async function savePieces(c, fields, label, msg, undo = false) {
    const was = { splits: c.splits || [], removed: c.removed || [] };
    Object.assign(c, fields);
    commit(c, label);
    const mine = histOf(c).base;
    redrawPieces(c);
    if (msg) { if (undo) toastUndo(msg, () => { if (clip() === c && histOf(c).base === mine) historyGo(true); }); else toast(msg); }
    flushTrim();
    const url = `/api/projects/${pid()}/clips/${c.clip_index}`;
    const save = (st.histSave || Promise.resolve()).then(() => api(url, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(fields),
    })).then(() => { if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip(); }).catch((e) => {
      if (histOf(c).base === mine) { Object.assign(c, was); histOf(c).undo.pop(); histOf(c).base = snapOf(c); redrawPieces(c); }
      toast("Не вдалося зберегти: " + e.message, true);
    });
    st.histSave = save; // one after another: a quick S, S, Del reaches the server in that order
    await save;
  }
  function redrawPieces(c) {
    if (clip() !== c) return;
    renderDetails(); renderTrack(); renderList(); renderWords(); renderPauses();
    renderTc();
  }
  /** Del: the picked piece leaves the clip and its neighbours close up. At the clip's own edge the edge simply moves. */
  function deletePiece() {
    const c = clip(), p = pickedPiece(c);
    if (!c || !p) return;
    const all = piecesOf(c), k = all.findIndex((x) => x.a === p.a), sec = p.b - p.a;
    if (len(c) - goneOf(c).reduce((s, [a, b]) => s + b - a, 0) - sec < MIN_LEN) { toast(`У кліпі має лишитися щонайменше ${MIN_LEN} с`, true); return; }
    st.piece = null;
    const glued = gluePieces(c).find((g) => Math.abs(g.start - p.a) < 0.02 && Math.abs(g.end - p.b) < 0.02);
    if (glued) { reshape(`/api/projects/${pid()}/clips/${c.clip_index}/drop-piece`, { piece: glued.k }, `🗑 Кліп ${glued.k} прибрано`, c.clip_index); return; }
    const pt = partOf(c), msg = `🗑 Шматок видалено · −${fmt1(sec)} с`;
    const undo = () => { if (clip() === c) historyGo(true); };
    // the inner border of a part stays where it is (the next part starts there): such a piece is deleted like a middle one
    if (k === 0 && Math.abs(p.a - c.start_sec) < 0.01 && (!pt || pt.k === 1)) { if (setBounds(all[1].a, c.end_sec, { label: "видалено шматок" })) toastUndo(msg, undo); return; }
    if (k === all.length - 1 && Math.abs(p.b - c.end_sec) < 0.01 && (!pt || pt.k === pt.n)) { if (setBounds(c.start_sec, all[k - 1].b, { label: "видалено шматок" })) toastUndo(msg, undo); return; }
    savePieces(c, { removed: mergeCuts([...(c.removed || []), [p.a, p.b]]) }, "видалено шматок", msg, true);
    seek(all[k + 1] ? p.b : p.a);
  }
  function restorePiece(k) {
    const c = clip(), x = c && removedPieces(c)[k];
    if (!x) return;
    savePieces(c, { removed: (c.removed || []).filter(([a, b]) => b <= x[0] || a >= x[1]) }, "повернуто шматок", `Шматок повернуто · +${fmt1(x[1] - x[0])} с`);
  }
  /** Takes the span [a, b] out of the clip («Викинути цю фразу», «Своя вирізка»). */
  const cutOut = (c, a, b, msg) => {
    if (len(c) - goneOf(c).reduce((s, [x, y]) => s + y - x, 0) - (b - a) < MIN_LEN) { toast(`У кліпі має лишитися щонайменше ${MIN_LEN} с`, true); return; }
    savePieces(c, { removed: mergeCuts([...(c.removed || []), [a, b]]) }, "видалено шматок", msg, true);
  };
  /** The «map of the story» above the track: one segmented line, a block per part, the open one solid gold. */
  function renderStoryRibbon(c) {
    const R = $("edStoryRibbon"), pt = partOf(c);
    R.hidden = !pt;
    if (!pt) { R.innerHTML = ""; return; }
    const a = pt.m[0].start_sec, tot = pt.m[pt.n - 1].end_sec - a;
    R.innerHTML = pt.m.map((o, k) => `<button type="button" class="rb${o === c ? " on" : ""}" data-go="${st.clips.indexOf(o)}" style="flex:${Math.max(o.end_sec - o.start_sec, 1)} 1 0" title="${o === c ? "Відкрита частина" : "Відкрити цю частину"}"><b>Частина ${k + 1} з ${pt.n}</b><span>${fmtS(len(o))}</span></button>`).join("")
      + `<i class="rbt">⛓ Одна історія · ${fmtS(tot)}</i>`;
  }
  /** The × on a seam: glue the two parts on its sides into one clip. */
  function mergeSeam(a, b) {
    const first = st.clips.find((o) => o.clip_index === a), c = clip();
    if (!first) return;
    reshape(`/api/projects/${pid()}/clips/${a}/merge`, { with_index: b }, "Склеєно в один кліп", c && (c.clip_index === b ? a : c.clip_index));
  }
  function moveSeam(x) {
    const d = st.sdrag;
    const A = st.clips.find((o) => o.clip_index === d?.a), B = st.clips.find((o) => o.clip_index === d?.b);
    if (!A || !B) return;
    const t = Math.max(A.start_sec + MIN_PIECE, Math.min(B.end_sec - MIN_PIECE, trackTime({ clientX: x })));
    d.t = Math.round(t * 100) / 100;
    d.el.style.left = `${((tv(d.t) - st.zoom.lo) / (st.zoom.hi - st.zoom.lo)) * 100}%`;
    d.el.querySelector("em").firstChild.nodeValue = `✂ ${fmt(d.t)}`;
  }
  async function finishSeam() {
    const d = st.sdrag, c = clip();
    st.sdrag = null;
    if (!d || d.t == null || !c) { renderTrack(); return; }
    await reshape(`/api/projects/${pid()}/clips/${d.a}/seam`, { next_index: d.b, at: d.t }, `✂ Межу пересунуто на ${fmt(d.t)}`, c.clip_index);
  }
  /** Shift over the track: a hint where a click would cut (the end of the nearest sentence). */
  function showCutTip(e) {
    const T = $("edTrack"), tip = $("edCutTip");
    const on = e.shiftKey && !e.target.closest(".seam, .hd, .split, .ch, .mh, .sp, .rm");
    T.classList.toggle("cutting", on);
    if (!tip) return;
    if (!on) { tip.hidden = true; return; }
    const t = e.altKey ? trackTime(e) : snapPiece(trackTime(e));
    tip.textContent = `✂ Клац — розрізати тут · ${fmt(t)}`;
    tip.style.left = `${e.clientX + 12}px`;
    tip.style.top = `${e.clientY - 34}px`;
    tip.hidden = false;
  }
  const clipLink = (c) => `<button type="button" class="ed-golink" data-go="${st.clips.indexOf(c)}">№${c.num} «${esc(c.title)}»</button>`;

  function toast(msg, err = false) {
    if (err && Api.isOffline()) return; // the «Студія не відповідає» bar already says it
    const t = $("edToast");
    t.textContent = msg;
    delete t.dataset.job;
    t.classList.toggle("err", !!err);
    t.classList.remove("act"); // the layout of «… · Повернути»
    t.classList.add("on");
    clearTimeout(t._h);
    t._h = setTimeout(() => { t.classList.remove("on"); showWide(); }, err ? 4000 : 1800);
  }

  const api = Api.json;

  // ─── Numbering & ordering ──────────────────────────────────────────────────
  /** №N = place in the video. Computed once per open, so trimming never renumbers clips. */
  function assignNumbers() {
    [...st.clips.keys()].sort((a, b) => st.clips[a].start_sec - st.clips[b].start_sec).forEach((i, k) => { st.clips[i].num = k + 1; });
  }
  /** The score shown everywhere: the clip's place among this video's clips (99 best … 40 worst), not the raw AI number. */
  const scoreOf = (c) => (c.rank_score ?? c.virality_score ?? 0);
  const byScore = () => [...st.clips.keys()].sort((a, b) => scoreOf(st.clips[b]) - scoreOf(st.clips[a]) || st.clips[a].num - st.clips[b].num);
  const byTime = () => [...st.clips.keys()].sort((a, b) => st.clips[a].num - st.clips[b].num);
  const ordered = () => (st.sort === "time" ? byTime() : byScore());
  // Why the audience liked a clip (hints the AI got; set for stream recordings)
  const SIGNALS = {
    loud: ["😂 реакція залу", "Тут різко голосніше: сміх, оплески або крик"],
    chat: ["💬 чат вибухнув", "Під час стріму тут різко побільшало повідомлень у чаті"],
  };
  /** Clip statuses, like a todo list. '' = Нове, keep = В роботі, done = Виконано, drop = Не беру. */
  const STATUS = { "": "Нове", keep: "В роботі", done: "Виконано", drop: "Не беру" };
  const SHELVES = ["new", "keep", "done", "drop", "reserve"];
  /** «Запас»: weaker clips the AI found; they wait there so «Вірусні» shows only the best ones. */
  const shelfOf = (c) => c.review_status || (c.reserve ? "reserve" : "new");
  const TIER = { top: '<span class="ed-tier top" title="Серед найкращих кліпів цього відео">🔥 Топ</span>', good: '<span class="ed-tier good" title="Краще за половину кліпів цього відео">Добре</span>' };
  /** The open shelf: step 2 has its own (it starts on «В роботі»). */
  const shelfNow = () => (st.mode === "vx" ? st.vxFilter : st.filter);
  const matches = (c) => shelfOf(c) === st.filter;
  const kb = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} КБ` : n < 1024 ** 3 ? `${Math.round(n / 1024 ** 2)} МБ` : `${(n / 1024 ** 3).toFixed(1).replace(".", ",")} ГБ`);
  const visible = () => ordered().filter((i) => matches(st.clips[i]));

  // ─── Rendering ─────────────────────────────────────────────────────────────
  /** On step 2 the strip lists the kept clips (all of them while nothing is kept yet). */
  function stripClips() {
    if (st.mode !== "vx") return visible();
    if (st.vxFilter !== "keep") return byTime().filter((i) => shelfOf(st.clips[i]) === st.vxFilter);
    const kept = byTime().filter((i) => st.clips[i].review_status === "keep");
    return kept.length ? kept : byTime().filter((i) => st.clips[i].review_status !== "drop");
  }

  /** Step 2 while no clip is «В роботі»: an explanation instead of the phone. */
  const vxEmpty = () => st.mode === "vx" && !!st.project && st.vxFilter === "keep" && !st.clips.some((c) => c.review_status === "keep");

  /**
   * Pictures of the clips: only the cards in view (and near it), two at a time. A picture of a 4K video takes the
   * server seconds, and the browser keeps six connections: asked all at once, they hold up the video itself.
   */
  const thumbs = { ready: new Set(), busy: new Set(), wait: [], seen: null };
  function thumbNext() {
    while (thumbs.busy.size < 2 && thumbs.wait.length) {
      const img = thumbs.wait.shift(), url = img.dataset.thumb;
      if (!img.isConnected) continue; // the list was drawn again: its new card asks for itself
      if (thumbs.busy.has(url)) continue; // the same picture is on its way: when it comes, every card with it is filled
      thumbs.busy.add(url);
      const load = new Image();
      const end = (ok) => {
        thumbs.busy.delete(url);
        if (ok) thumbs.ready.add(url);
        $("edList").querySelectorAll("img[data-thumb]").forEach((el) => {
          if (el.dataset.thumb !== url) return;
          if (ok) el.src = url; else el.remove();
        });
        thumbNext();
      };
      load.onload = () => end(true);
      load.onerror = () => end(false);
      load.src = url;
    }
  }
  function watchThumbs(L) {
    thumbs.seen?.disconnect();
    thumbs.wait = [];
    thumbs.seen = new IntersectionObserver((es) => {
      es.forEach((e) => {
        const at = thumbs.wait.indexOf(e.target);
        if (e.isIntersecting && at < 0) thumbs.wait.push(e.target);
        else if (!e.isIntersecting && at >= 0) thumbs.wait.splice(at, 1); // scrolled past: not needed now
      });
      thumbNext();
    }, { root: L, rootMargin: "200px" });
    L.querySelectorAll("img[data-thumb]").forEach((img) => {
      if (thumbs.ready.has(img.dataset.thumb)) img.src = img.dataset.thumb; // from the browser's cache
      else thumbs.seen.observe(img);
    });
  }

  /** «24.12 о 11:50»: when the clip was last downloaded in this shape, "" = never, or its bounds moved since (the file is another clip). */
  function savedAt(c, shape = "9x16") {
    const f = ((c && c.downloads) || {})[shape];
    if (!f || Math.abs(f.start - c.start_sec) > 0.05 || Math.abs(f.end - c.end_sec) > 0.05) return "";
    const d = new Date(f.at * 1000), two = (n) => String(n).padStart(2, "0");
    return `${two(d.getDate())}.${two(d.getMonth() + 1)} о ${two(d.getHours())}:${two(d.getMinutes())}`;
  }
  /** «скачано» in the bottom line of a card, the same on both steps: the 9:16 is in the folder; «16:9» = only the clean clip is. */
  function savedTag(c) {
    const tall = savedAt(c), wide = savedAt(c, "16x9");
    if (!tall && !wide) return "";
    const tip = [tall && `Вертикальне 9:16 скачано ${tall}`, wide && `Чистий кліп 16:9 скачано ${wide}`].filter(Boolean).join("\n");
    // one line of the card has room for the short sign only beside «не беру» and the story chip
    const short = c.review_status === "drop" || (tall && (isStory(c) || storyOf(c)));
    const text = !tall ? "⬇ 16:9" : c.start_sec >= 3600 ? "скачано" : "⬇ скачано";
    return `<span class="ed-saved" title="${tip}">${short ? "⬇" : text}</span>`;
  }
  /** A file has just been saved (downloads.js): a video (9:16 or the clean 16:9) or an archive of them marks its clips at once. */
  async function onDownloaded(url) {
    const one = /^\/api\/projects\/([^/]+)\/clips\/(\d+)\/(vertical|download)\b/.exec(url), zip = /^\/api\/vertical-jobs\/\w+(?=\/file)/.exec(url);
    let of = one && one[1], made = one ? [Number(one[2])] : [], shape = one && one[3] === "download" ? "16x9" : "9x16";
    if (zip) {
      const job = await api(zip[0]).catch(() => null); // which clips got into the archive
      if (job) { of = encodeURIComponent(job.project_id); made = job.made || []; shape = job.format; }
    }
    if (!made.length || !st.project || of !== pid()) return;
    st.clips.forEach((c) => { if (made.includes(c.clip_index)) c.downloads = { ...c.downloads, [shape]: { at: Date.now() / 1000, start: c.start_sec, end: c.end_sec } }; });
    renderList();
  }

  function renderList() {
    const L = $("edList");
    const hadFocus = L.contains(document.activeElement); // the rebuild must not drop the keyboard to <body>
    L.innerHTML = "";
    const vis = stripClips();
    const lis = new Map();
    vis.forEach((i) => {
      const c = st.clips[i];
      const r = c.review_status || "";
      const li = document.createElement("li");
      li.className = "ed-row" + (r === "drop" ? " dropped" : "") + (st.menuClip === c ? " ctx" : "") + (savedAt(c) ? " saved" : "");
      li.tabIndex = 0;
      li.dataset.i = i;
      li.setAttribute("aria-current", String(i === st.cur));
      li.title = [c.title, trTitle(c)].filter(Boolean).join("\n"); // the card shows one line of each when there is a translation
      const html = (pc) => `<div class="ed-th"><img data-thumb="/api/projects/${pid()}/clips/${c.clip_index}/thumbnail?s=${Math.round(c.start_sec * 10)}${pc ? `&at=${pc.start.toFixed(1)}` : ""}" alt="" draggable="false">
          <span class="ed-num">${pc ? `Кліп ${pc.k}/${pc.n}` : `№${c.num}`}</span>${partOf(c) ? `<span class="ed-part" title="Частина ${partOf(c).k} з ${partOf(c).n} однієї історії">Ч${partOf(c).k}/${partOf(c).n}</span>` : ""}<span class="ed-dur">${durLabel(pc ? pc.end - pc.start : playLen(c))}</span>${TIER[c.tier] || ""}${r === "keep" ? '<span class="ed-ok" title="В роботі">✓</span>' : ""}</div>
        <div class="ed-rb"><div class="ed-rt">${pc && pc.k > 1 ? "⛓ Продовження" : esc(c.title)}</div>${!(pc && pc.k > 1) && trTitle(c) ? `<div class="ed-rtu">${esc(trTitle(c))}</div>` : ""}
        <div class="ed-rm"><span>${pc ? fmtS(pc.start) : isStory(c) && !partOf(c) ? `<span class="ed-story-chip" title="Довга історія">📖 ${inParts(c) ? "×2" : "ціла"}</span>`
          : storyOf(c) ? `<span class="ed-in-chip" title="Цей момент є в довгій історії №${storyOf(c).num}">📖 є в №${storyOf(c).num}</span>` : fmtS(pc ? pc.start : c.start_sec)}${r === "drop" ? " · не беру" : ""}</span>${pc && pc.k > 1 ? "" : savedTag(c)}${pc && pc.k > 1 ? "" : `<span class="s" title="Місце серед кліпів цього відео (ШІ дав ${esc(c.virality_score)})">★ ${esc(scoreOf(c))}</span>`}</div></div>`;
      li.innerHTML = html(null);
      const pcs = gluePieces(c);
      if (pcs.length > 1) li._pieces = pcs.map((pc, k) => { const x = li.cloneNode(false); x.innerHTML = html(pc); x.dataset.piece = String(k + 1); return x; });
      // step 2 with nothing in work: a clip opens on step 1, where it can be taken «В роботі»
      const pick = () => { if (vxEmpty()) setMode("table"); select(i); showStage(); };
      li.addEventListener("click", pick);
      li.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); pick(); } });
      (li._pieces || []).forEach((x) => {
        x.addEventListener("click", pick);
        x.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); pick(); } });
      });
      lis.set(i, li);
    });
    // the pieces of one cut-up story stand together in one gold frame (in step 2 too)
    const done = new Set();
    vis.forEach((i) => {
      if (done.has(i)) return;
      const g = groupOf(st.clips[i]).map((m) => st.clips.indexOf(m)).filter((j) => lis.has(j));
      if (g.length < 2 && lis.get(i)?._pieces) { // clips glued together: the pieces stand in one gold frame, any of them opens the clip
        done.add(i);
        const pcs = lis.get(i)._pieces, w = document.createElement("li");
        w.className = "ed-grp";
        w.innerHTML = `<div class="ed-grp-lab">⛓ Склеєно · ${pcs.length} ${clipsWord(pcs.length)} в одному · разом ${durLabel(playLen(st.clips[i]))}</div><ul class="ed-grp-cards"></ul>`;
        pcs.forEach((x) => w.querySelector("ul").appendChild(x));
        L.appendChild(w);
        return;
      }
      if (g.length < 2) { done.add(i); L.appendChild(lis.get(i)); return; }
      const wrap = document.createElement("li");
      wrap.className = "ed-grp";
      wrap.innerHTML = `<div class="ed-grp-lab">⛓ Одна історія · ${g.length} ${plural(g.length, "частина", "частини", "частин")} · разом ${fmtS(g.reduce((a, j) => a + len(st.clips[j]), 0))}</div><ul class="ed-grp-cards"></ul>`;
      g.forEach((j) => { done.add(j); wrap.querySelector("ul").appendChild(lis.get(j)); });
      L.appendChild(wrap);
    });
    L.classList.toggle("has-grp", !!L.querySelector(".ed-grp"));
    watchThumbs(L);
    if (!vis.length) {
      const empty = { new: "Вірусних кліпів не лишилось: усі розібрано.", keep: "У роботі поки нічого. Познач кліп «В роботі» в меню статусу.",
        done: "Виконаних ще немає.", drop: "Відкинутих кліпів немає.", reserve: "У запасі порожньо." };
      L.innerHTML = `<li class="ed-empty">${st.mode === "vx" && st.vxFilter === "keep" ? "Тут поки порожньо." : empty[shelfNow()]}</li>`;
    }
    const anyKept = st.clips.some((c) => c.review_status === "keep");
    $("edVx").classList.toggle("is-empty", vxEmpty());
    $("vxEmpty").hidden = !vxEmpty();
    $("editor").classList.toggle("vx-none", !anyKept);
    $("edStripTitle").textContent = "Кліпи";
    const note = document.querySelector("#editor .ed-vx-note");
    note.textContent = anyKept ? "" : "Клік по кліпу відкриє його на кроці 1.";

    SHELVES.forEach((f) => {
      $(`edCnt_${f}`).textContent = st.clips.filter((c) => shelfOf(c) === f).length;
      document.querySelector(`#edShelves [data-f="${f}"]`).setAttribute("aria-pressed", String(shelfNow() === f));
    });
    const cur = clip();
    $("edShelfNote").textContent = cur && !matches(cur) && st.mode !== "vx" ? `№${cur.num} тепер на полиці «${shelfName(shelfOf(cur))}»` : "";
    if (hadFocus) (L.querySelector('[aria-current="true"]') || L.querySelector(".ed-row") || $("edShelves").querySelector('[aria-pressed="true"]'))?.focus({ preventScroll: true });
    renderProgress();
    if (typeof Vertical !== "undefined") Vertical.paintPick(); // the circles of «Вибрати кілька» on the new cards
    updateScroll();
  }

  /** Header bar and the step counters: how many clips are reviewed and kept. */
  function renderProgress() {
    const kept = st.clips.filter((c) => c.review_status === "keep").length;
    const seen = st.clips.filter((c) => c.review_status).length;
    $("edCntPick").textContent = `${kept} ${clipsWord(kept)}`;
    const mini = $("editor").classList.contains("rail-mini");
    const allSeen = seen === st.clips.length && st.clips.length > 0;
    const b1 = document.querySelector('#edMode [data-m="table"]');
    b1.classList.toggle("done", allSeen && st.mode === "vx");
    $("edStep1").textContent = allSeen && st.mode === "vx" ? (mini ? `✓ ${kept}` : `✓ в роботі ${kept}`) : (mini ? `${seen}/${st.clips.length}` : `розібрано ${seen} з ${st.clips.length}`);
    $("edStep2").textContent = mini ? String(kept) : `в роботі ${kept}`;
    Recheck.badge();
  }

  function updateScroll() {
    const L = $("edList");
    const more = L.scrollWidth > L.clientWidth + 4;
    $("edScrollPrev").hidden = !more || L.scrollLeft < 8;
    $("edScrollNext").hidden = !more || L.scrollLeft + L.clientWidth >= L.scrollWidth - 8;
  }

  /** On a small window step 1 scrolls and its strip is under the video: a clicked card brings the video back into view. */
  function showStage() {
    if (st.mode === "vx") return;
    const r = $("edScreen").getBoundingClientRect();
    if (r.top < 0) document.querySelector(".ed-stage").scrollIntoView({ block: "start" });
  }

  function scrollToCurrent() {
    const row = $("edList").querySelector('[aria-current="true"]');
    if (!row) return;
    // only sideways inside the strip: scrollIntoView also scrolled the whole editor down on a phone
    const L = $("edList"), lr = L.getBoundingClientRect(), rr = row.getBoundingClientRect();
    if (rr.left < lr.left) L.scrollLeft += rr.left - lr.left - 8;
    else if (rr.right > lr.right) L.scrollLeft += rr.right - lr.right + 8;
  }

  function renderDetails() {
    const c = clip();
    if (!c) return;
    $("edNo").textContent = `№${c.num}`;
    if (document.activeElement !== $("edClipTitle")) $("edClipTitle").textContent = c.title || "";
    $("edScore").innerHTML = c.virality_score != null ? `<span title="Місце серед кліпів цього відео: 99 найкращий, 40 найслабший. ШІ дав ${esc(c.virality_score)}">оцінка ШІ <b>★ ${esc(scoreOf(c))}</b></span>` : "";
    $("edPromote").hidden = !(c.reserve && !c.review_status);
    $("vxNo").textContent = `№${c.num} · ${durLabel(playLen(c))}${inParts(c) ? " · 2 частини" : ""}${gluePieces(c).length > 1 ? ` · ⛓ ${gluePieces(c).length} ${clipsWord(gluePieces(c).length)}` : ""}`;
    $("vxClipNo").textContent = c.title || "";
    ["edStatusT", "vxStatus"].forEach((id) => {
      const b = $(id);
      b.dataset.s = c.review_status || "";
      b.querySelector(".ed-sdot").dataset.s = c.review_status || "";
      b.querySelector(".ed-sbtn-l").textContent = STATUS[c.review_status || ""];
    });
    if (c.review_status === "drop" && c.drop_reason) $("edStatusT").querySelector(".ed-sbtn-l").textContent += ` · ${DropReason.label(c.drop_reason)}`;
    const kept = c.review_status === "keep"; // «✓ В роботі» is the most frequent pick: its own button next to the status menu
    if (kept && document.activeElement === $("edKeep")) $("edGoNext").focus({ preventScroll: true });
    $("edKeep").hidden = kept; // the state by the title says it; the next step is the next clip
    $("edGoNext").classList.toggle("pri", kept);
    const sig = (c.signals || []).filter((k) => SIGNALS[k])
      .map((k) => `<span class="ed-sig" title="${esc(SIGNALS[k][1])}">${esc(SIGNALS[k][0])}</span>`).join("");
    $("edWhy").innerHTML = (sig ? `<span class="ed-sigs">${sig}</span>` : "") + (c.reason ? `<b>Чому:</b> ${esc(c.reason)}` : "");
    $("edWhy").title = c.reason || ""; // one line next to the translation: the whole reason on hover
    renderUnclear(c);
    renderStory(c);
    renderTranslation();
    Check.render();
    $("edStartTc").textContent = fmt(c.start_sec);
    $("edEndTc").textContent = fmt(c.end_sec);
    renderPauses();
    if (document.activeElement !== $("edCaption")) $("edCaption").value = c.caption || "";
    if (document.activeElement !== $("edTags")) $("edTags").value = (c.hashtags || []).join(" ");

    renderTc();
  }

  /** «Без початку незрозуміло»: what the viewer misses and «Почати раніше». Shown while the start is where the AI judged it. */
  function renderUnclear(c) {
    const u = c.unclear || {}, here = (t) => t != null && Math.abs(c.start_sec - t) < 0.3, on = here(u.at);
    $("edUnchecked").hidden = on || !here(u.skipped); // Gemini did not answer about this clip
    $("edUnclear").hidden = !on;
    if (!on) return;
    $("edUnclearWhy").textContent = u.missing || "";
    const b = $("edEarlier"), can = u.start != null && u.start < c.start_sec;
    b.hidden = !can;
    if (can) b.textContent = `Почати раніше · ${Math.max(1, Math.round(c.start_sec - u.start))} с`;
  }

  /** «📖 Довга історія»: the «Ціла | 2 частини» switch above the video. */
  function renderStory(c) {
    const host = storyOf(c);
    $("edInStory").hidden = !host;
    $("edInStory").innerHTML = host
      ? `📖 Цей момент є в довгій історії ${clipLink(host)}. Можна взяти обидва: короткий для охоплення, історію для перегляду до кінця.` : "";
    const whole = isStory(c) && !partOf(c); // parts of a cut-up story have no «Ціла | 2 частини» switch
    $("edStory").hidden = !whole;
    if (!whole) return;
    const cut = splitOf(c);
    const played = playLen(c), first = playPos(c, cut - c.start_sec); // what plays: the cut-out pauses and glued gaps do not count
    $("edStoryWhole").textContent = `${fmtS(played)} одним кліпом`;
    $("edStoryParts").textContent = `${fmtS(first)} + ${fmtS(played - first)}`;
    $("edStoryView").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === (inParts(c) ? "parts" : "whole"))));
    const inner = insideOf(c);
    const innerTxt = !inner.length ? ""
      : (inner.length === 1 ? `Всередині короткий кліп ${clipLink(inner[0])}` : `Всередині короткі кліпи ${inner.map(clipLink).join(", ")}`) + " · позначено на доріжці";
    $("edStoryNote").innerHTML = inParts(c) ? "Тягни ✂ на доріжці, щоб змінити місце розрізу" + (innerTxt ? `. ${innerTxt}` : "")
      : innerTxt || "Shorts і TikTok беруть до 3 хв";
  }

  const storyBody = (c) => ({ view: c.story_view === "parts" ? "parts" : "whole", ...(c.split_sec == null ? {} : { split_sec: c.split_sec }) });
  async function setStory(fields, c = clip(), was = storyBody(c), log = true) {
    if (!isStory(c)) return;
    const here = pid();
    Object.assign(c, fields);
    renderDetails();
    renderTrack();
    renderList();
    try {
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/story`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...(fields.story_view ? { view: fields.story_view } : {}), ...(fields.split_sec != null ? { split_sec: fields.split_sec } : {}) }),
      });
      if (d && d.clip) { c.split_sec = d.clip.split_sec; c.story_view = d.clip.story_view; }
      if (log && here === pid()) { // into the same Ctrl+Z line as the statuses
        sLog.push({ story: true, pid: here, c, before: was, after: storyBody(c), label: was.view !== storyBody(c).view ? "вигляд історії" : "місце розрізу", tick: ++tick });
        sRedo.length = 0;
      }
      if (clip() === c) { renderDetails(); renderTrack(); }
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
      return true;
    } catch (e) {
      c.story_view = was.view;
      c.split_sec = was.split_sec ?? null;
      if (here === pid()) { renderList(); if (clip() === c) { renderDetails(); renderTrack(); } }
      toast("Не вдалося зберегти: " + e.message, true);
      return false;
    }
  }
  /** Ctrl+Z / Ctrl+Y for «Ціла | 2 частини» and the place of the cut. */
  async function storyGo(e, back) {
    const c = live(e.c), to = back ? e.before : e.after, i = st.clips.indexOf(c);
    if (i >= 0 && c !== clip()) select(i);
    const turned = e.before.view !== e.after.view;
    if (await setStory(turned ? { story_view: to.view } : { split_sec: to.split_sec ?? splitOf(c) }, c, storyBody(c), false)) toast(`${back ? "↶ Скасовано" : "↷ Повернуто"}: ${e.label}`);
  }

  function renderTc(t = video().currentTime) {
    const c = clip();
    if (!c) return;
    const inClip = t >= c.start_sec - 0.05 && t <= c.end_sec + 0.05;
    $("edTc").innerHTML = inClip ? `<b>${fmt(playPos(c, Math.max(0, t - c.start_sec)))}</b> / ${fmt(playLen(c))}` : `<b>${fmt(t)}</b> поза кліпом / ${fmt(playLen(c))}`; // what the viewer sees: cut-out parts do not count
  }

  // ─── Ukrainian helper translation (foreign-language videos only; the clip itself stays as is) ───
  const trTitle = (c) => (st.tr.foreign && c && st.tr.titles[String(c.clip_index)]) || "";

  const trBusy = new Set();  // projects whose translation is on its way
  const trAuto = new Set();  // projects whose titles were already asked for by themselves on this page
  const TR_SHOW = "studio-tr-preview";
  let trShow = false;
  try { trShow = localStorage.getItem(TR_SHOW) === "1"; } catch (_) { /* no storage */ }

  async function loadTranslation() {
    st.tr = { foreign: false, titles: {}, clips: {} };
    const key = st.project && st.project.id;
    try {
      const r = await api(`/api/projects/${key}/translation`);
      if (!st.project || st.project.id !== key) return;
      st.tr = { foreign: !!r.foreign, titles: r.titles || {}, clips: r.clips || {} };
    } catch (e) { Api.note("Translation did not load", e); }
    Recheck.langKnown();
    renderList();
    renderTranslation();
    // a video opened for the first time (or searched again): all titles in one request, without a click
    const missing = st.clips.filter((c) => !trTitle(c)).length;
    if (st.tr.foreign && missing && missing * 2 >= st.clips.length && !trAuto.has(key)) {
      trAuto.add(key);
      runTranslate(null, true);
    }
  }

  async function runTranslate(clipIndex, auto = false, force = false) {
    const key = st.project.id;
    if (trBusy.has(key)) return;
    trBusy.add(key);
    st.tr.note = "";
    renderTranslation();
    const here = () => st.project && st.project.id === key;
    try {
      const r = await api(`/api/projects/${key}/translate`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(clipIndex == null ? {} : { clip_index: clipIndex, force }),
      });
      if (here()) st.tr = { foreign: true, titles: r.titles || {}, clips: r.clips || {} };
    } catch (e) {
      if (!auto) toast(e.message, true);
      else if (here()) st.tr.note = e.message; // nobody asked for it, so no red toast: a line next to the button
    } finally {
      trBusy.delete(key);
      if (here()) { renderList(); renderTranslation(); }
    }
  }

  /** The translated text with its button; the same on step 1 (id = "ed") and step 3 ("rc"). */
  const trBody = (lines, busy, id) => (lines
    ? `<label class="ed-trshow"><input type="checkbox" id="${id}TrShow"${trShow ? " checked" : ""}> Показувати переклад у прев'ю</label>` +
      `<div class="ed-trrows">${lines.map((l) => `<div class="ed-trl"><button type="button" class="ed-trt" data-t="${l.start}" aria-label="Слухати з ${fmt(l.start)}">${fmt(l.start)}</button><div class="ed-tro">${esc(l.text)}</div><div class="ed-tru">${esc(l.uk)}</div></div>`).join("")}</div>`
    : "") + `<button type="button" class="ed-btn sm" id="${id}TrLines"${busy ? " disabled" : ""}>${busy ? "Перекладаю…" : lines ? "↻ Перекласти ще раз" : "🌐 Переклад тексту українською"}</button>` +
    `<div class="ed-small">Лише підказка для тебе: кліп і субтитри лишаються мовою відео.</div>`;

  /** «🌐 Переклад»: the title in Ukrainian under the clip title, and the spoken lines in the «Текст кліпу» tab. */
  function renderTranslation() {
    const c = clip();
    const box = $("edTr"), body = $("edTrText");
    if (!c || !st.tr.foreign) { box.hidden = true; body.hidden = true; markTrLine(0); return; }
    const t = trTitle(c), busy = trBusy.has(st.project.id), off = busy ? " disabled" : "";
    box.hidden = false;
    box.innerHTML = t ? `<span class="ed-tr-l">🌐 Українською:</span> ${esc(t)}`
      : `<button type="button" class="ed-btn sm" id="edTrTitles"${off}>${busy ? "Перекладаю…" : "🌐 Перекласти заголовки українською"}</button>` +
        (st.tr.note ? ` <span class="ed-small">${esc(st.tr.note)}</span>` : "");
    const lines = st.tr.clips[String(c.clip_index)];
    body.hidden = false;
    body.innerHTML = trBody(lines, busy, "ed");
    markTrLine(video().currentTime);
  }

  /** The line spoken now: marked in the list (and kept in sight while playing), and over the video if switched on. */
  function markTrLine(t) {
    const c = clip();
    const lines = (st.tr.foreign && c && st.tr.clips[String(c.clip_index)]) || [];
    markRows(lines, t, "ed", video(), $("edTabText"));
  }
  /** id = "ed" / "rc", the player and the scrolled pane of that step. */
  function markRows(lines, t, id, v, pane) {
    const i = lines.findIndex((l) => t >= l.start && t < l.end), over = $(`${id}TrOver`);
    over.hidden = !trShow || i < 0;
    over.textContent = over.hidden ? "" : lines[i].uk;
    const rows = $(`${id}TrText`).querySelectorAll(".ed-trl"), row = rows[i];
    if (row && row.classList.contains("now")) return;
    rows.forEach((r) => r.classList.toggle("now", r === row));
    if (!row || v.paused) return;
    const p = pane.getBoundingClientRect(), r = row.getBoundingClientRect();
    if (r.top < p.top || r.bottom > p.bottom) pane.scrollTop += r.top - p.top - (p.height - r.height) / 2;
  }

  function renderWords() {
    const W = $("edWords");
    const c = clip();
    if (!st.words.length) {
      W.innerHTML = `<span class="ed-small">Тексту для цього відео не знайдено. Межі можна змінити жовтими краями під відео.</span>`;
      return;
    }
    W.innerHTML = "";
    let first = null, seen = 0;
    const fl = seamsOf(c), rem = removedPieces(c);
    let gone = 0;
    st.words.forEach((w, j) => {
      if (inFold(w.start)) return; // a glued clip: not the words of the video cut out between its pieces
      const k = fl.filter(([, fb]) => w.start >= fb - 0.01).length; // after how many стики
      while (gone < rem.length && w.start >= rem[gone][1] - 0.01) { // a deleted piece: a small mark in its place, a click brings it back
        const [ra, rb] = rem[gone], n = gone++, m = document.createElement("button");
        m.type = "button"; m.className = "ed-wgone"; m.textContent = `✂ −${fmt1(rb - ra)} с`; m.title = "Видалений шматок. Клік: повернути";
        m.addEventListener("click", () => restorePiece(n));
        W.append(m, " ");
      }
      if (k > seen) { seen = k; const m = document.createElement("span"); m.className = "ed-wseam"; m.textContent = `⛓ Кліп ${k + 1}`; W.append(m, " "); }
      const out = w.start < c.start_sec - 0.05 || w.start >= c.end_sec;
      const sp = document.createElement("span");
      sp.className = "ed-w" + (out ? " out" : "");
      sp.textContent = w.word;
      sp.dataset.j = j;
      sp.title = out ? "Поза кліпом: клік, щоб почати чи закінчити тут" : `Клік: почати чи закінчити цим словом. Подвійний клік: слухати з ${fmt(w.start)}`;
      sp.addEventListener("click", (ev) => wordClick(j, ev));
      sp.addEventListener("dblclick", () => wordListen(j));
      W.appendChild(sp);
      W.appendChild(document.createTextNode(" "));
      if (!out && !first) first = sp;
    });
    const body = $("edTabText");
    if (first && !body.hidden) body.scrollTop = Math.max(0, first.offsetTop - body.offsetTop - 120);
  }

  // the clip's text is the only tab left on step 1: the post moved to step 2, tab «Перевірка»
  function renderTabs() { $("edTabText").hidden = false; }

  /** List order: best score first, or as the clips go in the video. Remembered. */
  function setSort(v) {
    st.sort = v === "time" ? "time" : "score";
    try { localStorage.setItem("studio-sort", st.sort); } catch (_) { /* no storage */ }
    document.querySelectorAll("#edSort button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.s === st.sort)));
    if (st.project) renderList();
  }

  // ─── Address ───────────────────────────────────────────────────────────────
  /** The address keeps the open video, step and clip (#v=…&s=2&c=5): F5 comes back to the same place. */
  function writeHash(push = false) {
    if (!st.project || $("editor").hidden) return;
    const p = new URLSearchParams({ v: st.project.id, s: { vx: "2", rc: "3" }[st.mode] || "1" });
    const c = clip();
    if (c) p.set("c", String(c.clip_index));
    const h = "#" + p.toString();
    if (location.hash === h) return;
    try { history[push ? "pushState" : "replaceState"](null, "", h); } catch (_) { /* the address stays as it was */ }
  }
  /** Leaves the video's address (replace: no new step in the browser history). */
  function clearHash(push = false) {
    const v = new URLSearchParams(location.hash.slice(1)).get("v");
    if (!v || (!push && st.project && v !== st.project.id)) return; // the address already points at another video
    try { history[push ? "pushState" : "replaceState"](null, "", location.pathname + location.search); } catch (_) { /* the address stays as it was */ }
  }
  /** Same video, another step or clip (browser «Назад» / «Вперед» inside one video). */
  function go(route) {
    if (!st.project) return;
    if (route.mode !== st.mode) setMode(route.mode);
    const i = route.clip == null ? -1 : st.clips.findIndex((c) => c.clip_index === route.clip);
    if (i >= 0 && i !== st.cur) select(i);
  }

  /** «✂ Монтажний стіл» or «📱 Вертикальні кліпи»: two screens over the same clip list and player. */
  function setMode(m) {
    DropReason.leave();
    FramePeek.stop();
    const was = st.mode;
    st.mode = m === "vx" || m === "rc" ? m : "table";
    if (st.mode !== "rc") { try { localStorage.setItem("studio-mode", st.mode); } catch (_) { /* no storage */ } } // another video never opens on step 3
    document.querySelectorAll("#edMode button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.m === st.mode)));
    const vx = st.mode === "vx";
    document.querySelector("#editor .ed-cols").classList.toggle("vx-mode", vx);
    document.getElementById("editor").classList.toggle("is-vx", vx);
    $("edVx").hidden = !vx;
    if (st.mode === "rc") {
      leaveTitle(); flushTrim(); closePop(); closeStatusMenu(); video().pause();
      Recheck.show();
      renderProgress();
      writeHash();
      return;
    }
    Recheck.hide();
    if (st.project) renderList();
    if (was === "rc" && st.reselect && st.project) { st.reselect = false; select(visible()[0] ?? 0); } // the open clip was taken away by «Повернути»
    if (vx) {
      // step 2 works on the clips «В роботі»: open the first of them unless one is open already
      const list = st.project ? stripClips() : [];
      const c = clip();
      if (list.length && (!c || c.review_status !== "keep") && st.clips[list[0]].review_status === "keep") select(list[0]);
      if (typeof Vertical !== "undefined") Vertical.onShow();
    }
    else if (st.project && clip()) { renderTrack(); }
    writeHash();
  }

  // ─── Trim track ────────────────────────────────────────────────────────────
  /** The track never goes further than this from the clip: no endless grey (dragging a yellow edge moves it along). */
  const ROOM = 40;        // how far the track can be zoomed out around the clip (s on each side)
  const VIEW_PAD = 10;    // the room the track shows when a clip opens
  function computeZoom() {
    const c = clip();
    return { lo: tv(Math.max(0, c.start_sec - ROOM)), hi: tv(Math.min(st.project.duration || c.end_sec + ROOM, c.end_sec + ROOM)) };
  }
  /** What the track shows when a clip opens (and on ⤢): the clip with a little room, so the scrollbar shows there is more. */
  function defaultView() {
    const c = clip(), R = computeZoom();
    const m = groupOf(c), a = tv(m.length > 1 ? m[0].start_sec : c.start_sec), b = tv(m.length > 1 ? m[m.length - 1].end_sec : c.end_sec);
    const pad = Math.min(VIEW_PAD, Math.max(4, (b - a) * 0.25));
    return { lo: Math.max(R.lo, a - pad), hi: Math.min(R.hi, b + pad) };
  }

  // ─── A glued clip on the track: the video cut out between its pieces folds into a narrow «стик» ───
  // The track (st.zoom) counts «track seconds»: real seconds of the video, except that each seam of the open clip
  // takes only FOLD_W of them (a deleted piece: FOLD_CUT, its neighbours close up). tv() turns a moment of the video into track seconds, vt() back; both are monotonic,
  // so every drag and click keeps working in real time.
  const FOLD_W = 0.8, FOLD_CUT = 0.12;
  let foldMemo = { c: null, cuts: null, removed: null, s: 0, e: 0, v: [] };
  function folds() {
    const c = clip();
    if (!c) return [];
    const m = foldMemo;
    if (m.c !== c || m.cuts !== c.cuts || m.removed !== c.removed || m.s !== c.start_sec || m.e !== c.end_sec) {
      const seams = seamsOf(c);
      const v = goneOf(c).map(([a, b]) => [a, b, Math.min(b - a, seams.some(([x]) => x >= a && x < b) ? FOLD_W : FOLD_CUT)]);
      foldMemo = { c, cuts: c.cuts, removed: c.removed, s: c.start_sec, e: c.end_sec, v };
    }
    return foldMemo.v;
  }
  function tv(t) {
    let s = 0;
    for (const [a, b, w] of folds()) {
      if (t >= b) { s += b - a - w; continue; }
      if (t > a) return a - s + (w * (t - a)) / (b - a);
      break;
    }
    return t - s;
  }
  function vt(v) {
    let s = 0;
    for (const [a, b, w] of folds()) {
      const va = a - s;
      if (v <= va) break;
      if (v < va + w) return a + ((v - va) / w) * (b - a);
      s += b - a - w;
    }
    return v + s;
  }
  const inFold = (t) => folds().some(([a, b]) => t > a + 0.01 && t < b - 0.01);

  /** Splits the words into phrases at pauses and sentence ends (a phrase stays under ~6 s, a short sentence joins the next), as [first, last] word indexes. */
  function phrasesOf(words) {
    const out = [];
    const fl = folds();
    let j0 = 0;
    for (let j = 1; j <= words.length; j++) {
      const w = words[j], prev = words[j - 1];
      const brk = !w || w.start - prev.end > 0.5 || w.start - words[j0].start > 6
        || fl.some(([fa, fb]) => (prev.start <= fa && w.start > fa) || (prev.start < fb && w.start >= fb)) // a стик of a glued clip ends a phrase
        || (/[.!?…]$/.test(prev.word.trim()) && prev.end - words[j0].start > 1.5);
      if (brk) { out.push([j0, j - 1]); j0 = j; }
    }
    return words.length ? out : [];
  }

  function renderTrack() {
    const c = clip();
    if (!c) return;
    if (!st.drag && !st.zoomManual) st.zoom = defaultView();
    FramePeek.again();
    const { lo: vlo, hi: vhi } = st.zoom;
    const lo = vt(vlo), hi = vt(vhi); // the view in real seconds of the video (for what is in sight)
    const T = $("edTrack");
    const W = T.clientWidth || 600;
    const p = (t) => ((tv(t) - vlo) / (vhi - vlo)) * 100;
    let h = `<canvas class="wave" aria-hidden="true"></canvas>`;
    const pick = pickedPiece(c);
    $("edDelPiece").disabled = !pick;
    const gp = partOf(c), gA = gp ? gp.m[0].start_sec : 0, gB = gp ? gp.m[gp.n - 1].end_sec : 0;
    // phrase cards (split at pauses), each laid out on time: the text, then its start time; every word is clickable
    const cards = [];
    phrasesOf(st.words).forEach(([j0, j1]) => {
      const a = st.words[j0].start, b = st.words[j1].end;
      cards.push([a, b]);
      if (b < lo || a > hi || inFold((a + b) / 2)) return; // nothing of the video cut out between glued pieces
      const left = p(a), width = Math.max(0.4, p(b) - left);
      const px = (width / 100) * W;
      const inside = a < c.end_sec && b > c.start_sec;
      let inner = "";
      // the first word must fit whole (≈7.5 px a letter + padding); otherwise the card stays empty and the words are in the card above on hover
      const firstFits = px >= 40 && st.words[j0].word.trim().length * 7.5 + 18 <= px;
      if (firstFits) {
        for (let j = j0; j <= j1; j++) inner += `<span class="w" data-j="${j}">${esc(st.words[j].word)}</span> `;
        inner = `<div class="tx">${inner}</div>` + (px >= 56 ? `<small>${fmt(a)}</small>` : "");
      }
      h += `<div class="phr${inside ? " in" : gp && a < gB && b > gA ? " gpart" : ""}${!firstFits ? (px < 26 ? " tiny" : " more") : px < 56 ? " notime" : ""}${pick ? (Math.min(b, pick.b) - Math.max(a, pick.a) >= Math.min(b - a, pick.b - pick.a) / 2 ? " lit" : " away") : ""}" data-a="${a}" data-b="${b}"
        style="left:${left}%;width:calc(${width}% - 3px)" title="${fmt(a)} – ${fmt(b)}">${inner}</div>`;
    });
    // a cut pause: a small square with ✂ between the phrases (a thin line under the words when it is inside a phrase), and a hatched band on the wave
    const gapMark = (a, b, cls, data, title) => {
      const t = (a + b) / 2;
      if (cards.some(([x, y]) => t > x && t < y)) cls += " in";
      const mid = (p(a) + p(b)) / 2, wpx = Math.max(18, ((p(b) - p(a)) / 100) * W - 4);
      return `<div class="cut${cls}" ${data} style="left:calc(${mid}% - ${wpx / 2}px);width:${wpx}px" title="${title}">✂</div>`
        + `<div class="cutw" style="left:${p(a)}%;width:${p(b) - p(a)}%"></div>`;
    };
    const off = !!c.cuts_off;
    savedCuts(c).forEach(([a, b], k) => {
      if (b < lo || a > hi || b - a > MERGE_MAX_GAP) return; // a seam is drawn as a стик below
      if (inFold(a) && inFold(b)) return; // inside a deleted piece
      if (off) { h += gapMark(a, b, " off", `data-k="${k}"`, "Паузи вимкнено. Клік: увімкнути"); return; }
      h += gapMark(a, b, "", `data-k="${k}"`, `Вирізано ${fmt1(b - a)} с. Клік: повернути. Краї можна тягнути`);
      h += `<div class="ch" data-k="${k}" data-s="0" style="left:calc(${p(a)}% - 4px)" title="Тягни: початок вирізки"></div>`
        + `<div class="ch" data-k="${k}" data-s="1" style="left:calc(${p(b)}% - 4px)" title="Тягни: кінець вирізки"></div>`;
    });
    fillersOf(c).forEach((f, k) => {
      if (f.b < lo || f.a > hi) return;
      h += `<div class="fl" data-k="${k}" style="left:${p(f.a)}%" title="Звук-паразит «${esc(f.text)}». Клік: вирізати">${esc(f.text)}</div>`;
    });
    const moff = !!c.mutes_off;
    savedMutes(c).forEach(([a, b, kind], k) => { // muted words: a speaker mark above the wave and a band on it
      if (b < lo || a > hi) return;
      const mid = (p(a) + p(b)) / 2, wpx = Math.max(20, ((p(b) - p(a)) / 100) * W - 2);
      const what = kind === "swear" ? "Мат" : kind === "risky" ? "Делікатна тема" : "Заглушено вручну";
      h += `<div class="mu ${esc(kind || "own")}${moff ? " off" : ""}" data-k="${k}" style="left:calc(${mid}% - ${wpx / 2}px);width:${wpx}px" title="${moff ? "Заглушення вимкнено. Клік: увімкнути" : what + ". Клік: повернути звук"}">${icon("volume-x")}</div>`
        + `<div class="muw ${esc(kind || "own")}${moff ? " off" : ""}" style="left:${p(a)}%;width:${p(b) - p(a)}%"></div>`
        + `<div class="mh" data-k="${k}" data-s="0" style="left:calc(${p(a)}% - 4px)" title="Тягни: де починається тиша"></div>`
        + `<div class="mh" data-k="${k}" data-s="1" style="left:calc(${p(b)}% - 4px)" title="Тягни: де закінчується тиша"></div>`;
    });
    st.restored.forEach(([a, b], k) => {
      if (b < lo || a > hi || a < c.start_sec || b > c.end_sec || inFold((a + b) / 2)) return;
      h += gapMark(a, b, " ghost", `data-r="${k}"`, "Пауза повернута. Клік: вирізати знову").replace('<div class="cutw"', '<div class="cutw" hidden');
    });
    if (st.trace && st.trace.clip === c && st.trace.moved) { // where the bounds were before Ctrl+Z / Ctrl+Y
      const w = st.trace.was, g0 = Math.max(0, p(w[0])), g1 = Math.min(100, p(w[1]));
      if (g1 > g0) h += `<div class="trace" style="left:${g0}%;width:${g1 - g0}%"><span>було ${fmt(w[0])} – ${fmt(w[1])}</span></div>`;
    }
    const pt = partOf(c);
    const a0 = pt ? pt.m[0].start_sec : c.start_sec, b0 = pt ? pt.m[pt.n - 1].end_sec : c.end_sec;  // the whole story, or the clip
    h += `<div class="shade" style="left:0;width:${p(a0)}%"></div><div class="shade" style="left:${p(b0)}%;right:0"></div>`;
    if (pt) {
      // CapCut-like: the story stays one stretch; the open part is bright, the others are muted (a click there opens that part)
      pt.m.forEach((o, k) => {
        const i = st.clips.indexOf(o), on = o === c;
        h += `<div class="pband${on ? " on" : " dim"}" ${on ? "" : `data-go="${i}"`} style="left:${p(o.start_sec)}%;width:${p(o.end_sec) - p(o.start_sec)}%" title="${on ? "Відкрита частина" : "Клік: відкрити цю частину"}"></div>`;
        h += `<div class="partlab grp${on ? " on" : ""}" style="left:${(p(Math.max(lo, o.start_sec)) + p(Math.min(hi, o.end_sec))) / 2}%">Частина ${k + 1} з ${pt.n} · ${fmtS(len(o))}</div>`;
        if (k > 0) {
          const q = pt.m[k - 1];
          h += `<div class="seam" data-a="${q.clip_index}" data-b="${o.clip_index}" style="left:${p(o.start_sec)}%" title="Тягни: межа між частинами. × склеїти"><em>✂ ${fmt(o.start_sec)}<b class="x" data-a="${q.clip_index}" data-b="${o.clip_index}" title="Склеїти частини">×</b></em></div>`;
        }
      });
    }
    if (!pt || pt.k === 1) h += `<div class="hd" data-h="start" style="left:${p(c.start_sec)}%" title="Тягни: початок кліпу. Alt + ← / →: на одне слово"><em>${fmt(c.start_sec)}</em></div>`;
    if (!pt || pt.k === pt.n) h += `<div class="hd" data-h="end" style="left:${p(c.end_sec)}%" title="Тягни: кінець кліпу. Alt + ← / →: на одне слово"><em>${fmt(c.end_sec)}</em></div>`;
    if (inParts(c)) {
      const cut = splitOf(c);
      h += `<div class="split" style="left:${p(cut)}%" title="Тягни: де закінчується «Частина 1» і починається «Частина 2»"><em>✂ розріз</em></div>`;
      h += `<div class="partlab" style="left:${(p(Math.max(lo, c.start_sec)) + p(cut)) / 2}%">Частина 1 · ${fmtS(cut - c.start_sec)}</div>`;
      h += `<div class="partlab" style="left:${(p(cut) + p(Math.min(hi, c.end_sec))) / 2}%">Частина 2 · ${fmtS(c.end_sec - cut)}</div>`;
    }
    const pcs = gluePieces(c);
    if (pcs.length) { // a glued clip: «Кліп 1 з 2» over each piece and a стик between them instead of the minutes cut out
      pcs.forEach((pc) => {
        if (pc.end < lo || pc.start > hi) return;
        const played = pc.end - pc.start - cutsOf(c).reduce((t, [a, b]) => t + Math.max(0, Math.min(b, pc.end) - Math.max(a, pc.start)), 0);
        h += `<div class="partlab glab" style="left:${(p(Math.max(lo, pc.start)) + p(Math.min(hi, pc.end))) / 2}%">Кліп ${pc.k} з ${pc.n} · ${fmtS(played)}</div>`;
      });
      seamsOf(c).forEach(([a, b], k) => {
        if (b < lo || a > hi) return;
        h += `<div class="fold" data-fa="${a}" data-fb="${b}" style="left:${(p(a) + p(b)) / 2}%" title="Стик: кінець кліпу ${k + 1} (${fmt(a)}) → початок кліпу ${k + 2} (${fmt(b)}). Відео між ними не входить. Клік: меню"><b>⛓</b></div>`;
      });
    }
    h += piecesHtml(c, p, lo, hi, W);
    insideOf(c).forEach((x) => { // a short clip that already covers part of this story
      const a = Math.max(lo, x.start_sec), b = Math.min(hi, x.end_sec);
      if (b <= a) return;
      h += `<div class="inband" style="left:${p(a)}%;width:${p(b) - p(a)}%" title="Короткий кліп №${x.num} «${esc(x.title)}»"></div>`
        + `<div class="inbandl" style="left:${p(a)}%">№${x.num}</div>`;
    });
    h += `<div class="zph" id="edZph"></div>`;
    hidePhraseCard(true);
    T.innerHTML = h;
    renderStoryRibbon(c);
    // a phrase whose text does not fit gets the full text in a card above the track on hover
    T.querySelectorAll(".phr .tx").forEach((el) => {
      if (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1) el.parentElement.classList.add("more");
      if (el.scrollWidth > el.clientWidth + 1) el.classList.add("fade"); // a long word fades out instead of being chopped
    });
    renderMap();
    drawWave();
    renderRuler();
    placePlayhead(video().currentTime || 0);
  }

  /**
   * The pieces on the track: separate bars with a gap at every cut (✂ shows under the mouse), a frame with handles on
   * the picked one (the rest of the clip and its phrases fade), and a small ✂ on the join where a piece was deleted.
   */
  function piecesHtml(c, p, lo, hi, W) {
    const all = piecesOf(c), pick = pickedPiece(c), on = pick && all.find((x) => x.a === pick.a), rem = removedPieces(c);
    let h = "";
    // half of the gap between two bars; none at the clip's own edges, where the yellow brackets stand
    const box = (x) => `left:${p(x.a)}%;width:${p(x.b) - p(x.a)}%;--gl:${x === all[0] ? 0 : 5}px;--gr:${x === all[all.length - 1] ? 0 : 5}px`;
    if (all.length > 1) all.forEach((x) => {
      if (x.b < lo || x.a > hi) return;
      h += `<div class="pc${on === x ? " on" : ""}" data-a="${x.a}" data-b="${x.b}" style="${box(x)}"></div>`;
    });
    marksOf(c).forEach((t) => {
      if (t < lo || t > hi) return;
      h += `<div class="sp" data-t="${t}" style="left:${p(t)}%" title="Розріз. Тягни: посунути. Клік: прибрати або зробити частини"><b>✂</b></div>`;
    });
    rem.forEach(([a, b], k) => {
      if (b < lo || a > hi) return;
      h += `<div class="rm" data-k="${k}" style="left:${(p(a) + p(b)) / 2}%"><i class="rh" data-k="${k}" data-s="0" title="Тягни: де закінчується лівий шматок"></i>`
        + `<i class="rh" data-k="${k}" data-s="1" title="Тягни: де починається правий шматок"></i><b title="Тут видалено ${fmt1(b - a)} с. Клік: повернути">✂<span>Повернути ${fmt1(b - a)} с</span></b></div>`;
    });
    if (on && on.b > lo && on.a < hi) h += `<div class="pcf" style="${box(on)}"></div>`;
    return h;
  }
  /** The piece under the mouse lights up a little: it can be clicked. */
  function hoverPiece(e) {
    const T = $("edTrack"), t = e.type === "pointermove" && !st.drag && !st.scrub && !st.pdrag && !e.target.closest(".sp, .rm, .hd, .cut, .ch, .w") ? trackTime(e) : null;
    T.querySelectorAll(".pc").forEach((el) => el.classList.toggle("hov", t != null && t >= Number(el.dataset.a) && t < Number(el.dataset.b)));
  }

  // ─── Moving around the track: wheel scrolls, Ctrl+wheel and − + zoom, the map above shows where you are ───
  const MIN_SPAN = 3;
  /** What the map above the track shows: the whole clip with some room around it (and the view, if it is wider). */
  function mapRange() {
    const d = computeZoom();
    return { lo: Math.min(d.lo, st.zoom.lo), hi: Math.max(d.hi, st.zoom.hi) };  // wider only while an edge is dragged out
  }
  function setZoom(lo, span) {
    const d = computeZoom();
    span = Math.max(MIN_SPAN, Math.min(d.hi - d.lo, span));
    lo = Math.max(d.lo, Math.min(d.hi - span, lo));
    st.zoom = { lo, hi: lo + span };
    const v = defaultView();
    st.zoomManual = Math.abs(lo - v.lo) > 0.01 || Math.abs(lo + span - v.hi) > 0.01;
    renderTrack();
  }
  function resetZoom() { st.zoomManual = false; renderTrack(); }
  /** Zoom keeps the white playhead in place (or the middle, when the playhead is out of view). */
  function zoomBy(f) {
    const { lo, hi } = st.zoom;
    const t = tv(video().currentTime || 0);
    const a = t >= lo && t <= hi ? t : (lo + hi) / 2;
    const dur = st.project.duration ? tv(st.project.duration) : hi;
    const span = Math.max(MIN_SPAN, Math.min(dur, (hi - lo) * f));
    setZoom(a - (a - lo) * (span / (hi - lo)), span);
  }
  function panBy(dt) { setZoom(st.zoom.lo + dt, st.zoom.hi - st.zoom.lo); }

  /** Zoom slider: left = the whole clip, right = 3 seconds (log scale, so each step feels the same). */
  const zoomFull = () => computeZoom().hi - computeZoom().lo;
  function spanToSlider(span) {
    const full = zoomFull();
    if (full <= MIN_SPAN) return 0;
    return Math.round(100 * Math.max(0, Math.min(1, Math.log(full / span) / Math.log(full / MIN_SPAN))));
  }
  function sliderToSpan(v) { const full = zoomFull(); return full * Math.pow(MIN_SPAN / full, v / 100); }

  function renderMap() {
    const M = $("edMap");
    const c = clip();
    if (!M || !c) return;
    const { lo, hi } = mapRange();
    const p = (t) => ((tv(t) - lo) / (hi - lo)) * 100;
    const pv = (v) => ((v - lo) / (hi - lo)) * 100; // the view is in track seconds already
    if (!M.querySelector("canvas")) M.innerHTML = `<canvas aria-hidden="true"></canvas><div class="clip"></div><div class="win" title="Тягни: рухати доріжку. Тягни краї: масштаб"></div><div class="ph"></div>`;
    const cl = M.querySelector(".clip"), win = M.querySelector(".win");
    cl.style.left = `${p(c.start_sec)}%`; cl.style.width = `${p(c.end_sec) - p(c.start_sec)}%`;
    win.style.left = `${pv(st.zoom.lo)}%`; win.style.width = `${pv(st.zoom.hi) - pv(st.zoom.lo)}%`;
    M.classList.toggle("zoomed", st.zoomManual);
    const sl = $("edZoomRange");
    if (sl) sl.value = spanToSlider(st.zoom.hi - st.zoom.lo);
    const all = $("edZoomAll");
    if (all) all.disabled = !st.zoomManual;
  }

  function onMapDown(e) {
    if (e.button > 0 || !clip()) return;
    e.preventDefault();
    const M = $("edMap");
    const r = M.getBoundingClientRect();
    const { lo, hi } = mapRange();
    const tAt = (x) => lo + ((x - r.left) / r.width) * (hi - lo);
    const win = M.querySelector(".win").getBoundingClientRect();
    const edge = 8;
    let mode = "move";
    if (Math.abs(e.clientX - win.left) <= edge) mode = "left";
    else if (Math.abs(e.clientX - win.right) <= edge) mode = "right";
    else if (e.clientX < win.left || e.clientX > win.right) { // jump: centre the view where you clicked
      const span = st.zoom.hi - st.zoom.lo;
      setZoom(tAt(e.clientX) - span / 2, span);
    }
    M.setPointerCapture(e.pointerId);
    st.mapDrag = { mode, x: e.clientX, z: { ...st.zoom }, tAt, range: { lo, hi } };
  }
  function onMapMove(e) {
    const d = st.mapDrag;
    if (!d) return;
    const r = $("edMap").getBoundingClientRect();
    const dt = ((e.clientX - d.x) / r.width) * (d.range.hi - d.range.lo);
    if (d.mode === "move") setZoom(d.z.lo + dt, d.z.hi - d.z.lo);
    else if (d.mode === "left") { const nlo = Math.min(d.z.hi - MIN_SPAN, d.z.lo + dt); setZoom(nlo, d.z.hi - nlo); }
    else { const nhi = Math.max(d.z.lo + MIN_SPAN, d.z.hi + dt); setZoom(d.z.lo, nhi - d.z.lo); }
  }
  function onMapUp() { st.mapDrag = null; }

  /** While playing a zoomed-in track, it turns the page when the playhead reaches the right edge. */
  function followPlayhead(t) {
    if (!st.zoomManual || st.drag || st.scrub || st.mapDrag || video().paused) return;
    t = tv(t);
    const { lo, hi } = st.zoom;
    const span = hi - lo;
    if (t > hi - span * 0.04 || t < lo) setZoom(t - span * 0.1, span);
  }

  /** Dragging a yellow edge to the side of a zoomed-in track scrolls it further. */
  function edgeScroll() {
    if (!st.drag || !st.drag.dir) { if (st.drag) st.drag.raf = null; return; }
    const span = st.zoom.hi - st.zoom.lo;
    const before = st.zoom.lo;
    st.zoomManual = true;
    const R = computeZoom();  // follows the dragged edge, so the clip can still grow
    const lo = Math.max(R.lo, Math.min(R.hi - span, before + st.drag.dir * span * 0.012));
    st.zoom = { lo, hi: lo + span };
    if (lo !== before) moveBound(st.drag.lastX);
    renderTrack();
    st.drag.raf = requestAnimationFrame(edgeScroll);
  }

  /** Time ruler in the gap between the phrase cards and the wave: a tick every second (or more when zoomed out), labels every 5 s or more. */
  function renderRuler() {
    const c = clip();
    const { lo: vlo, hi: vhi } = st.zoom;
    const span = vhi - vlo, lo = vt(vlo), hi = vt(vhi);
    const [minor, major] = span <= 70 ? [1, 5] : span <= 200 ? [2, 10] : [10, 60];
    const p = (t) => ((tv(t) - vlo) / span) * 100;
    const seams = folds().map(([a, b]) => p((a + b) / 2));  // each piece of a glued clip keeps its own times; no label right at a стик
    let h = "";
    for (let t = Math.ceil(lo / minor) * minor; t <= hi; t += minor) {
      if (inFold(t)) { const nb = folds().find(([a, b]) => t > a && t < b); t = Math.ceil(nb[1] / minor) * minor - minor; continue; }
      const big = t % major === 0, inClip = t >= c.start_sec && t <= c.end_sec;
      h += `<i class="${big ? "big" : ""}${inClip ? " in" : ""}" style="left:${p(t)}%"></i>`;
      if (big && !seams.some((x) => Math.abs(x - p(t)) < 3)) h += `<b class="${inClip ? "in " : ""}${p(t) > 97 ? "r" : ""}" style="left:${p(t)}%">${fmtS(t)}</b>`;
    }
    const u0 = Math.max(0, p(c.start_sec)), u1 = Math.min(100, p(c.end_sec)); // the clip's own stretch of the line
    if (u1 > u0) h += `<u style="left:${u0}%;width:${u1 - u0}%"></u>`;
    const el = document.createElement("div");
    el.className = "rl";
    el.setAttribute("aria-hidden", "true");
    el.innerHTML = h;
    $("edTrack").prepend(el);
    // the times of the bounds win: a ruler label under one of them is not shown
    const ems = [...$("edTrack").querySelectorAll(".hd em")].map((x) => x.getBoundingClientRect());
    const under = [...el.querySelectorAll("b")].filter((b) => { const r = b.getBoundingClientRect(); return ems.some((m) => r.left < m.right + 4 && r.right > m.left - 4); });
    under.forEach((b) => b.remove());
  }

  /** Sound wave behind the words: where people talk, laugh and where it is quiet. */
  function drawWave() {
    drawLevels($("edTrack").querySelector("canvas.wave"), st.zoom.lo, st.zoom.hi);
    drawLevels($("edMap").querySelector("canvas"), mapRange().lo, mapRange().hi);
  }
  function drawLevels(cv, lo, hi) {
    const L = st.levels;
    if (!cv || !L || !L.db.length) return;
    const c = clip();
    const W = cv.clientWidth, H = cv.clientHeight;
    if (!W || !H) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d");
    g.scale(dpr, dpr);
    const css = getComputedStyle($("editor"));
    const colIn = css.getPropertyValue("--ed-accent").trim() || "#d4a944";
    const colOut = css.getPropertyValue("--ed-faint").trim() || "#6b665e";
    const floor = L.floor, top = L.top;
    const pick = cv.classList.contains("wave") ? pickedPiece(c) : null; // the wave outside the picked piece fades
    const step = 3;
    for (let x = 0; x < W; x += step) {
      const t0 = vt(lo + (x / W) * (hi - lo)), t1 = vt(lo + ((x + step) / W) * (hi - lo));
      if (inFold((t0 + t1) / 2)) continue; // the стик of a glued clip: the video cut out between the pieces is not drawn
      const i0 = Math.floor((t0 - L.start) * L.rate), i1 = Math.max(i0 + 1, Math.ceil((t1 - L.start) * L.rate));
      if (i1 <= 0 || i0 >= L.db.length) continue;
      let m = -120;
      for (let i = Math.max(0, i0); i < Math.min(L.db.length, i1); i++) if (L.db[i] > m) m = L.db[i];
      const a = Math.max(0, Math.min(1, (m - floor) / (top - floor || 1)));
      const bh = Math.max(1.5, a * (H - 2));
      const tm = (t0 + t1) / 2;
      const inClip = tm >= c.start_sec && tm <= c.end_sec;
      g.globalAlpha = !inClip ? 0.45 : !pick ? 0.8 : tm >= pick.a && tm < pick.b ? 1 : 0.35;
      g.fillStyle = inClip ? colIn : colOut;
      g.fillRect(x, (H - bh) / 2, step - 1, bh);
    }
  }

  async function loadLevels() {
    const c = clip();
    if (!c) return;
    const key = `${c.clip_index}:${c.start_sec}:${c.end_sec}`;
    if (st.levels && st.levels.key === key) return;
    trackLoading(1);
    try {
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/levels?lo=${Math.max(0, c.start_sec - TEXT_PAD)}&hi=${c.end_sec + TEXT_PAD}`);
      if (clip() !== c || !d.db || !d.db.length) return;
      const sorted = [...d.db].sort((a, b) => a - b);
      const q = (f) => sorted[Math.min(sorted.length - 1, Math.floor(f * sorted.length))];
      st.levels = { key, start: d.start, rate: d.rate, db: d.db, floor: q(0.1) - 3, top: q(0.97) };
      drawWave();
    } catch (e) { Api.note("Sound wave did not load", e); } // words still work
    finally { trackLoading(-1); }
  }

  /** A thin running line on the timeline while its text and sound wave are loading. */
  let loadingN = 0;
  function trackLoading(d) {
    loadingN = Math.max(0, loadingN + d);
    const t = $("edTrack");
    if (t) t.classList.toggle("loading", loadingN > 0);
  }

  function placePlayhead(t) {
    const mp = $("edMap")?.querySelector(".ph");
    if (mp) { const { lo, hi } = mapRange(); mp.style.left = `${((tv(t) - lo) / (hi - lo)) * 100}%`; }
    const T = $("edTrack");
    if (T) T.querySelectorAll(".phr").forEach((el) => el.classList.toggle("now", t >= Number(el.dataset.a) - 0.05 && t < Number(el.dataset.b) + 0.15));
    const z = $("edZph");
    if (z) {
      const { lo, hi } = st.zoom, v = tv(t);
      z.style.display = v >= lo && v <= hi ? "" : "none";
      z.style.left = `${((v - lo) / (hi - lo)) * 100}%`;
    }
  }

  // ─── Selection & playback ──────────────────────────────────────────────────
  async function select(i, autoplay = false) {
    if (i < 0 || i >= st.clips.length) return;
    leaveTitle();
    if (i === st.cur) DropReason.cancel();
    st.cur = i;
    DropReason.leave(); // went on without an answer: that clip is «Не беру» without a reason
    writeHash();
    st.zoomManual = false;
    st.restored = [];
    st.piece = null;
    st.cutMode = false;
    st.muteMode = false;
    st.levels = null;
    if (st.mode !== "vx" && !matches(st.clips[i])) st.filter = shelfOf(st.clips[i]); // a clip picked on the map opens its own shelf
    video().pause();
    st.stopAt = null;
    st.words = [];
    closePop();
    histOf(clip()); // the starting point of this clip for Ctrl+Z
    renderList();
   
    renderDetails();
    renderTrack();
    scrollToCurrent();
    seek(clip().start_sec);
    if (typeof Vertical !== "undefined") Vertical.onClip();
    await loadWords();
    loadLevels();
    if (autoplay) playClip();
  }

  /** The playhead always stays inside the clip bounds; moving a bound is the way to reach further. */
  const clamp = (t) => { const c = clip(); return c ? Math.min(Math.max(t, c.start_sec), c.end_sec) : Math.max(0, t); };
  function seek(t) {
    t = clamp(t);
    try { video().currentTime = Math.max(0, t); } catch (_) { /* media not ready yet */ }
    placePlayhead(t);
    renderTc(t);
  }

  async function loadWords() {
    const c = clip();
    const key = `${c.clip_index}`;
    st.wordsFor = key;
    st.textRange = null;
    $("edWords").textContent = "Завантаження тексту…";
    trackLoading(1);
    let words = [];
    st.wordsLang = null;
    const lo = Math.max(0, c.start_sec - TEXT_PAD), hi = c.end_sec + TEXT_PAD;
    try {
      const data = await api(`/api/projects/${pid()}/clips/${c.clip_index}/words?lo=${lo}&hi=${hi}`);
      words = data.words || [];
      st.wordsLang = { lang: data.lang || "", known: !!data.lang_known, any: !!data.available };
      st.textRange = { lo, hi };
    } catch (e) { // the editor still works with the edges
      toast("Текст кліпу не завантажився: " + e.message, true);
      Api.note("Clip words did not load", e);
    }
    finally { trackLoading(-1); }
    if (st.wordsFor !== key) return;
    st.words = words;
    renderWords();
    renderTrack();
    Check.render();
  }

  /** Text and sound wave are loaded a bit beyond the clip; when a dragged edge gets near the end of what is loaded, load further (no switching videos needed). */
  const TEXT_PAD = 45;
  function ensureText() {
    const c = clip(), R = st.textRange;
    if (!c || !R || st.textBusy) return;
    const dur = st.project.duration || Infinity;
    const nearLo = R.lo > 0 && c.start_sec - R.lo < TEXT_PAD / 3, nearHi = R.hi < dur && R.hi - c.end_sec < TEXT_PAD / 3;
    if (!nearLo && !nearHi) return;
    const lo = Math.max(0, c.start_sec - TEXT_PAD), hi = c.end_sec + TEXT_PAD;
    const key = st.wordsFor;
    st.textBusy = true;
    Promise.all([
      api(`/api/projects/${pid()}/clips/${c.clip_index}/words?lo=${lo}&hi=${hi}`).catch(() => null),
      api(`/api/projects/${pid()}/clips/${c.clip_index}/levels?lo=${lo}&hi=${hi}`).catch(() => null),
    ]).then(([w, l]) => {
      st.textBusy = false;
      if (clip() !== c || st.wordsFor !== key) return;
      if (w && w.words) { st.words = w.words; st.textRange = { lo, hi }; renderWords(); renderTrack(); }
      if (l && l.db && l.db.length) {
        const sorted = [...l.db].sort((a, b) => a - b);
        const q = (f) => sorted[Math.min(sorted.length - 1, Math.floor(f * sorted.length))];
        st.levels = { key: `${c.clip_index}:${c.start_sec}:${c.end_sec}`, start: l.start, rate: l.rate, db: l.db, floor: q(0.1) - 3, top: q(0.97) };
        drawWave();
      }
      ensureText(); // the edge may have moved on while loading
    });
  }

  /** Play from the playhead to the clip end, then jump back to the start. At the very end: start over. */
  function playClip(from) {
    const v = video();
    const c = clip();
    if (!c) return;
    if (from != null) seek(from);
    else if (v.currentTime >= c.end_sec - 0.1 || v.currentTime < c.start_sec - 0.05) seek(c.start_sec);
    st.stopAt = c.end_sec; st.backToStart = true;
    v.play().catch(() => { /* stopped before it began */ });
  }
  /** Preview speed 1× / 2× / 3× (only the preview: the downloaded clips are unchanged). Kept for the next visit. */
  function setSpeed(rate, remember = true) {
    const r = [1, 2, 3].includes(rate) ? rate : 1;
    const v = video();
    v.defaultPlaybackRate = r; // a new source (another clip) keeps it
    v.playbackRate = r;
    $("edSpeed").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.r) === r)));
    if (remember) { try { localStorage.setItem("studio-speed", String(r)); } catch (_) { /* private window */ } }
  }

  function togglePlay() { DropReason.cancel(); if (!video().paused) video().pause(); else playClip(); }

  /** Click on a word of «Текст кліпу»: the same menu as on the timeline (start here / end here / listen from here). */
  function wordClick(j, ev) {
    const w = st.words[j];
    if (!w) return;
    if (st.muteMode) { toggleWordMute(j); return; } // «＋ Слова вручну» works here as on the timeline
    const r = ev && ev.currentTarget ? ev.currentTarget.getBoundingClientRect() : null;
    openWordMenu(j, ev ? ev.clientX : (r ? r.left : 0), r ? r.bottom - 12 : (ev ? ev.clientY : 0));
  }

  /** Double click on a word of the text: listen from it straight away (no menu). */
  function wordListen(j) {
    const w = st.words[j], c = clip();
    closePop();
    if (!w || w.start < c.start_sec - 0.05 || w.start >= c.end_sec) return;
    playClip(Math.max(c.start_sec, w.start - 0.05));
  }

  function onTime() {
    const v = video();
    const c = clip();
    if (!c) return;
    let t = v.currentTime;
    if (!st.drag && (t < c.start_sec - 0.15 || t > c.end_sec + 0.15)) { // never show a playhead outside the clip
      if (!v.paused) v.pause();
      seek(t);
      t = clamp(t);
    }
    skipCuts();
    followPlayhead(t);
    placePlayhead(t);
    renderTc(t);
    markTrLine(t);
    if (st.stopAt != null && t >= st.stopAt && !v.paused) {
      v.pause();
      const back = st.backToStart;
      st.stopAt = null;
      if (back) setTimeout(() => { if (v.paused && !st.scrub) seek(clip().start_sec); }, 350);
    }
    const W = $("edWords");
    const prev = W.querySelector(".ed-w.now");
    const j = wordAt(t);
    if (prev && prev.dataset.j !== String(j)) prev.classList.remove("now");
    if (j >= 0 && !v.paused) {
      const el = W.querySelector(`.ed-w[data-j="${j}"]`);
      if (el && !el.classList.contains("now")) el.classList.add("now");
    }
  }

  function onPlayState() {
    const paused = video().paused;
    $("edScreen").classList.toggle("paused", paused);
    $("edPlay").textContent = paused ? "▶" : "❚❚";
    if (!paused) requestAnimationFrame(skipLoop); else restoreVolume();
    $("edPlay").setAttribute("aria-label", paused ? "Грати" : "Пауза");
    if (paused) { const n = $("edWords").querySelector(".ed-w.now"); if (n) n.classList.remove("now"); }
  }

  function wordAt(t) {
    let j = -1;
    for (let k = 0; k < st.words.length; k++) { if (st.words[k].start <= t + 0.02) j = k; else break; }
    return j;
  }

  // ─── Editing bounds ────────────────────────────────────────────────────────
  // ─── Ctrl+Z / Ctrl+Y on step 1: bounds, pauses and muted words of a clip, one history per clip ───
  const hist = {};
  const snapOf = (c) => JSON.stringify([c.start_sec, c.end_sec, c.cuts || [], c.cuts_off ? 1 : 0, c.mutes || [], c.mutes_off ? 1 : 0, c.splits || [], c.removed || []]);
  /** Status changes (Нове / В роботі / Виконано / Не беру) live in the same Ctrl+Z line: the newest action, of either kind, is undone first. */
  const sLog = [], sRedo = [];
  let tick = 0;
  const histOf = (c) => (hist[`${pid()}:${c.clip_index}`] ||= { undo: [], redo: [], base: snapOf(c) });
  /** The clip object on the screen now for one kept in the history: every reload of the clips makes new objects. */
  const live = (c) => st.clips.find((o) => o.clip_index === c.clip_index) || c;
  /**
   * The clips were loaded again. A history that ends in another state than the clip has now (a split, a glue, a new search
   * gave its number to another clip) is put aside; it comes back when that split or glue is undone.
   */
  const parked = {};
  function matchHistory() {
    for (const c of st.clips) {
      const key = `${pid()}:${c.clip_index}`, now = snapOf(c), aside = (parked[key] ||= []);
      if (hist[key]?.base === now) continue;
      if (hist[key]) aside.push(hist[key]);
      const k = aside.findIndex((h) => h.base === now);
      if (k >= 0) hist[key] = aside.splice(k, 1)[0]; else delete hist[key];
    }
  }
  /** Call right after a change to the clip's bounds, cuts or mutes (the first call of a clip also sets its starting point). */
  function commit(c, label) {
    const h = histOf(c), now = snapOf(c);
    if (now === h.base) return;
    h.undo.push([h.base, label, Date.now(), ++tick]);
    if (h.undo.length > 100) h.undo.shift();
    h.redo = [];
    sRedo.length = 0;
    h.base = now;
  }
  /** After Ctrl+Z / Ctrl+Y: a dashed frame where the bounds were, and a line saying what changed. It fades after a few seconds. */
  function showTrace(c, was, now, label, back) {
    const parts = [];
    if (was[0] !== now[0]) parts.push(`початок ${fmt(was[0])} → ${fmt(now[0])}`);
    if (was[1] !== now[1]) parts.push(`кінець ${fmt(was[1])} → ${fmt(now[1])}`);
    if (was[2].length !== now[2].length) parts.push(`паузи ${was[2].length} → ${now[2].length}`);
    if (was[4].length !== now[4].length) parts.push(`заглушені слова ${was[4].length} → ${now[4].length}`);
    if (was[6].length !== now[6].length) parts.push(`розрізи ${was[6].length} → ${now[6].length}`);
    if (String(was[7]) !== String(now[7])) parts.push(was[7].length !== now[7].length ? `видалені шматки ${was[7].length} → ${now[7].length}` : "край шматка");
    if (was[3] !== now[3]) parts.push(now[3] ? "паузи вимкнено" : "паузи увімкнено");
    if (was[5] !== now[5]) parts.push(now[5] ? "заглушення вимкнено" : "заглушення увімкнено");
    st.trace = { clip: c, was, label, back, text: parts.join(" · "), wasLen: was[1] - was[0], moved: was[0] !== now[0] || was[1] !== now[1] };
    clearTimeout(st.traceTimer);
    st.traceTimer = setTimeout(() => { st.trace = null; renderTraceChip(); if (clip()) { renderTrack(); } }, 4500);
    renderTraceChip();
  }
  function renderTraceChip() {
    const el = $("edChg"), t = st.trace;
    if (!t || t.clip !== clip()) { el.hidden = true; el.textContent = ""; return; }
    el.hidden = false;
    el.textContent = "";
    const a = document.createElement("b");
    a.textContent = `${t.back ? "↶ Скасовано" : "↷ Повернуто"}: ${t.label}`;
    el.append(a, document.createTextNode((t.text ? ` · ${t.text}` : "") + (t.moved ? ` · було ${durLabel(t.wasLen)}` : "")));
  }

  /** Undo / redo of a glue, split or moved seam: the clips of the video go back to the snapshot taken before (or after) it. */
  async function shapeGo(e, back) {
    if (e.pid !== pid()) return;
    try {
      await api(`/api/projects/${pid()}/clip-rows`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rows: back ? e.before : e.after }) });
      const r = await api(`/api/projects/${pid()}`);
      const want = back ? e.opened : e.idx;
      open(r.project, r.clips, { mode: st.mode, clip: r.clips.some((c) => c.clip_index === want) ? want : r.clips[0]?.clip_index, same: true });
      toast(`${back ? "↶ Скасовано" : "↷ Повернуто"}: ${e.label}`);
    } catch (err) {
      toast("Не вдалося: " + err.message, true);
    }
  }
  /** Ctrl+Z / Ctrl+Y for «Виправити імʼя в усьому відео»: the video gets back the corrections it had before (or after) it. */
  async function namesGo(e, back) {
    if (e.pid !== pid()) return;
    try {
      await api(`/api/projects/${pid()}/names`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ names: back ? e.before : e.after }) });
      reloadText();
      toast(`${back ? "↶ Скасовано" : "↷ Повернуто"}: ${e.label}`);
    } catch (err) {
      toast("Не вдалося: " + err.message, true);
    }
  }
  /** The words of the video changed: step 1 and the captions of step 2 load them again. */
  function reloadText() {
    loadWords();
    if (typeof Vertical !== "undefined") Vertical.onClip();
  }
  /** Ctrl+Z / Ctrl+Y for a status change or a glue / split: the clip gets its old state back and opens again. */
  async function statusGo(back) {
    const e = (back ? sLog : sRedo).pop();
    if (!e) return false;
    (back ? sRedo : sLog).push(e);
    e.tick = ++tick;
    if (e.shape) { await shapeGo(e, back); return true; }
    if (e.names) { await namesGo(e, back); return true; }
    if (e.many) { await manyGo(e, back); return true; }
    if (e.story) { await storyGo(e, back); return true; }
    const to = back ? e.prev : e.next, c = live(e.c);
    await mark(to, c, { undo: false, log: false, reason: back ? e.prevWhy : e.why });
    toast(`${back ? "↶ Скасовано" : "↷ Повернуто"}: №${c.num} — «${STATUS[to]}»`);
    const i = st.clips.indexOf(c);
    if (i >= 0 && st.mode !== "vx") select(i);
    return true;
  }
  /** Is the newest action a status change (and not a bounds / pauses / mutes edit)? */
  const statusIsNewest = (list, own) => {
    const top = list[list.length - 1], mine = own[own.length - 1];
    return !!top && (!mine || top.tick > mine[3]);
  };

  async function historyGo(back) {
    if (DropReason.asking()) { DropReason.cancel(); return; } // nothing is marked yet: undoing means «залишити кліп»
    const c = clip();
    if (!c) return;
    const h = histOf(c), from = back ? h.undo : h.redo, to = back ? h.redo : h.undo;
    if (statusIsNewest(back ? sLog : sRedo, from)) { statusGo(back); return; }
    if (!from.length) { toast(back ? "Нема що скасовувати" : "Нема що повертати"); return; }
    flushTrim(); // a pending bounds save goes first, so it can not overwrite the undo
    const [snap, label, made] = from.pop();
    to.push([h.base, label, made, ++tick]);
    const was = JSON.parse(h.base), [s0, e0, cuts, co, mutes, mo, splits, removed] = JSON.parse(snap);
    h.base = snap;
    c.start_sec = s0; c.end_sec = e0; c.duration = e0 - s0;
    c.cuts = cuts; c.cuts_off = co; c.mutes = mutes; c.mutes_off = mo; c.splits = splits; c.removed = removed;
    st.piece = null;
    showTrace(c, was, [s0, e0, cuts, co, mutes, mo, splits, removed], label, back);
    seek(clamp(video().currentTime));
    renderDetails(); renderTrack(); renderList(); renderWords(); renderPauses();
    ensureText();
    // saves go one after another, so quick repeated Ctrl+Z reach the server in order
    const url = `/api/projects/${pid()}/clips/${c.clip_index}`;
    st.histSave = (st.histSave || Promise.resolve()).then(async () => {
      try {
        if (was[0] !== s0 || was[1] !== e0) {
          await api(`${url}/trim`, {
            method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ start_sec: s0, end_sec: e0 }),
          });
        }
        await api(url, {
          method: "PATCH", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cuts, cuts_off: !!co, mutes, mutes_off: !!mo, splits, removed }),
        });
        if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip(label === MUTE_LABEL);
      } catch (e) { toast("Не вдалося зберегти: " + e.message, true); }
    });
  }

  function setBounds(start, end, { save = true, label = "" } = {}) {
    const c = clip();
    const dur = st.project.duration || end;
    if (save) for (const [a, b] of removedPieces({ ...c, start_sec: 0, end_sec: Infinity })) { // an edge dropped inside a deleted piece goes to its side
      if (start > a + 0.01 && start < b) start = b;
      if (end > a && end < b - 0.01) end = a;
    }
    start = Math.max(0, Math.round(start * 100) / 100);
    end = Math.min(dur, Math.round(end * 100) / 100);
    if (end - start < MIN_LEN) { toast(`Кліп має тривати щонайменше ${MIN_LEN} с`, true); return false; }
    c.start_sec = start;
    c.end_sec = end;
    c.duration = end - start;
    if (!st.drag) { const t = video().currentTime; if (t < start || t > end) seek(t); }
    renderDetails();
    renderTrack();
    ensureText();
    if (!save) return true;
    const before = JSON.parse(histOf(c).base), depth = histOf(c).undo.length;
    commit(c, label || "межі кліпу");
    renderList();
    renderWords();
    if (st.trim && st.trim.c !== c) flushTrim();
    const first = st.trim || { was: [before[0], before[1]], depth }; // several quick moves are one save
    if (st.trim) clearTimeout(st.trim.timer);
    const url = `/api/projects/${pid()}/clips/${c.clip_index}/trim`, mine = histOf(c).base;
    const run = async () => {
      try {
        await api(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ start_sec: start, end_sec: end }) });
        if (!label && clip() === c && histOf(c).base === mine) toast(`Межі збережено: ${fmt(start)} – ${fmt(end)}`); // a deleted piece has its own message
        if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
      } catch (e) {
        if (histOf(c).base === mine) { // not saved: the edges go back where the server has them
          [c.start_sec, c.end_sec] = first.was;
          c.duration = len(c);
          histOf(c).undo.length = first.depth;
          histOf(c).base = snapOf(c);
          renderList();
          if (clip() === c) { renderDetails(); renderTrack(); renderWords(); }
        }
        toast("Не вдалося зберегти межі: " + e.message, true);
      }
    };
    st.trim = { c, was: first.was, depth: first.depth, run, timer: setTimeout(flushTrim, 500) };
    return true;
  }
  /** Sends the moved edges now: something else is about to be saved, downloaded or opened. */
  function flushTrim() {
    const t = st.trim;
    if (!t) return;
    clearTimeout(t.timer);
    st.trim = null;
    st.histSave = (st.histSave || Promise.resolve()).then(t.run);
  }

  const startAt = (j) => Math.max(st.words[j - 1]?.end ?? 0, st.words[j].start - 0.12);
  const endAt = (j) => (st.words[j + 1] ? Math.min(st.words[j + 1].start, st.words[j].end + 0.3) : st.words[j].end + 0.3);

  /** Snap a dragged edge to a clean word edge when one is within 0.6 s. */
  function snap(which, t) {
    let best = null, bd = 0.6;
    st.words.forEach((w, j) => {
      const d = Math.abs((which === "start" ? w.start : w.end) - t);
      if (d < bd) { bd = d; best = j; }
    });
    if (best == null) return t;
    return which === "start" ? startAt(best) : endAt(best);
  }

  /** [ and ]: the start lands just before the word being spoken, the end just after it. */
  function snapPlayhead(which, t) {
    const j = wordAt(t);
    if (which === "start") {
      const k = st.words[j] && t - st.words[j].start < 0.35 ? j : j + 1;
      return st.words[k] && Math.abs(st.words[k].start - t) <= 0.6 ? startAt(k) : t;
    }
    return st.words[j] && t - st.words[j].end <= 0.6 ? endAt(j) : t;
  }

  function boundToPlayhead(which) {
    const c = clip();
    const t = snapPlayhead(which, video().currentTime);
    if (which === "start") {
      if (t >= c.end_sec - MIN_LEN) { toast("Плеєр стоїть після кінця кліпу. Перемісти його раніше.", true); return; }
      setBounds(t, c.end_sec);
    } else {
      if (t <= c.start_sec + MIN_LEN) { toast("Плеєр стоїть перед початком кліпу. Перемісти його пізніше.", true); return; }
      setBounds(c.start_sec, t);
    }
  }

  /** Alt + ← / →: the edge nearer to the playhead moves by one word; the playhead goes along, so the next press moves the same edge. */
  function nudgeBound(dir) {
    const c = clip(), v = video(), pt = partOf(c);
    if (!c || !st.words.length) return;
    const now = v.currentTime, start = now - c.start_sec <= c.end_sec - now;
    if (pt && (start ? pt.k > 1 : pt.k < pt.n)) { toast("Це межа між частинами: тягни її мишкою.", true); return; }
    const gone = removedPieces({ ...c, start_sec: 0, end_sec: Infinity }), mid = (w) => (w.start + w.end) / 2;
    const first = st.words.findIndex((w) => mid(w) >= c.start_sec), after = st.words.findIndex((w) => mid(w) > c.end_sec);
    let j = start ? (first < 0 ? st.words.length : first) : (after < 0 ? st.words.length : after) - 1; // the word the edge stands at now
    do j += dir; while (st.words[j] && gone.some(([a, b]) => mid(st.words[j]) > a && mid(st.words[j]) < b)); // a deleted piece is stepped over
    const to = !st.words[j] ? null : start ? startAt(j) : endAt(j), word = st.words[j]?.word.trim();
    if (to == null || (start ? c.end_sec - to : to - c.start_sec) < MIN_LEN) { toast(to == null ? "Далі слів немає." : `Кліп має тривати щонайменше ${MIN_LEN} с`, true); return; }
    if (!setBounds(start ? to : c.start_sec, start ? c.end_sec : to)) return;
    if (v.paused) seek(start ? c.start_sec : Math.max((c.start_sec + c.end_sec) / 2 + 0.1, c.end_sec - 1.5)); // Space plays the new beginning or the last words
    else if (!start && st.stopAt != null) st.stopAt = c.end_sec;
    toast(start ? `Початок: «${word}»` : `Кінець: «${word}»`);
  }

  function trackTime(e) {
    const r = $("edTrack").getBoundingClientRect();
    const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    return vt(st.zoom.lo + f * (st.zoom.hi - st.zoom.lo));
  }
  /**
   * Pointer on the track: a yellow edge drags the clip bound; anything else scrubs the video while you drag.
   * A word chip that is pressed and released without moving opens the word menu instead.
   */
  function onTrackDown(e) {
    if (e.button > 0) return;
    e.preventDefault();
    leaveTitle(); // preventDefault keeps the focus: the next keys would be typed into the title
    const xEl = e.target.closest(".seam .x");
    if (xEl) { mergeSeam(Number(xEl.dataset.a), Number(xEl.dataset.b)); return; }
    const foldEl = e.target.closest(".fold");
    if (foldEl) { openFoldMenu(Number(foldEl.dataset.fa), Number(foldEl.dataset.fb), foldEl); return; }
    const seamEl = e.target.closest(".seam");
    if (seamEl) {
      video().pause();
      $("edTrack").setPointerCapture(e.pointerId);
      $("edTrack").classList.add("dragging");
      st.sdrag = { a: Number(seamEl.dataset.a), b: Number(seamEl.dataset.b), el: seamEl };
      return;
    }
    const dimEl = e.target.closest(".pband.dim");
    if (dimEl) { select(Number(dimEl.dataset.go)); return; }
    const spEl = e.target.closest(".sp"), rhEl = e.target.closest(".rh"), rmEl = e.target.closest(".rm");
    if (spEl || rhEl) {
      video().pause();
      closePop();
      const c = clip(), t = spEl ? Number(spEl.dataset.t) : 0;
      st.pdrag = spEl ? { x: e.clientX, t, splits: c.splits || [], el: spEl } : { x: e.clientX, k: Number(rhEl.dataset.k), side: Number(rhEl.dataset.s), orig: removedPieces(c), removed: c.removed };
      $("edTrack").setPointerCapture(e.pointerId);
      $("edTrack").classList.add("dragging");
      return;
    }
    if (rmEl) { restorePiece(Number(rmEl.dataset.k)); return; }
    if (e.shiftKey && !e.target.closest(".hd, .split, .ch, .mh")) { cutPiece(trackTime(e), e.altKey); return; }
    const chEl = e.target.closest(".ch");
    if (chEl) {
      const c = clip();
      video().pause();
      st.cdrag = { k: Number(chEl.dataset.k), side: Number(chEl.dataset.s), orig: savedCuts(c).map((x) => [...x]) };
      $("edTrack").setPointerCapture(e.pointerId);
      $("edTrack").classList.add("dragging");
      return;
    }
    const mhEl = e.target.closest(".mh");
    if (mhEl) {
      const c = clip();
      video().pause();
      st.mdrag = { k: Number(mhEl.dataset.k), side: Number(mhEl.dataset.s), orig: savedMutes(c).map((x) => [...x]) };
      $("edTrack").setPointerCapture(e.pointerId);
      $("edTrack").classList.add("dragging");
      return;
    }
    const muEl = e.target.closest(".mu");
    if (muEl) {
      const c = clip();
      if (c.mutes_off) { setMutesOff(c, false); return; }
      saveMutes(c, savedMutes(c).filter((_, i) => i !== Number(muEl.dataset.k)), "Звук слова повернуто");
      return;
    }
    const flEl = e.target.closest(".fl");
    if (flEl) {
      const c = clip();
      const f = fillersOf(c)[Number(flEl.dataset.k)];
      if (f) savePauses(c, mergeCuts([...savedCuts(c), [f.a, f.b]]), `Вирізано «${f.text}»`);
      return;
    }
    const cutEl = e.target.closest(".cut");
    if (cutEl && clip().cuts_off) { setCutsOff(clip(), false); return; }
    if (cutEl) {
      const c = clip();
      const cuts = savedCuts(c);
      if (cutEl.dataset.k != null) {
        const k = Number(cutEl.dataset.k);
        st.restored.push(cuts[k]);
        savePauses(c, cuts.filter((_, i) => i !== k), "Паузу повернуто");
      } else {
        const r = st.restored.splice(Number(cutEl.dataset.r), 1)[0];
        savePauses(c, [...cuts, r].sort((a, b) => a[0] - b[0]), "Паузу знову вирізано");
      }
      return;
    }
    closePop();
    hidePhraseCard(true);
    $("edTrack").setPointerCapture(e.pointerId);
    if (e.target.closest(".split")) {
      video().pause();
      st.drag = { which: "split", was: storyBody(clip()) };
      $("edTrack").classList.add("dragging");
      return;
    }
    const h = e.target.closest(".hd");
    if (h) {
      video().pause();
      st.drag = { which: h.dataset.h };
      $("edTrack").classList.add("dragging");
      return;
    }
    if (st.cutMode) { // «＋ Своя вирізка»: drag along the track to mark a piece to cut
      video().pause();
      const t = trackTime(e);
      st.newcut = { t0: t, t1: t };
      $("edTrack").setPointerCapture(e.pointerId);
      $("edTrack").classList.add("dragging");
      return;
    }
    const w = e.target.closest(".w");
    if (st.muteMode && w) { toggleWordMute(Number(w.dataset.j)); return; } // «＋ Слова вручну»: a click on a word mutes it
    st.scrub = { x: e.clientX, x0: e.clientX, word: w ? Number(w.dataset.j) : null, moved: !w, wasPlaying: !video().paused };
    if (!w) { video().pause(); seek(trackTime(e)); $("edTrack").classList.add("scrubbing"); }
  }
  /** Dragging a cut mark, or an edge of a piece next to a deleted one (it gives back or takes more of the video). */
  function movePiece(x) {
    const c = clip(), d = st.pdrag;
    if (!c || !d || (!d.moved && Math.abs(x - d.x) < 4)) return;
    d.moved = true;
    const sec = ((x - d.x) / ($("edTrack").clientWidth || 600)) * (st.zoom.hi - st.zoom.lo);
    if (d.orig) {
      const [a, b] = d.orig[d.k], pcs = piecesOf({ ...c, removed: d.orig });
      const L = pcs.filter((q) => q.b <= a + 0.01).pop(), R = pcs.find((q) => q.a >= b - 0.01);
      d.now = d.side === 0 ? [Math.max((L ? L.a : c.start_sec) + MIN_BIT, Math.min(b - MIN_CUT, a + sec)), b] : [a, Math.min((R ? R.b : c.end_sec) - MIN_BIT, Math.max(a + MIN_CUT, b + sec))];
      c.removed = d.orig.map((q, k) => (k === d.k ? d.now : q));
      renderTrack();
      seek(d.side === 0 ? d.now[0] : d.now[1]);
      return;
    }
    const pcs = piecesOf(c), i = d.i ??= pcs.findIndex((q) => Math.abs(q.a - d.t) < 0.01);
    d.lim ||= [pcs[i - 1].a + MIN_BIT, pcs[i].b - MIN_BIT];
    d.now = Math.max(d.lim[0], Math.min(d.lim[1], d.t + sec));
    c.splits = d.splits.map((q) => (Math.abs(q - d.t) < 0.01 ? d.now : q));
    renderTrack();
    seek(d.now);
  }
  function finishPiece(e) {
    const c = clip(), d = st.pdrag;
    st.pdrag = null;
    if (!c) return;
    if (d.orig) c.removed = d.removed; else c.splits = d.splits;
    if (e.type !== "pointerup" || !d.moved) { renderTrack(); if (e.type === "pointerup" && !d.orig) openMarkMenu(d.t, e.clientX, e.clientY); return; }
    if (d.orig) {
      let [a, b] = d.now;
      if (!e.altKey) { if (d.side === 0) a = Math.min(b - MIN_CUT, snap("end", a)); else b = Math.max(a + MIN_CUT, snap("start", b)); } // to a clean word edge; Alt = exact
      savePieces(c, { removed: mergeCuts(d.orig.map((q, k) => (k === d.k ? [a, b] : q))) }, "край шматка", "");
    } else {
      const s = e.altKey ? d.now : snapPiece(d.now), at = s >= d.lim[0] && s <= d.lim[1] ? s : d.now;
      savePieces(c, { splits: d.splits.map((q) => (Math.abs(q - d.t) < 0.01 ? Math.round(at * 100) / 100 : q)) }, "розріз", "");
    }
  }
  function onTrackMove(e) {
    FramePeek.move(e, e.shiftKey || !!(st.sdrag || st.pdrag || st.cdrag || st.mdrag || st.newcut || st.scrub || st.drag || st.pop));
    if (st.sdrag) { moveSeam(e.clientX); return; }
    if (st.pdrag) { movePiece(e.clientX); return; }
    hoverPiece(e);
    if (!st.drag && !st.scrub) showCutTip(e);
    if (st.cdrag) { moveCutEdge(e.clientX); return; }
    if (st.mdrag) { moveMuteEdge(e.clientX); return; }
    if (st.newcut) { moveNewCut(e.clientX); return; }
    if (st.scrub) {
      if (!st.scrub.moved && Math.abs(e.clientX - st.scrub.x) < 5) return;
      if (!st.scrub.moved) { st.scrub.moved = true; video().pause(); $("edTrack").classList.add("scrubbing"); }
      seek(trackTime(e));
      return;
    }
    if (!st.drag) return;
    moveBound(e.clientX);
    const r = $("edTrack").getBoundingClientRect();
    const dir = e.clientX > r.right - 24 ? 1 : e.clientX < r.left + 24 ? -1 : 0;
    st.drag.dir = dir;
    if (dir && !st.drag.raf) st.drag.raf = requestAnimationFrame(edgeScroll);
  }
  function moveBound(x) {
    const c = clip();
    if (!st.drag || !c) return;
    st.drag.lastX = x;
    const t = trackTime({ clientX: x });
    if (st.drag.which === "split") {
      c.split_sec = Math.max(c.start_sec + STORY_PART_MIN, Math.min(c.end_sec - STORY_PART_MIN, t));
      renderStory(c);
      renderTrack();
      seek(c.split_sec);
      return;
    }
    if (st.drag.which === "start") setBounds(Math.min(t, c.end_sec - MIN_LEN), c.end_sec, { save: false });
    else setBounds(c.start_sec, Math.max(t, c.start_sec + MIN_LEN), { save: false });
    seek(st.drag.which === "start" ? c.start_sec : Math.max(c.start_sec, c.end_sec - 1));
  }
  /** Dragging an edge of a cut: it cannot cross its neighbours or the clip's ends, and stays at least MIN_CUT long. */
  function moveCutEdge(x) {
    const c = clip(), d = st.cdrag;
    if (!c || !d) return;
    const t = trackTime({ clientX: x });
    const cuts = d.orig.map((y) => [...y]);
    const cur = cuts[d.k];
    if (d.side === 0) cur[0] = Math.max(d.k ? cuts[d.k - 1][1] + 0.02 : c.start_sec + 0.05, Math.min(t, cur[1] - MIN_CUT));
    else cur[1] = Math.min(d.k < cuts.length - 1 ? cuts[d.k + 1][0] - 0.02 : c.end_sec - 0.05, Math.max(t, cur[0] + MIN_CUT));
    c.cuts = cuts;
    d.now = cuts;
    renderTrack();
    seek(d.side === 0 ? cur[0] : cur[1]);
  }
  /** Dragging an edge of a muted span: how much of the word goes silent. Cannot cross neighbours or the clip's ends. */
  function moveMuteEdge(x) {
    const c = clip(), d = st.mdrag;
    if (!c || !d) return;
    const t = trackTime({ clientX: x });
    const ms = d.orig.map((y) => [...y]);
    const cur = ms[d.k];
    if (d.side === 0) cur[0] = Math.max(d.k ? ms[d.k - 1][1] + 0.01 : c.start_sec, Math.min(t, cur[1] - 0.05));
    else cur[1] = Math.min(d.k < ms.length - 1 ? ms[d.k + 1][0] - 0.01 : c.end_sec, Math.max(t, cur[0] + 0.05));
    c.mutes = ms;
    d.now = ms;
    renderTrack();
    seek(d.side === 0 ? cur[0] : cur[1]);
  }
  function moveNewCut(x) {
    const c = clip();
    if (!c || !st.newcut) return;
    st.newcut.t1 = trackTime({ clientX: x });
    const { lo, hi } = st.zoom;
    const a = Math.max(c.start_sec, Math.min(st.newcut.t0, st.newcut.t1)), b = Math.min(c.end_sec, Math.max(st.newcut.t0, st.newcut.t1));
    let el = $("edTrack").querySelector(".cutsel");
    if (!el) { el = document.createElement("div"); el.className = "cutsel"; $("edTrack").appendChild(el); }
    const p = (t) => ((tv(t) - lo) / (hi - lo)) * 100;
    el.style.left = p(a) + "%";
    el.style.width = Math.max(0, p(b) - p(a)) + "%";
    el.dataset.len = b > a ? fmt1(b - a) + " с" : "";
  }
  function onTrackUp(e) {
    $("edTrack").classList.remove("scrubbing", "dragging");
    if (st.sdrag) { if (e.type === "pointerup") finishSeam(); else { st.sdrag = null; renderTrack(); } return; }
    if (st.pdrag) { finishPiece(e); return; }
    if (st.mdrag) {
      const c = clip(), d = st.mdrag;
      st.mdrag = null;
      if (c && d.now) { c.mutes = d.orig; saveMutes(c, d.now, ""); }
      else if (c) { c.mutes = d.orig; }
      return;
    }
    if (st.cdrag) {
      const c = clip(), d = st.cdrag;
      st.cdrag = null;
      if (c && d.now) { c.cuts = d.orig; savePauses(c, mergeCuts(d.now), ""); }
      else if (c) { c.cuts = d.orig; }
      return;
    }
    if (st.newcut) {
      const c = clip(), n = st.newcut;
      st.newcut = null;
      $("edTrack").querySelector(".cutsel")?.remove();
      if (!c) return;
      const a = Math.max(c.start_sec + 0.05, Math.min(n.t0, n.t1)), b = Math.min(c.end_sec - 0.05, Math.max(n.t0, n.t1));
      if (b - a >= MIN_CUT && e.type === "pointerup") cutOut(c, a, b, `Вирізано ${fmt1(b - a)} с`);
      else if (e.type === "pointerup") seek(n.t0);
      return;
    }
    if (st.scrub) {
      const s = st.scrub;
      st.scrub = null;
      if (e.type === "pointerup" && Math.abs(e.clientX - s.x0) < 5) pickPiece(trackTime(e)); // a click, not a drag: the piece under it
      if (!s.moved && s.word != null && e.type === "pointerup") openWordMenu(s.word, e.clientX, e.clientY);
      else if (s.wasPlaying) playClip();
      if (s.moved && e.type === "pointerup") FramePeek.scrubbed();
      return;
    }
    if (!st.drag) return;
    const c = clip();
    const which = st.drag.which;
    if (st.drag.raf) cancelAnimationFrame(st.drag.raf);
    const wasStory = st.drag.was;
    st.drag = null;
    if (which === "split") {
      // the cut lands in the pause before the nearest word, so neither part chops a word
      const j = st.words.findIndex((w) => w.start >= c.split_sec - 0.6);
      const cut = j > 0 && Math.abs(st.words[j].start - c.split_sec) < 0.6 ? startAt(j) : c.split_sec;
      setStory({ split_sec: Math.round(Math.max(c.start_sec + STORY_PART_MIN, Math.min(c.end_sec - STORY_PART_MIN, cut)) * 100) / 100 }, c, wasStory);
      return;
    }
    if (which === "start") setBounds(snap("start", c.start_sec), c.end_sec);
    else setBounds(c.start_sec, snap("end", c.end_sec));
  }

  // ─── Card with the full phrase above the track (for phrases too narrow for their text) ───
  function phraseRange(el) {
    const a = Number(el.dataset.a), b = Number(el.dataset.b);
    let j0 = -1, j1 = -1;
    st.words.forEach((w, j) => { if (w.start >= a - 0.001 && w.end <= b + 0.001) { if (j0 < 0) j0 = j; j1 = j; } });
    return [j0, j1];
  }
  function showPhraseCard(el) {
    if (st.scrub || st.drag || st.pop) return;
    clearTimeout(st.cardHide);
    if (st.card && st.card.phr === el) return;
    hidePhraseCard(true);
    const [j0, j1] = phraseRange(el);
    if (j0 < 0) return;
    const c = clip();
    let inner = "";
    for (let j = j0; j <= j1; j++) {
      const w = st.words[j];
      const wIn = w.start >= c.start_sec - 0.05 && w.start < c.end_sec;
      inner += `<span class="w${wIn ? "" : " out"}" data-j="${j}">${esc(w.word)}</span> `;
    }
    const card = document.createElement("div");
    card.className = "ed-phrcard";
    card.innerHTML = `<small>${fmt(st.words[j0].start)} – ${fmt(st.words[j1].end)} · клік по слову</small>${inner}`;
    $("editor").appendChild(card);
    const tr = $("edTrack").getBoundingClientRect(), pr = el.getBoundingClientRect();
    const cw = Math.min(card.offsetWidth, tr.width);
    card.style.maxWidth = `${Math.min(440, tr.width)}px`;
    card.style.left = `${Math.max(tr.left, Math.min(pr.left, tr.right - cw))}px`;
    card.style.top = `${Math.max(4, tr.top - card.offsetHeight - 6)}px`;
    card.addEventListener("mouseenter", () => clearTimeout(st.cardHide));
    card.addEventListener("mouseleave", () => hidePhraseCard());
    card.addEventListener("click", (ev) => {
      const w = ev.target.closest(".w");
      if (!w) return;
      if (st.muteMode) { toggleWordMute(Number(w.dataset.j)); return; } // «＋ Слова вручну» works in the full-phrase card too
      hidePhraseCard(true);
      openWordMenu(Number(w.dataset.j), ev.clientX, ev.clientY);
    });
    st.card = { el: card, phr: el };
  }
  function hidePhraseCard(now = false) {
    clearTimeout(st.cardHide);
    const go = () => { if (st.card) { st.card.el.remove(); st.card = null; } };
    if (now) go(); else st.cardHide = setTimeout(go, 160);
  }
  function onTrackOver(e) {
    const el = e.target.closest(".phr");
    if (el && (el.classList.contains("more") || el.classList.contains("tiny"))) showPhraseCard(el);
    else if (st.card) hidePhraseCard();
  }

  function openWordMenu(j, x, y) {
    closePop();
    const w = st.words[j];
    const c0 = clip();
    const inClip = w.start >= c0.start_sec - 0.05 && w.start < c0.end_sec;
    const pop = document.createElement("div");
    pop.className = "ed-wpop"; // not .ed-pop: that class is the Темп/Мат chip pop-ups
    pop.id = "edPop";
    pop.setAttribute("role", "menu");
    pop.innerHTML = `<div class="cap">«${esc(w.word)}» · ${fmt(w.start)}</div>
      ${inClip ? `<button class="ed-btn" type="button" role="menuitem" data-p="play">${icon("play")}Слухати звідси</button>` : ""}
      <button class="ed-btn" type="button" role="menuitem" data-p="start">${icon("right")}Почати з цього слова</button>
      <button class="ed-btn" type="button" role="menuitem" data-p="end">${icon("left")}Закінчити цим словом</button>
      ${inClip ? "" : `<div class="cap">Поза кліпом. Щоб почути, спершу посунь дужку.</div>`}
      ${/\p{L}/u.test(w.word) ? `<hr><button class="ed-btn" type="button" role="menuitem" data-p="name">${icon("pen")}Виправити імʼя в усьому відео</button>` : ""}`;
    pop.addEventListener("click", (ev) => {
      const a = ev.target.closest("[data-p]")?.dataset.p;
      if (!a) return;
      if (a === "name") { openNameFix(w.word, x, y); return; }
      const c = clip();
      if (a === "start") {
        if (startAt(j) >= c.end_sec - MIN_LEN) toast("Це слово після кінця кліпу. Спершу посунь кінець.", true); else setBounds(startAt(j), c.end_sec);
      } else if (a === "end") {
        if (endAt(j) <= c.start_sec + MIN_LEN) toast("Це слово перед початком кліпу. Спершу посунь початок.", true); else setBounds(c.start_sec, endAt(j));
      } else {
        playClip(Math.max(c.start_sec, w.start - 0.05));
      }
      closePop();
    });
    showPop(pop, x, y);
  }
  function showPop(pop, x, y) {
    $("editor").appendChild(pop);
    st.pop = pop;
    placePop(pop, x, y);
    pop.querySelector("button").focus();
  }
  /** Under the click, but always whole on the screen. */
  function placePop(pop, x, y) {
    pop.style.left = `${Math.max(8, Math.min(x, window.innerWidth - pop.offsetWidth - 8))}px`;
    pop.style.top = `${Math.max(8, Math.min(y + 12, window.innerHeight - pop.offsetHeight - 8))}px`;
  }

  /** «Виправити імʼя в усьому відео»: the right spelling, then every similar word of the video with a tick.
   *  Only the author knows which of them are the same name, so nothing changes before the gold button. */
  function openNameFix(word, x, y) {
    closePop();
    const was = word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
    const pop = document.createElement("form");
    pop.className = "ed-wpop ed-names";
    pop.id = "edPop";
    pop.setAttribute("aria-label", "Виправити імʼя в усьому відео");
    pop.innerHTML = `<label class="cap" for="edNameIn">Як правильно писати «${esc(was)}»?</label>
      <input id="edNameIn" type="text" maxlength="60" autocomplete="off" spellcheck="false" value="${esc(was)}">
      <div class="cap" id="edNameNote" role="status" hidden></div>
      <div class="nm-list" id="edNameList" hidden></div>
      <button class="ed-btn primary" type="submit" disabled>Виправити всюди</button>`;
    const inp = pop.querySelector("input"), note = pop.querySelector("#edNameNote"), list = pop.querySelector(".nm-list"), go = pop.querySelector("[type=submit]");
    let found = [], foundFor = "", timer = 0;
    const ticked = () => found.filter((_, i) => list.querySelector(`input[data-i="${i}"]`)?.checked);
    const say = (text) => { note.textContent = text; note.hidden = !text; };
    const count = () => {
      const n = ticked().reduce((s, f) => s + f.count, 0);
      go.textContent = n ? `Виправити всюди (${n})` : "Виправити всюди";
      go.disabled = !n;
    };
    const search = async () => {
      const now = inp.value.trim();
      if (now === foundFor) return;
      foundFor = now;
      found = []; list.hidden = true; list.innerHTML = ""; count(); say("");
      if (!now || now === was) return;
      try {
        const d = await api(`/api/projects/${pid()}/names/lookalikes`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ was, now }) });
        if (foundFor !== now || st.pop !== pop) return; // typed on, or closed
        found = d.found;
      } catch (e) {
        if (foundFor === now && st.pop === pop) { foundFor = ""; say(e.message); placePop(pop, x, y); }
        return;
      }
      list.innerHTML = found.map((f, i) => `<label><input type="checkbox" data-i="${i}" ${f.sure ? "checked" : ""}><span>${esc(f.was)} → <b>${esc(f.now)}</b></span>${f.count > 1 ? `<small>×${f.count}</small>` : ""}</label>`).join("");
      list.hidden = false;
      say(found.length > 1 ? "Зніми галочки там, де це інше слово" : "Схожих слів більше немає");
      count();
      placePop(pop, x, y);
    };
    inp.addEventListener("input", () => { go.disabled = true; clearTimeout(timer); timer = setTimeout(search, 300); });
    list.addEventListener("change", count);
    pop.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (inp.value.trim() !== foundFor) { clearTimeout(timer); search(); return; } // Enter right after typing: show the list first
      const picked = ticked();
      if (!picked.length || go.disabled) return;
      go.disabled = true;
      const n = picked.reduce((s, f) => s + f.count, 0), label = `«${foundFor}» виправлено, слів: ${n}`;
      try {
        const d = await api(`/api/projects/${pid()}/names`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ names: Object.fromEntries(picked.map((f) => [f.was, f.now])) }) });
        const entry = { names: true, pid: pid(), before: d.before, after: d.after, label, tick: ++tick };
        sLog.push(entry);
        sRedo.length = 0;
        closePop();
        reloadText();
        toastUndo(label, () => { const k = sLog.indexOf(entry); if (k >= 0) { sLog.splice(k, 1); sRedo.push(entry); entry.tick = ++tick; } namesGo(entry, true); });
      } catch (e) {
        go.disabled = false;
        say(e.message);
      }
    });
    $("editor").appendChild(pop);
    st.pop = pop;
    placePop(pop, x, y);
    inp.focus();
    inp.select();
  }
  function closePop() { if (st.pop) { st.pop.remove(); st.pop = null; } }

  /** Click on a стик of a glued clip: listen to the jump, or take the clip apart there again. */
  function openFoldMenu(a, b, el) {
    closePop();
    video().pause();
    const c = clip(), pcs = gluePieces(c), k = pcs.findIndex((pc) => Math.abs(pc.end - a) < 0.02);
    const pop = document.createElement("div");
    pop.className = "ed-wpop";
    pop.id = "edPop";
    pop.setAttribute("role", "menu");
    pop.innerHTML = `<div class="cap">Стик · кліп ${k + 1} → кліп ${k + 2}</div>
      <button class="ed-btn ghost" type="button" role="menuitem" data-p="play">${icon("play")}Послухати перехід</button>
      <button class="ed-btn" type="button" role="menuitem" data-p="unglue">${icon("scissors")}Розʼєднати тут</button>
      <button class="ed-btn ghost" type="button" role="menuitem" data-p="drop" data-k="${k + 1}">${icon("trash")}Прибрати кліп ${k + 1} (ліворуч)</button>
      <button class="ed-btn ghost" type="button" role="menuitem" data-p="drop" data-k="${k + 2}">${icon("trash")}Прибрати кліп ${k + 2} (праворуч)</button>
      <div class="cap">Між ними вирізано ${durLabel(b - a)} відео</div>`;
    const r = el.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left - 100, window.innerWidth - 240))}px`;
    pop.style.top = `${Math.min(r.bottom + 6, window.innerHeight - 220)}px`;
    pop.addEventListener("click", (ev) => {
      const act = ev.target.closest("[data-p]")?.dataset.p;
      if (!act) return;
      closePop();
      if (act === "play") playClip(Math.max(c.start_sec, a - 3));
      else if (act === "drop") { const n = Number(ev.target.closest("[data-k]").dataset.k); reshape(`/api/projects/${pid()}/clips/${c.clip_index}/drop-piece`, { piece: n }, `🗑 Кліп ${n} прибрано`, c.clip_index); }
      else unglue(c, a, b);
    });
    $("editor").appendChild(pop);
    st.pop = pop;
    pop.querySelector("button").focus();
  }
  /** A cut mark: make it a real border between two parts (two videos), or take the cut away. */
  function openMarkMenu(t, x, y) {
    closePop();
    const c = clip(), short = t - c.start_sec < MIN_PIECE || c.end_sec - t < MIN_PIECE;
    const pop = document.createElement("div");
    pop.className = "ed-wpop ed-markpop";
    pop.id = "edPop";
    pop.setAttribute("role", "menu");
    pop.innerHTML = `<div class="cap">Розріз · ${fmt(t)}</div>
      <button class="ed-btn" type="button" role="menuitem" data-p="parts"${short ? " disabled" : ""}>${icon("link")}<span>Зробити межею частин (Ч1 | Ч2)<small>${short ? `частина має бути від ${MIN_PIECE} с` : "лише тоді вийде два окремі відео"}</small></span></button>
      <button class="ed-btn ghost" type="button" role="menuitem" data-p="off">${icon("close")}Прибрати розріз</button>`;
    $("editor").appendChild(pop);
    pop.style.left = `${Math.max(8, Math.min(x + 8, window.innerWidth - pop.offsetWidth - 8))}px`;
    pop.style.top = `${Math.min(y + 8, window.innerHeight - pop.offsetHeight - 8)}px`;
    pop.addEventListener("click", (ev) => {
      const act = ev.target.closest("[data-p]")?.dataset.p;
      if (!act) return;
      closePop();
      if (act === "parts") cutAt(t, true);
      else { st.piece = null; savePieces(c, { splits: (c.splits || []).filter((q) => Math.abs(q - t) > 0.01) }, "прибрано розріз", "Розріз прибрано"); }
    });
    st.pop = pop;
    pop.querySelector("button:not(:disabled)").focus();
  }
  const unglue = (c, a, b) => reshape(`/api/projects/${pid()}/clips/${c.clip_index}/unglue`, { at: (a + b) / 2 }, "✂ Розʼєднано на два кліпи", c.clip_index);

  /** Right mouse button on the timeline: split at that moment, or cut out the phrase under the pointer. */
  function openTrackMenu(e) {
    const c = clip();
    if (!c || e.target.closest(".fold, .seam, .pband.dim")) return; // these have their own click
    e.preventDefault();
    closePop();
    hidePhraseCard(true);
    if (e.target.closest(".sp")) { openMarkMenu(Number(e.target.closest(".sp").dataset.t), e.clientX, e.clientY); return; }
    if (e.target.closest(".rm")) return;
    pickPiece(trackTime(e));
    const t = trackTime(e), phr = e.target.closest(".phr");
    const a = phr ? Math.max(c.start_sec + 0.05, Number(phr.dataset.a)) : 0, b = phr ? Math.min(c.end_sec - 0.05, Number(phr.dataset.b)) : 0;
    const cut = b - a >= MIN_CUT && !cutsOf(c).some(([x, y]) => x <= a && y >= b);
    const inside = t > c.start_sec && t < c.end_sec;
    if (!inside && !cut) return;
    const pc = pickedPiece(c), two = inside && t - c.start_sec >= MIN_PIECE && c.end_sec - t >= MIN_PIECE;
    const pop = document.createElement("div");
    pop.className = "ed-wpop";
    pop.id = "edPop";
    pop.setAttribute("role", "menu");
    pop.innerHTML = `<div class="cap">${fmt(t)}</div>
      ${inside ? `<button class="ed-btn" type="button" role="menuitem" data-p="piece">${icon("scissors")}Розрізати тут<kbd>Shift + клік</kbd></button>` : ""}
      ${pc ? `<button class="ed-btn" type="button" role="menuitem" data-p="del">${icon("trash")}Видалити цей шматок<kbd>Del</kbd></button>` : ""}
      ${cut ? `<button class="ed-btn" type="button" role="menuitem" data-p="cut">${icon("trash")}Викинути цю фразу<small>−${fmt1(b - a)} с</small></button>` : ""}
      ${two ? `<button class="ed-btn ghost" type="button" role="menuitem" data-p="split">${icon("link")}Розділити на частини тут<small>Ч1 | Ч2</small></button>` : ""}`;
    $("editor").appendChild(pop);
    pop.style.left = `${Math.max(8, Math.min(e.clientX, window.innerWidth - pop.offsetWidth - 8))}px`;
    pop.style.top = `${Math.min(e.clientY + 6, window.innerHeight - pop.offsetHeight - 8)}px`;
    pop.addEventListener("click", (ev) => {
      const act = ev.target.closest("[data-p]")?.dataset.p;
      if (!act) return;
      closePop();
      if (act === "split") cutAt(t);
      else if (act === "piece") cutPiece(t);
      else if (act === "del") deletePiece();
      else cutOut(c, a, b, `Фразу викинуто: −${fmt1(b - a)} с`);
    });
    st.pop = pop;
    pop.querySelector("button").focus();
  }

  /** The title being edited is saved to its own clip before another one opens. */
  function leaveTitle() { if (document.activeElement === $("edClipTitle")) $("edClipTitle").blur(); }

  // ─── Post texts & status ───────────────────────────────────────────────────
  async function patch(fields, quiet = false, c = clip()) {
    try {
      const sent = api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(fields),
      });
      st.patching = sent.catch(() => null);
      const data = await sent;
      for (const k of Object.keys(fields)) if (k in data.clip) c[k] = data.clip[k]; // only what we sent: a pending trim must not be undone
      if (!quiet) toast("Збережено");
      return true;
    } catch (e) {
      toast("Не вдалося зберегти: " + e.message, true);
      return false;
    }
  }

  const shelfName = (f) => ({ new: "Вірусні", keep: "В роботі", done: "Виконані", drop: "Не беру", reserve: "Запас" })[f];

  /** «⬆ Перенести у «Вірусні»»: a clip from «Запас» joins the main shelf. */
  async function promote(c = clip()) {
    closeStatusMenu();
    if (!c || !c.reserve) return;
    const vis = stripClips();
    if (c === clip() && vis.includes(st.cur)) st.anchor = vis.indexOf(st.cur);
    c.reserve = 0;
    renderList(); renderDetails();
    try {
      await api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reserve: false }),
      });
      toast("⬆ Перенесено у «Вірусні»");
    } catch (e) {
      c.reserve = 1;
      renderList(); renderDetails();
      toast("Не вдалося перенести: " + e.message, true);
    }
  }

  /**
   * The author picked a status by a key or in the menu. «Не беру» for the clip on the screen of step 1 first asks why, over the
   * video (drop_reason.js); the clip is marked after the answer. Going on to another clip counts as «без причини».
   */
  function pick(status, c = clip()) {
    if (!c) return;
    if (c !== clip() || st.mode === "vx") { mark(status, c); return; }
    if (status === "drop" && DropReason.asking()) { DropReason.answer(""); return; } // N once more: no reason
    DropReason.cancel();
    if (status !== "drop" || c.review_status === "drop") { mark(status, c); return; }
    closeStatusMenu();
    closePop();
    video().pause();
    DropReason.ask(c.num, (reason, leaving) => mark("drop", c, { reason, move: !leaving }));
  }
  /** The reason of a clip that is already «Не беру», from the state menu. The chosen one again takes it away. */
  async function setReason(c, reason) {
    closeStatusMenu();
    const was = c.drop_reason || "";
    c.drop_reason = reason === was ? "" : reason;
    renderDetails();
    try {
      await api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ drop_reason: c.drop_reason }),
      });
      toast(`№${c.num}: ${c.drop_reason ? DropReason.label(c.drop_reason) : "без причини"}`);
    } catch (e) {
      c.drop_reason = was;
      renderDetails();
      toast("Не вдалося зберегти причину: " + e.message, true);
    }
  }

  /**
   * Sets the clip status. A clip that leaves the open shelf makes way: the next clip of that shelf opens. «Виконано» and «Не беру» delete the clip's
   * rendered files on the server; its bounds, text and style stay, so «Скачати» makes them again.
   */
  async function mark(status, c = clip(), { undo = true, log = undo, reason = "", move = true } = {}) {
    closeStatusMenu();
    if (!c) return;
    const prev = c.review_status || "";
    if (prev === status) return;
    const vis = stripClips();
    if (c === clip() && vis.includes(st.cur)) st.anchor = vis.indexOf(st.cur);
    const prevReserve = c.reserve, prevWhy = c.drop_reason || "";
    c.review_status = status;
    c.drop_reason = status === "drop" ? reason : "";
    if (status) c.reserve = 0; // a reviewed clip leaves «Запас» (the server does the same)
    renderList(); renderDetails();
    // step 1: the clip left the open shelf; step 2: it is no longer «В роботі». Either way the next clip of the strip opens
    const left = move && c === clip() && (st.mode === "vx" ? shelfOf(c) !== st.vxFilter : !matches(c));
    if (left) {
      const rest = stripClips().filter((i) => st.mode !== "vx" || st.vxFilter !== "keep" || st.clips[i].review_status === "keep");
      if (rest.length) select(rest[Math.min(st.anchor, rest.length - 1)]);
    }
    // into the history at once, so a quick Ctrl+Z finds it; the requests go one after another, so the last state wins
    const here = pid(), entry = { c, prev, prevWhy, next: status, why: reason, tick: ++tick };
    if (log) { sLog.push(entry); sRedo.length = 0; }
    const url = `/api/projects/${pid()}/clips/${c.clip_index}`;
    const sent = (st.marking || Promise.resolve()).then(() => api(url, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ review_status: status, drop_reason: status === "drop" ? reason : "" }),
    }));
    st.marking = sent.catch(() => null);
    try {
      const data = await sent;
      const freed = data.freed_bytes || 0;
      const msg = { "": "Знову «Нове»", keep: "✓ В роботі", done: "✓ Виконано", drop: "✕ Не беру" + (reason ? `: ${DropReason.label(reason)}` : "") }[status]
        + (freed ? `. Звільнено ${kb(freed)}` : "");
      const back = () => { if (here !== pid()) return; const k = sLog.indexOf(entry), c = live(entry.c); if (k >= 0) sLog.splice(k, 1); const i = st.clips.indexOf(c); mark(prev, c, { undo: false, reason: prevWhy }); if (i >= 0 && (st.mode !== "vx" || (prev || (c.reserve ? "reserve" : "new")) === st.vxFilter)) select(i); };
      const shelf = shelfName(shelfOf(c));
      const where = !status || msg.includes(shelf) ? "" : ` → «${shelf}»`;  // «✓ В роботі · №6», not «… → «В роботі»» twice
      if (undo && prev !== status) toastUndo(left ? `${msg} · №${c.num}${where}` : msg, back);
      else toast(msg);
    } catch (e) {
      if (sLog.includes(entry)) sLog.splice(sLog.indexOf(entry), 1);
      c.review_status = prev;
      c.drop_reason = prevWhy;
      c.reserve = prevReserve;
      renderList(); renderDetails();
      toast("Не вдалося змінити статус: " + e.message, true);
    }
    renderList();
  }

  const stateRow = (c) => ({ clip_index: c.clip_index, review_status: c.review_status || "", drop_reason: c.drop_reason || "", reserve: !!c.reserve });
  function putStates(rows) {
    const by = new Map(rows.map((r) => [r.clip_index, r]));
    st.clips.forEach((c) => { const r = by.get(c.clip_index); if (r) { c.review_status = r.review_status; c.drop_reason = r.drop_reason; c.reserve = r.reserve ? 1 : 0; } });
    renderList(); renderDetails();
  }
  const sendStates = (rows) => api(`/api/projects/${pid()}/clip-states`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clips: rows }) });
  /** «Вибрати кілька»: one state for all these clips, undone together (each clip gets its own old state back). */
  async function markMany(status, clips, reason = "") {
    const moved = clips.filter((c) => (c.review_status || "") !== status || (!status && c.reserve)), n = moved.length;
    if (!n) return;
    const here = pid(), vis = stripClips();
    if (moved.includes(clip()) && vis.includes(st.cur)) st.anchor = vis.indexOf(st.cur);
    const before = moved.map(stateRow), after = before.map((r) => ({ ...r, review_status: status, drop_reason: status === "drop" ? reason : "", reserve: false }));
    const opened = clip()?.clip_index, name = shelfName(status || "new");
    putStates(after);
    if (moved.includes(clip()) && !stripClips().includes(st.cur)) { // the open clip left the shelf: the next one of it opens
      const rest = vxEmpty() ? [] : stripClips();
      if (rest.length) select(rest[Math.min(st.anchor, rest.length - 1)]);
    }
    const label = `${n} ${clipsWord(n)} → «${name}»${reason ? `: ${DropReason.label(reason)}` : ""}`;
    const sent = sendStates(after); // Ctrl+Z works at once and waits for this answer
    const entry = { many: true, pid: here, before, after, opened, label, tick: ++tick, saved: sent.then(() => true, () => false) };
    sLog.push(entry);
    sRedo.length = 0;
    try {
      const freed = (await sent).freed_bytes || 0;
      if (!sLog.includes(entry)) return; // undone while it was being saved
      if (here === pid()) toastUndo(label + (freed ? `. Звільнено ${kb(freed)}` : ""), () => { const k = sLog.indexOf(entry); if (k >= 0) { sLog.splice(k, 1); sRedo.push(entry); entry.tick = ++tick; } manyGo(entry, true); });
    } catch (e) {
      [sLog, sRedo].forEach((l) => { if (l.includes(entry)) l.splice(l.indexOf(entry), 1); });
      if (here === pid()) putStates(before);
      toast("Не вдалося змінити стан: " + e.message, true);
    }
  }
  /** «↶ Повернути» / Ctrl+Z / Ctrl+Y for markMany. */
  async function manyGo(e, back) {
    if (e.pid !== pid()) return;
    const rows = back ? e.before : e.after;
    if (!(await e.saved) || e.pid !== pid()) return;
    try {
      await sendStates(rows);
      if (e.pid !== pid()) return;
      putStates(rows);
      const vis = vxEmpty() ? [] : stripClips(), was = st.clips.findIndex((c) => c.clip_index === e.opened);
      if (back && vis.includes(was)) select(was);
      else if (vis.length && !vis.includes(st.cur)) select(vis[0]);
      toast(`${back ? "↶ Скасовано" : "↷ Повернуто"}: ${e.label}`);
    } catch (err) {
      toast("Не вдалося: " + err.message, true);
    }
  }
  /** A state picked for the marked clips, by a button or a key. Step 1 asks once why «Не беру», as it does for one clip. */
  function pickMany(status, clips) {
    if (status === "drop" && DropReason.asking()) { DropReason.answer(""); return; } // N once more: no reason
    DropReason.cancel();
    if (!clips.length) return;
    if (status !== "drop" || st.mode === "vx") { markMany(status, clips); return; }
    closePop();
    video().pause();
    DropReason.ask(0, (reason) => markMany("drop", clips, reason), `${clips.length} ${clipsWord(clips.length)}`);
  }
  /** «Прибрати паузи» in many clips, one after another. Clips whose pauses are cut out already stay as the author left them. */
  async function pausesMany(clips, onStep) {
    const here = pid(), { gap, keep } = PAUSE_MODES[pauseMode()], undo = [];
    let sec = 0, error = "";
    for (const [i, c] of clips.entries()) {
      onStep(i);
      if (!c.cuts_off && savedCuts(c).some((x) => !isSeam(x))) continue;
      histOf(c); // the starting point for Ctrl+Z
      const was = { cuts: c.cuts || [], cuts_off: !!c.cuts_off };
      try {
        const d = await api(`/api/projects/${here}/clips/${c.clip_index}/pauses`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ min_gap: gap, keep }),
        });
        if (here !== pid()) return;
        c.cuts = d.clip.cuts;
        c.cuts_off = 0;
        commit(c, "автопаузи");
        if (d.count) { undo.push([c, was]); sec += d.removed_sec; }
      } catch (e) { error = e.message; break; }
    }
    if (here !== pid()) return;
    redrawCuts();
    if (error) { toast("Не вдалося знайти паузи: " + error, true); return; }
    if (!undo.length) { toast(`Нових пауз, довших за ${fmt1(gap)} с, немає`); return; }
    toastUndo(`✂ Паузи прибрано: ${undo.length} ${clipsWord(undo.length)} · −${fmt1(sec)} с`, async () => {
      if (here !== pid()) return;
      try {
        for (const [c, was] of undo) {
          await api(`/api/projects/${here}/clips/${c.clip_index}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(was) });
          c.cuts = was.cuts;
          c.cuts_off = was.cuts_off ? 1 : 0;
          commit(c, "повернуто паузи");
        }
        toast("↶ Паузи повернуто");
      } catch (e) { toast("Не вдалося: " + e.message, true); }
      redrawCuts();
    });
  }
  function redrawCuts() {
    renderList(); renderTrack(); renderPauses();
    if (typeof Vertical !== "undefined") Vertical.onClip();
  }

  /** `more` = [label, action]: one more button before the undo. */
  function toastUndo(msg, onUndo, label = "↶ Повернути", more = null) {
    const t = toastAct(msg, label, onUndo);
    if (more) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "ed-toast-undo"; b.textContent = more[0];
      b.addEventListener("click", () => { t.classList.remove("on", "act"); more[1](); }, { once: true });
      t.insertBefore(b, t.lastChild);
    }
    t._h = setTimeout(() => { t.classList.remove("on", "act"); showWide(); }, 5000);
  }
  /** A note with a button; stays until something hides it. */
  function toastAct(msg, label, onClick) {
    const t = $("edToast");
    t.innerHTML = `<span></span><button type="button" class="ed-toast-undo"></button>`;
    t.firstChild.textContent = msg;
    t.lastChild.textContent = label;
    delete t.dataset.job;
    t.classList.remove("err");
    t.classList.add("on", "act");
    t.querySelector("button").addEventListener("click", () => { t.classList.remove("on", "act"); onClick(); }, { once: true });
    clearTimeout(t._h);
    return t;
  }

  // ─── Status menu (one drop-down shared by step 1 and step 2) ──────────────
  /**
   * The menu of a clip. From a button (anchor = the button) it belongs to the open clip; from the right mouse button
   * (`at` = the pointer) it belongs to the clip under the pointer, which need not be open.
   * It never shows everything at once: «Нове ▾» opens the states, «⋯» the actions (`acts`), the right button the states and «Дії з кліпом…».
   */
  function openStatusMenu(btn, target = clip(), at = null, acts = false) {
    const m = $("edStatusMenu");
    const c = target;
    if (!c) return;
    closeStatusMenu();
    st.menuClip = c;
    st.menuAt = at;
    st.menuSwap = false;
    m.querySelectorAll("[data-s]").forEach((b) => { if (b.tagName === "BUTTON") b.setAttribute("aria-checked", String(b.dataset.s === (c.review_status || ""))); });
    const s = c.review_status || "";
    DropReason.chips($("edMenuWhy"), s === "drop" ? c.drop_reason || "" : null);
    $("edPromote").hidden = !(c.reserve && !s);
    $("edMenuOpen").hidden = c === clip();
    [2, 3].forEach((n) => { $("edSplit" + n).hidden = len(c) < n * STORY_PART_MIN; });
    $("edSplitHere").hidden = c !== clip() || st.mode !== "table" || len(c) < 2 * MIN_PIECE; // the player stands in the open clip only
    const pcs = gluePieces(c);
    $("edMenuUnglue").hidden = !pcs.length;
    $("edMenuUnglueT").textContent = pcs.length > 2 ? `відʼєднати останній, кліп ${pcs.length}` : "назад на два кліпи";
    $("edMenuPauses").hidden = !c.cuts_off && savedCuts(c).some((x) => !isSeam(x)); // already cut out
    const nx = mergeNeighbour(c, true), pv = mergeNeighbour(c, false);
    $("edMergeNext").hidden = !nx;
    $("edMergePrev").hidden = !pv;
    $("edMergeAny").hidden = st.clips.length < 2;
    $("edSubSplitW").hidden = $("edSplitHere").hidden && $("edSplit2").hidden && $("edSplit3").hidden;
    $("edSubGlueW").hidden = $("edMergeNext").hidden && $("edMergePrev").hidden && $("edMergeAny").hidden;
    [["edMergeNext", nx], ["edMergePrev", pv]].forEach(([id, o]) => { if (o) { $(id + "T").textContent = `№${o.num}`; $(id).title = `№${o.num} «${o.title}»`; } });
    const some = [...$("edMenuActs").querySelectorAll("button")].some((b) => !b.hidden);
    FramePeek.menu(acts && c === clip() && st.mode === "table"); // it is about the track of step 1
    if (acts && !some && $("edMenuPeek").hidden) { st.menuClip = null; toast("Для цього кліпу дій немає"); return; }
    $("edMenuStates").hidden = acts;
    $("edMenuActs").hidden = !acts;
    $("edMenuMore").hidden = $("edMenuHr").hidden = !at || !some;
    m.hidden = false;
    placeStatusMenu(btn);
    if (btn) btn.setAttribute("aria-expanded", "true");
    st.menuBtn = btn;
    if (at) renderList(); // marks the card under the pointer
    menuItems()[acts ? 0 : Math.max(0, menuItems().findIndex((x) => x.getAttribute("aria-checked") === "true"))].focus({ preventScroll: true });
  }
  /** Step 3: the same states for a find. The pick goes to onPick(status); null closes the menu. */
  function findMenu(onPick, btn = null, at = null) {
    closeStatusMenu();
    closePop();
    if (!onPick) return;
    const m = $("edStatusMenu");
    st.menuPick = onPick; st.menuAt = at; st.menuSwap = false; st.menuBtn = btn;
    m.querySelectorAll("button[data-s]").forEach((b) => b.setAttribute("aria-checked", String(!b.dataset.s)));
    DropReason.chips($("edMenuWhy"), null);
    $("edMenuStates").hidden = false;
    $("edMenuActs").hidden = $("edMenuMore").hidden = $("edMenuHr").hidden = true;
    m.hidden = false;
    placeStatusMenu(btn);
    if (btn) btn.setAttribute("aria-expanded", "true");
    menuItems()[0].focus({ preventScroll: true });
  }
  function placeStatusMenu(btn = st.menuBtn) {
    const m = $("edStatusMenu"), at = st.menuAt;
    const h = m.offsetHeight, w = m.offsetWidth;
    let top, left;
    if (at) {
      top = at.y + h + 8 > window.innerHeight ? at.y - h : at.y; // near the bottom edge (the strip) the menu opens upwards
      left = Math.min(at.x, window.innerWidth - w - 8);
    } else {
      const b = btn.getBoundingClientRect();
      top = b.top - h - 8 > 8 ? b.top - h - 8 : Math.min(window.innerHeight - h - 8, b.bottom + 8);
      left = Math.min(btn.classList.contains("ed-actsbtn") ? b.right - w : b.left, window.innerWidth - w - 8); // «⋯» stands at the right end: its menu opens to the left
    }
    m.style.top = `${Math.max(8, top)}px`;
    m.style.left = `${Math.max(8, left)}px`;
  }
  /** «Дії з кліпом…»: the actions take the place of the states in the same menu. */
  function showActions() {
    $("edMenuStates").hidden = $("edMenuMore").hidden = $("edMenuHr").hidden = true;
    $("edMenuActs").hidden = false;
    st.menuSwap = true;
    placeStatusMenu();
    menuItems()[0].focus({ preventScroll: true });
  }
  /** The buttons the arrows walk over. */
  const menuItems = () => [...$("edStatusMenu").querySelectorAll("button")].filter((b) => !b.closest("[hidden]"));
  /** Right mouse button on a clip card, the video or the title row: the clip menu instead of the browser's own. */
  function ctxMenu(e, target) {
    if (!target) return;
    e.preventDefault();
    e.stopPropagation();
    openStatusMenu(null, target, { x: e.clientX, y: e.clientY });
  }
  function closeStatusMenu() {
    const m = $("edStatusMenu");
    if (!m || m.hidden) return;
    const back = m.contains(document.activeElement) ? st.menuBtn : null; // Esc or a pick: the keyboard returns to «Статус ▾»
    m.hidden = true;
    const marked = st.menuClip;
    st.menuClip = st.menuPick = null;
    if (marked && $("edList").querySelector(".ctx")) renderList();
    if (st.menuBtn) { st.menuBtn.setAttribute("aria-expanded", "false"); st.menuBtn = null; }
    if (back && back.isConnected) back.focus({ preventScroll: true });
  }

  // ─── «Прибрати паузи» (jump cut) ───────────────────────────────────────────
  const fmt1 = (x) => (Math.round(x * 10) / 10).toFixed(1).replace(".", ",");
  /** The clip's cut pauses that still lie inside its bounds. */
  const savedCuts = (c) => (c?.cuts || []).filter(([a, b]) => a >= c.start_sec && b <= c.end_sec && b > a);
  /** The cuts that really apply: none while the user has switched the pause cuts off (they stay saved). */
  const cutsOf = (c) => { // the seams of a glued clip and the deleted pieces stay cut even with pauses off
    const own = c?.cuts_off ? seamsOf(c) : savedCuts(c);
    return c?.removed?.length ? mergeCuts([...own, ...removedPieces(c)]) : own;
  };
  /** The seams of a glued clip: its saved cuts longer than MERGE_MAX_GAP (twin of db.seam_cuts). They are its shape, not pauses. */
  const isSeam = ([a, b]) => b - a > MERGE_MAX_GAP;
  const seamsOf = (c) => savedCuts(c).filter(isSeam).sort((x, y) => x[0] - y[0]);
  /** The pieces of a clip glued from far-apart clips: its saved cuts longer than MERGE_MAX_GAP are the seams. [] for an ordinary clip. */
  function gluePieces(c) {
    const seams = seamsOf(c);
    if (!seams.length) return [];
    const out = [];
    let from = c.start_sec;
    seams.forEach(([a, b]) => { out.push({ start: from, end: a }); from = b; });
    out.push({ start: from, end: c.end_sec });
    out.forEach((pc, k) => { pc.k = k + 1; pc.n = out.length; });
    return out;
  }
  /** How long the clip really plays: its length without the cut-out pauses (and the cut-out gap of two glued clips). */
  const playLen = (c) => len(c) - cutsOf(c).reduce((a, [x, y]) => a + (y - x), 0);
  /** A moment of the source video (seconds from the clip start) as the viewer counts it: cut-out parts before it do not count. */
  const playPos = (c, t) => t - cutsOf(c).reduce((a, [x, y]) => a + Math.max(0, Math.min(t + c.start_sec, y) - x), 0);
  const MIN_CUT = 0.15;
  /** Sorts the cuts and joins the ones that touch or overlap. */
  function mergeCuts(list) {
    const out = [];
    [...list].sort((x, y) => x[0] - y[0]).forEach(([a, b]) => {
      const r = [Math.round(a * 100) / 100, Math.round(b * 100) / 100];
      if (out.length && r[0] <= out[out.length - 1][1]) out[out.length - 1][1] = Math.max(out[out.length - 1][1], r[1]);
      else out.push(r);
    });
    return out;
  }
  /** «еее», «ааа», «мм»…: filler sounds the transcript caught (not the real word «а»), not yet cut. */
  const FILLER = /^(?:е+|е+х+|м{1,}|гм+|хм+|а{2,}|э+|u+h+|u+m+|e+r+|e+h+|h+m+)$/i;
  function fillersOf(c) {
    if (!c || c.cuts_off) return [];
    const cuts = cutsOf(c);
    return st.words.filter((w) => {
      const t = String(w.word || "").trim().toLowerCase().replace(/[.,!?…:;"«»\-–—]/g, "");
      return t && FILLER.test(t) && w.start >= c.start_sec && w.end <= c.end_sec && w.end - w.start > 0.05
        && !cuts.some(([a, b]) => w.start < b && w.end > a);
    }).map((w) => ({ a: Math.max(c.start_sec + 0.05, w.start - 0.03), b: Math.min(c.end_sec - 0.05, w.end + 0.03), text: String(w.word).trim().replace(/[.,!?…]/g, "").slice(0, 6) }));
  }
  const removedOf = (c) => cutsOf(c).reduce((s, [a, b]) => s + (b - a), 0);
  /** How hard «Прибрати паузи» cuts: which pauses count and how much silence each one keeps. */
  const PAUSE_MODES = {
    calm: { label: "Спокійний", gap: 1.0, keep: 0.3, hint: "лише паузи довші за 1 с, лишає 0,3 с тиші: звучить природно" },
    normal: { label: "Звичайний", gap: 0.6, keep: 0.2, hint: "паузи довші за 0,6 с, лишає 0,2 с тиші" },
    dense: { label: "Щільний", gap: 0.4, keep: 0.1, hint: "паузи довші за 0,4 с, лишає 0,1 с тиші: швидкий темп, як у TikTok" },
  };
  function pauseMode() {
    let m = null;
    try { m = localStorage.getItem("studio-pause-mode"); } catch (_) { /* no storage */ }
    return PAUSE_MODES[m] ? m : "dense";
  }

  // Темп / Мат / «?»: buttons in the row of tools open small pop-ups
  const POPS = [["edChipTempo", "edPopTempo"], ["edChipMute", "edPopMute"], ["edHelp", "edPopHelp"]];
  function closePops(except) {
    POPS.forEach(([b, p]) => {
      if (p === except) return;
      $(p).hidden = true;
      $(b).setAttribute("aria-expanded", "false");
      $(b).classList.toggle("open", false);
    });
  }
  /** The pop-up opens upward: when the window is too short for it, it scrolls inside instead of leaving the screen. */
  function fitPop(pop, chip) {
    pop.style.maxHeight = "";
    pop.style.left = "";
    if (pop.hidden) return;
    // a parent card clips what sticks out: keep the pop-up inside it (scroll when too tall, slide left when too wide)
    let box = pop.parentElement, limit = window.innerWidth - 8, top = 8, from = 8;
    for (; box && box !== document.body; box = box.parentElement) {
      if (getComputedStyle(box).overflowX !== "visible" || getComputedStyle(box).overflowY !== "visible") {
        const r = box.getBoundingClientRect();
        limit = Math.min(limit, r.right - 8);
        top = Math.max(top, r.top + 6);
        from = Math.max(from, r.left + 8);
        break;
      }
    }
    const room = chip.getBoundingClientRect().top - 8 - top;
    if (pop.offsetHeight > room) pop.style.maxHeight = Math.max(220, room) + "px";
    const r = pop.getBoundingClientRect();
    if (r.right > limit) pop.style.left = -Math.min(r.right - limit, r.left - from) + "px";
  }
  function togglePop(chipId, popId) {
    const open = $(popId).hidden;
    closePops(open ? popId : null);
    $(popId).hidden = !open;
    fitPop($(popId), $(chipId));
    $(popId).scrollTop = 0;
    $(chipId).setAttribute("aria-expanded", String(open));
    $(chipId).classList.toggle("open", open);
  }
  /** While «＋ Своя вирізка» / «＋ Слова вручну» is on, a visible «✓ Готово» stays next to the chips (the pop-ups are closed so the track is free). */
  function renderLive() {
    const el = $("edOptsLive");
    if (!el) return;
    $("edTbar").classList.toggle("live", !!(st.cutMode || st.muteMode)); // «✓ Готово» and its hint take the place of the chips
    el.innerHTML = st.cutMode ? `<button type="button" class="ed-act on" data-a="own" aria-pressed="true">✓ Готово</button><span class="hint">Потягни по доріжці, щоб вирізати шматок</span>`
      : st.muteMode ? `<button type="button" class="ed-act on" data-a="mown" aria-pressed="true">✓ Готово</button><span class="hint">Клікай по словах на доріжці: слово без звуку</span>` : "";
  }

  /** A row of a pop-up: icon, name, then a chevron or a real switch; the explanation is in the tooltip. */
  function popRow({ a, ic, title, sw, on, go, tip }) {
    const end = sw ? `<i class="edp-sw${on ? " on" : ""}" aria-hidden="true"></i>` : go ? `<span class="edp-go" aria-hidden="true">${icon("chevr")}</span>` : "";
    const role = sw ? ` role="switch" aria-checked="${!!on}"` : "";
    return `<button type="button" class="edp-row" data-a="${a}"${role}${tip ? ` title="${esc(tip)}"` : ""}><span class="edp-ric">${ic}</span><b>${title}</b>${end}</button>`;
  }
  const undoLink = (a, label) => `<button type="button" class="edp-undo" data-a="${a}">${icon("undo")}${label}</button>`;

  function renderPauses() {
    const c = clip();
    if (!c) return;
    const cuts = c.cuts_off ? [] : savedCuts(c).filter((x) => !isSeam(x)); // the pauses only: seams and deleted pieces are not pauses
    const saved = savedCuts(c).filter((x) => !isSeam(x));
    const off = !!c.cuts_off && saved.length > 0;
    const fl = fillersOf(c);
    const base = len(c) - goneOf(c).reduce((t, [a, b]) => t + (b - a), 0); // without the video between glued pieces and the deleted ones
    const rm = base - playLen(c); // the pauses alone
    const gone = removedPieces(c).length > 0;
    renderTc(); // the whole length next to «грати» is what really plays, without the cut-out parts
    renderTraceChip();
    const btn = $("edPauses");
    btn.classList.toggle("on", cuts.length > 0);
    btn.innerHTML = cuts.length ? `${icon("check")}<span>Паузи <span class="ed-wide">прибрано · </span>−${fmt1(rm)} с</span>` : `${icon("scissors")}Прибрати паузи`;
    const bar = $("edPauseBar");
    const cut = cuts.length > 0 || st.restored.length > 0;
    const mode = pauseMode();
    bar.hidden = false;
    const pv = st.pausePreview && st.pausePreview.key === previewKey(c) ? st.pausePreview.tempos : null;
    if (!pv) loadPausePreview(c);
    const none = !cut && !saved.length && pv && Object.values(pv).every((r) => !r.count);
    btn.disabled = false;
    btn.dataset.do = none || cuts.length || off ? "menu" : "cut"; // nothing left to cut: the left half opens the same menu as the right one
    $("edPauseDuo").classList.toggle("on", cuts.length > 0);
    btn.classList.toggle("none", !!none);
    btn.title = none ? "Довгих пауз немає: кліп і так іде щільно" : cuts.length ? "Паузи прибрано. Клік: темп, своя вирізка, повернути" : off ? "Вирізки вимкнено. Клік: увімкнути" : "Вирізати довгі паузи всередині кліпу (jump cut). Чистий оригінал лишається для скачування";
    if (off) btn.innerHTML = `${icon("scissors")}Паузи вимкнено`;
    if (none) btn.innerHTML = `${icon("check")}Пауз немає`; // the button itself says it
    const pvm = pv && pv[mode];
    if (!cuts.length && !off && !none && pvm && pvm.count) btn.innerHTML += ` <small class="ed-silence-s">−${fmt1(pvm.removed_sec)} с</small>`;
    $("edChipTempoV").textContent = PAUSE_MODES[mode].label; // the left half says the rest: cut, switched off or no pauses
    renderLive();
    const sw = !none || saved.length ? popRow({ a: saved.length ? "toggle" : "cut", ic: icon("clock"), title: "Вирізати паузи", sw: true, on: cuts.length > 0,
      tip: cuts.length ? "Вимкнути: кліп піде цілий, вирізки збережуться" : off ? "Увімкнути: вирізки знову діють" : "Вирізати довгі паузи всередині кліпу" }) : "";
    if (off) {
      bar.innerHTML = `<div class="edp-rows">${sw}</div><p class="edp-note">Кліп іде цілий, вирізки збережено.</p>`;
    } else {
      const own = popRow({ a: "own", ic: icon("scissors"), title: "Своя вирізка", go: true, tip: "Виділи мишкою шматок на доріжці, і він буде вирізаний" });
      const fillerRow = fl.length ? popRow({ a: "fillers", ic: "е", title: `Вирізати «еее / ааа» · ${fl.length}`, tip: `Звуки-паразити з тексту: ${fl.map((f) => f.text).join(", ")}` }) : "";
      const seg = none ? `<p class="edp-note">Довгих пауз немає: кліп і так іде щільно.</p>` : `<div class="edp-seg" role="group" aria-label="Темп: наскільки різати паузи">${Object.entries(PAUSE_MODES).map(([k, m]) => {
        const can = pv && pv[k] ? pv[k].removed_sec : 0;
        const now = k === mode && cuts.length ? rm : can; // the picked tempo shows what is really cut, like the button beside: the author may have moved the bounds or given a pause back
        const again = now !== can && fmt1(now) !== fmt1(can) ? `. Клік: порахувати паузи заново, буде −${fmt1(can)} с` : "";
        return `<button type="button" data-m="${k}" aria-pressed="${k === mode}" title="${m.label}: ${m.hint}${again}"><b>${m.label}</b><small>${now ? "−" + fmt1(now) : "0"} с</small></button>`;
      }).join("")}</div>`;
      const after = cuts.length ? base - rm : pvm && pvm.count ? base - pvm.removed_sec : null;
      const sum = after === null ? "" : `<div class="edp-sum"><span>${cuts.length ? "" : "стане "}<b>${fmt1(after)} с</b> замість ${fmt1(base)} с</span>${cuts.length ? undoLink("all", "Повернути все") : ""}</div>`;
      bar.innerHTML = seg + sum + `<div class="edp-rows">${own}${fillerRow}${sw}</div>`;
    }
    const nMu = mutesOf(c).length;
    $("edMp4Lab").textContent = cuts.length ? "Кліп 16:9 · без пауз" + (nMu ? " · заглушено" : "") : nMu ? "Кліп 16:9 · заглушено" : "Кліп 16:9 · MP4";
    $("edMp4Info").innerHTML = cuts.length ? `${fmt1(base - rm)} с` : nMu ? `${durLabel(base)}<span class="q"> · слова без звуку</span>` : gone ? `${fmt1(base)} с` : `${durLabel(base)}<span class="q"> · весь кадр</span>`;
    $("edMp4Raw").hidden = !cuts.length && !nMu && !gone;
    // a story: «Ціла історія», or one button per part
    const parts = inParts(c);
    $("edMp4").hidden = parts;
    $("edMp4Parts").hidden = !parts;
    $("edMp4Whole").hidden = !parts;
    if (isStory(c) && !parts) $("edMp4Lab").textContent = cuts.length ? "Ціла історія 16:9 · без пауз" : "Ціла історія 16:9 · MP4";
    if (parts) {
      const cut = splitOf(c);
      const rmIn = (a, b) => cutsOf(c).reduce((s, [x, y]) => s + Math.max(0, Math.min(y, b) - Math.max(x, a)), 0);
      const durs = [cut - c.start_sec - rmIn(c.start_sec, cut), c.end_sec - cut - rmIn(cut, c.end_sec)];
      $("edMp4Parts").querySelectorAll("small").forEach((el, k) => { el.textContent = fmtS(durs[k]); });
      $("edMp4WholeBtn").textContent = `⬇ ціла історія ${fmtS(playLen(c))}`;
    }
    renderMutes();
    POPS.forEach(([b, p]) => fitPop($(p), $(b)));
  }

  // ─── Muted words: swear and risky words silenced (not cut), by the same rules as the pause cuts ───
  /** The clip's muted words that still lie inside its bounds: [start, end, kind]. */
  const savedMutes = (c) => (c?.mutes || []).filter(([a, b]) => b > a && a >= c.start_sec - 0.01 && b <= c.end_sec + 0.01);
  /** The mutes that really apply: none while the user has switched them off (they stay saved). */
  const mutesOf = (c) => (c?.mutes_off ? [] : savedMutes(c));
  /** The delicate topics (the same list as TOPICS in swear_lists.py): id, name, on from the start. */
  const TOPICS = [["drugs", "Наркотики", true], ["violence", "Насильство", true], ["suicide", "Самогубство", true], ["sex", "Секс", true],
    ["weapons", "Зброя", true], ["hate", "Ненависть", true], ["war", "Війна", false]];
  const TOPICS_KEY = "studio-mute-topics";
  /** The topics the author chose to look for, on both steps. */
  const muteTopics = () => {
    let off = null;
    try { off = JSON.parse(localStorage.getItem(TOPICS_KEY)); } catch (_) { /* no storage */ }
    return TOPICS.filter(([id, , on]) => (off && id in off ? off[id] : on)).map(([id]) => id);
  };
  function toggleTopic(id) {
    const on = muteTopics();
    const next = Object.fromEntries(TOPICS.map(([t]) => [t, on.includes(t) !== (t === id)]));
    try { localStorage.setItem(TOPICS_KEY, JSON.stringify(next)); } catch (_) { /* no storage */ }
  }
  const muteRisky = () => { try { return localStorage.getItem("studio-mute-risky") !== "0"; } catch (_) { return true; } };

  const topicRow = () => { const on = muteTopics(); return `<div class="edp-tags" role="group" aria-label="Які теми глушити">${TOPICS.map(([id, name]) =>
    `<button type="button" data-a="mtopic" data-t="${id}" aria-pressed="${on.includes(id)}">${name}</button>`).join("")}</div>`; };

  function renderMutes() {
    const c = clip();
    const bar = $("edMuteBar");
    if (!c || !bar) return;
    const saved = savedMutes(c);
    const off = !!c.mutes_off && saved.length > 0;
    $("edChipMuteV").textContent = off ? "вимкнено" : saved.length ? `без звуку · ${saved.length}` : "не заглушено";
    $("edChipMute").classList.toggle("on", saved.length > 0 && !off);
    renderLive();
    const n = (kind) => saved.filter((m) => m[2] === kind).length;
    const tg = saved.length ? popRow({ a: "mtoggle", ic: icon("volume-x"), title: "Слова без звуку", sw: true, on: !off,
      tip: off ? "Увімкнути: слова знову без звуку" : "Вимкнути: звук лишається цілий, мітки збережуться" }) : "";
    bar.hidden = false;
    if (off) { bar.innerHTML = `<div class="edp-rows">${tg}</div><p class="edp-note">Звук цілий, мітки збережено.</p>`; return; }
    const rows = popRow({ a: "mdetect", ic: icon("search"), title: saved.length ? "Знайти ще раз" : "Заглушити мат і заборонене",
        tip: "ШІ не потрібен: слова беруться з тексту відео з точним часом. Звук глушиться, картинка й субтитри йдуть як є (у субтитрах слово зірочками)" })
      + popRow({ a: "mown", ic: icon("plus"), title: "Слова вручну", go: true, tip: "Клікай по словах на доріжці: слово без звуку. Ще клік: звук повернеться" })
      + popRow({ a: "mrisky", ic: icon("alert"), title: "Делікатні теми", sw: true, on: muteRisky(),
        tip: "Окрім мату глушити й слова, за які карають TikTok і YouTube. Які саме теми, обери нижче. Правила платформ змінюються, тож це порада, не гарантія" })
      + (muteRisky() ? topicRow() : "") + tg;
    const wd = plural(saved.length, "слово", "слова", "слів");
    const kinds = [["мат", "swear"], ["делікатних", "risky"], ["своїх", "own"]].filter(([, k]) => n(k)).map(([t, k]) => `${t} ${n(k)}`).join(", ");
    bar.innerHTML = (saved.length ? `<div class="edp-sum"><span>Без звуку <b>${saved.length} ${wd}</b>${kinds ? `: ${kinds}` : ""}</span>${undoLink("mall", "Прибрати все")}</div>` : "")
      + `<div class="edp-rows">${rows}</div><p class="edp-note">${saved.length ? "Клік по мітці на доріжці повертає звук." : noList() ? "Мат цією мовою студія не знає: познач слова вручну." : "У субтитрах слово буде зірочками."}</p>`;
  }

  const MUTE_LABEL = "заглушення слів";
  async function saveMutes(c, mutes, msg) {
    const prev = c.mutes, prevOff = c.mutes_off;
    c.mutes = mutes;
    c.mutes_off = 0; // editing the marks switches them back on
    commit(c, MUTE_LABEL);
    if (clip() === c) { renderTrack(); renderPauses(); }
    try {
      const sent = api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mutes, mutes_off: false }),
      });
      st.muteSave = sent.catch(() => null);
      const d = await sent;
      c.mutes = d.clip.mutes;
      histOf(c).base = snapOf(c); // the server may have joined marks
      if (msg) toast(msg);
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip(true);
    } catch (e) {
      c.mutes = prev;
      c.mutes_off = prevOff;
      toast("Не вдалося зберегти заглушення: " + e.message, true);
    }
    if (clip() === c) { renderTrack(); renderPauses(); }
  }

  async function setMutesOff(c, off) {
    const prev = c.mutes_off;
    c.mutes_off = off ? 1 : 0;
    commit(c, "перемикач заглушення");
    if (off) st.muteMode = false;
    if (clip() === c) { renderTrack(); renderPauses(); }
    try {
      await api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mutes_off: off }),
      });
      toast(off ? "Заглушення вимкнено: звук цілий. Мітки збережено" : "Слова знову без звуку");
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
    } catch (e) {
      c.mutes_off = prev;
      toast("Не вдалося зберегти: " + e.message, true);
    }
    if (clip() === c) { renderTrack(); renderPauses(); }
  }

  /** Is the video in a language without a word list? */
  const noList = () => !!(st.wordsLang && st.wordsLang.any && !st.wordsLang.known);

  async function detectMutes() {
    const c = clip();
    if (!c) return;
    const btn = $("edMuteBar").querySelector("[data-a='mdetect']");
    if (btn) { btn.disabled = true; const t = btn.querySelector("b"); if (t) t.textContent = "Шукаю слова…"; }
    histOf(c); // the starting point for Ctrl+Z
    try {
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/mutes/detect`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ include_risky: muteRisky(), topics: muteTopics() }),
      });
      c.mutes = d.clip.mutes;
      c.mutes_off = 0;
      commit(c, MUTE_LABEL);
      toast(d.swear + d.risky ? `Без звуку: мат ${d.swear}, делікатних слів ${d.risky}. Перевір мітки на доріжці`
        : d.known ? "Мату й делікатних слів не знайдено" : "Цією мовою студія мат не знає. Познач слова вручну", !d.known && !(d.swear + d.risky));
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
    } catch (e) { toast("Не вдалося: " + e.message, true); }
    if (clip() === c) { renderTrack(); renderPauses(); }
  }

  /** The middle of a word (same rule as profanity.core_span): its start and end stay audible, the core is silenced. */
  function wordCore(w) {
    const d = w.end - w.start;
    let a = w.start + d * 0.13, b = w.end - d * 0.13;
    if (b - a < 0.12) { const m = (w.start + w.end) / 2; a = m - 0.06; b = m + 0.06; }
    return [a, b];
  }
  /** Click on a word in «＋ Слова вручну»: mutes it, or gives its sound back when it was already muted. */
  function toggleWordMute(j) {
    const c = clip(), w = st.words[j];
    if (!c || !w || w.start < c.start_sec - 0.05 || w.end > c.end_sec + 0.05) return;
    const mid = (w.start + w.end) / 2, cur = savedMutes(c);
    if (cur.some(([a, b]) => mid >= a && mid <= b)) saveMutes(c, cur.filter(([a, b]) => !(mid >= a && mid <= b)), "");
    else saveMutes(c, [...cur, [Math.max(c.start_sec, wordCore(w)[0]), Math.min(c.end_sec, wordCore(w)[1]), "own"]].sort((x, y) => x[0] - y[0]), "");
  }

  /** Everything changed a moment ago has reached the server. */
  async function settled() {
    flushTrim();
    if (typeof Vertical !== "undefined") await Vertical.flush();
    await Promise.all([st.patching, st.histSave, st.muteSave]);
  }

  /** The tab «Перевірка» (clip_check.js): the ban risk and the clip's own checks. */
  const Check = ClipCheck({ $, st, clip, pid, api, esc, toast, fmtS, fmt, durLabel, playLen, cutsOf, mutesOf, savedMutes, saveMutes, wordCore, muteTopics, settled, setMode: (m) => setMode(m) });

  /** What each tempo would cut in this clip (one request, nothing saved): shown on the tempo buttons. */
  const previewKey = (c) => `${pid()}:${c.clip_index}:${c.start_sec}:${c.end_sec}:${JSON.stringify(removedPieces(c))}`; // a deleted piece takes its pauses along
  async function loadPausePreview(c) {
    const key = previewKey(c);
    if (st.pausePreviewLoading === key) return;
    st.pausePreviewLoading = key;
    clearTimeout(st.pausePreviewTimer);
    st.pausePreviewTimer = setTimeout(async () => {
      try {
        await st.histSave; // the server counts with the pieces just deleted
        const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/pauses/preview`);
        st.pausePreview = { key, tempos: d.tempos };
        if (clip() === c && previewKey(c) === key) renderPauses();
      } catch (e) { Api.note("Pause preview did not load", e); } // the buttons just show no numbers
      finally { if (st.pausePreviewLoading === key) st.pausePreviewLoading = null; }
    }, 400);
  }

  /** The pauses of the clip changed: its card shows the new length, open or not. */
  function cutsChanged(c) {
    renderList();
    if (clip() === c) { renderTrack(); renderPauses(); }
  }
  async function savePauses(c, cuts, msg) {
    cuts = mergeCuts([...cuts.filter((x) => !isSeam(x)), ...seamsOf(c)]); // pauses never take a seam away (only «Розʼєднати» does)
    const prev = c.cuts;
    const prevOff = c.cuts_off;
    c.cuts = cuts;
    c.cuts_off = 0; // editing the cuts switches them back on
    commit(c, "паузи");
    cutsChanged(c);
    try {
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cuts, cuts_off: false }),
      });
      if (c.cuts === cuts) c.cuts = d.clip.cuts; // Ctrl+Z may have been quicker than the answer
      if (msg) toast(msg);
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
    } catch (e) {
      c.cuts = prev;
      c.cuts_off = prevOff;
      toast("Не вдалося зберегти паузи: " + e.message, true);
    }
    cutsChanged(c);
  }

  /** The master switch: the cuts stay saved, but nothing is cut (video, download and 9:16 all follow). */
  async function setCutsOff(c, off) {
    const prev = c.cuts_off;
    c.cuts_off = off ? 1 : 0;
    commit(c, "перемикач пауз");
    if (off) st.cutMode = false;
    cutsChanged(c);
    try {
      await api(`/api/projects/${pid()}/clips/${c.clip_index}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cuts_off: off }),
      });
      toast(off ? "Паузи вимкнено: кліп іде цілий. Вирізки збережено" : "Паузи знову вирізано");
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
    } catch (e) {
      c.cuts_off = prev;
      toast("Не вдалося зберегти: " + e.message, true);
    }
    cutsChanged(c);
  }

  async function findPauses(mode = pauseMode(), c = clip()) {
    const { gap, keep } = PAUSE_MODES[mode];
    if (!c) return;
    const btn = $("edPauses");
    if (clip() === c) { btn.disabled = true; btn.textContent = "Шукаю паузи…"; } // from the menu of another card the button is not about it
    try {
      const d = await api(`/api/projects/${pid()}/clips/${c.clip_index}/pauses`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ min_gap: gap, keep }),
      });
      c.cuts = d.clip.cuts; // with the seams of a glued clip
      c.cuts_off = 0;
      commit(c, "автопаузи");
      if (clip() === c) st.restored = [];
      toast(d.count ? `✂ Прибрано ${d.count} ${plural(d.count, "паузу", "паузи", "пауз")} · −${fmt1(d.removed_sec)} с` : `Пауз, довших за ${fmt1(gap)} с, немає`);
      if (typeof Vertical !== "undefined" && clip() === c) Vertical.onClip();
    } catch (e) {
      toast("Не вдалося знайти паузи: " + e.message, true);
    } finally {
      btn.disabled = false;
      cutsChanged(c);
    }
  }

  /** While playing, jump over the cut pauses, so you hear the clip as it will be. */
  const FADE = 0.08;
  function skipCuts() {
    const v = video();
    const c = clip();
    if (!c || v.paused || st.drag || st.scrub) { restoreVolume(); return; }
    const t = v.currentTime;
    const cuts = cutsOf(c);
    const cut = cuts.find(([a, b]) => t >= a && t < b - 0.03);
    if (cut) {
      try { v.currentTime = cut[1]; } catch (_) { /* media not ready yet */ }
      v.classList.remove("cutdip"); void v.offsetWidth; v.classList.add("cutdip");
      st.fadeIn = performance.now();
      setFade(0);
      return;
    }
    // volume goes down just before a cut and comes back up right after it (≈80 ms each way)
    const ahead = cuts.find(([a]) => a > t && a - t < FADE);
    let g = ahead ? (ahead[0] - t) / FADE : 1;
    if (mutesOf(c).some(([a, b]) => t >= a && t < b)) g = 0; // the muted words are silent in the preview too
    if (st.fadeIn != null) {
      const k = (performance.now() - st.fadeIn) / (FADE * 1000);
      if (k >= 1) st.fadeIn = null; else g = Math.min(g, k);
    }
    setFade(g);
  }
  /** Scales the volume the person chose, without losing it. */
  function setFade(g) {
    const v = video();
    if (g >= 1) { restoreVolume(); return; }
    if (st.userVol == null) st.userVol = v.volume;
    v.volume = Math.max(0, Math.min(1, st.userVol * g));
  }
  function restoreVolume() {
    if (st.userVol == null) return;
    video().volume = st.userVol;
    st.userVol = null;
    st.fadeIn = null;
  }
  function skipLoop() { skipCuts(); if (!video().paused) requestAnimationFrame(skipLoop); }

  function step(dir) {
    const vis = stripClips();
    if (!vis.length) return;
    let pos = vis.indexOf(st.cur);
    // the open clip may have just left this shelf: carry on from the place where it was
    if (pos < 0) pos = Math.max(0, Math.min(vis.length - 1, dir > 0 ? st.anchor : st.anchor - 1));
    else pos = Math.max(0, Math.min(vis.length - 1, pos + dir));
    if (vis[pos] !== st.cur) select(vis[pos]);
  }

  /** The clip as 16:9 / as SRT; a story in «2 частини» gives two files. Used by both steps. True = everything is saved. */
  async function downloadParts(path, c = clip(), job = "") {
    const url = `/api/projects/${pid()}/clips/${c.clip_index}/${path}?${job ? `job=${job}&` : ""}`;
    await settled();
    if (!inParts(c)) return !!await download(url.slice(0, -1));
    return !!await download(`${url}part=1`) && !!await download(`${url}part=2`);
  }

  /** The 16:9 clip of step 1. Taking the pauses out may last a minute: the note stays all that time and can stop it. */
  const wide = []; // names of such downloads going on now, the last one is on the note
  async function downloadWide(query = "") {
    const job = Downloads.newJob(), url = `/api/projects/${pid()}/clips/${clip().clip_index}/download?job=${job}${query}`;
    wide.push(job);
    showWide();
    await settled(); // edges moved a moment ago are in the file too
    if (!wide.includes(job)) return; // stopped already
    await download(url);
    endWide(job);
  }
  function showWide() {
    if (!wide.length) return;
    const job = wide[wide.length - 1];
    toastAct("Готуємо відео…", "✕ Скасувати", () => { endWide(job); Downloads.stop(job); toast("Збірку скасовано"); });
    $("edToast").dataset.job = job;
  }
  function endWide(job) {
    const k = wide.indexOf(job), t = $("edToast");
    if (k >= 0) wide.splice(k, 1);
    if (t.dataset.job === job) t.classList.remove("on", "act");
  }

  const postText = () => [$("edCaption").value, $("edTags").value].map((x) => x.trim()).filter(Boolean).join("\n\n");
  /** Shorts shows only the title (up to 100 characters): the 9:16 hook title, else the clip title, plus #shorts when it fits. */
  function shortsTitle() {
    const c = clip();
    const hook = ((c && c.vertical_opts && c.vertical_opts.hook_text) || (c && c.title) || "").replace(/\s+/g, " ").trim();
    const base = hook.length > 100 ? `${hook.slice(0, 99).trimEnd()}…` : hook;
    return base.length + 8 <= 100 ? `${base} #shorts` : base;
  }

  function copy(text, said = "Скопійовано") {
    const done = () => toast(said);
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, () => fallbackCopy(text, done));
    } else fallbackCopy(text, done);
  }
  function fallbackCopy(text, done) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); done(); } catch (_) { toast("Не вдалося скопіювати", true); }
    ta.remove();
  }

  function download(url) {
    return Downloads.save(url); // into the download folder (downloads.js)
  }

  /** The step rail folds to a narrow strip of pictures. Remembered. */
  function setRail(mini, remember = false) {
    $("editor").classList.toggle("rail-mini", mini);
    $("edFold").setAttribute("aria-expanded", String(!mini));
    $("edFold").title = mini ? "Розгорнути меню" : "Згорнути меню";
    $("edFold").querySelector(".ed-fold-ic").textContent = mini ? "»" : "«";
    if (remember) { try { localStorage.setItem("studio-rail", mini ? "mini" : "full"); } catch (_) { /* no storage */ } }
    if (st.project) { renderProgress(); renderTrack(); updateScroll(); }
  }

  // ─── Keyboard ──────────────────────────────────────────────────────────────
  const CONTROL = 'button, a[href], summary, [role="button"], [role="tab"], [role="menuitem"], [role="menuitemradio"], .ed-row';
  function ownsKey(t, k) {
    if (!t || !t.closest || !(k === " " || k === "Enter" || k.startsWith("Arrow"))) return false;
    const c = t.closest(CONTROL);
    if (!c || !keyboardFocus(c)) return false;
    if (k === " " || k === "Enter") return true;
    return !!c.closest('[role="tablist"], [role="menu"], [role="radiogroup"]');
  }
  const altArrow = (e) => e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && /^Arrow(Left|Right)$/.test(e.key);
  function onKey(e) {
    if ($("editor").hidden) return;
    if (st.mode === "rc") { Recheck.key(e, ownsKey); return; }
    if (e.key === "Escape") { if (DropReason.asking() && $("edStatusMenu").hidden) DropReason.cancel(); if (!st.pop && $("edStatusMenu").hidden) pickPiece(null); closePop(); closeStatusMenu(); return; }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === "KeyZ" || e.code === "KeyY") && $("edVx").hidden) { // by key position: works on the Ukrainian layout too
      const t = e.target;
      if (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || (t.tagName === "INPUT" && !/^(range|checkbox|radio|color|button)$/.test(t.type))) return;
      e.preventDefault();
      historyGo(!(e.code === "KeyY" || e.shiftKey));
      return;
    }
    if (altArrow(e)) {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
      if (st.mode === "table" && !typing && !DropReason.asking()) nudgeBound(e.key === "ArrowLeft" ? -1 : 1);
      return;
    }
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable || e.ctrlKey || e.metaKey || (e.altKey && e.code !== "KeyS")) return; // Alt + S: cut exactly here
    if (e.target.closest && e.target.closest(".theme-menu")) return; // the theme drop-down handles its own keys
    const k = e.key;
    // A control reached with the keyboard keeps its own keys: Space presses it, arrows move inside a group.
    // After a mouse click the same keys still drive the player (keyboardFocus in app.js).
    if (ownsKey(e.target, k)) return;
    if (DropReason.asking()) { // «Чому не береш?» is open: only its keys, the player, the statuses and the way to another clip
      if (DropReason.key(k)) { e.preventDefault(); return; }
      if (!/^( |ArrowUp|ArrowDown|[jokлyYнНuUгГnNтТ0])$/.test(k)) return;
    }
    const s = /^[yYнН]$/.test(k) ? "keep" : /^[uUгГ]$/.test(k) ? "done" : /^[nNтТ]$/.test(k) ? "drop" : k === "0" ? "" : null;
    if (s !== null && st.menuClip && st.menuClip !== clip() && !$("edMenuStates").hidden) { pick(s, st.menuClip); return; } // the menu of another card shows these keys: they are about that card
    if (s !== null && typeof Vertical !== "undefined" && Vertical.pickState(s)) return; // «Вибрати кілька»: the marked clips, not the open one
    if (k === " ") { e.preventDefault(); togglePlay(); }
    else if (k === "ArrowDown" || k === "j" || k === "о") { e.preventDefault(); step(1); }
    else if (k === "ArrowUp" || k === "k" || k === "л") { e.preventDefault(); step(-1); }
    else if (k === "ArrowLeft") { e.preventDefault(); seek(video().currentTime - 2); }
    else if (k === "ArrowRight") { e.preventDefault(); seek(video().currentTime + 2); }
    else if (s !== null) pick(s);
    else if ((k === "Delete" || k === "Backspace") && st.mode === "table") {
      e.preventDefault();
      if (pickedPiece()) deletePiece();
      else if (clip() && piecesOf(clip()).length > 1) toast("Спершу клікни по шматку, який видалити.");
    }
    else if (/^[sSіІ]$/.test(k) && st.mode === "table") cutHere(e.altKey);
    else if (k === "[" || k === "х") boundToPlayhead("start");
    else if (k === "]" || k === "ї") boundToPlayhead("end");
  }

  // ─── Open / close ──────────────────────────────────────────────────────────
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("#edTrTitles, #edTrLines, #edTrText .ed-trt");
    if (!b) return;
    if (b.id === "edTrTitles") runTranslate(null);
    else if (b.id === "edTrLines") { const c = clip(); if (c) runTranslate(c.clip_index, false, !!st.tr.clips[String(c.clip_index)]); } // «↻ Перекласти ще раз» asks anew
    else seek(Number(b.dataset.t));
  });
  document.addEventListener("change", (e) => {
    if (e.target.id !== "edTrShow" && e.target.id !== "rcTrShow") return;
    trShow = e.target.checked;
    try { localStorage.setItem(TR_SHOW, trShow ? "1" : "0"); } catch (_) { /* no storage */ }
    document.querySelectorAll("#edTrShow, #rcTrShow").forEach((x) => { x.checked = trShow; }); // one switch for both steps
    markTrLine(video().currentTime);
    Recheck.mark();
  });

  /** Step 3 made a clip out of a find (or took it back): the clips of steps 1 and 2 are read again, nothing is reopened. */
  async function reloadClips() {
    const id = st.project?.id, open = clip()?.clip_index;
    const r = await api(`/api/projects/${pid()}`);
    if (!st.project || st.project.id !== id) return;
    if (st.tr?.foreign) { // a find comes with its translation
      try {
        const t = await api(`/api/projects/${id}/translation`);
        if (!st.project || st.project.id !== id) return;
        st.tr = { ...st.tr, titles: t.titles || {}, clips: t.clips || {} };
      } catch (e) { Api.note("Translation did not load", e); }
    }
    st.clips = r.clips.map((c) => ({ ...c, review_status: c.review_status || "" }));
    assignNumbers();
    sLog.length = sRedo.length = 0; // their snapshots do not know this clip: Ctrl+Z would delete it
    const i = st.clips.findIndex((c) => c.clip_index === open);
    if (i < 0) st.reselect = true;
    st.cur = Math.max(0, i);
    $("edProjMeta").textContent = `${fmtS(st.project.duration || 0)} · ${st.clips.length} ${clipsWord(st.clips.length)}`;
    renderList();
  }

  function open(project, clips, route = null) {
    DropReason.leave();
    leaveTitle();
    flushTrim();
    const shape = (list) => list.map((c) => `${c.clip_index}:${c.start_sec}:${c.end_sec}`).join();
    if (st.project && !route?.same && (st.project.id !== project.id || shape(st.clips) !== shape(clips))) { sLog.length = sRedo.length = 0; } // Ctrl+Z is about these clips only
    const back = !route && st.resume && st.resume.id === project.id ? st.resume.clip : null; // «Шукати кліпи заново» was called off
    st.resume = null;
    st.broken = false;
    st.project = project;
    st.clips = clips.map((c) => ({ ...c, review_status: c.review_status || "" }));
    assignNumbers();
    matchHistory();
    loadTranslation();
    // open on the first shelf that has clips: new ones first, then the ones in work
    st.filter = SHELVES.find((f) => st.clips.some((c) => shelfOf(c) === f)) || "new";
    st.anchor = 0;
    st.tab = "text";
    $("edProjTitle").textContent = project.title || "Відео";
    renderSearchMode(project);
    $("edProjMeta").textContent = `${fmtS(project.duration || 0)} · ${clips.length} ${clipsWord(clips.length)}`;
    const v = video();
    v.src = `/api/media?path=${encodeURIComponent(project.preview_path || project.source_path)}`;
    v.load();
    st.building = !!project.preview_building;
    st.waiting = false;
    updateChip();
    watchPreviewCopy(project);
    $("editor").hidden = false;
    document.body.style.overflow = "hidden";
    st.cur = 0; // a clip of this video (not of the previous one) until select() picks the right one
    if (!route) writeHash(true); // a new step in the browser history: «Назад» returns to the videos
    renderTabs();
    let mode = "table";
    try { mode = localStorage.getItem("studio-mode") || "table"; } catch (_) { /* no storage */ }
    if (route) mode = route.mode;
    Recheck.load(project);
    setMode(mode);
    let mini = false;
    try { mini = localStorage.getItem("studio-rail") === "mini"; } catch (_) { /* no storage */ }
    setRail(mini);
    let sort = "score";
    try { sort = localStorage.getItem("studio-sort") || "score"; } catch (_) { /* no storage */ }
    setSort(sort);
    const want = route ? route.clip : back;
    const fromRoute = want != null ? st.clips.findIndex((c) => c.clip_index === want) : -1;
    if (fromRoute >= 0 && st.mode !== "vx" && !matches(st.clips[fromRoute])) st.filter = shelfOf(st.clips[fromRoute]);
    select(fromRoute >= 0 ? fromRoute : (st.mode === "vx" ? stripClips()[0] : visible()[0]) ?? ordered()[0] ?? 0);
  }

  /** The hint in the corner of the video: waiting for the file, or making the light copy of a 4K video. */
  function updateChip() {
    const el = $("edChip");
    if (!el) return;
    const copy = st.building && st.project ? Activity.find("copy", st.project.id) : null;
    const pct = copy && copy.percent != null ? ` ${copy.percent}%` : "";
    const msg = st.broken ? "Відео не відкривається. Перевір, чи файл на місці" : st.waiting ? (st.building ? `Відео вантажиться… 4K важке, роблю легку копію${pct}` : "Відео вантажиться…")
      : st.building ? `Роблю легку копію 4K${pct}: потім перемотка буде плавнішою` : "";
    el.textContent = msg;
    el.hidden = !msg;
    el.classList.toggle("ask", !!msg && st.building && !st.broken);
    el.title = st.building ? "Клік: навіщо це" : "";
    $("editor").classList.toggle("vid-loading", st.waiting); // a spinner instead of ▶ (editor.css)
  }
  document.addEventListener("studio:activity", () => { if (st.building) updateChip(); });
  /** «Шукати кліпи заново»: under it, how these clips were searched, and why when «Авто» picked it. */
  function renderSearchMode(project) {
    const raw = project.search_mode || "", auto = raw.startsWith("Auto: ");
    const name = raw.includes("(") ? raw.replace("Auto: ", "").split(" (")[0] : ""; // older videos: unknown
    const b = $("edReanalyze");
    b.querySelector("small").textContent = name ? `зараз: ${auto ? "Авто · " : ""}${name}` : "інший набір моментів";
    b.title = (name && project.search_note ? `«Авто» обрало «${name}»: ${project.search_note}.\n` : "") + REANALYZE_HINT;
  }
  const REANALYZE_HINT = "Gemini ще раз перегляне розмову і запропонує нові кліпи (можна вибрати інший спосіб пошуку). Транскрипція береться з кешу, тож це швидко.";
  let waitTimer = 0, copyTimer = 0;
  function setWaiting(on) {
    clearTimeout(waitTimer);
    if (!on) { if (st.waiting) { st.waiting = false; updateChip(); } return; }
    waitTimer = setTimeout(() => { st.waiting = true; updateChip(); }, 350); // a short wait is not worth a flash
  }
  /** While the light copy is being made, ask now and then; when it is ready, switch to it (paused, same moment). */
  function watchPreviewCopy(project) {
    clearInterval(copyTimer);
    if (!project.preview_building) return;
    const id = project.id;
    copyTimer = setInterval(async () => {
      if (!st.project || st.project.id !== id || $("editor").hidden) { clearInterval(copyTimer); return; }
      try {
        const r = await api(`/api/projects/${id}/preview-state`);
        if (!r.building) { st.building = false; updateChip(); }
        if (!r.ready || !r.preview_path) { if (!r.building) clearInterval(copyTimer); return; }
        const v = video();
        if (!v.paused) return; // not in the middle of playing: swap on the next check
        const t = v.currentTime;
        st.project.preview_path = r.preview_path;
        v.src = `/api/media?path=${encodeURIComponent(r.preview_path)}`;
        v.addEventListener("loadedmetadata", () => { v.currentTime = t; }, { once: true });
        v.load();
        clearInterval(copyTimer);
        toast("Легка копія готова: відео стало плавнішим");
      } catch (_) { /* try again at the next tick */ }
    }, 15000);
  }

  function close() {
    DropReason.leave();
    leaveTitle();
    flushTrim();
    if (!wide.length) $("edToast").classList.remove("on", "act"); // its «Повернути» is about this video
    clearInterval(copyTimer);
    st.building = false; updateChip();
    const v = video();
    v.pause();
    v.removeAttribute("src");
    v.load();
    setWaiting(false);
    closePop();
    hidePhraseCard(true);
    FramePeek.stop();
    Recheck.close();
    closeStatusMenu();
    clearHash();
    $("editor").hidden = true;
    document.body.style.overflow = "";
  }

  // the right panel's width (steps 1 and 3): drag the grip in the gap between the cards, double-click resets, remembered
  function wireSideResize(h, side, VAR, KEY, MIN, room) {
    const cols = h.parentElement;
    // the editor is hidden at start (width 0): then there is no upper limit to clamp to yet
    const maxW = () => (cols.clientWidth ? Math.max(MIN, Math.round(room(cols.clientWidth))) : 2000);
    const apply = (w) => {
      if (w == null) cols.style.removeProperty(VAR);
      else cols.style.setProperty(VAR, Math.max(MIN, Math.min(maxW(), Math.round(w))) + "px");
    };
    const save = () => { try { const v = cols.style.getPropertyValue(VAR); v ? localStorage.setItem(KEY, parseInt(v, 10)) : localStorage.removeItem(KEY); } catch (_) { /* no storage */ } };
    try { const w = parseInt(localStorage.getItem(KEY), 10); if (w) apply(w); } catch (_) { /* no storage */ }
    try { if (!localStorage.getItem(`${KEY}-seen`)) h.classList.add("hint"); } catch (_) { /* no storage */ }
    const seen = () => { h.classList.remove("hint"); try { localStorage.setItem(`${KEY}-seen`, "1"); } catch (_) { /* no storage */ } };
    h.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      h.setPointerCapture(e.pointerId);
      h.classList.add("drag");
      seen();
    });
    h.addEventListener("pointermove", (e) => {
      if (h.classList.contains("drag")) apply(cols.getBoundingClientRect().right - e.clientX - 7);
    });
    const end = () => { if (h.classList.contains("drag")) { h.classList.remove("drag"); save(); } };
    h.addEventListener("pointerup", end);
    h.addEventListener("pointercancel", end);
    h.addEventListener("dblclick", () => { apply(null); save(); });
    h.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      apply(side.getBoundingClientRect().width + (e.key === "ArrowLeft" ? 24 : -24));
      save();
    });
    window.addEventListener("resize", () => { const v = parseInt(cols.style.getPropertyValue(VAR), 10); if (v) apply(v); });
  }

  function init() {
    wireSideResize($("edResize"), document.querySelector("#editor .ed-side"), "--ed-side", "studio-ed-side", 320, (w) => w * 0.5);
    wireSideResize($("rcResize"), document.querySelector("#edRc .rc-text"), "--rc-side", "studio-rc-side", 230, (w) => w - document.querySelector("#edRc .rc-list").offsetWidth - 28 - 450); // the video and its buttons need 450
    Recheck.init({ st, api, toast, toastUndo, esc, fmt, fmtS, clock, plural, reloadClips,
      openClip: (idx) => { const i = st.clips.findIndex((c) => c.clip_index === idx); if (i < 0) return; st.reselect = false; setMode("table"); select(i); },
      backHere: () => setMode("rc"), menu: findMenu, showPop, closePop, trBody, markRows });
    if (typeof Vertical !== "undefined") {
      const clips = () => st.clips;
      const openClip = (clipIndex) => { const i = st.clips.findIndex((c) => c.clip_index === clipIndex); if (i >= 0) select(i); };
      Vertical.attach({ clip, pid, framing: () => (st.project && st.project.default_framing) || "", api, patch, toast, toastUndo, download, video, seek, togglePlay, clips, openClip, splitOf, downloadParts, savedAt,
        strip: () => (st.project && !vxEmpty() ? stripClips().map((i) => st.clips[i]) : []), shelf: shelfNow, inParts, pickMany, pausesMany });
    }
    document.addEventListener("studio:downloaded", (e) => onDownloaded(e.detail));
    document.addEventListener("keydown", onKey);
    // Alt + ← is «back» in the browser: not while the editor is open (either step, typing, a window on top that keeps its keys to itself)
    document.addEventListener("keydown", (e) => { if (altArrow(e) && !$("editor").hidden) e.preventDefault(); }, true);
    document.addEventListener("pointerdown", (e) => { if (st.pop && !e.target.closest(".ed-wpop, #edTrack .fold")) closePop(); });
    window.addEventListener("resize", () => { if (!$("editor").hidden && st.project) { renderTrack(); updateScroll(); } });
    $("edList").addEventListener("scroll", updateScroll, { passive: true });
    // Grab the strip with the mouse and drag it left or right. A real drag does not open the clip under the cursor;
    // a click with a hand that moved a little does, and so does one during which the cards were drawn anew.
    const L0 = $("edList"), DRAG_PX = 12;
    let drag = null;
    L0.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      drag = { x: e.clientX, left: L0.scrollLeft, moved: false, id: e.pointerId, row: e.target.closest(".ed-row"), can: L0.scrollWidth > L0.clientWidth + 4 };
    });
    L0.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id || !drag.can) return;
      const dx = e.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) < DRAG_PX) return;
      if (!drag.moved) { drag.moved = true; L0.setPointerCapture(e.pointerId); L0.classList.add("dragging"); }
      L0.scrollLeft = drag.left - dx;
    });
    const endDrag = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const { moved, row } = drag;
      drag = null;
      L0.classList.remove("dragging");
      if (moved) {
        const stop = (ev) => { ev.stopPropagation(); ev.preventDefault(); };
        window.addEventListener("click", stop, { capture: true, once: true });
        setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 0);
      } else if (e.type === "pointerup" && row && !row.isConnected) { // the pressed card is gone: the browser gives no click
        const now = [...L0.querySelectorAll(".ed-row")].find((x) => x.dataset.i === row.dataset.i && x.dataset.piece === row.dataset.piece);
        if (now) now.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, ctrlKey: e.ctrlKey, metaKey: e.metaKey, shiftKey: e.shiftKey }));
      }
    };
    L0.addEventListener("pointerup", endDrag);
    L0.addEventListener("pointercancel", endDrag);
    $("edList").addEventListener("wheel", (e) => { // a mouse wheel scrolls the strip sideways
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { e.currentTarget.scrollLeft += e.deltaY; e.preventDefault(); }
    }, { passive: false });
    $("edScrollPrev").addEventListener("click", () => { $("edList").scrollLeft -= $("edList").clientWidth * 0.8; });
    $("edScrollNext").addEventListener("click", () => { $("edList").scrollLeft += $("edList").clientWidth * 0.8; });
    $("edFold").addEventListener("click", () => setRail(!$("editor").classList.contains("rail-mini"), true));
    $("edGoNext").addEventListener("click", () => step(1));
    $("edKeep").addEventListener("click", () => pick("keep"));
    $("edEarlier").addEventListener("click", () => {
      const c = clip(), to = c && c.unclear ? c.unclear.start : null;
      if (to != null && setBounds(to, c.end_sec)) seek(to);
    });
    const T0 = $("edClipTitle");
    T0.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); T0.blur(); }
      else if (e.key === "Escape") { T0.textContent = clip()?.title || ""; T0.blur(); }
    });
    T0.addEventListener("blur", () => {
      const c = clip();
      if (!c) return;
      const val = T0.textContent.replace(/\s+/g, " ").trim();
      if (!val) { T0.textContent = c.title || ""; toast("Заголовок не може бути порожнім", true); return; }
      if (val === c.title) return;
      const was = c.title;
      c.title = val; renderList(); renderDetails();
      patch({ title: val }).then((ok) => { if (!ok && c.title === val) { c.title = was; renderList(); renderDetails(); } });
    });
    const v = video();
    v.addEventListener("timeupdate", onTime);
    v.addEventListener("play", onPlayState);
    v.addEventListener("pause", onPlayState);
    ["loadstart", "waiting", "seeking"].forEach((n) => v.addEventListener(n, () => setWaiting(true)));
    ["playing", "canplay", "seeked", "loadeddata", "error"].forEach((n) => v.addEventListener(n, () => setWaiting(false)));
    v.addEventListener("error", () => { st.broken = !!v.error && !$("editor").hidden; updateChip(); });
    v.addEventListener("loadedmetadata", () => { if (st.broken) { st.broken = false; updateChip(); } });
    $("edChip").addEventListener("click", (e) => { if (st.building) { e.stopPropagation(); Activity.explain(e.currentTarget, "copy"); } });
    $("edScreen").addEventListener("click", togglePlay);
    $("edPlay").addEventListener("click", togglePlay);
    $("edSpeed").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-r]");
      if (b) setSpeed(Number(b.dataset.r));
    });
    let savedSpeed = 1;
    try { savedSpeed = Number(localStorage.getItem("studio-speed")) || 1; } catch (_) { /* no storage */ }
    setSpeed(savedSpeed, false);
    ["edStatusT", "vxStatus", "edActs", "vxActs"].forEach((id) => $(id).addEventListener("click", (e) => {
      e.stopPropagation();
      if (st.menuBtn === e.currentTarget) closeStatusMenu(); else { closeStatusMenu(); openStatusMenu(e.currentTarget, clip(), null, id.endsWith("Acts")); }
    }));
    $("edStatusMenu").addEventListener("click", (e) => {
      if (st.menuPick) { // a find of step 3
        const b = e.target.closest("button[data-s]"), pickIt = st.menuPick;
        if (b) { closeStatusMenu(); pickIt(b.dataset.s); }
        return;
      }
      const target = st.menuClip || clip();
      if (e.detail > 1 && st.menuSwap) return; // a double click on «Дії з кліпом…» must not hit the action that came under the pointer
      if (e.target.closest("#edPromote")) { promote(target); return; }
      if (e.target.closest("#edSplitHere")) { closeStatusMenu(); cutAt(video().currentTime); return; }
      if (e.target.closest("#edMenuUnglue")) { const [a, b] = seamsOf(target).pop(); unglue(target, a, b); return; }
      if (e.target.closest("#edMenuPauses")) { closeStatusMenu(); if (target.cuts_off) setCutsOff(target, false); else findPauses(pauseMode(), target); return; }
      if (e.target.closest("#edMenuMore")) { showActions(); return; }
      const sp = e.target.closest("[data-split]");
      if (sp) { reshape(`/api/projects/${encodeURIComponent(st.project.id)}/clips/${target.clip_index}/split`, { parts: Number(sp.dataset.split) }, `Розділено на ${sp.dataset.split} частини`); return; }
      if (e.target.closest("#edMergeAny")) {
        const r = $("edStatusMenu").getBoundingClientRect();
        closeStatusMenu();
        openMergePick(target, r);
        return;
      }
      if (e.target.closest("#edMergeNext") || e.target.closest("#edMergePrev")) {
        const other = mergeNeighbour(target, !!e.target.closest("#edMergeNext"));
        if (other) reshape(`/api/projects/${encodeURIComponent(st.project.id)}/clips/${target.clip_index}/merge`, { with_index: other.clip_index }, "Склеєно в один кліп");
        return;
      }
      if (e.target.closest("#edMenuOpen")) { const i = st.clips.indexOf(target); closeStatusMenu(); if (i >= 0) select(i); return; }
      const why = e.target.closest("button[data-why]");
      if (why) { setReason(target, why.dataset.why); return; }
      const b = e.target.closest("button[data-s]");
      if (b) pick(b.dataset.s, target);
    });
    // right mouse button: a card of the strip, the video, the title row, the phone of step 2
    $("edList").addEventListener("contextmenu", (e) => { const li = e.target.closest(".ed-row"); if (!li) return; const c = st.clips[Number(li.dataset.i)]; if (typeof Vertical === "undefined" || !Vertical.pickMenu(e, c)) ctxMenu(e, c); });
    $("edScreen").addEventListener("contextmenu", (e) => ctxMenu(e, clip()));
    document.querySelector(".ed-stage-head").addEventListener("contextmenu", (e) => { if (!e.target.closest("#edClipTitle")) ctxMenu(e, clip()); });
    $("edTrack").addEventListener("contextmenu", openTrackMenu);
    $("vxPhone").addEventListener("contextmenu", (e) => ctxMenu(e, clip()));
    $("edStatusMenu").addEventListener("keydown", (e) => {
      const act = document.activeElement;
      const items = menuItems();
      const i = items.indexOf(act);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
      else if (e.key === "Tab") closeStatusMenu();
    });
    $("edMergePick").addEventListener("click", (e) => {
      const from = st.mergeFrom;
      if (from && e.target.closest("button[data-all]")) { e.stopPropagation(); /* the button is gone after this: a click «outside» would close the list */ openMergePick(from, st.mergeBox, true); return; }
      const b = e.target.closest("button[data-i]");
      if (!b || b.disabled || !from) return;
      closeMergePick();
      reshape(`/api/projects/${encodeURIComponent(st.project.id)}/clips/${from.clip_index}/merge`, { with_index: Number(b.dataset.i) }, "Склеєно в один кліп");
    });
    $("edMergePick").addEventListener("keydown", (e) => {
      const items = [...$("edMergePick").querySelectorAll("button:not(:disabled)")];
      const i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.stopPropagation(); closeMergePick(); }
      else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && items.length) { e.preventDefault(); e.stopPropagation(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
    });
    document.addEventListener("click", (e) => { if (!e.target.closest("#edMergePick") && !e.target.closest("#edStatusMenu")) closeMergePick(); });
    document.addEventListener("click", (e) => { if (!e.target.closest("#edStatusMenu")) closeStatusMenu(); });
    document.addEventListener("contextmenu", (e) => { if (!e.defaultPrevented) closeStatusMenu(); });
    $("edPauses").addEventListener("click", () => { if ($("edPauses").dataset.do === "menu") togglePop("edChipTempo", "edPopTempo"); else findPauses(); });
    $("edCutHere").addEventListener("click", (e) => cutHere(e.altKey));
    $("edDelPiece").addEventListener("click", deletePiece);
    $("edStoryRibbon").addEventListener("click", (e) => { const b = e.target.closest("[data-go]"); if (b && !b.classList.contains("on")) select(Number(b.dataset.go)); });
    document.addEventListener("keyup", (e) => { if (e.key === "Shift") { $("edTrack").classList.remove("cutting"); $("edCutTip").hidden = true; } });
    POPS.forEach(([b, p]) => $(b).addEventListener("click", () => togglePop(b, p)));
    $("edOptsLive").addEventListener("click", (e) => {
      const act = e.target.closest("button[data-a]")?.dataset.a;
      if (act === "own") { st.cutMode = false; renderPauses(); }
      else if (act === "mown") { st.muteMode = false; renderMutes(); }
    });
    document.addEventListener("click", (e) => { if (!e.composedPath().some((n) => n.id === "edOpts" || n.classList?.contains("ed-help"))) closePops(); }); // composedPath: a re-render may have detached the target
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || POPS.every(([, p]) => $(p).hidden)) return;
      const own = POPS.find(([, p]) => $(p).contains(document.activeElement));
      const back = own ? $(own[0]) : null;
      closePops();
      if (back) back.focus({ preventScroll: true });
    });
    $("edPauseBar").addEventListener("click", (e) => {
      const g = e.target.closest("button[data-m]");
      if (g) { try { localStorage.setItem("studio-pause-mode", g.dataset.m); } catch (_) { /* no storage */ } findPauses(g.dataset.m); return; }
      const act = e.target.closest("button[data-a]")?.dataset.a;
      const c0 = clip();
      if (act === "cut") { findPauses(); return; }
      if (act === "toggle") { setCutsOff(c0, !c0.cuts_off); return; }
      if (act === "own") { st.cutMode = !st.cutMode; if (st.cutMode) closePops(); renderPauses(); return; }
      if (act === "fillers") {
        const f = fillersOf(c0);
        if (f.length) savePauses(c0, mergeCuts([...savedCuts(c0), ...f.map((x) => [x.a, x.b])]), `Вирізано «еее/ааа»: ${f.length}`);
        return;
      }
      if (e.target.closest("button[data-a='all']")) { const c = clip(); st.restored = []; savePauses(c, [], "Усі паузи повернуто"); }
    });
    $("edMuteBar").addEventListener("click", (ev) => {
      const act = ev.target.closest("button[data-a]")?.dataset.a;
      const c = clip();
      if (!act || !c) return;
      if (act === "mdetect") detectMutes();
      else if (act === "mtoggle") setMutesOff(c, !c.mutes_off);
      else if (act === "mown") { st.muteMode = !st.muteMode; if (st.muteMode) closePops(); renderMutes(); }
      else if (act === "mrisky") { try { localStorage.setItem("studio-mute-risky", muteRisky() ? "0" : "1"); } catch (_) { /* no storage */ } renderMutes(); }
      else if (act === "mtopic") {
        const t = ev.target.closest("button").dataset.t;
        toggleTopic(t);
        renderMutes();
        $("edMuteBar").querySelector(`[data-t="${t}"]`).focus({ preventScroll: true });
      }
      else if (act === "mall") saveMutes(c, [], "Звук усіх слів повернуто");
    });
    // the wave is a picture: a new theme has to draw it again
    const repaint = () => { if (clip()) drawWave(); }; // on the home screen no clip is open
    new MutationObserver(repaint).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    matchMedia("(prefers-color-scheme: light)").addEventListener("change", repaint);
    Check.init();
    $("edMp4Raw").addEventListener("click", () => downloadWide("&raw=1"));
    // mouse wheel over the track scrolls it sideways; Ctrl+wheel (or a trackpad pinch) zooms around the playhead
    const onWheel = (e) => {
      if (!clip()) return;
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) { zoomBy(e.deltaY > 0 ? 1.25 : 0.8); return; }
      const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      const px = e.deltaMode === 1 ? d * 30 : d; // lines → pixels (Firefox)
      panBy((px / 100) * (st.zoom.hi - st.zoom.lo) * 0.15);
    };
    $("edTrack").addEventListener("wheel", onWheel, { passive: false });
    $("edMap").addEventListener("wheel", onWheel, { passive: false });
    $("edMap").addEventListener("pointerdown", onMapDown);
    $("edMap").addEventListener("pointermove", onMapMove);
    $("edMap").addEventListener("pointerup", onMapUp);
    $("edMap").addEventListener("pointercancel", onMapUp);
    $("edMap").addEventListener("dblclick", resetZoom);
    $("edZoomOut").addEventListener("click", () => zoomBy(1.5));
    $("edZoomIn").addEventListener("click", () => zoomBy(1 / 1.5));
    $("edZoomAll").addEventListener("click", resetZoom);
    $("edZoomRange").addEventListener("input", (e) => zoomBy(sliderToSpan(Number(e.target.value)) / (st.zoom.hi - st.zoom.lo)));
    const T = $("edTrack");
    T.addEventListener("pointerdown", onTrackDown);
    T.addEventListener("pointermove", onTrackMove);
    T.addEventListener("pointerup", onTrackUp);
    T.addEventListener("pointercancel", onTrackUp);
    T.addEventListener("mouseover", onTrackOver);
    T.addEventListener("mouseleave", () => hidePhraseCard());
    FramePeek.init({ src: () => video().currentSrc, time: trackTime, fmt, toast, toastAct });
    document.querySelectorAll("#edShelves button").forEach((b) => b.addEventListener("click", () => {
      if (st.mode === "vx") st.vxFilter = b.dataset.f; else st.filter = b.dataset.f;
      const vis = stripClips();
      st.anchor = 0;
      renderList();
     
      $("edList").scrollLeft = 0;
      if (vis.length && !vis.includes(st.cur)) select(vis[0]); // open the first clip of the shelf
    }));
    $("edHome").addEventListener("click", () => $("edBack").click());
    $("edCaption").addEventListener("change", (e) => { clip().caption = e.target.value; patch({ caption: e.target.value }); });
    $("edTags").addEventListener("change", (e) => {
      const tags = e.target.value.split(/[\s,]+/).filter(Boolean).map((t) => (t.startsWith("#") ? t : "#" + t));
      e.target.value = tags.join(" ");
      clip().hashtags = tags; patch({ hashtags: tags });
    });
    $("edCopyCaption").addEventListener("click", () => copy($("edCaption").value));
    $("edCopyTags").addEventListener("click", () => copy($("edTags").value));
    $("vxNets").addEventListener("click", (e) => { // each app takes its own part of the post
      const b = e.target.closest("button[data-n]");
      if (!b) return;
      const text = b.dataset.n === "shorts" ? shortsTitle() : postText();
      if (!text) { toast("Опису й хештегів ще немає", true); return; }
      copy(text, `${b.querySelector("b").textContent}: скопійовано, встав у допис`);
    });
    $("edPostTxt").addEventListener("click", async () => {
      const url = `/api/projects/${pid()}/clips/${clip().clip_index}/post.txt`;
      await st.patching; // the field just left is still being saved
      download(url);
    });
    $("edMp4").addEventListener("click", () => downloadWide());
    $("edMp4WholeBtn").addEventListener("click", () => $("edMp4").click());
    $("edMp4Parts").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-part]");
      if (!b) return;
      downloadWide(`&part=${b.dataset.part}`);
    });
    ["edInStory", "edStoryNote"].forEach((id) => $(id).addEventListener("click", (e) => { // «№2 «…»»: open that clip
      const b = e.target.closest("[data-go]");
      if (b) select(Number(b.dataset.go));
    }));
    $("edStoryView").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (b && clip() && clip().story_view !== b.dataset.v) setStory({ story_view: b.dataset.v });
    });
    $("edSrt").addEventListener("click", () => downloadParts("export-srt"));
    document.querySelectorAll("#edMode button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.m)));
    document.querySelectorAll("#edSort button").forEach((b) => b.addEventListener("click", () => setSort(b.dataset.s)));
    $("edGoVx").addEventListener("click", () => setMode("vx"));
    // «Вертикальні кліпи»: one settings tab at a time (remembered), «Ще ▾» downloads, previous / next kept clip
    // 5 tabs (Кадр · Субтитри · Заголовок · Ефекти · Перевірка). Inside a tab: sub-tabs. A sub-tab either shows another
    // pane («Слова», «Музика») or another group of the same pane (elements with data-g: Вигляд / Налаштування …).
    // Every pane keeps its own state: sub-tabs only choose what is shown.
    const VX_SUBS = {
      style: [["style", "Вигляд", "look"], ["style", "Налаштування", "text"], ["text", "Слова"]],
      hook: [["hook", "Текст", "text"], ["hook", "Вигляд", "look"], ["hook", "Налаштування", "set"]],
      fx: [["fx", "Ефекти", "look"], ["fx", "Плашка", "plate"], ["music", "Музика"]],
    };
    const VX_PARENT = { text: "style", music: "fx" };
    const VX_GROUP0 = { style: "look", hook: "text", fx: "look" };  // what a pane opens on
    const vxTab = (t, g) => {
      const top = VX_PARENT[t] || t, subs = VX_SUBS[top] || [];
      const pane = document.querySelector(`#edVx .vx-pane[data-t="${t}"]`);
      if (pane && VX_GROUP0[t]) { if (g) pane.dataset.g = g; else if (!pane.dataset.g) pane.dataset.g = VX_GROUP0[t]; }
      const cur = pane && pane.dataset.g;
      document.querySelectorAll("#vxTabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.t === top)));
      const bar = $("vxSubs");
      bar.hidden = !subs.length;
      bar.innerHTML = subs.map(([id, name, grp]) => `<button type="button" role="tab" data-t="${id}"${grp ? ` data-g="${grp}"` : ""} aria-selected="${id === t && (!grp || grp === cur)}"${id === "text" && $("vxTabText").classList.contains("dot") ? ' class="dot"' : ""}>${name}</button>`).join("");
      document.querySelectorAll("#edVx .vx-pane").forEach((p) => { p.hidden = p.dataset.t !== t; });
      if (t === "hook" && typeof Vertical !== "undefined") Vertical.onHookPane();
      if (t === "post") Check.render();
      if (typeof Vertical !== "undefined" && Vertical.onTab) Vertical.onTab(t);
      const tp = document.querySelector("#edVx .vx-tp");
      if (tp) tp.scrollTop = 0;  // each tab starts at its top, not where the previous one was scrolled
      try { localStorage.setItem("studio-vx-tab", t); } catch (_) { /* no storage */ }
    };
    let savedTab = "style";
    try { savedTab = localStorage.getItem("studio-vx-tab") || "style"; } catch (_) { /* no storage */ }
    vxTab(document.querySelector(`#vxTabs button[data-t="${savedTab}"]`) ? savedTab : "style");
    $("vxTabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-t]"); if (b) vxTab(b.dataset.t); });
    $("vxSubs").addEventListener("click", (e) => { const b = e.target.closest("button[data-t]"); if (b) vxTab(b.dataset.t, b.dataset.g); });
    const closeVxMore = () => { $("vxMorePop").hidden = true; $("vxMoreBtn").setAttribute("aria-expanded", "false"); };
    $("vxMoreBtn").addEventListener("click", (e) => { e.stopPropagation(); const on = $("vxMorePop").hidden; $("vxMorePop").hidden = !on; $("vxMoreBtn").setAttribute("aria-expanded", String(on)); });
    $("vxMorePop").addEventListener("click", (e) => { if (e.target.closest("button")) closeVxMore(); });
    document.addEventListener("click", (e) => { if (!e.target.closest(".vx-more")) closeVxMore(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeVxMore(); });
    $("vxEmptyBack").addEventListener("click", () => setMode("table"));
    $("vxPrev").addEventListener("click", () => step(-1));
    $("vxNext").addEventListener("click", () => step(1));
    $("edBack").addEventListener("click", () => {
      clearHash(true); // «Вперед» in the browser opens this video again
      close();
      if (typeof resetStudioState === "function") resetStudioState();
      if (typeof loadRecentProjects === "function") loadRecentProjects();
    });
    $("edReanalyze").addEventListener("click", () => {
      st.resume = { id: st.project.id, clip: clip()?.clip_index };
      close();
      if (typeof retryAnalysisForCurrentProject === "function") retryAnalysisForCurrentProject();
    });
  }

  /** Read-only snapshot for UI tests and debugging. */
  function state() {
    const c = clip();
    return { cur: st.cur, clipIndex: c?.clip_index, num: c?.num, start: c?.start_sec, end: c?.end_sec, words: st.words.length, lastWord: st.words.length ? st.words[st.words.length - 1].end : 0, time: video().currentTime, paused: video().paused };
  }

  /** Step 2 asks: is the newest action a glue / split or a state of many clips (then Ctrl+Z / Ctrl+Y is ours)? */
  const shapeKey = (back) => { const top = (back ? sLog : sRedo)[(back ? sLog : sRedo).length - 1]; if (!top || !(top.shape || top.many)) return false; statusGo(back); return true; };
  /** Ctrl+Z on step 2 after «Заглушити» on the tab «Перевірка»: the words get their sound back. */
  const muteStep = (back) => {
    const c = clip();
    if (!c || st.mutedOn2 !== `${pid()}:${c.clip_index}`) return null;
    const top = (back ? histOf(c).undo : histOf(c).redo).slice(-1)[0];
    return top && top[1] === MUTE_LABEL ? top[2] : null; // when it was made
  };
  const muteKey = (back) => {
    if (muteStep(back) === null) return false;
    historyGo(back);
    toast(back ? "Звук слів повернуто" : "Слова знову без звуку");
    return true;
  };
  return { init, open, close, state, shapeKey, muteStep, muteKey, playLen, playPos, cutsOf, gluePieces, setMode, go, isOpen: () => !$("editor").hidden && !!st.project, projectId: () => st.project?.id };
})();

document.addEventListener("DOMContentLoaded", () => Editor.init());
