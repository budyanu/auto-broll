# Auto B-roll Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Локальний CLI, що накладає тематичні B-roll нарізки на розмовне вертикальне відео за планом від Claude і рендерить MP4 + plan.json.

**Architecture:** Пайплайн з незалежних модулів: transcribe → planner (Claude) → validate → clips → plan_io → render. Кожен модуль — чиста функція з dataclass-входом/виходом; зовнішні речі (whisper, Anthropic API, ffprobe) передаються як залежності, тож юніт-тести не потребують відео, мережі чи GPU.

**Tech Stack:** Python 3.11+, faster-whisper, anthropic SDK, PyYAML, ffmpeg/ffprobe (subprocess), pytest.

**Spec:** `docs/2026-11-10-auto-broll-design.md`

## Global Constraints

- Цільова ОС користувача: Windows 10/11. Код кросплатформний, шляхи лише через `pathlib`, усі файли читаються/пишуться в UTF-8, ffmpeg викликається списком аргументів (без `shell=True`).
- Python 3.11+. Залежності: лише `faster-whisper`, `anthropic`, `pyyaml` (+ `pytest` для розробки).
- Модель за замовчуванням `claude-sonnet-5-5`; whisper `large-v3`; language `auto`.
- Пресети: rare 15–25% / 2–3 с; medium 35–45% / 1.5–3 с; aggressive 60–70% / 1–2 с, макс 2.5 с.
- `hook_hold: 1.5`, `outro_hold: 1.5`, `fallback_folder: загальне` (обов'язкова папка).
- Рендер: H.264 `-crf 18 -preset veryfast`, AAC, аудіо оригіналу без змін, звук нарізок вимкнено, жорсткі склейки.
- Мінімальна швидкість сповільнення кліпу 0.8×; відступ 0.5 с від країв кліпу при виборі відрізка.
- Розробка в `/home/claude/auto_broll` з git; на ПК користувача копіюється готовий код (у його папці git не використовуємо — видалення там заборонене).

## Review Focus

1. **Кирилиця і пробіли в шляхах** (`Рабочий стол`, `нарізки/подорож`) — усе має працювати; тест у Task 7 і Task 8 з кириличними іменами.
2. **Дуже коротке відео або відео без мови** (тривалість ≤ hook_hold+outro_hold, або 0 слів) — інструмент не падає, рендерить копію без вставок з попередженням; тест у Task 3.
3. **Сміття в папках нарізок** (`опис.txt`, `.DS_Store`, `.jpg`, битий `.mp4`) — не-відео ігноруються за розширенням, файл, який ffprobe не читає, пропускається з попередженням; тест у Task 1 і Task 4.
4. **Основне відео не 9:16** (горизонтальне або квадратне) — вставки кропляться під роздільність основного, нічого не розтягується; тест у Task 7.
5. **Кліпів менше, ніж вставок, на агресивному темпі** — ланцюжок fallback → повтори, без нескінченного циклу і без падіння; тест у Task 4.

---

### Task 1: Каркас, конфіг і сканування бібліотеки

**Files:**
- Create: `pyproject.toml`, `auto_broll/__init__.py`, `auto_broll/config.py`, `auto_broll/library.py`, `config.example.yaml`
- Test: `tests/test_config.py`, `tests/test_library.py`

**Interfaces:**
- Produces:
  - `Density(share_min: float, share_max: float, len_min: float, len_max: float, len_cap: float)` (frozen dataclass); `DENSITY_PRESETS: dict[str, Density]`
  - `Config(root: Path, api_key: str, model: str, whisper_model: str, language: str, density: Density, density_name: str, fallback_folder: str, hook_hold: float, outro_hold: float)`; `load_config(path: Path) -> Config` — `root` = папка конфігу; `api_key` з файлу або `ANTHROPIC_API_KEY`; невідомий density → `ConfigError`.
  - `Folder(name: str, description: str, clips: list[Path])`; `scan_library(root: Path, fallback: str) -> dict[str, Folder]` — підпапки `root/"нарізки"`, кліпи з розширеннями `.mp4 .mov .mkv .webm .m4v` (без урахування регістру), відсортовані; відсутня або порожня fallback-папка → `LibraryError`.
  - `VIDEO_EXTS: frozenset[str]`

- [ ] **Step 1: Тести**
  - `test_presets_values`: `DENSITY_PRESETS["aggressive"] == Density(0.60, 0.70, 1.0, 2.0, 2.5)`, аналогічно rare `(0.15,0.25,2.0,3.0,3.0)`, medium `(0.35,0.45,1.5,3.0,3.0)`.
  - `test_load_config_defaults_and_env`: мінімальний yaml `{}` + `ANTHROPIC_API_KEY=k` → `model=="claude-sonnet-5-5"`, `density_name=="aggressive"`, `hook_hold==1.5`, `api_key=="k"`.
  - `test_unknown_density_raises`.
  - `test_scan_reads_description_and_filters`: `нарізки/подорож/{a.MP4, b.mov, опис.txt, x.jpg, .DS_Store}` + `нарізки/загальне/c.mp4` → `подорож.clips` = `[a.MP4, b.mov]`, `description` = вміст `опис.txt` (strip).
  - `test_missing_description_is_empty`, `test_missing_fallback_raises`, `test_empty_fallback_raises`.
- [ ] **Step 2:** `pytest tests/test_config.py tests/test_library.py -v` → FAIL (модулів нема).
- [ ] **Step 3:** Реалізувати; `config.example.yaml` — копія блоку з розділу 6 специфікації.
- [ ] **Step 4:** Тести → PASS.
- [ ] **Step 5:** `git init` (один раз), commit `feat: config and library scan`.

### Task 2: Медіа-проба і розшифровка з кешем

**Files:**
- Create: `auto_broll/media.py`, `auto_broll/transcribe.py`
- Test: `tests/test_media.py`, `tests/test_transcribe.py`, `tests/conftest.py`

**Interfaces:**
- Produces:
  - `MediaInfo(width: int, height: int, fps: float, duration: float, has_audio: bool)`; `probe(path: Path) -> MediaInfo` через `ffprobe -v error -print_format json -show_streams -show_format`; збій ffprobe → `MediaError`.
  - `Word(index: int, text: str, start: float, end: float)`
  - `transcribe(video: Path, cache: Path, model_name: str, language: str, engine: Callable[[Path, str, str], list[tuple[str, float, float]]] | None = None) -> list[Word]` — кеш JSON `{"sha256": ..., "words": [...]}`; хеш збігся → engine не викликається. `engine=None` → `whisper_engine`.
  - `whisper_engine(video, model_name, language)` — faster-whisper, `word_timestamps=True`, `device="cuda"` якщо доступна (`ctranslate2.get_cuda_device_count() > 0`), `compute_type` `float16`/`int8`; `language="auto"` → `None`.
- `tests/conftest.py` fixture `make_video(path, seconds, w, h, color, audio=True)` — генерує відео через ffmpeg `lavfi` (`color=` + `sine=`); використовується далі.

- [ ] **Step 1: Тести**
  - `test_probe_reads_generated_video`: `make_video(..., 2, 1080, 1920)` → `width==1080, height==1920, abs(duration-2)<0.1, has_audio`.
  - `test_probe_bad_file_raises`: текстовий файл з розширенням `.mp4` → `MediaError`.
  - `test_transcribe_uses_engine_and_writes_cache`: фейковий engine повертає `[("привіт",0.0,0.4),("світ",0.5,0.9)]` → `[Word(0,"привіт",0.0,0.4), Word(1,"світ",0.5,0.9)]`, кеш-файл існує.
  - `test_transcribe_cache_hit_skips_engine`: другий виклик з engine, що кидає виняток → той самий результат.
  - `test_transcribe_cache_invalidated_on_change`: змінити вміст відео → engine викликається знову.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: media probe and cached transcription`.

### Task 3: Валідація і виправлення плану

**Files:**
- Create: `auto_broll/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: `Word`, `Config`, `Folder`.
- Produces:
  - `RawInsert(start_word: int, end_word: int, folder: str, reason: str)` — те, що повертає Claude.
  - `Insert(start: float, end: float, folder: str, reason: str)`
  - `class PlanError(Exception)` — неможливо виправити (зміст повідомлення піде Claude при повторі).
  - `fix_plan(raw: list[RawInsert], words: list[Word], folders: dict[str, Folder], cfg: Config, duration: float) -> list[Insert]`

Правила, в цьому порядку:
1. Невідома папка, індекси поза межами або `start_word > end_word` → `PlanError` зі списком усіх таких проблем.
2. Час: `start = words[start_word].start`, `end = words[end_word].end`.
3. Обрізати до вікна `[hook_hold, duration - outro_hold]`; якщо нічого не лишилось → видалити.
4. Відсортувати; при накладці пізнішій вставці ставиться `start = попередня.end`.
5. Довше за `len_cap` → поділити на частини ≤ `len_max`, межі — на найближчу межу слова; друга і далі частини: та ж папка (вибір кліпу пізніше подбає про різноманіття).
6. Коротше за `len_min` → розширити до наступних слів у межах вікна і без накладки; не вийшло → видалити.
7. Дві суміжні вставки (зазор < 0.05 с) з однієї папки → другій ставиться `fallback_folder`.
- Якщо `words` порожній або вікно ≤ 0 → повертає `[]` (не помилка).

- [ ] **Step 1: Тести** (фікстура: 20 слів по 0.5 с, `duration=10.0`, aggressive):
  - `test_unknown_folder_raises` (повідомлення містить назву папки).
  - `test_word_indices_to_seconds`.
  - `test_clipped_to_hook_and_outro`: вставка на словах 0–5 → `start == 1.5`.
  - `test_overlap_resolved`.
  - `test_long_insert_split`: 0–… на 4 с → кожна частина ≤ 2.0, межі збігаються з `Word.start/end`.
  - `test_short_insert_extended_or_dropped`.
  - `test_same_folder_adjacent_gets_fallback`.
  - `test_empty_words_returns_empty`, `test_video_shorter_than_holds_returns_empty`.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: plan validation`.

### Task 4: Підбір кліпів

**Files:**
- Create: `auto_broll/clips.py`
- Test: `tests/test_clips.py`

**Interfaces:**
- Consumes: `Folder`, `Insert`, `MediaInfo`.
- Produces:
  - `Piece(file: Path, from_: float, to: float, speed: float)` — тривалість на таймлайні = `(to - from_) / speed`.
  - `class ClipPicker` з `__init__(self, folders: dict[str, Folder], fallback: str, rng: random.Random, duration_of: Callable[[Path], float | None])` і `pick(self, folder: str, length: float) -> list[Piece]`. `duration_of` повертає `None` для битого файлу → такий файл назавжди виключається (лог попередження).

Алгоритм `pick`:
1. Кандидати = невикористані кліпи папки; якщо порожньо → невикористані з fallback; якщо й там порожньо → усі кліпи папки, потім усі fallback (повтори). Якщо валідних кліпів нема ніде → `LibraryError`.
2. Взяти випадковий кандидат, позначити використаним. Доступно `avail = dur - 1.0` (по 0.5 с з країв; якщо `dur < 1.0`, то `avail = dur`, відступ 0).
3. `avail >= потрібно` → випадковий відрізок, `speed=1.0`.
4. `avail * (1/0.8) >= потрібно` → увесь доступний відрізок, `speed = avail / потрібно`.
5. Інакше взяти `avail` повністю (`speed=1.0`) і повторити з кроку 1 для залишку (той самий folder, тож ланцюжок природно переходить у fallback).
- Сума тривалостей на таймлайні == `length` з точністю 1e-3.

- [ ] **Step 1: Тести** (`duration_of` — dict-фейк):
  - `test_no_repeats_until_exhausted`: 3 кліпи по 10 с, 3 виклики → 3 різні файли.
  - `test_falls_back_when_folder_exhausted`.
  - `test_repeats_when_everything_exhausted`: 1 кліп у папці + 1 у fallback, 5 викликів → без винятку.
  - `test_slowdown_within_limit`: кліп 2.5 с (avail 1.5), потрібно 1.8 → один Piece, `speed == pytest.approx(1.5/1.8)`.
  - `test_concat_when_too_short`: кліпи по 1.2 с, потрібно 2.5 → кілька Piece, сума == 2.5.
  - `test_broken_clip_skipped`: `duration_of` повертає None для одного файлу → він ніколи не обирається.
  - `test_deterministic_with_seed`.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: clip picker`.

### Task 5: Планувальник (Claude)

**Files:**
- Create: `auto_broll/planner.py`
- Test: `tests/test_planner.py`

**Interfaces:**
- Consumes: `Word`, `Folder`, `Config`, `RawInsert`, `fix_plan`, `PlanError`.
- Produces:
  - `build_prompt(words: list[Word], folders: dict[str, Folder], cfg: Config, duration: float) -> str`
  - `plan_inserts(words, folders, cfg, duration, client) -> list[Insert]` — `client` має інтерфейс `anthropic.Anthropic().messages.create`.

Деталі:
- Інструмент `submit_plan` з JSON-схемою `{"inserts": [{"start_word": int, "end_word": int, "folder": enum(імена папок), "reason": str}]}`, `tool_choice={"type":"tool","name":"submit_plan"}`, `max_tokens=8000`.
- Промпт (українською) містить: слова у форматі `[i] слово (start–end)`, папки `- назва: опис`, цільову частку `share_min–share_max` від тривалості, `len_min–len_max`, вікно `hook_hold..duration-outro_hold`, правила: сенс важливіший за збіг слова (іронія/заперечення), не ставити однакову папку двічі підряд, нейтральні фрази → `fallback_folder`.
- Відповідь → `RawInsert` → `fix_plan`. На `PlanError` або відсутній tool_use — один повторний запит, де додано попередню відповідь і текст помилки; друга невдача → `PlanError`.

- [ ] **Step 1: Тести** (фейковий client записує виклики і повертає заготовлені відповіді):
  - `test_prompt_contains_folders_words_and_share`: у промпті є `опис`, `[3]`, `60`, `70`.
  - `test_tool_schema_enum_is_folder_names`.
  - `test_valid_response_returns_inserts`.
  - `test_retry_once_on_bad_folder`: перша відповідь з `"folder":"нема"`, друга валідна → результат з другої, у другому запиті є текст помилки.
  - `test_second_failure_raises`.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: claude planner`.

### Task 6: plan.json — збереження, завантаження, доповнення

**Files:**
- Create: `auto_broll/plan_io.py`
- Test: `tests/test_plan_io.py`

**Interfaces:**
- Consumes: `Insert`, `Piece`, `ClipPicker`, `fix_plan`-правила вікна/накладок.
- Produces:
  - `PlannedInsert(start: float, end: float, folder: str, reason: str, pieces: list[Piece])`
  - `Plan(source: Path, seed: int, density: str, inserts: list[PlannedInsert])`
  - `save_plan(plan: Plan, path: Path) -> None` — формат точно як у розділі 5 специфікації; шляхи відносно `cfg.root`, з `/`; ключ `from` (не `from_`); `ensure_ascii=False`, indent 2.
  - `load_plan(path: Path, root: Path) -> Plan`
  - `resolve_plan(plan: Plan, picker: ClipPicker, cfg: Config, duration: float) -> Plan` — повторно застосовує обрізку до вікна й усунення накладок (у секундах), для вставок з порожніми `pieces` викликає `picker.pick`; вставки з заданими `pieces` не змінює, але їхні файли позначає використаними в picker (щоб нові вибори їх не дублювали).

- [ ] **Step 1: Тести**
  - `test_roundtrip_keeps_cyrillic_and_relative_paths`: файл містить `"нарізки/подорож/кліп.mp4"` буквально.
  - `test_resolve_fills_only_empty_pieces`.
  - `test_resolve_marks_manual_files_used`.
  - `test_resolve_reclips_manually_moved_insert`: вставка зі `start=0.2` → `1.5`.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: plan io`.

### Task 7: Рендер

**Files:**
- Create: `auto_broll/render.py`
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `Plan`, `MediaInfo`, `probe`.
- Produces: `render(plan: Plan, root: Path, out: Path, workdir: Path) -> None`

Підхід:
1. Для кожної вставки — нормалізований сегмент у `workdir/seg_NNN.mp4`: для кожного `Piece` — `-ss from -to to`, фільтр `setpts=PTS/speed,scale=W:H:force_original_aspect_ratio=increase,crop=W:H,fps=FPS,setsar=1,format=yuv420p`, `-an`; кілька Piece склеюються через `concat` filter в одному виклику. W/H/FPS — з основного відео.
2. Фінальний виклик: основне відео + усі сегменти як входи; ланцюжок `[0:v][1:v]overlay=enable='between(t,s,e)':eof_action=pass` з `setpts=PTS-STARTPTS+s/TB` для кожного сегмента; `-map 0:a? -c:a aac`; `-c:v libx264 -crf 18 -preset veryfast -pix_fmt yuv420p`; `-movflags +faststart`.
3. Порожній план → те саме перекодування без overlay.
4. Помилка ffmpeg → `RenderError` з останніми 20 рядками stderr.

- [ ] **Step 1: Тести** (через `make_video`):
  - `test_render_overlays_at_right_time`: основне 1080×1920 сіре 6 с, кліп червоний 1920×1080 у папці з кириличною назвою й пробілом у шляху; вставка 2.0–3.5 → у результаті тривалість ±0.1 с від 6, є аудіо, кадр на 2.7 с червоний (середній піксель R>200, G<60), кадр на 1.0 с сірий.
  - `test_render_square_main_video`: основне 1080×1080 → вихід 1080×1080.
  - `test_render_empty_plan`.
  - `test_render_slowed_and_concat_pieces`: вставка з двох Piece, одна зі `speed=0.8` → тривалість збігається.
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** PASS. **Step 5:** commit `feat: ffmpeg render`.

### Task 8: CLI, наскрізний тест, README і встановлення на ПК

**Files:**
- Create: `auto_broll/cli.py`, `auto_broll/__main__.py`, `README.md`, `requirements.txt`, `run.bat`
- Test: `tests/test_cli_e2e.py`

**Interfaces:**
- Consumes: усе вище.
- Produces: `main(argv: list[str] | None = None, client=None, engine=None) -> int`

Поведінка:
- `run [video] [--force] [--config PATH]` — без `video` обробляє всі файли `VIDEO_EXTS` у `root/"вхідні"`. Для кожного: вихідна папка `root/"готові"/<stem>/`; якщо `<stem>.mp4` існує і нема `--force` → пропуск. Кроки: probe → transcribe (кеш `transcript.json`) → plan_inserts → Plan(seed=random) → resolve → save → render. Помилка одного відео логуюється, решта обробляються; код виходу 1, якщо була хоч одна помилка.
- `render PLAN [--config PATH]` — load → resolve → save → render у ту ж папку.
- Конфіг за замовчуванням — `config.yaml` у поточній папці.
- Друкує короткий звіт: кількість вставок, частка нарізок у %, час.
- `run.bat`: `python -m auto_broll run %*` + `pause`.
- README українською: встановлення Python, ffmpeg (winget `Gyan.FFmpeg`), `pip install -r requirements.txt`, ключ API, створення папок, як правити plan.json, опційно CUDA.

- [ ] **Step 1: Тест** `test_e2e_run_then_rerender`: tmp root з кириличними папками (`нарізки/подорож`, `нарізки/загальне`), відео 12 с у `вхідні/`, фейковий engine (24 слова по 0.5 с), фейковий client з валідним планом. `main(["run", "--config", ...])` → 0; існують `готові/<stem>/<stem>.mp4`, `plan.json`, `transcript.json`; частка нарізок > 0. Змінити в plan.json folder першої вставки і очистити pieces → `main(["render", plan])` → 0, нові pieces з нової папки. Повторний `run` без `--force` → пропуск (client не викликано).
- [ ] **Step 2:** FAIL. **Step 3:** Реалізувати. **Step 4:** Повний `pytest -v` → усе PASS.
- [ ] **Step 5:** commit `feat: cli and e2e`.
- [ ] **Step 6: Встановлення на ПК.** Скопіювати `auto_broll/`, `README.md`, `requirements.txt`, `run.bat`, `config.example.yaml` у `Clode Video\`; створити порожні `вхідні\`, `готові\`, `нарізки\загальне\`. Перевірити через `device_list_dir`.
