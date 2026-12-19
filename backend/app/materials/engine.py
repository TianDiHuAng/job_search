"""Material generation engine: deterministic always, optional LLM with fallback.

``build_material`` is the single entry point used by the materials service. It:

* **always** computes the deterministic output via
  :mod:`app.materials.builders`;
* when ``use_llm`` is set and the user's LLM config is usable, asks the LLM for a
  tailored resume / greeting / cover note and uses it with ``engine="llm"`` and
  the model recorded;
* when ``use_llm`` is set but **no usable config** exists, skips the LLM
  entirely and returns the deterministic output (``engine="rules"``) with **no**
  warning;
* when a usable config is **attempted but fails** (timeout, upstream error,
  malformed/invalid output, malformed base_url), returns the deterministic output
  (``engine="rules"``) with one bounded warning in ``content`` — never raising
  and never writing partial state.

The return value is a plain ``dict`` of :class:`app.models.Material` column
values (``content``/``text``/``engine``/``model``); the repository layer supplies
the ids and performs the upsert.
"""

from __future__ import annotations

import asyncio
from typing import Any, TypedDict

from app.materials import builders
from app.materials.llm import (
    MAX_JD_CHARS,  # noqa: F401  (re-exported for engine callers/tests)
    LLMConfig,
    LLMMaterialError,
    llm_tailored_resume,
    llm_text,
)

# Any LLM call is bounded so a slow/hanging endpoint cannot block generation.
LLM_TIMEOUT_SECONDS = 45.0
# Warning kept short; inserted into ``content`` only on an attempted-and-failed LLM.
_FALLBACK_WARNING = "LLM 生成不可用，已回退至规则生成"
_MAX_WARNING_CHARS = 300

_ALLOWED_KINDS = frozenset({"tailored_resume", "greeting", "cover_letter"})


class MaterialEngineEventLoopError(RuntimeError):
    """Raised when ``build_material`` is asked to do LLM work inside a live loop.

    ``build_material`` is a synchronous function that drives the async
    ``llm_*`` helpers through ``asyncio.run``. That is illegal while an event
    loop is already running (e.g. an ``async def`` route); rather than silently
    disabling the LLM we surface a clear, fixed error. Callers that need the LLM
    from an async context must run ``build_material`` in a worker thread (the
    sync router does exactly this).
    """

    def __init__(self) -> None:
        super().__init__(
            "素材引擎不能在事件循环内同步调用 LLM 生成，请在线程池中运行 build_material"
        )


class MaterialData(TypedDict):
    """Plain column values for one :class:`app.models.Material` row (sans ids)."""

    kind: str
    content: dict[str, Any]
    text: str
    engine: str
    model: str | None


def _clip(text: str, limit: int = _MAX_WARNING_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _coerce_llm_config(llm_config: Any) -> LLMConfig | None:
    """Return a usable :class:`LLMConfig`, or ``None`` when insufficiently configured."""
    if llm_config is None:
        return None
    if isinstance(llm_config, LLMConfig):
        config = llm_config
    else:

        def read(name: str, index: int) -> str:
            if isinstance(llm_config, dict):
                value = llm_config.get(name, "")
            elif isinstance(llm_config, (tuple, list)):
                value = llm_config[index] if len(llm_config) > index else ""
            else:
                value = getattr(llm_config, name, "")
            return value.strip() if isinstance(value, str) else ""

        config = LLMConfig(
            base_url=read("base_url", 0),
            api_key=read("api_key", 1),
            model=read("model", 2),
        )
    if not config.usable:
        return None
    return LLMConfig(
        base_url=config.base_url.strip(),
        api_key=config.api_key,
        model=config.model.strip(),
    )


def _deterministic(
    kind: str, base_data: dict[str, Any], job: Any, match: Any
) -> MaterialData:
    if kind == "tailored_resume":
        content = builders.build_tailored_resume(base_data, job, match)
        return MaterialData(
            kind=kind, content=content, text="", engine="rules", model=None
        )
    if kind == "greeting":
        text = builders.build_greeting(base_data, job, match)
        return MaterialData(
            kind=kind, content={"text": text}, text=text, engine="rules", model=None
        )
    # cover_letter
    text = builders.build_cover_letter(base_data, job, match)
    return MaterialData(
        kind=kind, content={"text": text}, text=text, engine="rules", model=None
    )


def _with_warning(result: MaterialData, warning: str) -> MaterialData:
    """Attach one bounded warning to ``content`` without touching the facts."""
    content = dict(result["content"])
    content["warning"] = _clip(f"{_FALLBACK_WARNING}：{warning}")
    return MaterialData(
        kind=result["kind"],
        content=content,
        text=result["text"],
        engine="rules",
        model=None,
    )


def build_material(
    kind: str,
    base_resume: Any,
    job: Any,
    match: Any = None,
    *,
    use_llm: bool = False,
    llm_config: Any = None,
) -> MaterialData:
    """Build one material as a dict of ``Material`` column values.

    Deterministic and side-effect free. The LLM is only consulted when
    ``use_llm`` is true *and* the config is usable; any failure degrades to the
    deterministic output instead of raising.
    """
    if kind not in _ALLOWED_KINDS:
        raise ValueError("unsupported material kind")

    base_data = base_resume if isinstance(base_resume, dict) else {}
    deterministic = _deterministic(kind, base_data, job, match)

    if not use_llm:
        return deterministic

    config = _coerce_llm_config(llm_config)
    if config is None:
        return deterministic

    # ``build_material`` is sync but the LLM helpers are async; ``asyncio.run``
    # would raise an opaque RuntimeError inside a live loop. Fail loudly with a
    # fixed, documented error instead of silently skipping the LLM.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise MaterialEngineEventLoopError()

    try:
        if kind == "tailored_resume":
            content = asyncio.run(
                llm_tailored_resume(
                    base_data, job, match, config, timeout=LLM_TIMEOUT_SECONDS
                )
            )
            return MaterialData(
                kind=kind,
                content=content,
                text="",
                engine="llm",
                model=config.model,
            )

        text = asyncio.run(
            llm_text(
                kind, base_data, job, match, config, timeout=LLM_TIMEOUT_SECONDS
            )
        )
        return MaterialData(
            kind=kind,
            content={"text": text},
            text=text,
            engine="llm",
            model=config.model,
        )
    except LLMMaterialError as exc:
        return _with_warning(deterministic, str(exc))
    except Exception:  # noqa: BLE001 - any unexpected failure must degrade, never 500
        # Defensive net: a non-typed error (e.g. a bug in an LLM helper or a
        # monkeypatched/upstream surprise) still falls back to the deterministic
        # output with a fixed bounded warning. We deliberately do not surface the
        # raw exception text, which could contain untrusted input.
        return _with_warning(deterministic, "内容生成失败")
