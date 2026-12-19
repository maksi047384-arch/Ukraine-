"""Бот тревог для Телеграм-канала. Всё в одном файле."""
from __future__ import annotations



# ============ settings ============
"""Настройки бота. Хранятся в JSON-файле и меняются командами из Телеграма."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

ALL_TYPES = ["AIR", "ARTILLERY", "URBAN_FIGHTS", "CHEMICAL", "NUCLEAR"]

DEFAULT_TPL_RED = (
    "🔴 <b>Червоний рівень тривоги</b>\n"
    "🚀 Ракетна небезпека\n"
    "📍 {region}\n"
    "🕒 {time}\n\n"
    "Негайно прямуйте в укриття!"
)
DEFAULT_TPL_YELLOW = (
    "🟡 <b>Жовтий рівень тривоги</b>\n"
    "🛸 Загроза ударних БпЛА\n"
    "📍 {region}\n"
    "🕒 {time}\n\n"
    "Будьте уважні та готові до укриття."
)
DEFAULT_TPL_CLEAR = (
    "🟢 <b>Відбій тривоги</b>\n"
    "📍 {region}\n"
    "🕒 {time}"
)


@dataclass
class Settings:
    channel: str = ""                       # @channel или -100123...
    region_query: str = "Ізмаїльський район"
    region_id: str = ""
    region_name: str = ""
    community_ids: list[str] = field(default_factory=list)
    poll_interval: int = 20                 # секунд
    notify_red: bool = True
    notify_yellow: bool = True
    notify_clear: bool = True
    alert_types: list[str] = field(default_factory=lambda: ["AIR"])
    tpl_red: str = DEFAULT_TPL_RED
    tpl_yellow: str = DEFAULT_TPL_YELLOW
    tpl_clear: str = DEFAULT_TPL_CLEAR
    last_level: str = "none"                # none | yellow | red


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
            if k in known:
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
"""Оформление сообщений по шаблонам, которые настраиваются командами."""

import html
from datetime import datetime
from zoneinfo import ZoneInfo


TYPE_NAMES = {
    "AIR": "Повітряна тривога",
    "ARTILLERY": "Артилерійський обстріл",
    "URBAN_FIGHTS": "Вуличні бої",
    "CHEMICAL": "Хімічна загроза",
    "NUCLEAR": "Радіаційна загроза",
}
LEVEL_NAMES = {RED: "червоний", YELLOW: "жовтий", "none": "відбій"}
LEVEL_EMOJI = {RED: "🔴", YELLOW: "🟡", "none": "🟢"}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def build_context(region: str, level: str, types: tuple[str, ...], reason: str = "", now: datetime | None = None) -> dict:
    now = now or datetime.now(ZoneInfo("Europe/Kyiv"))
    type_text = ", ".join(TYPE_NAMES.get(t, t) for t in types) or TYPE_NAMES["AIR"]
    return {
        "region": html.escape(region),
        "type": html.escape(type_text),
        "level": LEVEL_NAMES.get(level, level),
        "reason": html.escape(reason),
        "emoji": LEVEL_EMOJI.get(level, ""),
        "time": now.strftime("%H:%M"),
        "date": now.strftime("%d.%m.%Y"),
    }


def render(template: str, ctx: dict) -> str:
    text = template.replace("\\n", "\n")
    try:
        return text.format_map(_Safe(ctx))
    except (ValueError, AttributeError, IndexError, KeyError):
        return text


# ============ watcher ============
"""Опрос API и отправка сообщений в канал при смене уровня."""

import asyncio
import logging
from typing import Any, Awaitable, Callable


log = logging.getLogger(__name__)

Fetch = Callable[[str], Awaitable[Any]]
Send = Callable[[str, str], Awaitable[None]]       # (channel, html_text)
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

        enabled = {RED: s.notify_red, YELLOW: s.notify_yellow, NONE: s.notify_clear}[lvl.level]
        if enabled and s.channel:
            await self.send(s.channel, self.format(lvl.level, lvl.types, lvl.reason))
        elif enabled:
            log.warning("Канал не задан (/setchannel), сообщение пропущено")
            return None   # уровень не фиксируем, отправим как только появится канал

        s.last_level = lvl.level
        self.store.save()
        return lvl.level if enabled else None

    def format(self, level: str, types: tuple[str, ...], reason: str = "") -> str:
        s = self.store.s
        tpl = {RED: s.tpl_red, YELLOW: s.tpl_yellow, NONE: s.tpl_clear}[level]
        return render(tpl, build_context(s.region_name or s.region_query, level, types, reason))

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
"""Команды управления ботом (только для администраторов)."""

import html

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import Message


router = Router()

HELP = """<b>Команды (только админам)</b>

/status — текущие настройки и уровень
/check — проверить тревогу прямо сейчас
/setchannel @канал или -100… — куда слать
/setregion Ізмаїльський район — какой район
/setred текст — шаблон 🔴 красного уровня
/setyellow текст — шаблон 🟡 жёлтого уровня
/setclear текст — шаблон 🟢 отбоя
/preview red|yellow|clear — посмотреть сообщение
/test — отправить тест в канал
/toggle red|yellow|clear — вкл/выкл тип уведомлений
/types AIR,ARTILLERY — какие типы тревог слать
/setinterval 20 — как часто опрашивать (сек, от 10)
/resettemplates — вернуть шаблоны по умолчанию

<b>Подстановки в шаблонах:</b>
{region} {type} {level} {emoji} {time} {date} {reason}
({reason} — пояснение от сервиса, если есть)
Можно использовать HTML: &lt;b&gt;жирный&lt;/b&gt;, &lt;i&gt;курсив&lt;/i&gt;.
Новая строка: просто перенос строки в сообщении."""

SAMPLE = {"red": (RED, ("AIR",)), "yellow": (YELLOW, ("AIR",)), "clear": (NONE, ())}


class Admin(BaseFilter):
    async def __call__(self, message: Message, admin_ids: set[int]) -> bool:
        return bool(message.from_user and message.from_user.id in admin_ids)


async def reply_html(message: Message, text: str) -> None:
    try:
        await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)
    except TelegramBadRequest:
        await message.answer(text, parse_mode=None)


def _on_off(v: bool) -> str:
    return "вкл ✅" if v else "выкл ⛔"


# ---------- для всех ----------

@router.message(Command("start"))
async def cmd_start(message: Message, admin_ids: set[int]):
    uid = message.from_user.id
    note = "Вы администратор. /help — список команд." if uid in admin_ids else "Этот бот управляется администратором."
    await message.answer(f"Привет! Ваш Telegram ID: {uid}\n{note}")


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


# ---------- админы ----------

@router.message(Command("help"), Admin())
async def cmd_help(message: Message):
    await reply_html(message, HELP)


@router.message(Command("status"), Admin())
async def cmd_status(message: Message, store: SettingsStore):
    s = store.s
    lvl = {RED: "🔴 красный", YELLOW: "🟡 жёлтый", NONE: "🟢 тревоги нет"}[s.last_level]
    text = (
        "<b>Состояние</b>\n"
        f"Уровень сейчас: {lvl}\n"
        f"Канал: <code>{html.escape(s.channel or 'не задан')}</code>\n"
        f"Район: {html.escape(s.region_name or s.region_query)} (id {s.region_id or '—'})\n"
        f"Опрос: каждые {s.poll_interval} с\n"
        f"🔴 красный: {_on_off(s.notify_red)}\n"
        f"🟡 жёлтый: {_on_off(s.notify_yellow)}\n"
        f"🟢 отбой: {_on_off(s.notify_clear)}\n"
        f"Типы: {', '.join(s.alert_types)}"
    )
    await reply_html(message, text)


@router.message(Command("check"), Admin())
async def cmd_check(message: Message, watcher: Watcher):
    try:
        await watcher.ensure_region()
        lvl = await watcher.current()
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Ошибка запроса к API: {e}")
        return
    names = {RED: "🔴 красный", YELLOW: "🟡 жёлтый", NONE: "🟢 тревоги нет"}
    extra = f" ({', '.join(lvl.types)}{': ' + lvl.reason if lvl.reason else ''})" if lvl.types else ""
    await message.answer(f"Сейчас по API: {names[lvl.level]}{extra}")


@router.message(Command("setchannel"), Admin())
async def cmd_setchannel(message: Message, command: CommandObject, store: SettingsStore, bot):
    arg = (command.args or "").strip()
    if not arg:
        await message.answer("Пример: /setchannel @my_channel или /setchannel -1001234567890")
        return
    try:
        chat = await bot.get_chat(arg)
        member = await bot.get_chat_member(chat.id, bot.id)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не получилось получить доступ к каналу: {e}\nДобавьте бота в канал администратором.")
        return
    if member.status not in ("administrator", "creator"):
        await message.answer("Бот в канале не администратор. Сделайте его админом с правом публикации.")
        return
    store.s.channel = arg
    store.save()
    await message.answer(f"Канал сохранён: {chat.title or arg} ✅")


@router.message(Command("setregion"), Admin())
async def cmd_setregion(message: Message, command: CommandObject, watcher: Watcher):
    arg = (command.args or "").strip()
    if not arg:
        await message.answer("Пример: /setregion Ізмаїльський район")
        return
    try:
        region = await watcher.resolve_region(arg)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Ошибка запроса к API: {e}")
        return
    if region is None:
        await message.answer("Не нашёл такой район. Название должно быть как в Ukraine Alarm, по-украински.")
        return
    await message.answer(
        f"Район: {region.name} (id {region.id}, громад: {len(region.community_ids)}) ✅"
    )


def _template_setter(attr: str, label: str):
    async def handler(message: Message, command: CommandObject, store: SettingsStore):
        text = (command.args or "").strip()
        if not text:
            await message.answer(f"Напишите текст после команды, можно в несколько строк.\nПодстановки: {{region}} {{type}} {{level}} {{emoji}} {{time}} {{date}}")
            return
        setattr(store.s, attr, text)
        store.save()
        await message.answer(f"Шаблон «{label}» сохранён ✅ Посмотреть: /preview")
    return handler


router.message.register(_template_setter("tpl_red", "красный"), Command("setred"), Admin())
router.message.register(_template_setter("tpl_yellow", "жёлтый"), Command("setyellow"), Admin())
router.message.register(_template_setter("tpl_clear", "отбой"), Command("setclear"), Admin())


@router.message(Command("resettemplates"), Admin())
async def cmd_reset(message: Message, store: SettingsStore):
    store.s.tpl_red, store.s.tpl_yellow, store.s.tpl_clear = DEFAULT_TPL_RED, DEFAULT_TPL_YELLOW, DEFAULT_TPL_CLEAR
    store.save()
    await message.answer("Шаблоны сброшены ✅")


@router.message(Command("preview"), Admin())
async def cmd_preview(message: Message, command: CommandObject, watcher: Watcher):
    which = (command.args or "red").strip().lower()
    if which not in SAMPLE:
        await message.answer("Укажите: red, yellow или clear")
        return
    level, types = SAMPLE[which]
    await reply_html(message, watcher.format(level, types))


@router.message(Command("test"), Admin())
async def cmd_test(message: Message, store: SettingsStore, watcher: Watcher):
    if not store.s.channel:
        await message.answer("Сначала задайте канал: /setchannel @канал")
        return
    try:
        await watcher.send(store.s.channel, "🧪 <i>Тест</i>\n" + watcher.format(RED, ("AIR",)))
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не отправилось: {e}")
        return
    await message.answer("Тестовое сообщение отправлено в канал ✅")


@router.message(Command("toggle"), Admin())
async def cmd_toggle(message: Message, command: CommandObject, store: SettingsStore):
    which = (command.args or "").strip().lower()
    attr = {"red": "notify_red", "yellow": "notify_yellow", "clear": "notify_clear"}.get(which)
    if not attr:
        await message.answer("Укажите: red, yellow или clear")
        return
    setattr(store.s, attr, not getattr(store.s, attr))
    store.save()
    await message.answer(f"{which}: {_on_off(getattr(store.s, attr))}")


@router.message(Command("types"), Admin())
async def cmd_types(message: Message, command: CommandObject, store: SettingsStore):
    items = [t.strip().upper() for t in (command.args or "").split(",") if t.strip()]
    if not items or any(t not in ALL_TYPES for t in items):
        await message.answer("Допустимо: " + ", ".join(ALL_TYPES) + "\nПример: /types AIR,ARTILLERY")
        return
    store.s.alert_types = items
    store.save()
    await message.answer("Типы тревог: " + ", ".join(items) + " ✅")


@router.message(Command("setinterval"), Admin())
async def cmd_interval(message: Message, command: CommandObject, store: SettingsStore):
    try:
        value = int((command.args or "").strip())
    except ValueError:
        value = 0
    if value < 10:
        await message.answer("Укажите число секунд, не меньше 10. Пример: /setinterval 20")
        return
    store.s.poll_interval = value
    store.save()
    await message.answer(f"Опрос каждые {value} с ✅")


# последним: любая неизвестная команда или команда без доступа
@router.message(F.text.startswith("/"))
async def fallback(message: Message):
    await message.answer("Неизвестная команда или нет доступа. Список: /help (для админов)")


# ============ main ============

import asyncio
import logging
import os
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BotCommand
from dotenv import load_dotenv


log = logging.getLogger("alertbot")

COMMANDS = [
    ("help", "Список команд"),
    ("status", "Текущие настройки"),
    ("check", "Проверить тревогу сейчас"),
    ("setchannel", "Задать канал"),
    ("setregion", "Задать район"),
    ("setred", "Шаблон красного уровня"),
    ("setyellow", "Шаблон жёлтого уровня"),
    ("setclear", "Шаблон отбоя"),
    ("preview", "Посмотреть сообщение"),
    ("test", "Тест в канал"),
    ("toggle", "Вкл/выкл уведомления"),
    ("types", "Типы тревог"),
    ("setinterval", "Частота опроса"),
    ("id", "Мой Telegram ID"),
]


async def amain() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    token = os.environ.get("BOT_TOKEN", "").strip()
    api_key = os.environ.get("UKRAINEALARM_API_KEY", "").strip()
    if not token:
        raise SystemExit("Заполните BOT_TOKEN")
    admin_ids = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x}
    if not admin_ids:
        log.warning("ADMIN_IDS пуст: команды управления никому не доступны. Напишите боту /id и добавьте свой ID.")

    store = SettingsStore(Path(os.environ.get("DATA_DIR", "./data")) / "settings.json")
    bot = Bot(token)

    async with aiohttp.ClientSession() as session:
        client = AlarmClient(session, api_key)
        log.info("Источник данных: %s", client.source)

        async def send(channel: str, text: str) -> None:
            try:
                await bot.send_message(channel, text, parse_mode="HTML", disable_web_page_preview=True)
            except TelegramBadRequest:
                # если в шаблоне сломан HTML — шлём как обычный текст
                await bot.send_message(channel, text, parse_mode=None)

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
