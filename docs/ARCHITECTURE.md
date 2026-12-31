# Карта коду

Коротка карта: де що лежить. Читай перед пошуком по репозиторію, а не замість нього.
**Правило:** PR, що додає, видаляє, перейменовує чи розбиває файл або міняє, хто за що відповідає, оновлює цю карту в тому самому PR.

## Екрани → файли

| Екран | Фронтенд (`frontend/`) | Бекенд |
|---|---|---|
| Головна: «Додай відео», картки, пошук | `js/home.js`, `js/app.js` (спільні функції, проєкт, результати) | `backend/server.py` (`/api/projects`, `/api/analyze`) |
| Шапка головної: «Меню» (папка завантажень, налаштування, тема) | `initHeaderMenu` у `js/home.js`, `.home-menu` у `css/style.css` | — |
| Папки на головній | `js/folders.js` | `backend/db.py`, маршрути папок у `server.py` |
| Черга | `js/queue.js` | `backend/queue_routes.py`, `queue_runner.py` (по одному за раз), `notifier.py` (сповіщення Windows, коли черга закінчилась; показує `run_studio.py`) |
| Крок 1, «Монтажний стіл» (згори вниз: назва, стан, «⋯»; відео; плеєр і рішення `.ed-controls`; один рядок інструментів `.ed-tbar`, на вузькій картці коротшає через `@container edstage`; доріжка) | `js/editor.js`, `css/editor.css` | `server.py` (`/api/projects/{id}/clips/...`, у т.ч. `/split` (за N або в точці `at`), `/seam` (межа між частинами), `/merge` — у меню кліпу: «Нове ▾» показує лише стани, «⋯» лише дії, права кнопка стани й «Дії з кліпом…», одне `#edStatusMenu`, `/unglue` (розʼєднати склеєний кліп на стику); логіка в `db.split_clip`/`db.merge_clips`/`db.move_seam`/`db.unglue_clip`; стик склеєних кліпів = вирізка понад 10 с (`db.seam_cuts`, у JS `seamsOf`), на доріжці згорнутий у вузький «стик» (`tv`/`vt` у `editor.js`), паузи його не чіпають; групи частин — колонка `story_group`; частини робить лише «Розділити на частини» (меню кліпу, права кнопка на доріжці чи на розрізі); шматки ОДНОГО кліпу, як у CapCut: кнопка «Розрізати», S, Shift+клік, клік вибирає, Del видаляє — `cutPiece`/`piecesOf`/`deletePiece` в `editor.js`, колонки `splits` (розрізи) і `removed` (видалені шматки) окремо від пауз `cuts`, тож темп і вимикач пауз їх не чіпають; усе вирізане разом рахують `server._clip_cuts` і `cutsOf` у JS; паузи — `clip_refiner.split_points`), `clip_refiner.py`, `pauses.py`, `profanity.py`; «Виправити імʼя в усьому відео» в меню слова — `openNameFix` в `editor.js`, `/api/projects/{id}/names`, схожі слова шукає `name_fixer.py` (без Gemini), виправлення лежать у файлі транскрипції ключем `names` і підставляються під час читання (`transcription.py`), почуте Whisper не міняється; «Чому не береш?» після «Не беру» — плитки на відео, `js/drop_reason.js`, хід `pick()` в `editor.js`, колонка `drop_reason` (`db.DROP_REASONS`); ширина правої панелі — ручка `#edResize` (`--ed-side`, `studio-ed-side` у localStorage) |
| Крок 2, «Вертикальні кліпи» | `js/vertical.js` (ядро: стан, збереження, прев'ю, субтитри, заголовок), `js/vertical_geometry.js` (геометрія стріму), `js/safe_zone.js` | `vertical_render.py`, `streamer.py`, `stream_chat.py` (чат запису стріму Twitch / YouTube, місце файлу у стрімі за звуком), `picture_chat.py` (чат із самої картинки готового відео: рамка й читання повідомлень одного кліпу через Gemini, «чи читається» без Gemini), `chat_plate.py` (малює чат на 9:16), `active_speaker.py`, `music.py`, `title_ideas.py` (заголовки від ШІ й розмова з побажаннями автора: колонка `title_chat` на кліпі, рядок «Який заголовок ти хочеш?» у `js/vx/ideas.js`), `subtitle_cleaner.py` («Почистити субтитри»: моно-MP3 кліпу в пам'яті + слова → один запит Gemini, новий текст лягає на ті самі слова), `emoji_plate.py` (кольорові емодзі в заголовку: пропуск в ASS + PNG-накладка; прев'ю і пікер — `js/vx/emoji.js`, картинки — `frontend/emoji/`), `ban_risk.py`, `translation.py`, `backend/media_routes.py` (музика, шаблони) |
| Налаштування, ключ, оновлення, резервні копії | `js/settings.js`, `css/queue-settings.css` | `backend/settings_routes.py`, `app_update.py`, `backup.py`, `gemini_models.py`, `support_report.py` |
| «Що нового» (мітка з версією біля назви студії, вікно з версіями, смужка після оновлення) | `js/news.js`, `css/news.css`, тексти й картинки `news/` (`news.json`: мітка `new`/`better`/`fixed`, `steps`, `note`, `img`) | роздача `/news` у `server.py`; тести `tests/test_news.py`, `tests/e2e/test_news.py` |
| Перший запуск | `js/welcome.js`, `css/welcome.css` | `settings_routes.py` (перевірка ключа) |
| Текст «що робить студія» і золота смужка (головна й монтаж), відсоток збирання | `js/activity.js` (оновлює `queue.js`; тут же короткі пояснення «навіщо це», `ABOUT`) | `backend/activity.py` (`running(...)` навколо довгої роботи), віддає `GET /api/queue` |
| Усі запити до бекенда, «Студія не відповідає», помилки сторінки в лог | `js/api.js` (`Api.json/fetch/note`; напряму `fetch` не кличемо) | `/api/ping`, `/api/client-error` у `server.py` |
| Крок 3 «Доперевірка»: Gemini переглядає місця без кліпів; смужка, знахідки, доріжка, текст | `js/recheck.js` (`#edRc` в `index.html`, стилі внизу `editor.css`; `editor.js` вмикає крок, дає `reloadClips()`, меню стану і відкриває кліп на кроці 1) | `backend/recheck.py` (вільні місця, пошук, стан / «Не беру» / «Повернути», переклад українською: назви всіх знахідок одним запитом, текст знахідки по кнопці), `recheck_routes.py` (з кліпом передає його переклад кроку 1); таблиця `recheck_finds` — знахідки не є кліпами, доки автор їх не взяв; відповіді Gemini до ліміту — `web_output/<id>/gemini_recheck.json` |
| Завантаження, масштаб, тема | `js/downloads.js`, `js/zoom.js`, `js/theme.js` | `backend/downloads.py`, `ui_zoom.py` |

Стилі: `css/tokens.css` (єдине джерело кольорів, шрифтів `--fs-*`, радіусів `--r-*`), далі `style.css`, `editor.css`.
Усе підключається в `frontend/index.html`; збірки немає, порядок `<script>` важливий.

## Крок 2: вкладки в `frontend/js/vx/`

Кожен файл — `VxParts.<назва>(K)`, підключений в `index.html` перед `vertical.js`. Вкладка міняє лише свої ключі налаштувань
(`TAB_KEYS` у `vertical.js`; перевірки `tests/test_vertical_tabs.py`, `tests/e2e/test_tab_isolation.py`).

`fit.js` і `bg.js` («Весь кадр»: рух/зум і тло), `allframe.js` («Так само на всіх»: вигляд «Весь кадр» — `crop`, `fit`, `bg` — на всі кліпи «В роботі» цього відео, що теж у «Весь кадр», і типовий вигляд для нових кліпів у `localStorage` `studio-vx-allframe-look`; список ключів `LOOK_KEYS` — місце, куди додати «Авто» і «Стрім»), `allfx.js` («Так само на всіх» в «Ефекти», «Плашка» і «Музика»), `focus.js` (разом із «Не ділити екран на двох», `opts.solo`) («Кого показувати»), `halves.js` (split-екран), `seconds.js` («Кадр по секундах»),
`stream.js` («Стрім: вебка + гра»: рамки на кадрі, розкладки, нік), `windows.js` (вікна стріму на телефоні: рух, кути, зум, прилипання, справа або всі вікна «Вебка, Гра, Чат» і «Нік, Вікно N, Додати вікно», або лише налаштування клацнутого зі стрілкою назад, кошик і Delete для доданого, меню «⋯»), `chat.js` («Чат» на стрімі: «Звідки» і вигляд — «Як у відео», «Стрічка», «Репліки»; `opts.chat` з місцем `x`, `y` і розміром `size`, `off` — сховано оком), `fx.js` («Ефекти»: дзеркало, 4K HDR, віньєтка, колір, зерно, плашка), `fonts.js` (вибір шрифту),
`ideas.js` (три ідеї заголовка від AI), `srt.js` («Слова» → «Свої субтитри»: смуга-дропзона й вікно «Було → Буде»; чиста частина `SrtImport` розбирає SRT і розкладає текст по словах за часом, результат іде в ті самі `opts.edits`, що й ручна правка; тест `tests/test_srt_import.py`; там само кнопка «Почистити субтитри» → `POST …/clean-subtitles`, відповідь у тому самому вікні), `music.js`, `tpl.js` («Шаблони»), `quick.js` («Швидко» праворуч від телефона: для «Авто», «Весь кадр» і «Стрім» по чотири готові стилі; клік міняє лише субтитри й заголовок, кадр ніколи; права клавіша зберігає на місце стилю поточний вигляд — таблиця `quick_looks`, `/api/quick-looks` у `backend/media_routes.py`; тест `tests/e2e/test_quick_looks.py`),
`pick.js` («Вибрати кілька» на обох кроках і в кожній полиці: галочки на смужці кліпів, Ctrl/Shift+клік, меню вибраних; стан кількох кліпів — `pickMany()`/`markMany()` в `editor.js` і `POST …/clip-states`, «Повернути» одним кроком; «Прибрати паузи», шаблон; скачування файлами по черзі або одним ZIP: крок 1 — чисте 16:9, крок 2 — 9:16; «Зупинити»; «⬇ скачано» на картці — колонка `downloads`, пише `db.mark_downloaded`),
`dl.js` («Скачати … ▾»: меню лише обирає, велика кнопка скачує; стан кожного скачування — відсоток, «скачано», «не вдалося»; архіви — фонові задачі
`export-vertical-zip` / `export-zip` → `GET /api/vertical-jobs/{id}` з полем `percent`). «Скасувати» поруч зупиняє ffmpeg одразу й прибирає недороблений файл: сторінка дає скачуванню імʼя (`&job=…`, `Downloads.newJob/stop`) → `POST /api/renders/{job}/cancel` → `prepare.asked`/`stop_asked` у `backend/prepare.py`; на кроці 1 те саме в повідомленні «Готуємо відео…» (`downloadWide` в `editor.js`). Зелена цифра на «Папка завантажень» — `js/downloads.js` (`studio-dl-new`: файли, збережені після останнього відкриття папки).
`ready.js` («Підготувати» у «Вибрати кілька»: `POST /api/projects/{id}/prepare` ставить позначені кліпи в чергу, `backend/prepare.py` збирає їх 9:16 по одному з низьким пріоритетом, скачування йде першим; саме нічого не запускається; GET — стан і «⚡ готове», DELETE — зупинити).
Позначки на картках кліпів однакові на обох кроках: `savedTag()` в `editor.js` («⬇ скачано» і зелена рамка — є 9:16; «⬇ 16:9» — лише чистий кліп; зникають, коли змінились межі) і `ready.js` («у черзі», «збираю», «⚡ готове»).
`js/clip_check.js` — вкладка «Перевірка» (ризик бану, небезпечні слова зі звуком — позначки `flag` і `topic` у `GET …/words`, самі слова за мовами й темами — `swear_lists.py`, пошук — `profanity.find()`; мат у заголовку — `POST /api/swear-text`, кнопки соцмережі — `VxSafe.covered()`, тиша на початку, довжина; текст допису і `GET …/post.txt`).
`crop.js` («Обрізати краї»: рядок в «Кадр» і вікно з рамкою; `opts.crop` = частки кадру; `pix(video)` віддає прев'ю лише збережену частину).
Обрізка діє до будь-якого режиму кадрування: рендер ріже першим (`render_vertical(crop=)`), сервер планує на обрізаному кадрі (`crop_faces`, `crop_box`).

Подвійники (прев'ю на JS ↔ рендер на Python): чат стріму — `place/schedule/pop/stripRows` у `vx/chat.js` ↔ `chat_plate.py` (рядки розкладає лише сервер, `chat_plate.layout`; шматок картинки з чатом — `picTail/picRect` ↔ `picture_chat.tail/rect`; e2e `test_stream_chat_ui.py`); `streamPlan()` в `vertical_geometry.js` ↔ `streamer.plan()` (готові розкладки — лише початок: щойно автор посуне вікно, `winsOf()` записує `look.wins` і розкладка стає «Моя» (`free`): `winPx/seamOf/defaultWin` ↔ `_win_px/_seam/default_win`, `tests/test_preview_render_parity.py`); `cropPx/cropBox/cropPoint` ↔ `vertical_render.crop_px/crop_box/crop_point` (`tests/test_source_crop.py`, e2e `test_source_crop_golden.py`);
«Колір» `VxColor` у `js/vx/fx.js` ↔ `_COLOR_LOOKS` (`tests/test_preview_render_parity.py`); плашки по рядках `paintCapPlates()`/`paintHookPlates()` у `vertical.js` ↔ `plates()` у `build_ass` (e2e `test_preview_render_golden.py`); стиль, розмір, HDR,
заголовок у прев'ю ↔ `vertical_render.py` (тест `tests/test_preview_render_parity.py`, e2e `test_preview_render_golden.py`). Міняєш одне — міняй і друге.
Перенос рядків заголовка: прев'ю не переносить сам, а питає рендер (`POST /api/vertical-hook-lines` → `vertical_render.hook_lines()`, у JS `syncHookWrap()` у `vertical.js`) і ставить розриви там, де їх поставить `build_ass`; крок між рядками — CSS 1.56 × розмір літер × «Міжрядковий інтервал» для будь-якого шрифту (`HOOK_CSS_LINE`).

## Конвеєр аналізу

`backend/job_runner.py` (одне відео): `utils.py` (ffmpeg, YouTube, дедуплікація) → `transcription.py` (Whisper, кеш `.transcript_cache/`; поруч із ним `_webcam_ahead` шукає рамку вебки через `streamer.detect_webcam`)
→ `ai_selector.py` (Gemini, `gemini.candidate_models`) + `reactions.py` (підказки зі стрімів) + `format_detect.py` («Авто»: Gemini визначає формат за трьома уривками, запасний варіант — статистика тексту; підказка, який режим пошуку підходить шоу; текст у фінальному повідомленні; режим «Авто» сам обирає за ним режим; вибір і причина — колонки `search_mode`, `search_note`) → `clip_refiner.py` → `start_check.py` (лише інтерв'ю й подкасти: ще один прохід Gemini позначає кліпи, «незрозумілі без початку», і радить, звідки почати; колонка `unclear`, показ і кнопка «Почати раніше» — `renderUnclear` в `js/editor.js`, `{"skipped": початок}` = Gemini не відповів, екран так і каже; вимикач `gemini.check_start`) → `bounds_refine.py` (лише інтерв'ю й подкасти, перемикач `gemini.refine_bounds`, спершу вимкнений: сильніша модель ще раз обирає першу й останню фразу 15 найкращих кліпів; межі до й після — колонка `refined`, статистика — `scripts/bounds_stats.py`) → клипи 16:9.
Допоміжне: `state.py` (Whisper/Gemini клієнти), `hwdec.py` (декодування на GPU), `core.py` (фасад), `constants.py`, `languages.py`,
`mixed_language.py` (мова «Українська + російська»: Whisper обирає мову для кожної фрази, а не одну на все відео; викликається з `transcription.py`),
`subtitles_generator.py` (SRT), `backend/preview_proxy.py` («легка копія» 720p для перегляду).
`timings.py` — час кроків у лозі (`Timing: whisper 92.1 s`, наприкінці аналізу один рядок `Timing summary (...)`); кроки позначені в `queue_runner.py`, `transcription.py`, `job_runner.py`, рендер і обличчя — у `server.py`, легка копія — у `preview_proxy.py`. Лише лог, поведінки не міняє.
Точки входу: `run_studio.py` (вікно/браузер), `repurpose_agent.py` (CLI). `js_runtime.py` — Deno для yt-dlp (YouTube): на Windows завантажується в `tools/deno` при старті. `child_guard.py` — ffmpeg не переживає студію (Windows Job Object + прибирання осиротілих при старті). Роути зібрані в `backend/server.py`; решта `*_routes.py`
підключаються до нього, а `backend/lazy_server.py` дає їм доступ до `server` без циклічного імпорту.

## Де лежать дані

| Що | Де |
|---|---|
| «Очистити непотрібне» (Налаштування → Диск): перегляд і прибирання сміття та старих 9:16 | `storage.plan_safe_cleanup` / `safe_cleanup`, `GET`/`POST /api/storage/safe-cleanup` у `queue_routes.py`, `Settings.safeClean` |
| Налаштування: типові / користувача / ключ | `config.yaml` / `user_settings.json` / `.env` (`GEMINI_API_KEY`); читає `config_loader.py`, схема `config_schema.py` |
| База (проєкти, кліпи, папки, налаштування кліпів) | `studio_data.db` (SQLite, WAL), код `backend/db.py` |
| Архів вибору: що обрано, змінено й скачано у видалених відео + текст розмови (для статистики, лише локально). У «Зібрати звіт про проблему» йдуть тільки цифри (`numbers()` → `вибір.json`), звіти зводить `scripts/choice_stats.py` | таблиця `choice_archive` у `studio_data.db`, код `backend/choice_archive.py` |
| Завантажені відео, музика користувача | `web_uploads/`, `web_uploads/music/` |
| Результати: 16:9 кліпи, `vertical/` (чиститься при прибиранні диска), рамка вебки `stream.json`, чат стріму `stream_chat.json` (посилання, секунда стріму, з якої почався файл, повідомлення), чат із картинки `picture_chat.json` (рамка, прочитане, де читається) | `web_output/<id>/` |
| Кеш транскрипції | `.transcript_cache/` |
| Щоденні копії бази | `backups/daily/` |
| Вбудована музика, моделі (YuNet, Light-ASD), шрифти | `assets/music` (треки й настрої: `tracks.json`; нові готує `scripts/import_music.py`), `assets/models`, `frontend/fonts` |

Нові файли даних додавай у `$Keep` в `installer/update.ps1`.

## Тести

- `tests/test_*.py` — швидкі pytest (CI: `.github/workflows/tests.yml`, без e2e і visual; повний `tests/e2e` трьома частинами — перед релізом і вручну, вхід `full`).
- `tests/e2e/` — браузерні (Playwright + Chromium), по екранах: `test_home`, `test_folders_ui`, `test_step2_*`, `test_autoframe_ui`, `test_manual_framing_ui`, `test_music_ui`, `test_safe_zone_ui`, `test_focus`, `test_font_picker`…
- `tests/visual/` — знімки екранів проти еталонів `baselines/win32`, лише Windows, окремий запуск.
- `tests/conftest.py` ізолює базу і папки; `scripts/` — розробницькі скрипти (замір, знімки, збірка інсталятора).

## Інсталятор і релізи

`installer/install.ps1`, `update.ps1` + `.bat` у корені; точні версії бібліотек — `requirements-lock.txt` (`scripts/update_lock.py`); `version.json` + `.github/workflows/release.yml` (скіл `release-for-friends`); опис релізу для друзів — `docs/releases/vX.Y.Z.md`.
