"""Command line: `python -m auto_broll run|render`."""
from __future__ import annotations

import argparse
import logging
import random
import sys
import tempfile
import time
from pathlib import Path

from .clips import ClipPicker
from .config import Config, ConfigError, load_config
from .library import LibraryError, VIDEO_EXTS, scan_library
from .media import MediaError, probe
from .plan_io import Plan, PlannedInsert, load_plan, resolve_plan, save_plan
from .planner import plan_inserts
from .render import RenderError, render
from .transcribe import transcribe
from .validate import PlanError

INPUT_DIR = "вхідні"
OUTPUT_DIR = "готові"
USER_ERRORS = (ConfigError, LibraryError, MediaError, PlanError, RenderError)


def _say(msg: str) -> None:
    print(msg, flush=True)


def _duration_of(p: Path) -> float | None:
    try:
        return probe(p).duration
    except MediaError:
        return None


def _make_client(cfg: Config):
    if not cfg.api_key:
        raise ConfigError("Не задано ключ Anthropic API: впиши anthropic_api_key у config.yaml "
                          "або задай змінну середовища ANTHROPIC_API_KEY.")
    import anthropic
    return anthropic.Anthropic(api_key=cfg.api_key)


def _report(plan: Plan, duration: float, started: float) -> None:
    covered = sum(i.end - i.start for i in plan.inserts)
    share = covered / duration * 100 if duration else 0
    _say(f"   вставок: {len(plan.inserts)}, нарізки {share:.0f}% часу, {time.time() - started:.0f} с")


def _render_plan(plan: Plan, cfg: Config, plan_path: Path, out_mp4: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="auto_broll_") as work:
        render(plan, cfg.root, out_mp4, Path(work))
    save_plan(plan, plan_path, cfg.root)


def _process(video: Path, cfg: Config, force: bool, state: dict, engine) -> None:
    out_dir = cfg.root / OUTPUT_DIR / video.stem
    out_mp4 = out_dir / f"{video.stem}.mp4"
    if out_mp4.exists() and not force:
        _say(f"⏭  {video.name}: вже готово (додай --force, щоб переробити)")
        return
    started = time.time()
    _say(f"▶  {video.name}")
    info = probe(video)
    folders = scan_library(cfg.root, cfg.fallback_folder)
    if info.has_audio:
        _say("   розшифровка…")
        words = transcribe(video, out_dir / "transcript.json", cfg.whisper_model, cfg.language, engine=engine)
    else:
        words = []
    if not words:
        _say("   ⚠ мови не знайдено — відео буде без вставок")
    _say("   план вставок (Claude)…")
    if state.get("client") is None and words:
        state["client"] = _make_client(cfg)
    inserts = plan_inserts(words, folders, cfg, info.duration, state.get("client"))
    seed = random.randrange(1_000_000_000)
    plan = Plan(video, seed, cfg.density_name,
                [PlannedInsert(i.start, i.end, i.folder, i.reason, []) for i in inserts])
    picker = ClipPicker(folders, cfg.fallback_folder, random.Random(seed), _duration_of)
    plan = resolve_plan(plan, picker, cfg, info.duration)
    _say("   рендер…")
    save_plan(plan, out_dir / "plan.json", cfg.root)
    _render_plan(plan, cfg, out_dir / "plan.json", out_mp4)
    _say(f"✅ {out_mp4}")
    _report(plan, info.duration, started)


def cmd_run(args, client, engine) -> int:
    cfg = load_config(Path(args.config))
    if args.video:
        videos = [Path(args.video)]
    else:
        in_dir = cfg.root / INPUT_DIR
        in_dir.mkdir(exist_ok=True)
        videos = sorted(p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
        if not videos:
            _say(f"У папці {in_dir} нема відео.")
            return 0
    if client is None and not cfg.api_key:
        _make_client(cfg)  # raises a clear ConfigError before any slow work
    state = {"client": client}
    failed = 0
    for v in videos:
        try:
            _process(v, cfg, args.force, state, engine)
        except USER_ERRORS as e:
            failed += 1
            _say(f"❌ {v.name}: {e}")
        except Exception as e:  # keep going with the other videos
            failed += 1
            logging.exception("Неочікувана помилка")
            _say(f"❌ {v.name}: неочікувана помилка: {e}")
    return 1 if failed else 0


def cmd_render(args) -> int:
    cfg = load_config(Path(args.config))
    plan_path = Path(args.plan)
    started = time.time()
    plan = load_plan(plan_path, cfg.root)
    info = probe(plan.source)
    folders = scan_library(cfg.root, cfg.fallback_folder)
    picker = ClipPicker(folders, cfg.fallback_folder, random.Random(plan.seed), _duration_of)
    plan = resolve_plan(plan, picker, cfg, info.duration)
    out_mp4 = plan_path.parent / f"{plan.source.stem}.mp4"
    _say(f"▶  перерендер {out_mp4.name}")
    _render_plan(plan, cfg, plan_path, out_mp4)
    _say(f"✅ {out_mp4}")
    _report(plan, info.duration, started)
    return 0


def main(argv: list[str] | None = None, client=None, engine=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    logging.basicConfig(level=logging.WARNING, format="   ⚠ %(message)s")
    ap = argparse.ArgumentParser(prog="auto_broll", description="Автоматичні нарізки поверх розмовного відео")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="обробити відео з папки вхідні/ (або одне відео)")
    r.add_argument("video", nargs="?")
    r.add_argument("--force", action="store_true", help="переробити, навіть якщо вже готово")
    r.add_argument("--config", default="config.yaml")
    rr = sub.add_parser("render", help="перерендерити за відредагованим plan.json")
    rr.add_argument("plan")
    rr.add_argument("--config", default="config.yaml")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "run":
            return cmd_run(args, client, engine)
        return cmd_render(args)
    except USER_ERRORS as e:
        _say(f"❌ {e}")
        return 1
    except KeyboardInterrupt:
        _say("Зупинено.")
        return 130
