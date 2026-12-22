"""Asking Claude for an insert plan over the whole transcript (one call, one retry)."""
from __future__ import annotations

import logging
from typing import Any

from .config import Config
from .library import Folder
from .transcribe import Word
from .validate import Insert, PlanError, RawInsert, fix_plan, window

log = logging.getLogger(__name__)

TOOL_NAME = "submit_plan"

SYSTEM = (
    "Ти — монтажер коротких вертикальних відео (TikTok, Reels, Shorts). "
    "Твоє завдання — розставити B-roll нарізки поверх розмовного відео так, щоб картинка "
    "підсилювала сенс сказаного і тримала динаміку."
)


def _tool(folders: dict[str, Folder]) -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": "Передати фінальний план вставок нарізок.",
        "input_schema": {
            "type": "object",
            "properties": {
                "inserts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "start_word": {"type": "integer", "description": "індекс першого слова вставки"},
                            "end_word": {"type": "integer", "description": "індекс останнього слова вставки (включно)"},
                            "folder": {"type": "string", "enum": sorted(folders)},
                            "reason": {"type": "string", "description": "коротко, чому ця папка"},
                        },
                        "required": ["start_word", "end_word", "folder", "reason"],
                    },
                }
            },
            "required": ["inserts"],
        },
    }


def build_prompt(words: list[Word], folders: dict[str, Folder], cfg: Config, duration: float) -> str:
    d = cfg.density
    lo, hi = window(cfg, duration)
    folder_lines = "\n".join(
        f"- {name}: {f.description}" if f.description else f"- {name}"
        for name, f in sorted(folders.items())
    )
    word_lines = "\n".join(f"[{w.index}] {w.text} ({w.start:.2f}–{w.end:.2f})" for w in words)
    return f"""Тривалість відео: {duration:.2f} с.

ПАПКИ З НАРІЗКАМИ (назва: опис):
{folder_lines}

ТЕКСТ (індекс, слово, час у секундах):
{word_lines}

ПРАВИЛА:
1. Нарізки мають покривати {d.share_min * 100:.0f}–{d.share_max * 100:.0f}% тривалості відео.
2. Довжина однієї вставки: {d.len_min}–{d.len_max} с (абсолютний максимум {d.len_cap} с).
3. Вставки тільки в проміжку {lo:.2f}–{hi:.2f} с: на початку голова тримає хук, у кінці — CTA.
4. Вставка починається і закінчується на межах слів: вказуй індекси першого і останнього слова.
5. Обирай за СЕНСОМ фрази, а не за збігом слова. Враховуй іронію, заперечення і контекст
   («я ніколи не був у подорожі» — це не про літаки).
6. Не став дві вставки з однієї папки одна за одною.
7. Щоб вийти на потрібну частку, нейтральні фрази без явної теми накривай папкою «{cfg.fallback_folder}»
   або найближчою за настроєм.
8. Вставки не перетинаються між собою.

Поверни план через інструмент {TOOL_NAME}."""


def _tool_use(resp) -> Any | None:
    for block in getattr(resp, "content", []) or []:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == TOOL_NAME:
            return block
    return None


def _parse(block, words, folders, cfg, duration) -> list[Insert]:
    if block is None:
        raise PlanError(f"Відповідь не містить виклику інструмента {TOOL_NAME}")
    try:
        raw = [RawInsert(int(i["start_word"]), int(i["end_word"]), str(i["folder"]), str(i.get("reason", "")))
               for i in block.input["inserts"]]
    except (KeyError, TypeError, ValueError) as e:
        raise PlanError(f"Невірна структура плану: {e}") from e
    return fix_plan(raw, words, folders, cfg, duration)


def _api_hint(err: Exception) -> str:
    status = getattr(err, "status_code", None)
    if status == 401:
        return "невірний ключ API — перевір anthropic_api_key у config.yaml"
    if status == 400 and "credit" in str(err).lower():
        return "на рахунку Anthropic закінчились кредити — поповни баланс у console.anthropic.com"
    if status == 404 or (status == 400 and "model" in str(err).lower()):
        return "невідома модель — перевір рядок model у config.yaml"
    if status in (429, 529) or (status or 0) >= 500:
        return "сервери Claude перевантажені — спробуй ще раз за кілька хвилин"
    if status is None:
        return "нема з'єднання з API Claude — перевір інтернет"
    return "помилка API Claude — перевір ключ і баланс у config.yaml / console.anthropic.com"


def _create(client, **kw):
    try:
        import anthropic
        api_error: type[BaseException] = anthropic.APIError
    except ImportError:  # pragma: no cover
        api_error = ()  # type: ignore[assignment]
    try:
        return client.messages.create(**kw)
    except api_error as e:  # type: ignore[misc]
        raise PlanError(f"{_api_hint(e)} ({type(e).__name__}: {str(e)[:150]})") from e


def plan_inserts(words: list[Word], folders: dict[str, Folder], cfg: Config,
                 duration: float, client) -> list[Insert]:
    if not words:
        return []
    lo, hi = window(cfg, duration)
    if hi - lo <= 0:
        return []
    messages: list[dict[str, Any]] = [{"role": "user", "content": build_prompt(words, folders, cfg, duration)}]
    kwargs = dict(model=cfg.model, max_tokens=8000, system=SYSTEM, tools=[_tool(folders)],
                  tool_choice={"type": "tool", "name": TOOL_NAME})
    resp = _create(client, messages=messages, **kwargs)
    block = _tool_use(resp)
    try:
        return _parse(block, words, folders, cfg, duration)
    except PlanError as err:
        log.warning("План від Claude з помилкою, перепитую: %s", err)
        if block is not None:
            messages.append({"role": "assistant", "content": [
                {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}]})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                 "content": f"Помилка в плані: {err}. Виправ і надішли план ще раз."}]})
        else:
            messages.append({"role": "assistant", "content": "(без плану)"})
            messages.append({"role": "user", "content": f"Помилка: {err}. Надішли план через {TOOL_NAME}."})
    resp = _create(client, messages=messages, **kwargs)
    return _parse(_tool_use(resp), words, folders, cfg, duration)
