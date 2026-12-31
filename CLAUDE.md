# Студія моментів — нотатки для Claude

Локальна веб-студія: довге відео (YouTube-посилання або файл, 10 хв – 3 год) → Faster-Whisper транскрибує
локально (GPU NVIDIA або CPU) → Gemini за транскрипцією обирає вірусні моменти 15–60 с → у браузері
монтажний стіл, скачування чистих 16:9 кліпів і вертикальних 9:16 з субтитрами.
Користувачі: автор (Артур) і його друзі на Windows, кожен зі своїм безкоштовним ключем Gemini.

Мова: інтерфейс, повідомлення користувачу, README і коментарі для людей — українською.
Код, імена й повідомлення комітів — англійською.

## Карта коду

Коротка карта «екран → файли», вкладки `vx/`, місця даних: `docs/ARCHITECTURE.md` (міняєш структуру — оновлюй її в тому самому PR).

- `run_studio.py` — точка входу, http://127.0.0.1:8000. На Windows — власне вікно (pywebview + WebView2,
  профіль у `%LOCALAPPDATA%\StudioMomentiv\webview`, лог `studio_window.log`); `--browser` — по-старому,
  `--port N` — для перевірок; `STUDIO_REMOTE_DEBUG_PORT` дає CDP для Playwright. `repurpose_agent.py` — CLI.
- `backend/server.py` — FastAPI, усі `/api/*` маршрути. `backend/db.py` — SQLite (WAL, параметризовані запити).
- `backend/job_runner.py` (аналіз одного відео), `backend/queue_runner.py` (черга, по одному за раз),
  `backend/recheck.py` (крок 3 «Доперевірка»: пошук там, де немає кліпів), `backend/storage.py` (місце на диску, очищення), `backend/backup.py` (щоденна копія бази в `backups/daily`,
  «Відновити»), `backend/keep_awake.py` (ноутбук не засинає, поки працює черга), `backend/app_update.py` (версія, кнопка «Оновити»,
  перевірка ключа), `backend/support_report.py` («Зібрати звіт про проблему»).
- `transcription.py` (Whisper + кеш `.transcript_cache/`), `ai_selector.py` (Gemini: перебір
  `gemini.candidate_models`, до 3 проходів, потім `GeminiUnavailableError`; ніколи не вигадувати кліпи),
  `clip_refiner.py` (межі кліпів), `vertical_render.py` (9:16, кадрування за обличчям YuNet, субтитри ASS),
  `streamer.py` («Стрім: вебка + гра»: рамка вебки на відео, «вигляд» — розкладка, розміри, наближення, оформлення —
  на відео або на кліп, сцени всередині кліпу, «Моя» — вільні вікна `look.wins`, на екрані їх рухає `vx/windows.js`; `plan()` має двійника `streamPlan()` у `vertical.js`),
  `stream_chat.py` + `chat_plate.py` («Чат» на кліпі стріму: повідомлення запису Twitch / YouTube, їхнє місце за звуком, вигляд «Стрічка» і «Репліки»; двійник — `vx/chat.js`), `picture_chat.py` (чат із картинки готового відео: «З відео» — збільшений шматок, або Gemini читає повідомлення одного кліпу),
  `swear_lists.py` (мат і делікатні теми 9 мовами; після правки — `scripts/swear_stats.py <мова>`: які звичайні слова ловить), `profanity.py` (пошук, глушіння, зірочки),
  `start_check.py` (інтерв'ю: позначка «Без початку незрозуміло», межі сам не міняє), `bounds_refine.py` (інтерв'ю: сильніша модель уточнює межі 15 найкращих кліпів, спершу вимкнено; чи автор лишає ці межі — `scripts/bounds_stats.py`), `name_fixer.py` («Виправити імʼя в усьому відео»: схожі слова без Gemini, вирішує автор), `reactions.py` (для стрімів: сплески гучності й чат як підказки Gemini у транскрипції),
  `subtitles_generator.py` (SRT).
- `config.yaml` — значення за замовчуванням; `user_settings.json` (екран «Налаштування») поверх нього;
  ключ у `.env` (`GEMINI_API_KEY`). `config_loader.py`, `config_schema.py`.
- `frontend/` — vanilla JS без збірки: `app.js` (головна), `editor.js` (монтажний стіл), `vertical.js` (крок 2:
  спільне ядро — стан, збереження, прев'ю, субтитри й заголовок), частини вкладок у `frontend/js/vx/*.js`
  (`VxParts.<назва>(K)`, підключаються в `index.html` перед `vertical.js`). Кожна вкладка міняє лише свої ключі
  налаштувань: список `TAB_KEYS` у `vertical.js`, перевірки `tests/test_vertical_tabs.py` і `tests/e2e/test_tab_isolation.py`.
  `api.js` (усі запити й помилки; напряму `fetch` не кличемо), `activity.js` («Зараз: …»), `queue.js`, `settings.js`, `welcome.js` (перший запуск, ключ), `theme.js` (ключ localStorage `studio-theme`),
  `news.js` («Що нового»; тексти кожної версії — `frontend/news/news.json`).
  Стилі: `frontend/css/tokens.css` — єдина дизайн-система (кольори обох тем, шкала шрифтів `--fs-*`, заокруглення
  `--r-*`); інші CSS беруть значення лише звідти. `scripts/design_shots.py` — знімки екранів до/після, `scripts/css_stats.py` — підрахунок.
- `installer/install.ps1`, `installer/update.ps1` + `Встановити.bat`, `Запустити.bat`, `Оновити.bat` —
  інсталятор для друзів (uv + власний Python у `tools/`, ffmpeg у `tools/ffmpeg`, `.venv`).
- `requirements-lock.txt` — точні версії бібліотек, однакові в друзів, на ноутбуці й у CI (підключені рядком `-c` у
  `requirements-base.txt` і `requirements-gpu.txt`); руками не правити, лише `python scripts/update_lock.py`. yt-dlp поза ним: завжди найновіший.
- `version.json` + `.github/workflows/release.yml` — реліз (див. скіл `release-for-friends`).
- Gemini API: перед зміною коду з Gemini (`ai_selector.py`, `state.py`, `backend/app_update.py`) читати скіл
  `gemini-api-dev` (`.claude/skills/gemini-api-dev`, копія від Google) і шукати актуальну документацію через
  MCP `gemini-docs` (`.mcp.json`). Моделі й параметри змінюються швидше, ніж знання моделі.
  Студія поки на `generate_content`; перехід на Interactions API — лише за окремим рішенням автора.
- `.antigravity/` (разом із колишнім `PROJECT_MEMORY.md`) і `.agents/` — архів нотаток із Google Antigravity;
  відстають від коду, не оновлювати. Чеклист рев'ю звідти корисний: `.agents/rules/qa_guardian.md`.
- `.github/workflows/tests.yml` — pytest (без e2e і visual) на кожен PR у main і перед кожним релізом; повний `tests/e2e` — лише перед релізом або вручну (workflow_dispatch).
  `.claude/settings.json` — хук: після правки `.py`/`.js` Claude одразу бачить синтаксичну помилку.

## Команди

Windows (ноутбук автора, `C:\studio_momentiv`):
- запуск: `.venv\Scripts\python.exe run_studio.py` (або ярлик «Студія моментів»)
- тести: `.venv\Scripts\python.exe -m pytest tests -q`
- візуальні тести (скріншоти екранів до/після, лише Windows, окремий запуск): `.venv\Scripts\python.exe -m pytest tests/visual`;
  прийняти новий вигляд еталоном: `... -m pytest tests/visual --update-snapshots` (еталони в `tests/visual/baselines/win32`, перед комітом глянь їх очима)

Хмарна сесія Linux:
- `uv venv -p 3.12 .venv && uv pip install -p .venv -r requirements-base.txt httpx pytest pytest-cov playwright`
- `.venv/bin/python -m pytest tests -q -o addopts=""` (≈690 тестів без e2e, ~3 хв; `tests/e2e` — браузерні,
  Playwright + Chromium з `/opt/pw-browsers/chromium`)
- запустити й подивитися: скіл `run-studio`.

## Правила

- Чистий 16:9 кліп завжди має лишатися доступним для скачування (автор монтує в CapCut).
- Кадрування для вертикалі: лише «Авто (за обличчям)», «Весь кадр» і «Стрім: вебка + гра» (для записів стрімів).
  Рамка вебки зберігається на відео у `web_output/<id>/stream.json` (не у `vertical/`, бо прибирання диска чистить `vertical/`).
- Нічого не ламати в даних друзів при оновленні: `update.ps1` зберігає `.env`, `user_settings.json`,
  `studio_data.db*`, `web_output/`, `web_uploads/`, `.venv/`, `tools/`. Нові файли даних додавати в його `$Keep`.
- Помилки Gemini показувати чесно, людською мовою (ліміт безкоштовного ключа, неправильний ключ, 503).
- Жодних справжніх ключів у коді й тестах; фейковий ключ у тестах збирати під час виконання
  (інакше спрацьовує secret scanning GitHub).
- `subprocess.run` завжди з `timeout=`; шляхи через `pathlib`; захист від path traversal через
  `Path.resolve().is_relative_to()`.
- Тести ізолюють БД і папки (`tests/conftest.py`); нові тести не мають писати в справжні `web_output/` чи лог.
- Після змін бекенду на ноутбуці потрібен перезапуск студії і Ctrl+F5 у браузері.
- Папка `tools/` належить інсталятору і в `.gitignore`; скрипти для розробки кладемо в `scripts/`.

## Як ми працюємо

Повний посібник (бачення, реакції автора, що вдалося й що ні, список справ): `docs/DEVELOPMENT.md` — прочитай на початку сесії.

- Одна задача — одна коротка гілка `claude/<тема>` від свіжого `main`. Push і PR — лише зі слова автора.
  Після злиття PR гілку видаляємо (локально й на GitHub).
- «Працює» пишемо лише після перевірки: зміна UI — відкрити студію (скіл `run-studio`) або прогнати
  відповідний тест у `tests/e2e`; зміна рендера — відрендерити кліп і подивитися кадри (скіл `watch-video`).
  Що не перевірено — так і кажемо.
- Прев'ю і рендер рахують одне й те саме двічі (Python і JS, напр. `streamer.plan()` і `streamPlan()`,
  висота субтитрів `vertical_render.caption_pos()` і `autoPos()`):
  міняєш одне — міняй і тестуй обидва.
- Справжні відео й дані автора (`web_uploads/`, `web_output/`, `studio_data.db`, `.transcript_cache/`,
  `backups/`) не змінювати й не видаляти; для експериментів — копії або ізольована база.
- Тимчасові заміри й патчі — у `_bench*/` (в `.gitignore`), не в корені й не в `backups/`.
