"""Бот тревог для Телеграм-канала. Всё в одном файле."""
from __future__ import annotations



# ============ settings ============
"""Настройки бота. Хранятся в JSON-файле и меняются кнопками в Телеграме."""

import copy
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

LEVEL_KEYS = ("red", "yellow", "none")   # none = отбой


def _lvl(text: str, title_fmt: str = "b", body_fmt: str = "none", upper: bool = False) -> dict:
    return {"text": text, "title_fmt": title_fmt, "body_fmt": body_fmt, "upper": upper}


# Готовые дизайны. Первая строка текста = заголовок.
DESIGNS: dict[str, dict] = {
    "classic": {
        "name": "Класичний",
        "levels": {
            "red": _lvl("🔴 Червоний рівень тривоги\n🚀 Ракетна небезпека\n📍 {region}\n🕒 {time}\n\nНегайно прямуйте в укриття!"),
            "yellow": _lvl("🟡 Жовтий рівень тривоги\n🛸 Загроза ударних БпЛА\n📍 {region}\n🕒 {time}\n\nБудьте уважні та готові до укриття."),
            "none": _lvl("🟢 Відбій тривоги\n📍 {region}\n🕒 {time}"),
        },
    },
    "strict": {
        "name": "Строгий",
        "levels": {
            "red": _lvl("🔴 Повітряна тривога — червоний рівень\n{region}\nЧас: {time}\nРакетна небезпека. Негайно в укриття.", "b", "quote", True),
            "yellow": _lvl("🟡 Повітряна тривога — жовтий рівень\n{region}\nЧас: {time}\nЗагроза ударних БпЛА. Будьте готові до укриття.", "b", "quote", True),
            "none": _lvl("🟢 Відбій повітряної тривоги\n{region}\nЧас: {time}", "b", "quote", True),
        },
    },
    "bright": {
        "name": "Яскравий",
        "levels": {
            "red": _lvl("🚨🚨🚨 ТРИВОГА 🚨🚨🚨\n🔴 Червоний рівень\n🚀 Ракетна небезпека\n📍 {region}\n⏰ {time}\n\n⚠️ Негайно в укриття! ⚠️", "b", "i", True),
            "yellow": _lvl("⚠️⚠️⚠️ УВАГА ⚠️⚠️⚠️\n🟡 Жовтий рівень\n🛸 Загроза БпЛА\n📍 {region}\n⏰ {time}\n\nГотові до укриття!", "b", "i", True),
            "none": _lvl("✅✅✅ ВІДБІЙ ✅✅✅\n📍 {region}\n⏰ {time}\n\nБережіть себе 💙💛", "b", "i", True),
        },
    },
    "minimal": {
        "name": "Мінімалістичний",
        "levels": {
            "red": _lvl("🔴 {region}: червоний рівень, {time}"),
            "yellow": _lvl("🟡 {region}: жовтий рівень, {time}"),
            "none": _lvl("🟢 {region}: відбій, {time}"),
        },
    },
}


def default_levels() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, cfg in DESIGNS["classic"]["levels"].items():
        out[key] = {**copy.deepcopy(cfg), "photo": "", "enabled": True}
    return out


def default_map() -> dict:
    return {
        "button_on": True,
        "button_text": "🗺 Карта тривог",
        "button_url": "https://alerts.in.ua/",
        "image_url": "",
        "image_levels": {"red": True, "yellow": True, "none": False},
    }


MAP_SITES = {
    "alerts": ("alerts.in.ua", "https://alerts.in.ua/"),
    "ua": ("map.ukrainealarm.com", "https://map.ukrainealarm.com/"),
}


@dataclass
class Settings:
    channel: str = ""                       # @channel или -100123...
    region_query: str = "Ізмаїльський район"
    region_id: str = ""
    region_name: str = ""
    community_ids: list[str] = field(default_factory=list)
    poll_interval: int = 20                 # секунд
    alert_types: list[str] = field(default_factory=lambda: ["AIR"])
    levels: dict = field(default_factory=default_levels)
    last_level: str = "none"                # none | yellow | red
    map: dict = field(default_factory=default_map)
    managers: list[int] = field(default_factory=list)       # помощники (выдаёт владелец)
    manager_names: dict = field(default_factory=dict)       # id -> имя, для списка


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.s = Settings()
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        known = {f.name for f in fields(Settings)}
        for k, v in raw.items():
            if k not in known:
                continue
            if k == "levels" and isinstance(v, dict):
                for lk, lv in v.items():
                    if lk in self.s.levels and isinstance(lv, dict):
                        self.s.levels[lk].update(lv)
            elif k == "map" and isinstance(v, dict):
                self.s.map.update(v)
            else:
                setattr(self.s, k, v)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(self.s), f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


# ============ ukrainealarm ============
"""Клиент api.ukrainealarm.com (бесплатный ключ) + логика уровней."""

import re
from dataclasses import dataclass
from typing import Any, Iterable, Iterator

import aiohttp

SIREN_URL = "https://siren.pp.ua/api/v3"          # публичное зеркало, ключ не нужен
OFFICIAL_URL = "https://api.ukrainealarm.com/api/v3"  # официальный API, нужен ключ

RED, YELLOW, NONE = "red", "yellow", "none"


class AlarmClient:
    def __init__(self, session: aiohttp.ClientSession, api_key: str = ""):
        self._session = session
        self._base = OFFICIAL_URL if api_key else SIREN_URL
        self.source = "api.ukrainealarm.com (ключ)" if api_key else "siren.pp.ua (без ключа)"
        self._headers = {"User-Agent": "alertbot/1.0 (telegram channel notifications)"}
        if api_key:
            self._headers["Authorization"] = api_key

    async def _get(self, path: str) -> Any:
        async with self._session.get(
            f"{self._base}{path}",
            headers=self._headers,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status in (401, 403):
                raise RuntimeError(f"Источник данных отказал в доступе ({resp.status})")
            resp.raise_for_status()
            return await resp.json()

    async def regions(self) -> Any:
        root = await self._get("/regions")
        if any(n.get("regionType") == "District" for n in _walk(root)):
            return root
        # в корне только области — докачиваем районы каждой области (один раз)
        details = []
        for st in list(_walk(root)):
            if st.get("regionType") == "State":
                try:
                    details.append(await self._get(f"/regions/{st['regionId']}"))
                except Exception:  # noqa: BLE001
                    continue
        return {"root": root, "details": details}

    async def region_alerts(self, region_id: str) -> Any:
        return await self._get(f"/alerts/{region_id}")


# ---------- поиск района в дереве регионов ----------

@dataclass(frozen=True)
class Region:
    id: str
    name: str
    type: str
    community_ids: tuple[str, ...]


def _walk(node: Any) -> Iterator[dict]:
    if isinstance(node, dict):
        if "regionId" in node and "regionName" in node:
            yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _norm(s: str) -> str:
    s = s.lower()
    for ch in ("’", "ʼ", "`"):
        s = s.replace(ch, "'")
    for word in ("територіальна громада", "громада", "район", "область", "м."):
        s = s.replace(word, "")
    return " ".join(s.split())


_TYPE_PRIORITY = {"District": 0, "State": 1, "Community": 2}


def find_region(tree: Any, query: str) -> Region | None:
    q = _norm(query)
    if not q:
        return None
    nodes = list(_walk(tree))
    exact = [n for n in nodes if _norm(str(n["regionName"])) == q]
    cands = exact or [n for n in nodes if q in _norm(str(n["regionName"]))]
    if not cands:
        return None
    cands.sort(key=lambda n: _TYPE_PRIORITY.get(n.get("regionType"), 9))
    node = cands[0]
    children = [
        str(c["regionId"])
        for c in _walk(node.get("regionChildIds", []))
    ]
    return Region(
        id=str(node["regionId"]),
        name=str(node["regionName"]),
        type=str(node.get("regionType", "")),
        community_ids=tuple(children),
    )


# ---------- уровень тревоги ----------

@dataclass(frozen=True)
class Level:
    level: str                      # red | yellow | none
    types: tuple[str, ...] = ()
    last_update: str = ""
    reason: str = ""


def _items(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [i for i in payload if isinstance(i, dict)]
    return [payload] if isinstance(payload, dict) else []


def _levels(raw: Any) -> list[tuple[str, str]]:
    """activeAlertLevels -> [(red|yellow, причина)]"""
    out: list[tuple[str, str]] = []
    for it in raw or []:
        if isinstance(it, dict):
            lv = str(it.get("alertLevel") or it.get("level") or "").strip().lower()
            reason = str(it.get("reason") or "").strip()
        else:
            lv, reason = str(it).strip().lower(), ""
        if lv in (RED, YELLOW):
            out.append((lv, reason))
    return out


def compute_level(payload: Any, allowed_types: Iterable[str]) -> Level:
    """
    Уровень берётся из самого API (поле activeAlertLevels):
    🟡 жёлтый — менее опасный уровень (по официальной системе: угроза БпЛА),
    🔴 красный — более опасный (ракетная/баллистическая угроза).
    Если тревога активна, а уровень API не указал, считаем её красной (лучше перестраховаться).
    Если активны оба уровня, итог красный.
    """
    allowed = set(allowed_types)
    reds: list[tuple[dict, str]] = []
    yellows: list[tuple[dict, str]] = []
    for item in _items(payload):
        region_levels = _levels(item.get("activeAlertLevels"))
        for a in item.get("activeAlerts") or []:
            if a.get("type") not in allowed:
                continue
            lv = _levels(a.get("activeAlertLevels")) or (region_levels if a.get("type") == "AIR" else [])
            names = {l for l, _ in lv}
            if RED in names or not names:
                reds.append((a, "; ".join(dict.fromkeys(r for l, r in lv if l == RED and r))))
            else:
                yellows.append((a, "; ".join(dict.fromkeys(r for l, r in lv if r))))

    def pack(level: str, rows: list[tuple[dict, str]]) -> Level:
        alerts = [a for a, _ in rows]
        types = tuple(sorted({a["type"] for a in alerts}))
        upd = max((str(a.get("lastUpdate", "")) for a in alerts), default="")
        reason = "; ".join(dict.fromkeys(r for _, r in rows if r))
        return Level(level, types, upd, reason)

    if reds:
        return pack(RED, reds)
    if yellows:
        return pack(YELLOW, yellows)
    return Level(NONE)


# ============ messages ============
"""Оформление сообщений: простой текст + стиль (шрифт) -> HTML для Телеграма."""

import html
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


log = logging.getLogger(__name__)

TYPE_NAMES = {
    "AIR": "Повітряна тривога",
    "ARTILLERY": "Артилерійський обстріл",
    "URBAN_FIGHTS": "Вуличні бої",
    "CHEMICAL": "Хімічна загроза",
    "NUCLEAR": "Радіаційна загроза",
}
LEVEL_NAMES = {RED: "червоний", YELLOW: "жовтий", "none": "відбій"}
LEVEL_EMOJI = {RED: "🔴", YELLOW: "🟡", "none": "🟢"}
FMT_TAGS = {"b", "i", "u", "code"}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def build_context(region: str, level: str, types: tuple[str, ...], reason: str = "", now: datetime | None = None) -> dict:
    now = now or datetime.now(ZoneInfo("Europe/Kyiv"))
    return {
        "region": region,
        "type": ", ".join(TYPE_NAMES.get(t, t) for t in types) or TYPE_NAMES["AIR"],
        "level": LEVEL_NAMES.get(level, level),
        "reason": reason,
        "emoji": LEVEL_EMOJI.get(level, ""),
        "time": now.strftime("%H:%M"),
        "date": now.strftime("%d.%m.%Y"),
    }


def render_level(cfg: dict, ctx: dict) -> str:
    """cfg: {text, title_fmt, body_fmt, upper}. Возвращает HTML."""
    text = cfg.get("text", "").replace("\\n", "\n")
    try:
        text = text.format_map(_Safe(ctx))
    except (ValueError, AttributeError, IndexError, KeyError):
        pass
    first, _, rest = text.partition("\n")
    title = first.upper() if cfg.get("upper") else first
    title, rest = html.escape(title, quote=False), html.escape(rest, quote=False)

    tf = cfg.get("title_fmt", "b")
    if tf in FMT_TAGS and title.strip():
        title = f"<{tf}>{title}</{tf}>"
    bf = cfg.get("body_fmt", "none")
    if rest.strip():
        if bf == "i":
            rest = f"<i>{rest}</i>"
        elif bf == "quote":
            rest = f"<blockquote>{rest}</blockquote>"
    return title + ("\n" + rest if rest.strip() else "")


async def send_post(bot, chat_id, text: str, photo: str = "", button: tuple[str, str] | None = None) -> None:
    """
    Шлёт сообщение: фото (если есть) + текст + кнопка-ссылка (если есть).
    Если что-то не подошло (сломанная ссылка, фото, HTML) — отправляет более простой вариант.
    """
    markup = None
    if button:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=button[0], url=button[1])]])

    if photo:
        try:
            if len(text) <= 1000:
                for mk in ([markup, None] if markup else [None]):
                    try:
                        await bot.send_photo(chat_id, photo, caption=text, parse_mode="HTML", reply_markup=mk)
                        return
                    except TelegramBadRequest as e:
                        log.warning("Фото с подписью не ушло (%s)", e)
                        last_exc = e
                raise last_exc
            await bot.send_photo(chat_id, photo)
        except TelegramBadRequest as e:
            log.warning("Фото не отправилось (%s), шлю только текст", e)

    last = None
    for kwargs in (
        {"parse_mode": "HTML", "reply_markup": markup},
        {"parse_mode": "HTML"},
        {"parse_mode": None},
    ):
        try:
            await bot.send_message(chat_id, text, **kwargs)
            return
        except TelegramBadRequest as e:
            last = e
    raise last


# ============ watcher ============
"""Опрос API и отправка сообщений в канал при смене уровня."""

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable


log = logging.getLogger(__name__)

Fetch = Callable[[str], Awaitable[Any]]
Send = Callable[..., Awaitable[None]]  # (channel, html_text, photo, button)
LoadTree = Callable[[], Awaitable[Any]]


class Watcher:
    CLEAR_CONFIRMATIONS = 2   # столько раз подряд API должен сказать «чисто»

    def __init__(self, store: SettingsStore, fetch: Fetch, send: Send, load_tree: LoadTree):
        self.store = store
        self.fetch = fetch
        self.send = send
        self.load_tree = load_tree
        self._clear_streak = 0

    # ----- район -----
    async def resolve_region(self, query: str) -> Region | None:
        region = find_region(await self.load_tree(), query)
        if region is None:
            return None
        s = self.store.s
        s.region_query = query
        s.region_id = region.id
        s.region_name = region.name
        s.community_ids = list(region.community_ids)
        s.last_level = NONE
        self.store.save()
        return region

    async def ensure_region(self) -> None:
        if not self.store.s.region_id:
            if await self.resolve_region(self.store.s.region_query) is None:
                raise RuntimeError(f"Район «{self.store.s.region_query}» не найден в API")

    # ----- текущий уровень -----
    async def current(self) -> Level:
        s = self.store.s
        payload = await self.fetch(s.region_id)
        return compute_level(payload, s.alert_types)

    # ----- один цикл -----
    async def tick(self) -> str | None:
        """Возвращает отправленный тип сообщения (red/yellow/none) или None."""
        s = self.store.s
        if not s.region_id:
            await self.ensure_region()
        lvl = await self.current()
        prev = s.last_level

        if lvl.level == NONE and prev != NONE:
            self._clear_streak += 1
            if self._clear_streak < self.CLEAR_CONFIRMATIONS:
                return None
        else:
            self._clear_streak = 0

        if lvl.level == prev:
            return None

        enabled = bool(s.levels[lvl.level].get("enabled", True))
        if enabled and s.channel:
            await self.send(s.channel, self.format(lvl.level, lvl.types, lvl.reason), self.photo(lvl.level), self.button())
        elif enabled:
            log.warning("Канал не задан (/setchannel), сообщение пропущено")
            return None   # уровень не фиксируем, отправим как только появится канал

        s.last_level = lvl.level
        self.store.save()
        return lvl.level if enabled else None

    def format(self, level: str, types: tuple[str, ...], reason: str = "") -> str:
        s = self.store.s
        ctx = build_context(s.region_name or s.region_query, level, types, reason)
        return render_level(s.levels[level], ctx)

    def photo(self, level: str) -> str:
        """Картинка карты по ссылке (если включена для этого уровня) или своё фото уровня."""
        s = self.store.s
        m = s.map
        if m.get("image_url") and m.get("image_levels", {}).get(level):
            url = m["image_url"]
            return f"{url}{'&' if '?' in url else '?'}t={int(time.time())}"   # чтобы Телеграм не брал старую копию
        return s.levels[level].get("photo", "")

    def button(self) -> tuple[str, str] | None:
        m = self.store.s.map
        if m.get("button_on") and m.get("button_url"):
            return (m.get("button_text") or "🗺 Карта тривог", m["button_url"])
        return None

    async def run(self) -> None:
        backoff = 0
        while True:
            try:
                await self.tick()
                backoff = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Ошибка цикла опроса")
                backoff = min((backoff * 2) or 30, 300)
            await asyncio.sleep(max(self.store.s.poll_interval, 10) + backoff)


# ============ handlers ============
"""Панель управления ботом: всё делается кнопками.
Владельцы (ADMIN_IDS) могут всё и выдают доступ. Помощники могут настраивать, но не выдают доступ."""

import copy
import html

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder


router = Router()

LV_ICON = {"red": "🔴", "yellow": "🟡", "none": "🟢"}
LV_NAME = {"red": "Красный уровень", "yellow": "Жёлтый уровень", "none": "Отбой"}
TITLE_FMTS = [("b", "Жирный"), ("i", "Курсив"), ("u", "Подчёркнутый"), ("code", "Моно"), ("none", "Обычный")]
BODY_FMTS = [("none", "Обычный"), ("i", "Курсив"), ("quote", "Цитата")]
INTERVALS = [10, 20, 30, 60]
DEFAULT_REGION = "Ізмаїльський район"
PLACEHOLDERS = "{region} — район, {time} — время, {date} — дата, {level} — уровень, {type} — тип тревоги"

# запросы на доступ, ждущие решения владельца: id -> имя
PENDING: dict[int, str] = {}


class Form(StatesGroup):
    text = State()
    photo = State()
    channel = State()
    region = State()
    map_url = State()
    map_btn = State()
    map_img = State()
    access_add = State()


class Admin(BaseFilter):
    """Владелец или помощник."""

    async def __call__(self, event, admin_ids: set[int], store: SettingsStore) -> bool:
        u = getattr(event, "from_user", None)
        return bool(u and (u.id in admin_ids or u.id in store.s.managers))


class Owner(BaseFilter):
    """Только владелец (ADMIN_IDS)."""

    async def __call__(self, event, admin_ids: set[int]) -> bool:
        u = getattr(event, "from_user", None)
        return bool(u and u.id in admin_ids)


def esc(x) -> str:
    return html.escape(str(x), quote=False)


def name_of(options, key) -> str:
    return dict(options).get(key, key)


def user_label(user) -> str:
    name = " ".join(x for x in (user.first_name, user.last_name) if x) or "Без имени"
    return f"{name} (@{user.username})" if user.username else name


# ---------- показ экранов ----------

async def show(event, text: str, kb: InlineKeyboardMarkup | None = None, fresh: bool = False) -> None:
    """Правит текущий экран (если это нажатие кнопки) или шлёт новый."""
    msg = event.message if isinstance(event, CallbackQuery) else event
    if isinstance(event, CallbackQuery) and not fresh:
        try:
            await msg.edit_text(text, reply_markup=kb, parse_mode="HTML")
            return
        except TelegramBadRequest as e:
            if "not modified" in str(e):
                return
    await msg.answer(text, reply_markup=kb, parse_mode="HTML")


def sample_ctx(store: SettingsStore, level: str) -> dict:
    s = store.s
    return build_context(s.region_name or s.region_query, level, ("AIR",))


# ---------- главный экран ----------

def main_text(store: SettingsStore, owner: bool) -> str:
    s = store.s
    state = {RED: "🔴 красный", YELLOW: "🟡 жёлтый", NONE: "🟢 тревоги нет"}[s.last_level]
    channel = f"<code>{esc(s.channel)}</code>" if s.channel else "не задан ⚠️"
    note = "" if s.channel else "\n\n⚠️ Сначала укажите канал: кнопка «📢 Канал»."
    return (
        "🛡 <b>Панель бота</b>\n\n"
        f"📢 Канал: {channel}\n"
        f"📍 Район: {esc(s.region_name or s.region_query)}\n"
        f"Сейчас: {state}\n"
        f"Ваша роль: {'владелец' if owner else 'помощник'}\n\n"
        "Нажмите, что хотите изменить." + note
    )


def main_kb(owner: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔴 Красный уровень", callback_data="m:red")
    kb.button(text="🟡 Жёлтый уровень", callback_data="m:yellow")
    kb.button(text="🟢 Отбой", callback_data="m:none")
    kb.button(text="🎨 Готовые дизайны", callback_data="m:design")
    kb.button(text="🗺 Карта к сообщению", callback_data="m:map")
    kb.button(text="📢 Канал", callback_data="c:channel")
    kb.button(text="📍 Район", callback_data="c:region")
    kb.button(text="⚙️ Частота проверки", callback_data="m:settings")
    kb.button(text="🔎 Проверить сейчас", callback_data="c:check")
    rows = [1, 1, 1, 1, 1, 2, 2]
    if owner:
        kb.button(text="👥 Доступ (помощники)", callback_data="m:access")
        rows.append(1)
    kb.adjust(*rows)
    return kb.as_markup()


async def show_main(event, store: SettingsStore, owner: bool, fresh: bool = False, prefix: str = "") -> None:
    await show(event, prefix + main_text(store, owner), main_kb(owner), fresh=fresh)


# ---------- экран уровня ----------

def level_text(store: SettingsStore, lv: str) -> str:
    c = store.s.levels[lv]
    upper = ", ЗАГЛАВНЫМИ" if c.get("upper") else ""
    return (
        f"{LV_ICON[lv]} <b>{LV_NAME[lv]}</b>\n\n"
        "<b>Как будет выглядеть:</b>\n"
        f"{render_level(c, sample_ctx(store, lv))}\n\n"
        f"🖼 Фото: {'есть ✅' if c.get('photo') else 'нет'}\n"
        f"🔤 Заголовок: {name_of(TITLE_FMTS, c.get('title_fmt'))}{upper}\n"
        f"🔤 Остальной текст: {name_of(BODY_FMTS, c.get('body_fmt'))}\n"
        f"🔔 Отправка в канал: {'вкл ✅' if c.get('enabled', True) else 'выкл ⛔'}"
    )


def level_kb(store: SettingsStore, lv: str) -> InlineKeyboardMarkup:
    c = store.s.levels[lv]
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Заголовок", callback_data=f"l:{lv}:title")
    kb.button(text="✏️ Текст под ним", callback_data=f"l:{lv}:body")
    kb.button(text="✏️ Весь текст сразу", callback_data=f"l:{lv}:text")
    kb.button(text="🖼 Фото", callback_data=f"l:{lv}:photo")
    kb.button(text="🔤 Шрифт и стиль", callback_data=f"l:{lv}:fmt")
    kb.button(text="👁 Предпросмотр", callback_data=f"l:{lv}:prev")
    kb.button(text="📨 Тест в канал", callback_data=f"l:{lv}:test")
    kb.button(text=("🔔 Выключить отправку" if c.get("enabled", True) else "🔕 Включить отправку"), callback_data=f"l:{lv}:toggle")
    rows = [2, 1, 2, 2, 1]
    if c.get("photo"):
        kb.button(text="🗑 Убрать фото", callback_data=f"l:{lv}:delphoto")
        rows.append(1)
    kb.button(text="↩️ Вернуть стандартный текст", callback_data=f"l:{lv}:reset")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    rows += [1, 1]
    kb.adjust(*rows)
    return kb.as_markup()


async def show_level(event, store: SettingsStore, lv: str, fresh: bool = False) -> None:
    await show(event, level_text(store, lv), level_kb(store, lv), fresh=fresh)


# ---------- шрифт и стиль ----------

def fmt_text(store: SettingsStore, lv: str) -> str:
    c = store.s.levels[lv]
    return (
        f"🔤 <b>Шрифт и стиль — {LV_NAME[lv].lower()}</b>\n\n"
        f"{render_level(c, sample_ctx(store, lv))}\n\n"
        "Телеграм не позволяет менять сам шрифт, но можно выбрать начертание: жирный, курсив, подчёркнутый, моно (как печатная машинка) и цитату."
    )


def fmt_kb(store: SettingsStore, lv: str) -> InlineKeyboardMarkup:
    c = store.s.levels[lv]
    kb = InlineKeyboardBuilder()
    for key, label in TITLE_FMTS:
        kb.button(text=("✓ " if c.get("title_fmt") == key else "") + label, callback_data=f"f:{lv}:t:{key}")
    for key, label in BODY_FMTS:
        kb.button(text=("✓ " if c.get("body_fmt") == key else "") + label, callback_data=f"f:{lv}:b:{key}")
    kb.button(text=f"ЗАГЛАВНЫЕ в заголовке: {'вкл ✅' if c.get('upper') else 'выкл'}", callback_data=f"f:{lv}:u")
    kb.button(text="⬅️ Назад", callback_data=f"m:{lv}")
    kb.adjust(3, 2, 3, 1, 1)
    return kb.as_markup()


# ---------- дизайны ----------

def design_list_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, d in DESIGNS.items():
        kb.button(text=f"🎨 {d['name']}", callback_data=f"d:v:{key}")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    kb.adjust(1)
    return kb.as_markup()


def design_view_text(store: SettingsStore, key: str) -> str:
    d = DESIGNS[key]
    parts = [render_level(d["levels"][lv], sample_ctx(store, lv)) for lv in LEVEL_KEYS]
    return f"🎨 <b>{esc(d['name'])}</b>\n\n" + "\n\n— — —\n\n".join(parts) + "\n\nФото и включение/выключение не изменятся."


def design_view_kb(key: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Применить ко всем уровням", callback_data=f"d:a:{key}")
    kb.button(text="⬅️ Другие дизайны", callback_data="m:design")
    kb.adjust(1)
    return kb.as_markup()


# ---------- карта ----------

def map_text(store: SettingsStore) -> str:
    m = store.s.map
    levels = ", ".join(f"{LV_ICON[k]}" for k in LEVEL_KEYS if m["image_levels"].get(k)) or "нигде"
    return (
        "🗺 <b>Карта к сообщению</b>\n\n"
        f"🔗 Кнопка под сообщением: {'вкл ✅' if m['button_on'] else 'выкл'}\n"
        f"   Подпись: {esc(m['button_text'])}\n"
        f"   Ссылка: {esc(m['button_url'])}\n\n"
        f"🖼 Картинка карты по ссылке: {esc(m['image_url']) if m['image_url'] else 'не задана'}\n"
        f"   Прикрепляется: {levels}\n\n"
        "Кнопка открывает карту тривог по нажатию. Картинку можно добавить, если у вас есть прямая ссылка на изображение живой карты (она будет обновляться при каждой отправке). "
        "Вместо этого можно просто загрузить своё фото в настройках уровня."
    )


def map_kb(store: SettingsStore) -> InlineKeyboardMarkup:
    m = store.s.map
    kb = InlineKeyboardBuilder()
    kb.button(text=f"🔗 Кнопка под сообщением: {'вкл ✅' if m['button_on'] else 'выкл'}", callback_data="p:btn")
    kb.button(text=("✓ " if m["button_url"] == MAP_SITES["alerts"][1] else "") + "alerts.in.ua", callback_data="p:site:alerts")
    kb.button(text=("✓ " if m["button_url"] == MAP_SITES["ua"][1] else "") + "map.ukrainealarm.com", callback_data="p:site:ua")
    kb.button(text="✍️ Своя ссылка", callback_data="p:site:custom")
    kb.button(text="✏️ Подпись на кнопке", callback_data="p:btntext")
    kb.button(text="🖼 Картинка карты по ссылке", callback_data="p:img")
    rows = [1, 2, 1, 1, 1]
    if m["image_url"]:
        kb.button(text="🗑 Убрать картинку", callback_data="p:delimg")
        rows.append(1)
        for lv in LEVEL_KEYS:
            on = m["image_levels"].get(lv)
            kb.button(text=f"{LV_ICON[lv]} {'✅' if on else '⛔'}", callback_data=f"p:il:{lv}")
        rows.append(3)
    kb.button(text="⬅️ Назад", callback_data="m:main")
    rows.append(1)
    kb.adjust(*rows)
    return kb.as_markup()


# ---------- доступ ----------

def access_text(store: SettingsStore, admin_ids: set[int]) -> str:
    owners = ", ".join(f"<code>{i}</code>" for i in sorted(admin_ids)) or "—"
    mans = store.s.managers
    lines = [
        f"• {esc(store.s.manager_names.get(str(i), 'Помощник'))} — <code>{i}</code>" for i in mans
    ] or ["Пока никого нет."]
    return (
        "👥 <b>Доступ к боту</b>\n\n"
        f"Владельцы: {owners}\n\n"
        "<b>Помощники:</b>\n" + "\n".join(lines) + "\n\n"
        "Помощники могут менять тексты, фото, канал и район, но не могут выдавать доступ другим. "
        "Человек может сам нажать «Запросить доступ» в боте, и вам придёт кнопка «Дать доступ»."
    )


def access_kb(store: SettingsStore) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i in store.s.managers:
        kb.button(text=f"🗑 Убрать: {store.s.manager_names.get(str(i), i)}", callback_data=f"a:del:{i}")
    kb.button(text="➕ Добавить по ID", callback_data="a:add")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    kb.adjust(1)
    return kb.as_markup()


# ---------- прочее ----------

def cancel_kb(back: str = "m:main") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data=back)
    return kb.as_markup()


def settings_kb(store: SettingsStore) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for n in INTERVALS:
        kb.button(text=("✓ " if store.s.poll_interval == n else "") + f"{n} сек", callback_data=f"s:int:{n}")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    kb.adjust(4, 1)
    return kb.as_markup()


def region_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=f"📍 {DEFAULT_REGION}", callback_data="c:regdef")
    kb.button(text="✍️ Другой район (ввести название)", callback_data="c:regtype")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    kb.adjust(1)
    return kb.as_markup()


def is_owner(event, admin_ids: set[int]) -> bool:
    return event.from_user.id in admin_ids


# ================= команды =================

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    await state.clear()
    uid = message.from_user.id
    if uid in admin_ids or uid in store.s.managers:
        await show_main(message, store, uid in admin_ids, fresh=True)
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="🙋 Запросить доступ", callback_data="req:send")
    await message.answer(
        f"Привет! Ваш Telegram ID: {uid}\nЭтот бот управляется администратором. Если вам нужен доступ, нажмите кнопку ниже.",
        reply_markup=kb.as_markup(),
    )


@router.message(Command("menu"), Admin())
async def cmd_menu(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    await state.clear()
    await show_main(message, store, is_owner(message, admin_ids), fresh=True)


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


# ================= запрос доступа (для любого) =================

@router.callback_query(F.data == "req:send")
async def cb_request(cb: CallbackQuery, store: SettingsStore, admin_ids: set[int], bot):
    uid = cb.from_user.id
    if uid in admin_ids or uid in store.s.managers:
        await cb.answer("У вас уже есть доступ. Откройте /menu", show_alert=True)
        return
    if uid in PENDING:
        await cb.answer("Запрос уже отправлен. Дождитесь ответа владельца.", show_alert=True)
        return
    if not admin_ids:
        await cb.answer("Владелец бота не настроен.", show_alert=True)
        return
    PENDING[uid] = user_label(cb.from_user)
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Дать доступ", callback_data=f"a:ok:{uid}")
    kb.button(text="❌ Отказать", callback_data=f"a:no:{uid}")
    kb.adjust(2)
    sent = 0
    for owner in admin_ids:
        try:
            await bot.send_message(owner, f"🙋 <b>Запрос доступа к боту</b>\n\n{esc(PENDING[uid])}\nID: <code>{uid}</code>",
                                   parse_mode="HTML", reply_markup=kb.as_markup())
            sent += 1
        except Exception:  # noqa: BLE001
            continue
    await cb.answer("Запрос отправлен владельцу ✅" if sent else "Не удалось связаться с владельцем", show_alert=True)


# ================= доступ (только владелец) =================

@router.callback_query(F.data.startswith("a:"), Owner())
async def cb_access(cb: CallbackQuery, state: FSMContext, store: SettingsStore, admin_ids: set[int], bot):
    parts = cb.data.split(":")
    action = parts[1]
    s = store.s

    if action == "add":
        await state.set_state(Form.access_add)
        await show(cb, "➕ <b>Добавить помощника</b>\n\nОтправьте его Telegram ID (число). Человек может узнать его, написав этому боту /id.\n\nИли пусть нажмёт «Запросить доступ» в боте, тогда вам придёт кнопка.", cancel_kb("m:access"))
    elif action in ("ok", "no"):
        uid = int(parts[2])
        label = PENDING.pop(uid, None)
        if action == "ok":
            if uid not in s.managers and uid not in admin_ids:
                s.managers.append(uid)
            s.manager_names[str(uid)] = label or "Помощник"
            store.save()
            await show(cb, f"✅ Доступ выдан: {esc(label or uid)}")
            try:
                await bot.send_message(uid, "✅ Вам выдан доступ к боту. Откройте панель: /menu")
            except Exception:  # noqa: BLE001
                pass
        else:
            await show(cb, f"❌ Отказано: {esc(label or uid)}")
            try:
                await bot.send_message(uid, "К сожалению, в доступе отказано.")
            except Exception:  # noqa: BLE001
                pass
    elif action == "del":
        uid = int(parts[2])
        if uid in s.managers:
            s.managers.remove(uid)
        s.manager_names.pop(str(uid), None)
        store.save()
        await show(cb, access_text(store, admin_ids), access_kb(store))
        try:
            await bot.send_message(uid, "Ваш доступ к боту отключён.")
        except Exception:  # noqa: BLE001
            pass
    await cb.answer()


@router.message(Form.access_add, Owner())
async def got_manager(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    uid = None
    origin = getattr(message, "forward_origin", None)
    sender = getattr(origin, "sender_user", None) if origin is not None else None
    if sender is not None:
        uid, label = sender.id, user_label(sender)
    elif message.text and message.text.strip().lstrip("-").isdigit():
        uid, label = int(message.text.strip()), "Помощник"
    if uid is None:
        await message.answer("Нужно число (Telegram ID). Попробуйте ещё раз или нажмите «Отмена» выше.")
        return
    await state.clear()
    if uid not in store.s.managers and uid not in admin_ids:
        store.s.managers.append(uid)
    store.s.manager_names[str(uid)] = label
    store.save()
    await message.answer(f"✅ Доступ выдан: {label} ({uid})")
    await show(message, access_text(store, admin_ids), access_kb(store), fresh=True)


# ================= навигация =================

@router.callback_query(F.data.startswith("m:"), Admin())
async def cb_nav(cb: CallbackQuery, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    await state.clear()
    key = cb.data.split(":")[1]
    owner = is_owner(cb, admin_ids)
    if key == "main":
        await show_main(cb, store, owner)
    elif key in LEVEL_KEYS:
        await show_level(cb, store, key)
    elif key == "design":
        await show(cb, "🎨 <b>Готовые дизайны</b>\n\nВыберите, чтобы посмотреть. Ничего не изменится, пока не нажмёте «Применить».", design_list_kb())
    elif key == "map":
        await show(cb, map_text(store), map_kb(store))
    elif key == "settings":
        await show(cb, "⚙️ <b>Как часто проверять тревогу</b>\n\nЧем меньше число, тем быстрее сообщение, но больше запросов к сервису. Обычно хватает 20 секунд.", settings_kb(store))
    elif key == "access":
        if not owner:
            await cb.answer("Только для владельца", show_alert=True)
            return
        await show(cb, access_text(store, admin_ids), access_kb(store))
    await cb.answer()


# ================= уровень =================

@router.callback_query(F.data.startswith("l:"), Admin())
async def cb_level(cb: CallbackQuery, state: FSMContext, store: SettingsStore, watcher: Watcher, bot):
    _, lv, action = cb.data.split(":")[:3]
    if lv not in LEVEL_KEYS:
        await cb.answer()
        return
    c = store.s.levels[lv]
    first, _, rest = c["text"].partition("\n")

    if action in ("text", "title", "body"):
        await state.set_state(Form.text)
        await state.update_data(level=lv, mode=action)
        if action == "title":
            head = "Отправьте новый заголовок (первую строку). Нажмите на текст ниже, чтобы скопировать, поправьте и отправьте мне."
            cur = f"<code>{esc(first)}</code>"
        elif action == "body":
            head = "Отправьте новый текст, который идёт под заголовком. Нажмите на текст ниже, чтобы скопировать, поправьте и отправьте мне."
            cur = f"<pre>{esc(rest)}</pre>" if rest else "(пусто)"
        else:
            head = "Отправьте весь текст одним сообщением. Первая строка будет заголовком. Нажмите на текст ниже, чтобы скопировать, поправьте и отправьте мне."
            cur = f"<pre>{esc(c['text'])}</pre>"
        await show(cb, (
            f"✏️ <b>{LV_NAME[lv]}</b>\n\n{head}\n\n{cur}\n\n"
            "Подстановки, которые заменятся сами:\n" + esc(PLACEHOLDERS)
        ), cancel_kb(f"m:{lv}"))
    elif action == "photo":
        await state.set_state(Form.photo)
        await state.update_data(level=lv)
        await show(cb, f"🖼 <b>Фото — {LV_NAME[lv].lower()}</b>\n\nОтправьте мне картинку как фото (не как файл). Она пойдёт вместе с сообщением в канал.", cancel_kb(f"m:{lv}"))
    elif action == "delphoto":
        c["photo"] = ""
        store.save()
        await show_level(cb, store, lv)
    elif action == "reset":
        c.update(copy.deepcopy(DESIGNS["classic"]["levels"][lv]))
        store.save()
        await show_level(cb, store, lv)
    elif action == "toggle":
        c["enabled"] = not c.get("enabled", True)
        store.save()
        await show_level(cb, store, lv)
    elif action == "fmt":
        await show(cb, fmt_text(store, lv), fmt_kb(store, lv))
    elif action == "prev":
        await send_post(bot, cb.message.chat.id, watcher.format(lv, ("AIR",)), watcher.photo(lv), watcher.button())
        await show_level(cb, store, lv, fresh=True)
        await cb.answer("Предпросмотр выше ⬆️")
        return
    elif action == "test":
        if not store.s.channel:
            await cb.answer("Сначала укажите канал", show_alert=True)
            return
        text = watcher.format(lv, ("AIR",)) + "\n\n🧪 <i>Це тестове повідомлення</i>"
        try:
            await send_post(bot, store.s.channel, text, watcher.photo(lv), watcher.button())
        except Exception as e:  # noqa: BLE001
            await cb.answer(f"Не отправилось: {e}"[:190], show_alert=True)
            return
        await cb.answer("Тест отправлен в канал ✅", show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("f:"), Admin())
async def cb_format(cb: CallbackQuery, store: SettingsStore):
    parts = cb.data.split(":")
    lv, what = parts[1], parts[2]
    c = store.s.levels[lv]
    if what == "t":
        c["title_fmt"] = parts[3]
    elif what == "b":
        c["body_fmt"] = parts[3]
    elif what == "u":
        c["upper"] = not c.get("upper", False)
    store.save()
    await show(cb, fmt_text(store, lv), fmt_kb(store, lv))
    await cb.answer()


# ================= дизайны, настройки, карта =================

@router.callback_query(F.data.startswith("d:"), Admin())
async def cb_design(cb: CallbackQuery, store: SettingsStore, admin_ids: set[int]):
    _, action, key = cb.data.split(":")
    if key not in DESIGNS:
        await cb.answer()
        return
    if action == "v":
        await show(cb, design_view_text(store, key), design_view_kb(key))
    elif action == "a":
        for lv in LEVEL_KEYS:
            store.s.levels[lv].update(copy.deepcopy(DESIGNS[key]["levels"][lv]))
        store.save()
        await show_main(cb, store, is_owner(cb, admin_ids), prefix=f"✅ Дизайн «{esc(DESIGNS[key]['name'])}» применён.\n\n")
    await cb.answer()


@router.callback_query(F.data.startswith("s:int:"), Admin())
async def cb_interval(cb: CallbackQuery, store: SettingsStore):
    store.s.poll_interval = int(cb.data.split(":")[2])
    store.save()
    await show(cb, "⚙️ <b>Как часто проверять тревогу</b>\n\nСохранено ✅", settings_kb(store))
    await cb.answer()


@router.callback_query(F.data.startswith("p:"), Admin())
async def cb_map(cb: CallbackQuery, state: FSMContext, store: SettingsStore):
    parts = cb.data.split(":")
    action = parts[1]
    m = store.s.map
    if action == "btn":
        m["button_on"] = not m["button_on"]
    elif action == "site":
        which = parts[2]
        if which in MAP_SITES:
            m["button_url"] = MAP_SITES[which][1]
        else:
            await state.set_state(Form.map_url)
            await show(cb, "✍️ Отправьте ссылку на карту, начиная с https://", cancel_kb("m:map"))
            await cb.answer()
            return
    elif action == "btntext":
        await state.set_state(Form.map_btn)
        await show(cb, f"✏️ Отправьте новую подпись для кнопки (коротко).\nСейчас: <code>{esc(m['button_text'])}</code>", cancel_kb("m:map"))
        await cb.answer()
        return
    elif action == "img":
        await state.set_state(Form.map_img)
        await show(cb, "🖼 Отправьте прямую ссылку на картинку карты (https://… .png или .jpg). Она будет подгружаться заново при каждой отправке.", cancel_kb("m:map"))
        await cb.answer()
        return
    elif action == "delimg":
        m["image_url"] = ""
    elif action == "il":
        lv = parts[2]
        m["image_levels"][lv] = not m["image_levels"].get(lv)
    store.save()
    await show(cb, map_text(store), map_kb(store))
    await cb.answer()


# ================= канал, район, проверка =================

@router.callback_query(F.data.startswith("c:"), Admin())
async def cb_config(cb: CallbackQuery, state: FSMContext, store: SettingsStore, watcher: Watcher, admin_ids: set[int]):
    action = cb.data.split(":")[1]
    if action == "channel":
        await state.set_state(Form.channel)
        await show(cb, (
            "📢 <b>Канал</b>\n\n"
            "1. Добавьте этого бота в канал администратором (с правом публикации).\n"
            "2. Затем перешлите мне сюда любое сообщение из канала или напишите его имя, например @my_channel."
        ), cancel_kb())
    elif action == "region":
        s = store.s
        await show(cb, f"📍 <b>Район</b>\n\nСейчас: {esc(s.region_name or s.region_query)}", region_kb())
    elif action == "regdef":
        await apply_region(cb, store, watcher, DEFAULT_REGION, admin_ids)
        return
    elif action == "regtype":
        await state.set_state(Form.region)
        await show(cb, "📍 Напишите название района по-украински, как на сайте тревог. Например: Ізмаїльський район", cancel_kb())
    elif action == "check":
        try:
            await watcher.ensure_region()
            lvl = await watcher.current()
        except Exception as e:  # noqa: BLE001
            await cb.answer(f"Ошибка запроса: {e}"[:190], show_alert=True)
            return
        names = {RED: "🔴 красный", YELLOW: "🟡 жёлтый", NONE: "🟢 тревоги нет"}
        extra = f"\n{lvl.reason}" if lvl.reason else ""
        await cb.answer(f"Сейчас: {names[lvl.level]}{extra}"[:190], show_alert=True)
        return
    await cb.answer()


async def apply_region(event, store: SettingsStore, watcher: Watcher, query: str, admin_ids: set[int]) -> None:
    is_cb = isinstance(event, CallbackQuery)

    async def say(text: str) -> None:
        if is_cb:
            await event.answer(text[:190], show_alert=True)
        else:
            await event.answer(text)

    try:
        region = await watcher.resolve_region(query)
    except Exception as e:  # noqa: BLE001
        await say(f"Ошибка запроса: {e}")
        return
    if region is None:
        await say("Не нашёл такой район. Пишите по-украински, как на сайте тревог.")
        return
    await show_main(event, store, is_owner(event, admin_ids), fresh=not is_cb, prefix=f"✅ Район: {esc(region.name)}\n\n")
    if is_cb:
        await event.answer()


# ================= ввод от пользователя =================

@router.message(Form.text, F.text, Admin())
async def got_text(message: Message, state: FSMContext, store: SettingsStore):
    data = await state.get_data()
    lv, mode = data.get("level"), data.get("mode", "text")
    await state.clear()
    if lv not in LEVEL_KEYS:
        return
    c = store.s.levels[lv]
    first, _, rest = c["text"].partition("\n")
    new = message.text.strip()
    if mode == "title":
        c["text"] = new.replace("\n", " ") + ("\n" + rest if rest else "")
    elif mode == "body":
        c["text"] = first + ("\n" + new if new else "")
    else:
        c["text"] = new
    store.save()
    await show_level(message, store, lv, fresh=True)


@router.message(Form.photo, F.photo, Admin())
async def got_photo(message: Message, state: FSMContext, store: SettingsStore):
    lv = (await state.get_data()).get("level")
    await state.clear()
    if lv in LEVEL_KEYS:
        store.s.levels[lv]["photo"] = message.photo[-1].file_id
        store.save()
        await show_level(message, store, lv, fresh=True)


@router.message(Form.photo, Admin())
async def need_photo(message: Message):
    await message.answer("Нужно отправить именно фото (не файл). Попробуйте ещё раз или нажмите «Отмена» выше.")


def _valid_url(text: str | None) -> bool:
    return bool(text) and text.strip().startswith(("https://", "http://")) and " " not in text.strip()


@router.message(Form.map_url, Admin())
async def got_map_url(message: Message, state: FSMContext, store: SettingsStore):
    if not _valid_url(message.text):
        await message.answer("Нужна ссылка, начинающаяся с https://. Попробуйте ещё раз или нажмите «Отмена» выше.")
        return
    await state.clear()
    store.s.map["button_url"] = message.text.strip()
    store.save()
    await show(message, map_text(store), map_kb(store), fresh=True)


@router.message(Form.map_img, Admin())
async def got_map_img(message: Message, state: FSMContext, store: SettingsStore):
    if not _valid_url(message.text):
        await message.answer("Нужна ссылка, начинающаяся с https://. Попробуйте ещё раз или нажмите «Отмена» выше.")
        return
    await state.clear()
    store.s.map["image_url"] = message.text.strip()
    store.save()
    await show(message, map_text(store), map_kb(store), fresh=True)


@router.message(Form.map_btn, F.text, Admin())
async def got_map_btn(message: Message, state: FSMContext, store: SettingsStore):
    await state.clear()
    store.s.map["button_text"] = message.text.strip()[:60]
    store.save()
    await show(message, map_text(store), map_kb(store), fresh=True)


@router.message(Form.channel, Admin())
async def got_channel(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int], bot):
    ref = None
    origin = getattr(message, "forward_origin", None)
    if origin is not None and getattr(origin, "chat", None) is not None:
        ref = origin.chat.id
    elif message.text:
        ref = message.text.strip()
    if ref is None:
        await message.answer("Перешлите сообщение из канала или напишите его имя, например @my_channel.")
        return
    try:
        chat = await bot.get_chat(ref)
        member = await bot.get_chat_member(chat.id, bot.id)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не получилось получить доступ к каналу: {e}\nДобавьте бота в канал администратором и попробуйте ещё раз.")
        return
    if member.status not in ("administrator", "creator"):
        await message.answer("Бот в канале не администратор. Сделайте его админом с правом публикации и попробуйте ещё раз.")
        return
    store.s.channel = f"@{chat.username}" if chat.username else str(chat.id)
    store.save()
    await state.clear()
    await show_main(message, store, is_owner(message, admin_ids), fresh=True, prefix=f"✅ Канал сохранён: {esc(chat.title or store.s.channel)}\n\n")


@router.message(Form.region, F.text, Admin())
async def got_region(message: Message, state: FSMContext, store: SettingsStore, watcher: Watcher, admin_ids: set[int]):
    await state.clear()
    await apply_region(message, store, watcher, message.text.strip(), admin_ids)


# ================= запасные обработчики =================

@router.callback_query()
async def cb_denied(cb: CallbackQuery):
    await cb.answer("Нет доступа", show_alert=True)


@router.message(F.text.startswith("/"))
async def fallback(message: Message, store: SettingsStore, admin_ids: set[int]):
    uid = message.from_user.id
    if uid in admin_ids or uid in store.s.managers:
        await message.answer("Откройте панель управления: /menu")
    else:
        await message.answer("У вас пока нет доступа. Нажмите /start, чтобы запросить его у владельца.")


# ============ main ============

import asyncio
import logging
import os
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand
from dotenv import load_dotenv


log = logging.getLogger("alertbot")

COMMANDS = [("menu", "Открыть панель управления"), ("id", "Мой Telegram ID")]


async def amain() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    token = os.environ.get("BOT_TOKEN", "").strip()
    api_key = os.environ.get("UKRAINEALARM_API_KEY", "").strip()
    if not token:
        raise SystemExit("Заполните BOT_TOKEN")
    admin_ids = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x}
    if not admin_ids:
        log.warning("ADMIN_IDS пуст: владельца нет, панель никому не доступна. Напишите боту /id и впишите свой ID в ADMIN_IDS.")

    store = SettingsStore(Path(os.environ.get("DATA_DIR", "./data")) / "settings.json")
    bot = Bot(token)

    async with aiohttp.ClientSession() as session:
        client = AlarmClient(session, api_key)
        log.info("Источник данных: %s", client.source)

        async def send(channel: str, text: str, photo: str = "", button=None) -> None:
            await send_post(bot, channel, text, photo, button)

        watcher = Watcher(store, client.region_alerts, send, client.regions)

        dp = Dispatcher()
        dp.include_router(router)
        dp["store"] = store
        dp["watcher"] = watcher
        dp["admin_ids"] = admin_ids

        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in COMMANDS])
        task = asyncio.create_task(watcher.run())
        try:
            await dp.start_polling(bot)
        finally:
            task.cancel()
            await bot.session.close()


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()
