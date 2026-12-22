"""plan.json: save / load / fill in missing clip choices."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from .clips import ClipPicker, Piece
from .config import Config
from .validate import PlanError, clamp_and_dedupe

log = logging.getLogger(__name__)
LENGTH_TOLERANCE = 0.05


@dataclass(frozen=True)
class PlannedInsert:
    start: float
    end: float
    folder: str
    reason: str
    pieces: list[Piece] = field(default_factory=list)


@dataclass(frozen=True)
class Plan:
    source: Path
    seed: int
    density: str
    inserts: list[PlannedInsert]


def _rel(p: Path, root: Path) -> str:
    try:
        return Path(p).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(p).resolve().as_posix()


def _abs(s: str, root: Path) -> Path:
    p = Path(s)
    return p if p.is_absolute() else Path(root) / p


def save_plan(plan: Plan, path: Path, root: Path) -> None:
    data = {
        "source": _rel(plan.source, root),
        "seed": plan.seed,
        "density": plan.density,
        "inserts": [
            {"start": i.start, "end": i.end, "folder": i.folder, "reason": i.reason,
             "pieces": [{"file": _rel(p.file, root), "from": p.from_, "to": p.to,
                         "speed": round(p.speed, 4)} for p in i.pieces]}
            for i in plan.inserts
        ],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_plan(path: Path, root: Path) -> Plan:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return Plan(
            source=_abs(data["source"], root),
            seed=int(data.get("seed", 0)),
            density=str(data.get("density", "")),
            inserts=[
                PlannedInsert(float(i["start"]), float(i["end"]), str(i.get("folder", "")),
                              str(i.get("reason", "")),
                              [Piece(_abs(p["file"], root), float(p["from"]), float(p["to"]),
                                     float(p.get("speed", 1.0)))
                               for p in i.get("pieces") or []])
                for i in data.get("inserts", [])
            ],
        )
    except (ValueError, KeyError, TypeError) as e:
        raise PlanError(f"Не вдалося прочитати {Path(path).name}: {e}") from e


def _pieces_ok(ins: PlannedInsert) -> bool:
    if not ins.pieces:
        return False
    if any(not p.file.is_file() or p.speed <= 0 or p.to <= p.from_ for p in ins.pieces):
        log.warning("Вставка %.2f–%.2f: файл не знайдено або відрізок некоректний — підберу новий",
                    ins.start, ins.end)
        return False
    total = sum(p.length for p in ins.pieces)
    return abs(total - (ins.end - ins.start)) <= LENGTH_TOLERANCE


def resolve_plan(plan: Plan, picker: ClipPicker, cfg: Config, duration: float) -> Plan:
    inserts = clamp_and_dedupe(plan.inserts, cfg, duration)
    keep = [_pieces_ok(i) for i in inserts]
    for ins, ok in zip(inserts, keep):
        if ok:
            for p in ins.pieces:
                picker.mark_used(p.file)
    out: list[PlannedInsert] = []
    for ins, ok in zip(inserts, keep):
        if ok:
            out.append(ins)
            continue
        if ins.folder not in picker.folders:
            raise PlanError(f"У plan.json вказано папку '{ins.folder}', якої нема в нарізках")
        out.append(replace(ins, pieces=picker.pick(ins.folder, round(ins.end - ins.start, 3))))
    return replace(plan, inserts=out)
