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

LEVEL_KEYS = ("red", "yellow", "none")   # воздушная тревога: красный, жёлтый, отбой
# остальные типы тревог: у каждого своё сообщение «тревога» и «отбой»
TYPE_KEYS = ("artillery", "urban_fights", "chemical", "nuclear")
API_TYPES = {"artillery": "ARTILLERY", "urban_fights": "URBAN_FIGHTS", "chemical": "CHEMICAL", "nuclear": "NUCLEAR"}
MSG_KEYS = LEVEL_KEYS + tuple(k for t in TYPE_KEYS for k in (t, f"{t}_clear"))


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


TYPE_DEFAULTS: dict[str, dict] = {
    "artillery": _lvl("🟠 Артилерійський обстріл\n📍 {region}\n🕒 {time}\n\nНегайно прямуйте в укриття!"),
    "artillery_clear": _lvl("🟢 Відбій: загроза артобстрілу минула\n📍 {region}\n🕒 {time}"),
    "urban_fights": _lvl("⚔️ Вуличні бої\n📍 {region}\n🕒 {time}\n\nЗалишайтесь в укритті та дотримуйтесь вказівок влади."),
    "urban_fights_clear": _lvl("🟢 Відбій: загроза вуличних боїв минула\n📍 {region}\n🕒 {time}"),
    "chemical": _lvl("☣️ Хімічна загроза\n📍 {region}\n🕒 {time}\n\nДотримуйтесь вказівок влади та слідкуйте за офіційними повідомленнями."),
    "chemical_clear": _lvl("🟢 Відбій: хімічна загроза минула\n📍 {region}\n🕒 {time}"),
    "nuclear": _lvl("☢️ Радіаційна загроза\n📍 {region}\n🕒 {time}\n\nПрямуйте в укриття та слідкуйте за офіційними повідомленнями."),
    "nuclear_clear": _lvl("🟢 Відбій: радіаційна загроза минула\n📍 {region}\n🕒 {time}"),
}


def default_levels() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, cfg in DESIGNS["classic"]["levels"].items():
        out[key] = {**copy.deepcopy(cfg), "photo": "", "enabled": True}
    for key, cfg in TYPE_DEFAULTS.items():
        out[key] = {**copy.deepcopy(cfg), "photo": "", "enabled": True}
    return out


DEFAULT_REGION = "Ізмаїльський район"

MAP_SITES = {
    "alerts": ("alerts.in.ua", "https://alerts.in.ua/"),
    "ua": ("map.ukrainealarm.com", "https://map.ukrainealarm.com/"),
}

# рамки вокруг сообщения: (значение, подпись на кнопке)
FRAMES = [
    ("", "Без рамки"),
    ("━━━━━━━━━━━━", "━━━ линия"),
    ("▬▬▬▬▬▬▬▬▬▬▬▬", "▬▬▬ толстая"),
    ("• • • • • • • •", "• • • точки"),
    ("🔹🔹🔹🔹🔹🔹", "🔹 ромбы"),
    ("🔺🔻🔺🔻🔺🔻", "🔺🔻 треугольники"),
]

MAX_CHANNELS_OWNER = 20
MAX_CHANNELS_MANAGER = 5


def default_map() -> dict:
    return {
        "render_on": {"red": True, "yellow": True, "none": False},   # прикреплять нарисованную карту
        "button_on": False,                                           # кнопка-ссылка под сообщением
        "button_text": "🗺 Карта тривог",
        "button_url": MAP_SITES["alerts"][1],
    }


def default_style() -> dict:
    return {"frame": "", "footer": ""}


@dataclass
class Channel:
    """Один канал со своим районом, оформлением и картой. Принадлежит одному пользователю."""
    key: str                                  # короткий id для кнопок: c1, c2...
    id: str                                   # id чата в Телеграме
    title: str = ""
    owner: int = 0
    enabled: bool = True
    region_query: str = DEFAULT_REGION
    region_id: str = ""
    region_name: str = ""
    last_level: str = "none"                  # воздушная тревога: none | yellow | red
    last_types: dict = field(default_factory=dict)   # остальные типы: ключ -> "active"
    levels: dict = field(default_factory=default_levels)
    style: dict = field(default_factory=default_style)
    map: dict = field(default_factory=default_map)


@dataclass
class Settings:
    poll_interval: int = 20                   # секунд (общая для всех, меняет владелец)
    alert_types: list[str] = field(default_factory=lambda: ["AIR"])
    managers: list[int] = field(default_factory=list)       # помощники (выдаёт владелец)
    manager_names: dict = field(default_factory=dict)       # id -> имя
    channels: list[Channel] = field(default_factory=list)
    next_key: int = 1
    my_designs: dict = field(default_factory=dict)          # id пользователя -> его «Мой дизайн»


def channel_from_dict(d: dict) -> Channel:
    ch = Channel(key=str(d.get("key", "")), id=str(d.get("id", "")))
    for f in fields(Channel):
        if f.name in d and f.name not in ("levels", "style", "map", "key", "id"):
            setattr(ch, f.name, d[f.name])
    for lk, lv in (d.get("levels") or {}).items():
        if lk in ch.levels and isinstance(lv, dict):
            ch.levels[lk].update(lv)
    if isinstance(d.get("style"), dict):
        ch.style.update(d["style"])
    m = d.get("map")
    if isinstance(m, dict):
        ro = m.get("render_on")
        ch.map.update({k: v for k, v in m.items() if k != "render_on"})
        if isinstance(ro, dict):
            ch.map["render_on"].update({k: v for k, v in ro.items() if k in ch.map["render_on"]})
    return ch


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.s = Settings()
        self.load()

    # ---- файл ----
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
            if k == "channels" and isinstance(v, list):
                self.s.channels = [channel_from_dict(d) for d in v if isinstance(d, dict) and d.get("id")]
            else:
                setattr(self.s, k, v)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(self.s), f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ---- каналы ----
    def get(self, key: str) -> Channel | None:
        return next((c for c in self.s.channels if c.key == key), None)

    def of_user(self, uid: int) -> list[Channel]:
        return [c for c in self.s.channels if c.owner == uid]

    def by_chat(self, chat_id: str) -> Channel | None:
        return next((c for c in self.s.channels if c.id == str(chat_id)), None)

    def add_channel(self, owner: int, chat_id: str, title: str) -> Channel:
        ch = Channel(key=f"c{self.s.next_key}", id=str(chat_id), title=title, owner=owner)
        self.s.next_key += 1
        self.s.channels.append(ch)
        self.save()
        return ch

    def remove_channel(self, key: str) -> None:
        self.s.channels = [c for c in self.s.channels if c.key != key]
        self.save()

    def remove_user_channels(self, uid: int) -> int:
        before = len(self.s.channels)
        self.s.channels = [c for c in self.s.channels if c.owner != uid]
        self.save()
        return before - len(self.s.channels)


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

    async def all_alerts(self) -> Any:
        """Все активные тревоги по стране (для рисования карты)."""
        return await self._get("/alerts")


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


def active_types(payload: Any) -> set[str]:
    """Какие типы тревог сейчас активны в ответе API (AIR, ARTILLERY, URBAN_FIGHTS, CHEMICAL, NUCLEAR)."""
    return {a.get("type") for item in _items(payload) for a in (item.get("activeAlerts") or []) if a.get("type")}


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
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup


log = logging.getLogger(__name__)

TYPE_NAMES = {
    "AIR": "Повітряна тривога",
    "ARTILLERY": "Артилерійський обстріл",
    "URBAN_FIGHTS": "Вуличні бої",
    "CHEMICAL": "Хімічна загроза",
    "NUCLEAR": "Радіаційна загроза",
}
LEVEL_NAMES = {RED: "червоний", YELLOW: "жовтий", "none": "відбій", "artillery": "артобстріл", "urban_fights": "вуличні бої",
               "chemical": "хімічна загроза", "nuclear": "радіаційна загроза"}
LEVEL_EMOJI = {RED: "🔴", YELLOW: "🟡", "none": "🟢", "artillery": "🟠", "urban_fights": "⚔️", "chemical": "☣️", "nuclear": "☢️"}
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


def render_level(cfg: dict, ctx: dict, style: dict | None = None) -> str:
    """cfg: {text, title_fmt, body_fmt, upper}; style: {frame, footer}. Возвращает HTML."""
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
    out = title + ("\n" + rest if rest.strip() else "")
    style = style or {}
    frame = html.escape(style.get("frame", ""), quote=False)
    footer = html.escape(style.get("footer", ""), quote=False)
    if frame:
        out = f"{frame}\n{out}\n{frame}"
    if footer:
        out += f"\n\n{footer}"
    return out


async def send_post(bot, chat_id, text: str, photo: str = "", button: tuple[str, str] | None = None) -> None:
    """
    Шлёт сообщение: фото (если есть) + текст + кнопка-ссылка (если есть).
    Если что-то не подошло (сломанная ссылка, фото, HTML) — отправляет более простой вариант.
    """
    if isinstance(photo, (bytes, bytearray)):
        photo = BufferedInputFile(bytes(photo), filename="map.png")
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


# ============ mapview ============
"""Карта тревог: бот сам рисует картинку по границам районов (© участники OpenStreetMap, ODbL)."""

import base64
import io
import json
import math
import zlib
from functools import lru_cache
from typing import Any


GEO_B85 = (
    "c-o}B%d%zJQ6>5-WooZwHhsQV{R+lMRO7a8M^YAuhU`*+OjrqlBrX`-"
    "R*6JHSt3*Vg%iI}Uvl@FKF095LlGz9qzsW6dEz|w*=s)BhmXhq{hj~zo&TCsI==INedoXa$)9}Z<$t_<`R@BKzkB)S@&8{x{`t%Q^78YSU%&g_%kSTP@$zpk"
    "|M~96FTcG%_>*_vefjF;>+c-"
    "jdHJiCU%vaZcRzUf>hW2>e0=zqFaP`9_ul>R@p)gp{O|wbAGp8ccaA^#lRm5*^Xl`c$Jr0Nj<X%<ILmQ9{^G3npXXuYu*d(M`SDr#uylXYX^#)wf3*A4>iv)"
    "FDEDXeW8UAO++SJN-{<?Ew!T$={PFQE?C}-"
    "t7?1x<$NgO&A8U{Qc>J9D_{X?^?ER7U_<r|apTmEAyZ>~*z{gjV$G_VBhx>b$`ycC**30o1cbx0jxqtlQL;3OA)BP&eYhK^;@j})syuXS664(8Yc_e+G?k^>"
    ";Z&dDIZhgYzuakcd{(fcsNBz@3{nO)HKDNil{`2wa|NidB@4ox-2R6$*uGH2G&-"
    "QrFPxIgXe!1&i&+C8P|CrW$(bj8TADH++IkG>{^?Tg!>H6YwKZ9d^E4zQ~`#qlc85!TgAL{y_-"
    "5<Ia4}LOUkoi}w=XyWT`<?WabN{@@zx?_5tC;?m_bbf)E39v}9`O3)$GTjvW4+4ta;?Q9THo<r4rlk(x}Mv5scrq$STCWkU*>+X>nk7M;acC#f64oA9`9lCW"
    "$@Srcyp|C_1gXC^-JXY@B96e#{D&Gjpcjk*uB=)pYB(&-"
    "iWiW7whlbz_;`LmDg{#UTwn*F6*nZFS)b&%kfRPR^M8?6;IgLp}))b&$;;5b^TVp1q$A$wmzDC$NJm&_<p{m{eQNeYcc%y{kzU}B=Fr{YwCUx-"
    "+qbz=;c2iYx$eU$A9<QnKaXNT>0^W1{d>vSom`|D_+KWKL;13`Fk|hO2HYSV=DQ_*6-c0GYoIbdbji1==Xa+{EZoWhbF(cV(Iy6Yxg<j?`OLoYQY0E-"
    "$(Vp39$~vwN?B2R>QZzdX)LNS6T7rV16d8HL=#B_4Sv-"
    "7u7oC=KTftSDj^@ppO@_mf8Ilwe@*c*RPWBtE|`bShDxu41b&a*jT#?@2BzX_#=+4|Nipj%kLj|&Ev}+N7s*Ed$#p@tkg8F13z><j<tUCx+01nD{E)ne}0_W"
    ")^Mlvb=u!+;acxyU5`2Yc`(;6KGr+O<KgjvY<Nd;8umCva>M!NkFxt}PkgxdJDYfhT>gyKp?Kmc-KQ7NqmIL{VF}rRjq8i6#;J@SuRrAVJDz@<^@B%f(-"
    "qTwL0q_(%DOY}Pw};B#_zN)<GH>i7Q4TU>_`5YyT1|~z1TVHYQP5QIGU>e@Uj+`A0+o1+rIq@`N`w&zx$|3e*N;z$JfSnmE*GJH$p$wTQJsRT}O9Xzsh>6uf"
    "yN3$D2K$FMso+%KWQw)@Cme{MRkML%2gP|Bh?7`7gUxPhJnp{Kv0l(AG(Nua*lJ$YX_G_XqElm<#W>?)T~X$J(WHod{{21AaCquV(z=a~H-"
    "zmi@l4_1S(rbpI9WTJw4RDt3S8b=0lfvvS3G9dP=W7=A+a>-a2q+Qn-kOZb|#9M^H#csX77N5@*_e!(?=E4>Cdy>41X)EQS1ZWu32?sMjT*B)=i{W2b3?6=z"
    "=v5ek*@%WFg?@Q#Bk~TdKi1avT*2&<PWB1cK<3X&4mV6(W@A|XqhHZWh`=yA>c@>kmK(2NEtdAOQ8b1q6i({>WgcXOIzOT=@7i&)Zp40D!a<2_j^>a3SYHV!"
    "XI|U2ec)qNvHF=3PeG%M`xNYZ!*CNSF2GbUASd?q;uh;K)2ulY1fKx}=@b8IY$q$;fSy23StnKx)S)v)Q=i+4`mLc|Q;aTT@or^z=?mvL%lP^4-nMJ28f48-"
    "P%J#6<1+q5LI=}99|LvFE&+gOfadzEx%kMwF@cO-LtQLRISTv0TC-uEEP?y}N3_f^8b?|tV7gy>!YShHAY;5<MF6@qyzf=AM?r&i@G4D%rmAYQIj@6g>Nn!W"
    "taUIweBPzl5J^MPW)_)INQ|ogp%6_~m^BQSgFaFW>P^{n&4XXvUmn!#xs>Jt;-}?8L_k&maI%zVyvsH^9C|y{+6s%L@v#skwxOC-tVQUTLUH2oYv+(nZeqHh"
    "zeMsSniF!BVyuW;Np+p}j$yti#^|aRQy{=xrq-}c9Z{Cay7T3NEzx^8g#p7dNzx(fNB|cW+<NyEj-"
    "49<m1Rra0UROgwIC#cQ@0V+IfUCu|!%sv@x=B<j__M~Pw0_mHt{|K15v|h54#W32QSJ^uTH1l1zPhG$XZd^8RiXNVE~xUW8t#g#X6@#?H1tboqUb4WrF8#8<"
    "qy5@b5!DI=4$l9#+S+!Ac2m16nSQTloCIv{QJJc3K>lUws=B6qPEWbhOxA@sei<C|EI^f^ShT{Ju2((y<S;g<?$?1@q^d5KQ19ZgexAiHJ&ihBy}9ocW2J00"
    "XSf;k`(3ZBn)Dxv@EfRFdTO4ZPL@bd{38hc!hO$D^}3H7Tr(TS4qDY-KzXn--JT9vcSO|vW}YS)nCRPzRDq+e$-"
    "f0Q+~H!2d+IsCtxgU3Xf>4p6P!v@Z!uNu^T$Fb;_K;1M*h$ueH(-uG#ekzJ-"
    "Q<$1}44Su4z&YFwrcD*>hQJu$xhdih_EkADC0AFmZicZog6yz7v%D&5DMa#!7Ry^(!wtNXgh02RhMhu0IiKdE^IQ-G|T6Bm2)-"
    "IWQylt5z&Zw>QpY`Df6OH^;1PeOh7n+R|b9qqvR(0M9#Rl1cO5@05OfX25Joj|<1==H09yfDJ9+JiSso~R;F3F5*0_2ZrY=J9`Dz5Da^E<c{Z@9qckXoA1@?"
    ")&e4ct45vKj#mhL~H%=7SGX-8t>V~<0@el*Fb49@g2LtfYqHGmUncBc-"
    "8d7o^>rTTU?06YhY9=SjN6Ib2K9@?mG2Pcz+$60G4s8qu~XyjvzsLe$Ak&$zB__brw~@h?jp(VcU_2jd(+K0h2PnBK)>k_24DAvMd1l^u_8c#1i4*)B8KT!!"
    "~iEXLMxvrB;Qpt}I`CwwCa<3Y7KE`D<+W?aP6>br4{v{;zibo*h__Zqeeus{c$?t`$EE4X9sh_in^uy?-"
    "5JQ?P!`wFbIBLY6yNp2>d`9GQ9TVcTKt;)jw0AHy#_-"
    ")nPy`^FaZbTmJ!y`KJ(GFoeY+Fq4UbckgGhz(cD(8*nRd7%BtYuS5c)VVzy3WK4hf&Bqj3$6|pawS$?iC)J0oW>P*5p1#)72L)5@MI5nc6LNHzMS`3@v?-"
    "aO2P^>ysql&n%mZl5VAwMnuV}SzXG2T-aGIg9TzrU_rQDWO?rOA5%f1c{CV{{Xk$Ef(MW@cC*A<>8csqKLr8%?zJ&M3-"
    "<=doyy7kObD;VH<T31vWpErZ*Y$d_(5rrO72c$r`8XVHI34rhh3C5YeY3JN_qq?ji8m6fI5=C}KlK0(Sl1nQ@4STmRa>hGtU37wzN@Ccfb6w~?^1NU<=~{E#"
    "tu8pP_az@)rE$Q<BFkkb?{EatIb}Dt`*#mIETx@vL0AB>X^I=9h|k5@9XfFjC<6}^ffLx+38~!S@d%3S$Yh<iXWGL!SJ%jtxxzHw@>%u1Iu{g=i+=qJKi*)A"
    "ufkk(uIr_4C}J)?=^?yxTyGvma&$&9-ChZ9QvWb#)&)E6RK)obyDyZ_!Q4iiLPl2@KE2z#>MMn!?n!cuq7W|-0I<8-IDcD5?nKxBYc`>`C&KFw-JBoJn;wr;"
    "J?)x4j8cRg*!D|^*-0?QPyZ$YXR`JXpZMyBxba8ZG&^N?<027{lGl}WWf9~z@4xVQ+#&!;}<K(m-"
    "G5?QL~>8)YN9HmGQn}qEh6YiB61&5MRCUg>qoEYL^(%J3DZF@*wVf1I(uaSYfNa^-"
    "bjvo)^5?KXnSi!3!Ta5~~nXBdp=u(XUMbVFnnwqg>L#ijtNnqUj34Lqoev#BOzYZ&-"
    "*wy=Tpj#dkLmU!E^NySvPL1pNxC@K~3RQf%b)oP7_qgEKa7pt_I4ax7Xeq}N$C^+iTJaJ3xw4Oj62{^B_8z1$i&bf%X&cCE8=-"
    "AXwwbcbEIZ!iD*>3`r`wg7|^=cMDPod>p+L-$0+v&OSCj)uL&!VLW4+Ni9FQ8to2;lJ*6;4SIE$2uw`jM`QIWbg}66nO2U3NK@MPqg3J-"
    ";5IH@AL}SFwf~&*IYaLAs|6aFRL{%A6!t5DtbAFf+i*v^<e#d^3z*f5`}{V)?05_k^lH;YVYOugVzto-mb?YG{<WOr_!iXxl1m<edAb_6iaa5+L|hJdVXzht"
    ")HjoR#@YVQz>L!Sfle-"
    "&P7Mbsv;~}r^X6z5eJIH{Fe1|*3mkAy6NAnVUZBa_Oobxw}GAuwZ%PO@q2Bs&RUOt;8_GyWi8CM6<F+lc!($L$hBY_q50zX4?YvEw@(?8ubt{wJpfZbG?SNT"
    ")BnI5)`qJ0d{}%lFSwk0(Q)5gPs66pk)08{6etPIwc?AgaEm5zI1zY2lTpEwnCGss;L*7}ahc&xIJ+7R>^VEGD0eF7DJs>sW|{4~ZF5Hr+dpSp{PWA#elC9k"
    "OQ?@ZZ(bL!Z8c-"
    "$Oc;*4<S)0f!Cp{|MU51|`#MCEfJ2<#z_z?NU#H>35#yL~^*6p^Qj>k*;@xOl(~nU$DqdW|mp{U+8^W*sYklR!?gKQL3FaB*2!(Vp%qfyHDEw*~-"
    "r%8DaZq>NFd5XeMk-W3(3uu8H7XAdfZJK9>4kNwLoWjsFu{ABi+!TgJ_&#t;lIJ-A_MLz`T^d77UHV+=Uj2X)_}qc)$WPQ_zLDw1~KY7`rg{AR?mSr{`Ear*"
    "v{V%0$b~IZczHGM=|@=D{Qqo=6&?!l>Mmn!vGw>E07#iPnq5C^apXpc`hO$%Th1KiS2lAlDA{{H1!GSw;H-"
    "B^iVw}SVPFffn~|dq+yzM@vvM!i060L6wl8+^Wq!FoYPT?h(men_W@c14@&;-Tz*WfU1;qPUFr0hRAp0B1-GHI^A()O(fJ*{0I1$5=GA-xm-"
    "oLvoy#^>6=1|^34)@nn~r>=$eV#h)(r^#jP>%9$C9{@uy5Y|@Vx)y-Cw-EXs(;)kxEAAkV{Od2M%-I;hiL{j5jcgc%d2gnuf0T&jtZc%%}~-"
    "!bzIeAl!6u4Y8^q`anAC<qI@Q;lerpTCI6iw3Sl<Z)FN94pgmc7!s9L5dk$HIS7^YAkqeCsj-"
    "P48qaqv_d*UJ+r)O5Dm)|AGm9X|Qy0yW=CC!oGrXlJN!fVe>~UI}vqo6CX5IimL)Td6!jR<dn+8`=p7_YUxNvQ5<R5>88vdR=u5w40P-"
    "wTP?<V$neL}4>p6$?GQ$*0a-"
    "^MpB=HI=1`SR;m`=mM+neAS|P4h$cab9*_Yd0pZxE*#BfMTQ|o>}uTp&*1vc4l>uw$vK>XLNkbL~!#`$|~MiKqX1_`g_Z<VRn07Ytc4P5Z1bKFeR^hdBLpd;"
    "Lkfp>>6jx3U9{@am}5@W%b3oYWeI7{URh#$q>h}Juyzo>X8}=25YIc>2m_CJ<I%xj5#5yo<=MVjU|fiP9SV;&L*k@v98H(xA|}Fm2J|@GovA@WGGZ85(H&85"
    "thg#TKKu&7b2bx$3ei?DF^6%!x6K=MzXN=D4e>Ze+A5HDA3I~??F>yM<W61v>E_c<27@#8ejAMvn7%rI4!z}bekq~C5d+G`+SwT1vSokP^5vUjq>BHaudowA"
    "G@%neoy;z#XPXbVto8oZ`i1R_wI|27R&WY_Z4Gl9y&b>pj?5SHAq?}1w)JKqVoptIL9l;xfB_U^^~n)MW^k%p;^xQvV05{v8RCwigBNx>pnrq1maNxlhkX#h"
    "Cm5CP3@irS*z~F=hQeDCd%amAYuTp#v}?8H!t_|fjTo|p)FuXYzXyMYo7t^t*XuWGEg{WEWHZ2!FRfo3fHae4M`<4>U03n>6t9hv)4G8x2{jt$>caojUi-"
    "Z!{(G*jxKTLktANWAyF3}vTh^1y%ZHvPL3MJ#%-ds?yTxCYtF|u8_#Tij3-"
    "zpcuHEElVwaWDJ26{$F|VF!JoqQOmgzvx)84@1c2N>8++<UkKOd+m*0b4^y|kqy8ra$D?4oeiZ5SNtUQjmc46gsv4&~|1@pOxvz*YBBeS+yXBrytHAI-"
    "a7TBzdXZP4Wo%_TZ#2$^5xFOivw{pU#CGTKYc|JH<Uw7{1-@P7=IddzbT&&!_z%UG}-1qHP3;BR&-JIqVRFori-JeMayWjrTp`+T_ELNy3>H*+Y|9!^ctuol"
    ";e(yGp&&mef5vwbKXMyu1h`MXypK-(bII9SP%8vbHAQ>b`_>XA*ow$xc&mqx36&l(!?7ZtJF>R1?$pDZ}?WTd>zwn017;OM4vY-"
    "Z?wv%iICV6|4%ufB{$ngSh4N~9&3wk`?$@?0!j6~`hwKc$x%|~yObGL1ujkWPcG%m&AK7MA4YHn_K2*{k&sSG|jkT-"
    "Xf@<JORPX7o|6}J+wjPt_gc`hdFY9M#us*}q!@Z6$L$16|Y`si3K;s5#W|9tnCuMw5{m5-|rw!T87a55Hco+0S9Vi>Gt-lf}+1|*Z1T2aBShk;4+^xI^Sp$;"
    "9oC*ds=!<T<L7`+A_E(`KPrW1u^m@JK;v}E*Pd=3}HB<t-"
    "4f;uq$=>7?n#V#tRx}O0zY=?a*nVX^baAHjN^+Care+i$hUojK95`k$Qbihs|V<UMu`Vzk{p!j(Z5;Z>q9K^cV?uvrhq}nK&ZC_rCa~5Ri_HZ3uxT1k&cFCG"
    "{w!0b`aTMnf3@{XOCDsM`Y7GaAZ>^kAH(&-"
    ">f|PPndMP0UpP|zTdQ9lh0IW~^_FH8Qi@$`l>Ng+TEA8GZ?Ot#qb^EioB8dj{VQ5J!o15$(DA;H7UP%S>$f}x{xTIfF>mjdR%R8Ndj?_VLp$Sf-IDLLweGNF"
    "tD93aIJI~MuH*XldgTdhK+~8$)4k(M90)}nY4)z-"
    "b+ET~UuvW47($?@uiiN4<r40$ORB&{tqeUHq!m=GD3d<f`+8WwJ0XWq7_!)3!vB01pwvA6=JhC~M;qJ2%Eqk8gJm`|Q=vBbA-"
    "v=w2P!=zJHrNx}sbGfPgfKO+tun6MbchO$H`7oJ;h->)5>E?8ND))&%xRlzZp!JmZ;-"
    "!VEZEQC#LvfCX|+Cq$^PK8NFZ0Btn(S5MvXK$;cdQ8)}Xa4q;It=4ey4Ro0%;+$^hSPzIYQ$3fl=*Bo&=h*Cc3{apbXpvP^WhJ#jlP&YN6ly`E1aFc~~(N!L"
    "ec;n0S26q-"
    "BA$H8im<Ze>Jr|7xt<_$}g_n4KqBiKZ(&u1NzIpb(SmbN6hkH3H`<dsGB50FZ$(K`@?u)HaJ`yWxK{Nk=tZWo1{B=HLO{?QL#Geh;)G{0p%9mWY}!KfwZ9^~"
    "9Ytx8OvH3;s3Jot|gZvivr%3elS^dRvi#k)B~a3(TcQU7||KKb*S&Z@Ih3Qz=7CR`~Ssl_Hf&>V%pgpqA`2jI?sixN|bnXf(6G%xH<qCJgX5ReRz1hT&3TH~"
    "9+siqnc3_-@~vx*~qCsZgIV4~4Iq66vReXqfN_dVG{#Rk}&L<-LSG8I)>15kS+XV~DinZ^Apo8E<hz$DU>fDHNlGDEyNLf6EhUohMAaczve7R-"
    ")<87!GF7PQ$MmqXqP77Yjr9{Do^{_T6|XOAuOB`hxP?enXT?x$ht<{71api%Og_F`+QOGod77r}!aY70=aL<?-"
    "`saP%HmqFOO?gOM}1=p&>afVXxRu<(Fz|cC5sP)P>jtxjSD%?w0t-)%AGG23win*FF0};F8yQ2JT7#U>oN-J4wL(NEL?Zt^v-"
    "^Zg=%|(Hl*i~=LKXc_vVgF~Shd2Zr(fDhfiRYqzT^G^Gs&i7<in$z4XXCXt{+KfP7dIU2bD5hb@$%bOPwbJ(qmJz@i|A=f4&!bK7dXyNd|5~1MBj{yyto)ZJ"
    "1Fo6P8V25b(LE+`f7AX>BuDT<{0u+atK>=9K7O*m9F)}Hy?<ow>RY2T#)HiT?DKUP!(j+Yh_lF3GcY1E|cMt*>Lh}cy^LPcbbl}qIZb`)U`g>FP)7;P3J?Ou"
    "4T826%ZXZPLZJ<TS}<@8*z0r733v48mm#$jIAb#2P5>>s81Ojis+~dRg8Z_94`wV$rLDEyt{!f!Nh1)v$e$5FR{P2m7-DGj0MvCm`)fmotPa}-Wi#rt3l-"
    "75}$Tq59eH~8Z$UD*g7%Hruuwyn<+5_X-nalHOk#bi^Q)2nJXcUDD=4qnjy;u9=@E+woOl1smj#OzvXVfeuWRU{H<QTe)q-"
    "W10UVrtvzm#K9dA2;MAC8=Z$(Cp8hV}<o}(S9H_M_9<Ob*o^ImdAO<aU)W8|*MGf_g_gWijxUEQR=!-"
    "{3@gUlQx=zxA;zN^DyD0~osuF{>4Xz#{zhqej#P1qxHIyJ=3mAY-a1sV#Oc|L>kq!&*z(!6bx_@UV`uHf(B|+qYsnQEK3a^)hsa8-"
    "ldHA6bnAqgRc^xu_wGr;B$u-qb#dJL{yVrn8YYL(R*K+1-PHb3-&GCK9TraHRF4D05``_?nubh#)!w<P$8BnEd^a%-pKfTI*#QDu)8~pO)>%64-"
    "=xHY|md5+3vLAw;)Bjl1w{x-`UTI)<n#4%Fwh9n45SBUy1Li*lD>N@LqAQNeHu)EgqY5kpAqzD_m6ls|W*Mr=rfO)`-;X6e$-"
    "qR}<<sSCoP=286}A7ynUvMEdHxjD-(Jd{GX^)I0Gh|fxGS-oZPPJV4ekU!W`Z1IW{F1Xv<i3IKwU`;2!NA05#a(&f+{2kT`{(jmlS}vM%RmzH$kS0i8#d~Ca"
    "5ZoA`U7@-fTj(N{k%K6B%U^dz&CLrYImkd!_%)4Q;v%;g$1zjC-%??is4jrY`rn6SdM-&&HI?M^IkpoRo&q+$<fNW*EOtKE(9a<S=~jHunq@N=Lsnh;b-"
    "e=oF%1ED4cvIw*Hts)RyiS{B{ZV3$#e)|P8)iZ6^pz~JtvPopkK@yxs<&n&^(vIiS7L3EK2yyD2{DhcDkOt{q`F6-"
    "2$jgYNaA=mQ67#FiTvXN}lyoRV!GkRJJlu%iQl^=;U?q-7TbsaSTWO+Q$Z^Z)56X-|Y<dBW!=by^YpYfq}dYccmIm0iJ%x}wdAnGhij2<>Vf3mV!Ic-"
    "(Qq+YS@6BslKC3KCxupsBM%?d?>b>oG8=3PrWX<B8NngWF)d%cp#d<8ntNc`>xUFYPdQR4=HSK68`q+>UhF}VxDxP~$-"
    "o$rlijU8=prNvzfjMGQUBbfLz6d*$c?7_tgzTjy)HE+g<!Qa8Xa!O>wBy6V)8ii5e$QgJg%e~9^t?+Sp>Bh^W29j4Oklm1_BC+AQsb{m$IQnFAAi=5c=5&zD"
    "6EU4!NJEtwgWOOPf|X?`6;PVa&)ysNO!w}-"
    "zkc`QM{WM`lRVvns*YpV8Y^w_S_;swQ|j<Z(Izyw=d}%{su)d_qLg4_o$_!gv|HkUNHPu1t>m9zPn1Z4ctz?D(JIdx%4~iBUVnbFTybL<h;un+Lv(I+d)*<p"
    "+cJ;34yG|}R>s}eyTahYE-"
    "@VOBYe0r5HK=;hVztRN04Z+=pzU@!*o(}VCP~g@M$@gh+RzSn~L9Cl_!)JLfwy7zG|`{r$jiY8MwHu#9*}@asHcFs*+2Vts37n>P5U0$|`b<3W<}(PwMK5{g"
    "No;N2w?hHH)J^ET+%j4QttdEmzEsSMax?@1tKmDm#)KP<^I((m9-c&^SCYK<<DR)85TZ)dy9IL#n&Ue6S%XdWL-*VYy23L&wbBY%_!!QA?fLYE?&`&m@-"
    "cyi%r#d5ypA;~;&g6I`64ilbjDLRjJBnBz#mBgulXO@}H<aBvrmWg5AW#-n&cE8$noM&qcmKX#MVV6lSHKq>u(ii`Y-"
    "cPFzp?G&;CovChJeXajHRSGUk5(<{|Taa_;YGx38nhUuB75a^R`Qk7<*AW(exez1HEcz$$qju~de~Wi_T^d5vE=qWDnHb7|oMKASI1Wiq4gp0Tc+_ZX3-"
    ">1jVw|k9&<cWLjatRRtkQx5WRf7(&3UcEG%RE--nqJHQcQdfr&(M03+tb~%YW*#!FOMLa{4^Vc)W47CQRG1aLPi(KHj;DoplQ^9V0?`&AH~h!>x&Y3zZ8#qP"
    "RUJoiLdQ2F+-"
    "<*9Ptfk2*JOGgMhKbn>X)p{S|2TY5Cjm9~OQ!BKczs6Rg^w?i2eUa8RE>_X(ihFwKhAFNP5;46B)xfwQ$pzGv>8nU{e?6aTct$_dSC&;X$EX-"
    "$AyfB;);I;ZsJhwg+NIL04k7w$wzjOX5-|^GsQqhv14CpJ02kYB?R$_$beOQgTZ6kr-"
    "`?dkomPXPExp4h}^canS6~~1HtK|TeO;=AN0+{7_bT;&p^N6x`bvT)m?99%C6D&-R1#h2WcQl~LFc=>V%2LDE{CL9BHSs-nsZ<SjqOv)X5Rx0P&19L7juEzC"
    "Y)$0~llJPVN_aDHYK%k90~RX!OtLWdXA0h0-Z?_lH)tRiPG;v6xuFEWLPaONgSZaC)bPU$Qm-?ppJT6Ke*E&)GMC#WoFB&9Z@-dXJwEFPuVOT<-"
    "9|!>%@IU}xwo2Y+4;G*ZY8T6s}@>H)`Qk!QNx+j8Bf-"
    "*s#okFhX|FE`GnmaQ7ycf>Jj9rE;IQghrVF(Ux!J4j`?1ePjgP_4NJ5bI5g$l+vuWd7iD~>Z>fuqI+N4cNul2RKo~tIHI?T!L~evOYV@Oi7B-"
    "y4CrbJh9aG;lQbvP_4op-^>a(+dpz{{EXckAbBoKn$WfKHFX{Tn(DD5Ci!DOpbsC%BFLB288%8#_o{IhEsH>F`tbeo=X-"
    "!dsTH$_?AiFBO6nGgT?&}R@G@*B6shd%E^n<CvUXG$V(u`C({uEHw1;5;c@JKJ2oN+CQQiK)S49%0{u!_Lf=Z@>()g;wY~wq>|vaPC9`%G+FZ!dxXeyo0*0c"
    "dYJ-"
    "9=yVIxN0U`RwtXn=9vi6#`RL$<>Veqgh!M*QBYDO_O?wAvkS}=`jdkTU#NRJTVzCN1#c>vFg$v~ah+RU*#4lAb{<;~XT?U)p>E@G7d3V9z7ytYmU+>E4<gk_"
    "2{hm6AKq{cwL_L%@FKV%w5@(MjzFdhH0mn3GBi_VhxEY$ZJV5cNiPu>Vnl#5FKh^IJp{&(J763p8`a72PMz+2K2Rl|Pxfyjgc7Wjc0YV$QUES_ODZ`%1me^T"
    "l%gwZcui;H{C{(ONUUURLlew45rc6`UXGnGC8ad*ybOSqGa6sRru+30CKs1Z4R-}fKzq={b4X?33q-hTvTC`I-H<R&VgifY%97|cX*0|-"
    "^|dS#rzlL|LqeQ>W>LY#YZliFw1pCcp%Fk<iUMBr4-"
    "0~*Jty!q{N^?2KxI>Qi#<ehj7|0(Gy1daI>g<vfHx4`d(XEX<v&>ysM}%r`>!TcwCdVa8(X`I!3n)&FV@u@^~k+y5rt8pIn^ud-"
    "5PTPU}w;H4uy$Y13Sh7HpM(agI4jnI$PgD-#grKno^pD4^jqeUt_&;!0cgqqnKFCUnJyoc^q5XjAWWTIw?Gr-=&4K^d97s*-"
    "a#(;6`J|b)B64V~z8wke1HCrt~1p`xI+nYfS+^>v!yOr{DC~Q9~9MRQ@<B=F}bX)3Fa4G7Mm88yCD1Z<mMSX!LHcTQ-Ymb-"
    "@|2BglyMcp*exJ1sAKIEU39=vyFBOXx8;Q$%diP?%8(>33FUSv?{fN&81A4&+@?G$grSuit<p1d^DA{{|R7(66@8&bg~It{VsZbbbIcNb+HncG0OQ@^%RBB9"
    "1U4?*s=sZ8z!IpXIUB;2?p~%KA-"
    "^<<UYMSb}bjnO2B_<yu&D9AmY&;5Rgh^HOMeOE9C1AwgaJnpi7uJGcJ!(T)A(%fElZjiS|ZpIVk%%t?6R4sjAi!yq34SeYvS=_^nCbTUXA$7V_Dh~Qkc0}Wh"
    "aC6PD*fZ91xXX~=pCS$UG>|}R(KG^1I=cxmxrFz%415_phcikfz<W~(oe1ihK^FxIrNFcyy#ZiIQLymk6v=TBY&&7OcuEv;7A?Xy$HVM*4cub$f;0#sz>8Tq"
    "DGU&!G3g&-"
    "Rz=v!yIVgK?9xM$|QHCMTBMb_M22h=Z;x21hE(b1*Ca~yYZCy9djr^oI&Gz1?vV}s^3p?ow82rWd>=fbZY&%Iv9$OdMG<|^E<ZmCV{I@IOa)pn562kcPovru"
    "^fKh8NH_1dK1D|+b2Z?x@{u`$0d18Ev)PVEpD&-}Mftx$)LxnnGbW)DI8L+nSgTDY-T-yv2Mh@U>x$vSN#+gZtDWE)5P^4P|uQo%T#F#V+F_{llC9VY_@Qf6"
    "VA(0svdJVFR9M)W-Ce%RL>jul&p6wy;wI=O+^pA2b=78@sT*Me9o%yNskrFe9Rn+G8Tf%ld>k1YVTSnb6)ZhEQDq)-"
    "A2(LG<#h<?WVtwWhKCu?Z4K!bkwb{PjswRA>^cophmU%u6fIZ~hHWeBf!2wBr23f3C2Kt-<kzJZbiaO-iedB3LcKaZJ)#yc)MVD%<9Nng$CcB+&{c6*C<hE^"
    "A(m1{{t20N+=b;nc%QUsnJtR<uc@f!)r>1D=ALg;)TP677UH(TBb2c0YQ>jgxz(nU6r9X8yHh$9Rv|awH4U)vv=sJ6PsDrk4&yUqf?lsgs>jQ6Ii$7mc!LP2"
    "vF&?*CPitK1kPUr(b2x>W?EP@6G|>G!5m84LCU|U;s+k>B;9gL{kVWZ=u+wn`(9$q@_G(%FG7?7CC)5;LT-"
    "d<6vszJO9e5Oudl`VYCwu!5jWQ>4=J8S+VP_QrZ+`dx@!em3>J;ene)kR1e;+QX3~O%7eNnD#4(GLFMzv~rql#9~6E#e7E<e^LwvTaE1DZa41c7;jy1_{Y4U"
    "jAUvXT1XmqQP!ev6863-"
    "WS_=}{x`PI82y0H(qd|CDAwN9$OF!M7Q=21iFEpRoyNSg~*J<LgmB9$ua0vCeyyGQMngz?&cM|NHVEkJ@}83$JM1YRxyZb>aY#kc5C(6H}B!sLcQ(k)*LZAZ"
    "1y2upXety}Tnciqd%?55$f2%RxzZK}8>44lwp^Ea`oAVVTY4V0)<p+c*G-"
    "L9r$$mvGODn;+t&O9({?aOupF7hT8G+@8=@S0G}jA1%c!0OFKQV2m>0+ID!H6wx|MpK{vVxOOIbm>&_PzIl24^CHQ8T*6Y@NcX~+4nB_%QHPOe4#m1@oTcy#"
    "+mtrV6DvZ92JaBZkuMd1mD=y4>|*!L-yl$P#&IP2*9{138+9<&IE89(X0aYcE*L-"
    "<_Z7?&JQ;}O050xIH*@c$I$>%vphSZW=DHS~0TYg(xx`Dirts)1k|SFD@d|6NiHdQXJ7gBTG2qUdV=6&s<+XIrYmS7#EM0ik7@Hg3wq^ADC(DmlCbO@a=nU("
    "R^QD%{E1^n1d&q^6+=n4llBctn%T2n`dB~rM(FH+yT96PpjFuHj4tlKVKtG>3fBuKXB=G%d!!IUgeYGGz&L<&S7Ed|L`qyV6x!qa8t8cA~80EgK1O0W(GL1D"
    "<6{|6!BDs6*b>iKB?zD)_m7K=5MCTH;Ikq*(?4FSYG3eUto>DSm;B5X{oP8jnh30KnT<W-"
    "6Pwgh_dJ{6A9E9lEwmd@y+6h+=zoySyU4MQ52LmErv3JXlx29gp4a2LGd%cUo8Z()y#NA6acth40a$@qA>@q}IA#s`ZJ4(0(<)3qL#y;b_7^d}31u`CEO%ww"
    "0Auq&Mij|J-"
    "y;jYs`w`ie*%!!UJ5%Ue!(J%4au}Y<r6`fR(Ao<rb4gMM5K|48&S0#eg#ln!oGHEhYDBvGwQj())^P)jFF&`ZpMK(h_*ozFy0}%4ZF1HXW<WgFIbJ*sHhnSp"
    "N(%AK_)QVuQ$=4XG4h5LHvMP@6%i-"
    ">i4~m&F@=`_#wRs=vMtEXB0oJzIh4VpRn*6Q&89VKr4YmYjS)Z8L+yXcs|XRBxu_E!1QbgTqr%KmtI|3CY){(oM%wLQzDE`HPm-"
    "0yAyD6dm>!|LO)=7}7*P{sH);htn?0zffb{J|c8X+PWkI<%o<!Z)Y9|=;GfX9|hb~Jn(~!U@1v4&2yY*Qu_Ic~{rwj4^@xsVI>H2e}$AwaJ4O`_5hv`JElxd"
    "CN?Y9&vJl4y+!;UQd0qCVovmr}VCD>;0Hl>!s^Brylmv{rCh%ivk5@?L_U$N%up<?hJC`;gfU({~aHEB4st9<D8<-"
    "V&~A~rue6p?IXTR9480QK?_%6<mxB^n)%-O!o>8IF_@cDw*n-`5vLkGAs~Fg_OFzHPbRsH(5s`<J-"
    "}LH})9gm9NIGUM<fy2ee7P6Xa)Vse~A8>2@%cSG>cTaG_N9>TwW!gAtDcOkZQXy+;^yq7XwT%}U|&9@e3iS^LxT8^UM=gFl=y#bq@wKP)1?e=}Z>-"
    "tiW<C<Ij$*AiB;gqV>(&<7dQbZfh#L5+J85#8(JVGXE%@=8+=D$PU7C?$MLHhP!z){{3vLs1^qM2ig!t<}PU7hlMfRM0m3G-}kDJVvBYECs<-"
    "!LhDkZ@fJ?MMo?k*spMvZ?SDUMcw8)k>r;h+R@*@_~E&B6*EUu$<@`3VVUc%+l<0xfXNAvN1PA=?|gN2quMUi-"
    "0r!{FayBGV}B0pVoT)=E*tb!*$`K>v;EPOPT&!P*c5bwpq^#b)o%SSNtY!Iy$RUB;B_p4x`Hz=p$GBwj9(qir15$dX^M33xLT)6_@K2CT3abbOZa+tII*8yG"
    "bw}G6V21y-dCKt5I?DwoTqI9X=!w$+ORPnQ9iX*}wf2>br08m_G3(A9!B#o`$dJ0t^c|<uFETTB9nt#B9_qj8`W{r8F}}@?@tpb@&s-"
    "w#CUCYEkG(FXh%|k*Aqx%fat4WJWnDSoV7fxN=8Jk!YKbtltu@&St@Q-"
    "Nk3Xc3hTvg*Q@`9hhce)#)a5ELVgdbe|?00?)zB4!;6m3y6F5ylc>w+)vQljJ0opF$r~J<J%!($tl0bD~gr2(R3>baLl8dPxH4e+NC}tr(4$674E<3$!s!*&"
    "o!D)L8mQDjH;x-d~^2z_!er+OC|Zm!;IstXLDkX>uk%S%a!y-"
    "BpKKY8=Jgk64zss0S2hik1c{!Qu3X5_w9G1i(|idWzKSsSVr}2QX@|5^3<B=X@z1QRtK9yM^%n3_f)b<XKWcZRZ~QO9O*jqw<~EEs}SrQ4Q8rEX<L&qRW>By"
    "-e0i>K9vW=;LN$O9cbWTCFX7v5N<=f**DQ|4Jq`+g*e$c)nMswhAt)nu-"
    "=Q!@Q!9n^7EVAC@tK`=MxvG1?)$bC=x<~f+|GmVs5fJ))dUwNVU#?%p&qa^Xq#7y>jn93fsq08konaFqz?4L4F7pHq#I+wp4k7+VGwj1HJtqA%DBY6e@GRCx"
    "h96CKf|g3Ol^-8t8kv!*``I?c`K0I{--"
    "yyv%r<55HV1CeDsM*%c~;q7#bsmkm{4Tc|D=ZW}sD2kIP&z&?iQs#7stAR}r<rA57S3@*qj#uX=}`V_gnMrA2Vd05Z>ack!BAFtl~*PR^L8&l9K8>R8A=JL5"
    "?X0+3FX#SAo9>LK-rd3=Lx;KH*WTyZqDv^e5mLdRymFtE!z@wyw|9=>8an|76mHA$H)OL{cZ~s32{q0!!_>3PvKL49n5%)SD#s4)Drr;ZrzVV&2BDM%zt_!z"
    "^@6aV-"
    "4n}Qa6q3fFZ*QTSVbj#rx!|OqPIP3biy!d`+o~Omi*5A%Yrz_I1h!FU#At~Ts8!xPM+B!3ChJg=6gtn%wON64OgX}fW{GPTHh|}rjZgxsS8$?j307vI4nY|J"
    "oWsN)!xH$(%UAFI_SGl;S9j{>WB2^|nzFoJJGVI>d+4gXD(U)g=^P*<()+}L--cNJ6<X=01DJ@J#*}tM0@3>AC!+~>zF8bQCIiKS4vVFX6RR7^<!wEti&-"
    "j`$?n+fxdw-_5ZE&o*-B^-OVorbOC!wMBaRacxlXM}RY~69QSZn60Trf_ZQ0&tj&6+Qd*UQyGn^}wx|Nu7)u5VXrhS-SBNNA-yFfvniRooW?v81glPeKs0kv"
    ">6hWn5tb`4XR>}+ny>5bDJ#eaqaXkzk#fBksMU+$tQ&4Wb|QPk@x;=~I$BeK$Xi|s~8IfwJ(*@Nj^1lmWX_4ylTksiK!_q~_je<D!4+sdv?{Q~GC2ZGH)6U4"
    "_U{?R0v-B>g>sX3Xpj@%>yV6q-"
    "Z9L5GiEhhREr4DVaFGnQgGehUNi9yl`lc~$0et~1{pp~FCA!C)<G1bkFB%#W?+nWr7bnG?Ssaz3SKY3foO&(F0`7luf8Wn2mz%EJJj7}l&-"
    "uhaH^Uol|vTx9YjFv8WS8D*AS%xWmHf;5%LoybdO_nZ6MwMrTR&w_;>_?9DUbGKd5hU>a3*Vt}jGan;76wFIjO(G;!e*S7UA<in-OBcho>LUojv7COrNyRUa"
    "+8MReIM;etoxkn=DRR^{O&9JCH0kC7eEx=!<<+-"
    "TznsdY#!T&wibycH8fd4LMWop0&hkQ1<vUe^iDJjoti;|aVVXFhC;H#M_y7;lIPma0*5}ACK7(C+II0Jrc$p6o<gbsEs^<)R&k}Sa4SLA>~UV8GJ}Hzk)MGj"
    "aCqRB^-YqsegXYj#PB6M$zVi+Z7(O86j^nXEr}23T>ZkS(S~t{d=G|Ia2=iDvR7F4ijmR-"
    "<Q0bHWK#0*M3N*Om&rHVoY2JZHNs4d?60s%Y2;x6+zcc6%GXsRV72MMpwPC`@Y3R3M*0ZnFXFzJV+17Aw((EhgGdyLQltEftxP6Qdc#)y;@uDKuHdzL?`}8K"
    "WRr<R@kT)jFw7LD1BK=;#iO0T(efF~^!J`aINUoKZa$lVV`pa!6W|gD-W2aP;-"
    "+Ci)~UutvTlFUbZi7=AfgKR&AXo9BC9Xh*n=!BgIj)~9Bg=LHvqP%ZX=kG;Otg{xmZcu%2DIzqwSfT02`=K$Vy>PO!movZInZPsFfhnlQ-"
    "&au#hDWhoyNZ1h0jBiJ2{qsfrZ~r#E#dpS|Ax`tccm@flpvHrrj)=jH_q@P>rQP8SNuE~v|J4q`U~K4v1{nGV{q2~fkEt^@{=Fn}7+!YtfB-"
    "9>wkD9y|XYo*oJ*<dTj^zDr+Up7hu&3=8~*ukvO5ltaH6HfV8CJBQphu^+w<fKDX7t(Yr=fvYD(Fqkmkrj5b-Xyr?$U^VntC~qr^-"
    "T<4l|nPtlLN=&3i!flQ3bzZR9rd9+`llKd2F;3up&=M&YJJD9KNs`Hsv6JEk(TED2MYZVl8Ph&-m@6%!0Wc#N$wEDodLp3Qyjt4|Md9EGj0mQ}%i1E}0=-"
    "I%47*%r?+MK$1y8{j=xk#Bc-dZp&|?BzgPt>VhHe!8E)aHgXMIz|51b$c#xZo8k)eNT0or|Ka7|9yiD9f{LEXG6cy5^}<D`NOkd)_clt<xNU5+X%-"
    "$Z7V^F^0&Ga8*X8O);D{nF`SK5nX{E#V4MriRDK&&>>Ewib(|V7+e)N13ru3YE2)LXvf-"
    "~=A%&)wmiD@~uh<ht;6AN&uKBEE<?Q{wWhC;vLFI&9)FG^2_S&h{r=5q32$_cx)(QRt$n`?kj(gHKdIfXBy7^*@4F$a5sc%H-"
    "m?UZ3d*}l=_`4rp;Yf&pz^&m6Y1XZn+jAUAn0@AL$H*G{kKxJmloto0iP|KbibvmQNw?O3QJ=$VU_URq-Pxy~lv9*=1bqx%ys2gioLRjV~R2L(0QourGCVGR"
    "6lx=J-Agn~m2I%At2uW&>FUOp?6ZDk4QbF3QHo0gwDb5Yk0`+w!7lKSqLWz455;q#9L9kJTrqx{y$kh3MY#pkF5%w1ITz5@y4NvS5$YYPWY+lF6kYU-"
    "@CDzUJc&)(Bs1&m;`o|>X-j*O8F9cj&=n(r8w_9aciY~E{{2{ZU^prlj3{`YgFPQ%Brr!^n`iKGj8mq0Dz$cbsyEPeYQlhq*F;fk5dCg-"
    "f)KSl7E6^aqtOf27j!k)?G-"
    "ZE429~_EVC3ix0NyUEYQ{GM@dU{YsYlj0z!kENm~2pM<=mB61WlH4gj|he8kphd2rd{{X441%9TVUIP3NVb<1han=@lvuhO;*^C2ZEYgOvr8r3f1G%9+8b>X"
    "H0h!k3{RWC+p*g3Ox2GS}iBE1P0Hs>`y?B?c#xPvQgq-XiJl*@Mp4uG=7sf9lFhqFkH;etB^KjO$S>W696Ji`@-"
    "7Zuuw270#`{)vovn!nf}1*>4^P`Nu5pd#QJnRvHQ|FItGmbuYnhPvJd5%(dUKY26!_N}7L*TpFJc=cmwD2UCqmj4Lmc;86QIr~B3(XQ^qC%UmMu4@~WB8Y3W"
    "S4s&MfP{)<9(8(Un;T7fBLJx*ZSd>$@=Nrfxj1!p1VKVksw93)EC?Ydc{D%v-Ox&3szX*AftiL1R=%kc9huU*cilJBAm10o<q_sozSrDA-mSx+#w$g*SwrLG"
    "rGkLz{6lpFqWZFXssLmBPVU#fbJR{N@=u`OCptj3Tw5&K2Dt#4e%-"
    "1)ADH<W_ozCxxzIXdEU8mQcWfSgLmZ`hM4aoU(iICI;Ol08YWIk#$9X@ilKan95+1+HwT%o9{G+G0p(1Lw3;wY$CGpAqc#%Vh75mPI0T+u`L)zNpx11D-"
    "J_+Y^POb+W7jQ+PBI)Cq<d0QmhpZlmDUx|me<;8n#NJT^WJmiz5t~A^r9j*&pkVVRK@DV+=S`^ZAODLIS;!WtJ$+bb(K~Mvin8J!C%b*(fEVNP~#k(k_S&6c"
    "YKEg<2TOOVaEcjN36Ylj3)-*g?s%m$uG8xr5RAp(}cP9@RDv)|%#u^ng-JG=ijE)bi5ez)&PKmHj3d(NT#|hKe4Mpo_Oj_c`sIjbRkOf?E#`rV``iq5~HfnT"
    ")$y7m4eEm>$;JRi`E$IXPBIW-"
    "}d>g_}Dw?jaURToYx2sD3;qjlper$v9EqcnYmImSDq_5s?63@6OmZ0rE^d^HB5|_J4Vp6v5^1U>p>nXxs_DDYJ5bs1PP+(Ol!m?~j^XMYJZke;}Bpv!Oc;#i"
    "^ppYeCo-vivz}cZ8yAzRSNjjq<)BYrluL<Kk;U!gw)rZ#?X1A{8o6x44AnGDLRT6KhNbqR~X}IawJS?RCG6gDT1$z6*5r(vb|C&4=vQNGjJp*EUWk?qd`IY;"
    "LCxDfU>Z|hGH7`!Wgf*?X@)}?}j8e2-=pZ3EukG}d!XuTF*c97N%!e-"
    "iDJEB|aw(xdqY$%gnN{S!SzI}ViOS$TT<gBUBr^$Uy2y7XxQf`rTmrbaPRR=gOy@S3Uw)e`m;df@3;p{x1^Un?{U0y?`R)ggZTgDrr;nT1Tk^4qjui&U8TwZ"
    "0otvH?*N%xOWfE97nSx!qo$Dsp=1^4%co3iIxx$>-V|c%H(UsB;X?=zqxB;a!>Bq(Dtq0*lC+QF1(3-"
    "+W8gbp?Gbo59YpVoVws>_DW_5X6^kWA=vJ|8WraW61@no$GMs0DBK%1*B<9JsjnEFe;B->bnpR*u-"
    "w9fbccy)L<=D5R2^Pq8ghAgB8akR*jeDfE=m|sU**pwM~b;Hk+jEMxLU2M4zrLbHgYIV0br>ec61n_*XMp4-"
    "o(Nh%8j<#mVQ_^v!3qWR0?`e0!>^C#1JIfriDax#%MUii9_DSECxnwmmv}#BJ8di!GX~|niHb*4dwylhBBu|ydyO6zXp{q<+i1;1-"
    "IY)O_q#Cw13jZoP47>ZvjO$K?>m5h=j$c(>D%uX^4a@EQ&-uV&8}l}`8^F=1(TQ-"
    "Dsob75HzTl<<<gYd_hD`WXWA*kMunqLbI>c(k>5uJFm=V%)G0>6XmIWGE%GJ@8y5aU;|Wa_G4k4TrA!{yeWRq-fY7(h+tX^;xGH$i#Iv-rO}-"
    "ktNsC|z!9p#l@tp>2LS`=%fLU!{2{u5)l6=lX{`opnZe!vfek#^{++n4?j)-"
    "{cOeFJb+k&~Y+3;1?A}O$@EHOjroFFA~yo2#&g>ylVF}s&bBG(e69?yY7+<3wZat{Y&kra)jE1fW!c6;@ct+@vSQ_Ht;iV+KkrEB8%n8XR%Gj%wjMY5m^^f="
    "7|rSsWo;L4x#w0^NTT;Kmhoat@KGOsHr;TPenzNw;V1RoD%j}n*lcwyXD4l7T(s85N4GW@t2U2?k;;0f#`j)P9cA(wpQ(EH$BF@>{m;1{i*09x;#hfB`W76m"
    "ro7ipSOMkIM9liYY009MyG;8EbF%MAd9&*M`dS&7~{5vg08IJU*uF%B!!O3)4?odR%U-"
    "bA%Vc}W#8<par(RN*qLWV7N1pT`~+%s@9uLkdLPTZVx(LUxA3X^;%&=nHyOMPU+mX)*S>l)2g?NpCt@JP+IR4>hdGM}2nB+DS5m)w10FPK!LPxn;W3TjMRo^"
    "e^r`v&6;zIlp`P)u-ZCd$LDyJujML7v3EgA<qj44Pcdo)|^W2ib0|z=v(s6a~==ptxq-"
    "*^I%=Ek5`L~*K_!0ZF5#Eje|+pTgZFb!>y2mTG9G}q7Bk*;WZSoi3!C=qUDV|4NcTvz*vb&pUn0dKv@gFSmgMH-_T&*!8m9GYg7RNXPwL2^Mc!30w2|3OsRp"
    "gZrMq9$Ihe+m?^W*sPu5JGzq2dF`;%EK1|7C7N#w`0aF5>{tuBcD{Iopk!OZ65NQ?VdEi;a2Q$uCB+}ZnS{5^3a0Zernk|VA88#sxzo6_;pb6DH?QPA+FW!B"
    "BS<gNG;uFOCaXZUivtGw@jsld|BhHZF)O!YZSQt~Bn=MCmOk-7Zo_c`#3rs^xG93%n@jBNtl#^16R!$=KbYSAI7C-`Wi)BBKRWjJiWz-oLB5eHm+KOg!DVyO"
    "2fx-86R4SmRd?*ISs|&R8(MluIT?10i8@32o0UmU|6DPBa;jmj6*>YBjJqFEGPaO4YH55*5ViHi8m4{)%dF{uJ2J@5J`wJR~D^gU!g-SZAIEUe66-"
    "KnUP<jZ9i{eFSVOx0HmC&N?^DhEa9OIAheXb!D7)lnfkTBObto{Gb|Kn9higCj**Jw;QEHrv>EN&hthGLt!Z<pD?31Z%f5#l0lWlE{dMNiN+ZM=Y>YlL;kMl"
    "wY*X+;pIxP65+c-A-bevG!pZs94IwNZdPh>am;hwh!;>1KnU)fB}{EOKvt8<+PM_=UZ3UWkL29G1j-bp~})TEmig`h35LO)Do-"
    "9i4f*MBRGIvR0GW%q&Z;Q1CYe`?ifKC7x&B%mbO$V^!`TKsPs<X;&(bR^JbA-"
    "RG-3rXQ_S_utoFe0)@1`{TX8W-q%2%ebqhHYad~5D$e!M5*jE>T{`x+B%@c>z@b0OCU1bwMJ)A=;|fVv1)pvNT-XJXQR=Ed0Riiio=*tEz)?QGtfMCDu`tiK"
    "0`JrMl~R32a{eC_it%i671&Npp4h{6wBSTIw@|Okv#JrLGBF?^lzOL^eKPld3&^8qc8JAgrDWKC%K=dte~|CccmYfb&fWQTg6nTwis^4EVt3Ioh}Np+Qx<-"
    "jH74=lP#OJQBv-j``cJ1T-asP-"
    "k4`duH_6!g>S#hOLB8A&p3*Xu10_M#Lx*1z_W&VVc%?7eui<~3!<QqRb9DeN+ds5>esR?8rUT#dG_bT7Bv)XZ7W^Fe7w*y$|83r$E(6zL_vD$iQcln-"
    "v68rntwmG;#FoOIVx{rL{Nlg#wEaVp#bCxG;x~RR{bZU=7m`ccE|~FOTpujJp?HCU6>tp7G>ea^+^4&A5?zRU1%M|L4kVA@uy2(;LC7saw=!AvL3($Drp~Ab"
    "TS6PNLB@sV;1M6%k|9%@qs6Q58lM(kX5aaG0%wu8z3JvL-Ble`W57aY^ec2@}dMs`3IB4CT6<?`=#zOHPjpaGBaE8NkUl`6E#8(O-"
    "nIT(`6Cm!NAy|VLNFP7YP8s27F@f7G}XKpr0%~*}I1;hny5w=^E2?7#@*frRW?Pphj>Ki4YZ?Kn9e;6LX@x=wd(1k7X!%v~8w6MbScMa8JW#5RPJAoEMs<S<"
    "I#Rl|3ZEs}g?0-u}g78-"
    "IQGV6R9yYrB1OuhfZ6FwhdiEgq7CAm1cqO@ykmsgtZ;j8*<3BtS+$4}&g6vL)8hxwp5_FL$(LmPO|^01fCkC`BkCJE;&*lA%^{#fJ%2Xo5`X5gnsgKxl)BAB"
    "BR!h6{zr37@}jGI-JZ0gz}g&l?L~Vo0|1MOeUcP2kvN#{_{L9Wv(5YU3ip2G&Wc&uSP_I?KgubG0mi<L-"
    "&Wx(7pJqFN=d=blyivMVc3IGiPUi0Fg@12RVjq8%lS?l>N=z)IkH|CS~F_``Q!w;k%YtZ+=gv$i`Y0le`Z_X<tN^py*to=IMU-qjHC)1b#1k{lL3-"
    "s<@93=vesRTSXN)p3bN(PO5eU2&fFs#V>hLSdG^WEtyeTe@*YPz~ewjwIlHFs}=hat=ph$Ezk8i2y+uFj#yI0^+M-hmY2(N1$^B-"
    "?xMUku~*c(r#T5(bc#n>9p6?du_gM4f<O<wjcz=qm3BP*JD#+nrJqs<Q2R2A0B&J>gsrMcxg2zIagL98t#k@W3u<0P4Mxt@wjt{2R2i<{A^TT*-"
    "v)Tyo}a7*ssQ3a%}N_1IRf8M#>&F1<$ZXd&$6IYSf|O@=NS6VNbgH`wd(1UtfOx^7|X<_;{Z=N?W!X81ZL`nT+N@!>2C^$?HjM(G&g}iOGA#<2OBR3@MwNTU"
    "gZt>vD!Y$Y4H$8c2)ns!@}{a0TNdBl6BN9zmC9mN6$-&@|>m`{SrQbg7n^8sXS5Ci+Q<K{?<j7*v%Y$!2=OdhV?Z1!x-Q`a-N$-"
    "Dnsm(2jCO<nF~!DXME~Y=*K06iI&<8OSCcbQe1}1{0SsvpsmSfZ^6-"
    "m%h1r`Cp5H``y=jlNC;KRfaN_SoMwmB(f~;f$xx#lb!>%F|~6*xX>*@ru*W}C(Z?GFiQlLWKNYk<txslH={QQ<c$5`*&7$d@G}e=9R-+C2TX-"
    "{p@wI2V%Ink0cw@mZIF0GP&bK($_8wrGcFZ<Dvb=N76ggSjTN>^c7zM}et7)!@t}UYaEo7l(xK;<@BZQ*7Q9BUt~Z;bUToe?q<IEt)OfXRwF9|wbcDmV>JB2"
    "g+1%f{gYP89Z)jJ<zre7x2GKLS9M%*nb#^>Pa=J6L)(KFIJjxXLQDqvQH>C#TN0AusbqJLNkMDyd?i#U7B9Ls`GQ$^l)vOiSI<`d(N1V9xvO42XS;=Hs*5t!"
    "8@hEBa7%aH4g|4MB{=y&y^E`v9i5>~CWi=P@ZS(9fr3pg4K_Rpq`olo^u><;?<`j~^6kJlb)AibticBWi^H974{S*p&z#azKy5egOpH`Fa=6DX1DG^gtgYR|"
    "mdCv$|i1NEVnbAxM<v18;<YW$60IvuWedqJH++ROF^qV!z{@$w@<K60`d}}o+GN`;~FizT2QOXi)Ilc!YR2ru;cL)1yy+xBS8Ur5mEDFQ}Md|FU3!OQm*OG<"
    "xi_-"
    "=(ih?`wIzTow1#LJD*|Yox&2ikS>taLT`2+LdeALN{a0g%aDN!a~)RrQV5}H1*ZYF>6NfL9;B!n4!p0^BQ#y?2=VNiBlVoq9Eywxydti<P?s(lurL5UV2byE"
    "wQgsuhgT+}04-"
    "h5eFsA+5X|Az~Zz@CgsI>op~Fi@pV>>>kN{9>tkOpcV7=Y;S9TMcnpjSn|jX}QIJX#EQ7Hhp0O8_WDC01(HrE5`^kuhHn{OVGlly6L!Rdk*X7O<;l2zWq-"
    "8@MnHtgXTL>q+FR5Vc>XlqP!xCdB{W)F^rsDq^&}$kF~cvb1sNJ3p!1}3J}Hmzcb&oOO6+qo?n}CFPFeypj4Rj5XtoK1SKRV4jgPtd`!$$N8J-"
    "v_NNo~6HHf%3VVqir~=9YNh}gVOmSeS;?)eFGFRjcHT6@VJAiGHsz@gGV6WBC^aV-"
    "q3L5c@SuDoAIcD3tDSzACk!4<&H@m7HW>kr4F{A|cFevvQPm2k>fFWG3;ZhG}KJ)8aB<1vt&|gDjxIUi3%Wj1~y?NFDY?+&WxlE;h`I^2cRr4g$9%S4eIc=&"
    "2hAcl<F?7+bX-kZke@T`c498EIyhGr#>Bi7>_Al%j8a1YEJE#-"
    "A0GZ6xVCqmrD!JHHRo<ej1e)aBl^}}+!Hw0x8eK32Pr(%;sI1BVYUzu7jE|7!8)=c_Sv%_hH|~dd<S^g@&Xc8dIN7q-"
    "Q0Jgn)5xm|eo@9=oZ<v%MwnGuA(h~)L2EK`m@=i?M)r7!??Y5<n@<#$;6J?l>aKM@8Oi>ePZ%zY$L(L0Hnv5BUkpq)W>5_Atp?Rq<w+8sIl?0JlvQGF%e9c?"
    "a9Rk^7(CKc$_(@-"
    "Ba+YXkSDT?C&O1eO_U1{0iMdhwofOo(%z{^`%_uRXGblohG8M<Y0S=RYM6XL2wL<}bd0X<nq;Y@9hUJfqIA!d$=Mc6rbMlqewo2PtZJc!QwZ~4nb>e`%KJ%b"
    "VaN}{wpX#_Mcu{V?X^khNeJl2p0fsk9{^4csWceh_p6zq@ZKV<@)cmA<?zSUmg&KJCVv9;iMQ=HdeA<1-"
    "7i;ZdA*%4Ke|0f*55B}=qu)L{qa^>#d=|gqGrK^l)1KD#DYe>y!4BB&HwEVaB7b?+ZG}261FU9Etq9XA9Q#37pNVTV<^zf!0?e=FDbM6+UUqKpETPd(#PS+D"
    "Wu~J`Alm_6$Z3nSE)Xprw^+GrAA9u0M2M(*?^Q!SCBYWBd?>xVBfrK?kXdLVX<`zEJbLQ;;4)beoj0qI!2%@CUEClJNDlAvlq;|$Dj4WA6OmzdK`&X1UR{$U"
    "IsBmCKC&!@u}%`w?;?}6ZQL2FKO)mX-gCK!BbA}b<=KG^wjsaLIaD;n+#pPpIu$x1R?fJNe`xIG)2V(oC!D;>UAYsaDClGRt@7NzxVH3cUG+~!6GLf08pF3)"
    "hgizfy6|H!iZez18hYJOLKZMyeo<~gTyM4>In|U6{ZXK%cLaRQ9nqLyrira!xPp|l=Pqmw3xMn42@E=%Kq^)SKFVz{N}C%A64UP^x@VY&F+=1!rVc{&8&dd^"
    ">Z(DwbiY(P5Qv%mMUJ>pI8!gK?Vlrq%(uSbi$Oj6lKDhZPZyps|c(qv?zue7V%Wf(>d)Rj(@^M4%{RXRLntOn_H_bOfo5joXk9~VqjhCGGqc#*2K+hGg~b|D"
    "l*+t7MLmhJItg}zT%-P#5}uJx#*{}Cd?RHT67r15lpe83H46bIkwQv&s-z>-+!!RE9nYPq-`Le-m;QlRAkMRWz=JvV==LEd$Q9&d*JxW*(0}t-"
    "atqoA%7K9UZs~yB+L>aXK;@0LvzsP^E%*go0k&GD~<xiqltzFS2r1po+c(w#W!0|qpX!#oT{sGEz6*hX&ho&CZ{K4HVzQLYgjO)KP*c7=vwC+z@xa#u!XZwy"
    "pUFcwZb=RY|v}k<c*WYrvd&!qsMV<#qD##cT^=^1cC#~$T0*x_5^kA(=DomKYCz0-"
    "5Wa{n~#LtUQgn~pShxcwrqD_mrS&AYxepct)}!r6SPyjFBw=OG;&B(7M${Y$?hNJlM`(M#J5`b^45*-"
    "X<|%n3XM%ve@3QI3tVIHF2Ev6a2J%(zN==uEkO@!75OfG)A*<?yEt=zk%qxLy&RsLYz+4xZI{k*X;bIbhN2=PLBXYVY?qPmq!bUXfQ~6gcJD7z>n;G-"
    "L*3d%3j~FcHR1&n6yx0PGNVJsQE2+hD~9%B*!o5`AGJa=GCw4rQ*5$zCF8Y-"
    "wrUZ(#YyqhKI`8213M&Ntq1ej^uHpokqZLD?mcNioFO%^Gg6c+l4u%(9k(16FM~_y-D)^Z&>N4#aheuz^58I-edad&`I?bnBYq-"
    "fsom<?tL9D~rA#ssZ4QN)D>2wJqS!@P<y_t{Hnue~Y_gi}$Hj&xhc`zkz2$Z6%{t%Y$9X^4A4TVw*=V20A3(9Ase+CPlOnZZXi`YX+kKfdn;3E?^7zs-JlJ~"
    "73vy&RKCOFH@HxqI4i!$7+fmURY-|A-2&xGi21f8r5^P8Yw9fE@EtKktX-"
    "940hFCUX5)TEpz$O**50#p%XvWS)Drmc~_*P2unt6Zu3D?74KPupRME8StUwqv4uwMC=a$MmIOrdm96rh}($>=K5OeP7vGyNm4NWbL*P4YwN;NR|klqNO<Zf"
    "d2D<|7VESxIw}Y-IaTcTkQ%n;CfTUpfc}t(h6pIFL?yh1q^`AXS7J*ppU@?i``G_UPvnaUWg_k?U5r{O+RA#}Yngfom3m2k7Hyt(TcccYjVus>-"
    "4IR|+TFZB)jgHw0InXImCt&qE`Sv<H}@?AQWr-lsBgdx}wP6elB>j%1F_Qd`&sX{K45a5APmIHXj<MDrKZb%4CNd#OM)tGsDr+#0-"
    "pdwp_UmmPa*TVO>$Mwka%l1X-MGJH5~8^?2niju2Si(C;q$hLpa(yeZeIhKR;$nwQw=-"
    "94W3Tk<EZ}NrTToF^B5gZ_gf8!jyVH~Z{bJM!LeAhHtuowKCou60~Y*L7LTGgB2uVD|ZO7t1PXmuVJnb?yW=pgI2AZ5DN!YS|O!`DkGEap-"
    "O%Nq?NljzzAIzuAeH<Ogg71)l=hr04@g4aMkf;~-B`78KZ6h{}bZMXFH8LVhpmZsoeY;tz!06V4Sc>*+Hz3i72F<T4mz?L_-dD4+>ZS6g)pb(<fH|?6AzI^r"
    "AB%e<9=xwgOGa=oaJWuvmpR_YLnuzZxdgS<BsQ#2WwdF0AZ*}8SMvg?ip4_&cbCBhcb`G4qk=f;^z1Zb+;8`%TbG}%d43v{XmZuV9m_nW9qhU12?<$7Y8t%t"
    "tQdkd6tP}LDSbff`a^xpdj$2}sTf81&;EuTm9hNZDY~Yj{;+!xFhR~uC(T3$`3K5mK`kBfjTof0AZg{iTH4-"
    "sUU5u^^Mz&!NnyWX%h<8f}hiu@!?!yat8u8KqC7q^cg90~`B&cGNbuzqtOWE8_9t-"
    "os%agZl4RtgOnS`_v!Sx2GN7@%oHx9=`Lq4~p4>5N3DBR;udasmSZk8$2e-Els;FubzG@%Sk;qp@hi2uAD{fD3Rf!#dHt=zMwGzT{!9Fc!F7*|7=^P-"
    "plnP+Fpr(1McWxE731(h0R^+@tKWhPCcfQ18CLR8xct6z7tRph8zmO&r-=2v;5yL{nrw8|3ngwO01!ZV)l22}pO9^v?3d~cz<n22%6%rcj-"
    "PsR`;F=?+B8k(4?Kb2QX80%&UJGk}-830Ubgge5xi`eVH&fvKhOs`76KD(ggHIN4qP114?_x-jT^15=iQ;joX)+CY6;H8-"
    "n9d}0OU+JxwWzw&Bx5@!oCO5ilI(gW+CGNbzId5_2Kbsq883LG#4w@o##SrYAH1?MLnQc^wg&^s-"
    "xX^s;_MJkw#vv?;2Sa{O{9D3LKfix{TcC?`v+UYEy2~C0&p`3WS*6Wok{yX!*)Ei19+6i_`zpYsn--n&$BUD$(0@x)V6wL20NJtoEaL%^V68`AU>lzrpS>ll"
    "{Crs^eY4f&ALgF^a=B@L6ie|~$&&k#-iuh<9BpbCBs_ToZ}OYn^xC47Yey_HT76}C^^8r`?ilzM#hQ2Lg7Dg9U{}N^hew7S5|WHh-"
    "0}rMycPRWhDsHDY`Nf_RZeu6ON@Z&U7K)<dDH?HjLuz4q0-4hsztPMwwi3HX__Y34SBCFrd+2PbIyU0D1pWrrTFcT2-"
    "d=@#HglTmuHEXAvFe<(9jFAOvsq&FP1gXz6C|lZFi9)V(n58dE$Q1@V+?^vyHg!-|J1Q_eY=XJX`Y4^P-hkd4Jn4AU=xxx*N%H98n{TBL$KgN=|yL(t@1#-"
    "rOuac*f?&w!^Ixj9NrN)EHZ2<SWp)tU~6rD%*CDqsZ(%UolSTF<^~NbFNO_PG_(Xk)_IzJ6nTU3zv9{Jnx~rZY#3MyeKjqd)jD=I|OCh&`c@Fu=Nm%lMgvqR"
    "Pq+lv9u@dZe=oQlf!EXLlByd!8a?hJ!R4eUD}M~wydlJ6aL=xX^+2u(^CAy&-"
    "&0|+V8bu*_c_9V^#LJdAvs+Pi}p|BGg>H1tZ4xl$W;P&Kw#G+u2r)nS&E%L4_vBPF?JwBx>^E$?PiIDxx|<hupwL%;Jr8<@I$rXs_(fua1p0f`48Hc8o|7N{"
    "FB8z}^J?4CM2bpaKIM3ux8NZSoGQ(IDM;X<-7;naDWTOS#z87Rt*T-^R{N$V#-c#xLTFxO*KiBzDcA0lOBdIi}2;YhYGo-sy&&Dbi1yVApw4CR7g-"
    "vl<Q^@@FEf`Q+I&6pWq1XS*nLcbip8W8QdRY3X!jO1)2%R>Pj#mWT-d4rY!PWhW%@q-"
    "#VaS><mMEK`PO8GX3T2+^WZdeg@I#j0>Vu`%=A>8D(<_@SzXF=NwUwD~)jNq0;!r6aGMrC^KP%Lt7LfBni2TvTnHORH`JZHD~ODjM^uvea_KuNlp~%CVN4LZ"
    "A9^ZGGKI=P@}TFO0{aB%9z93`iHPaXl9KWBL_0w|MmIh0P|gF1{=J#)eFa-gACOeU1w=+A{=bYE9vDr`7NS>ATrM(^#E$kl`a<<Q&U*Va&I&ki2y;r%xG)jf"
    "?~+x+5l~K;+7Rfh9ysXbE{T^~jq)5G$an45&=e&e-"
    ")SZHJYu^KUyv8FHA$1X(_>Cq1wWniSYeUtwGsh>h)NNee5Va|;m9VQIsxg&KL!n=h5Rn>~nXbEH34L4ER!%yEfm==O_8?e_I+<F;k+`nz}EzoW)pLr3qmnav"
    "@>8pMaqC)!IqR_MhKr8T5Vt^t5QC&#Q89r4d1b!t0$^q<4gKFH_cc}AWR<jOrfTAAHmIC1Dlr}@O%{hb_3Qj~lg=GRa^MBAT$eFiZWl0aymwgp&8ro-"
    "+QC}Z2}`l%3&kd$8}r@~HZyHHPHs%NEz#;L)hj8^52az?XJBh`fNFD$Q#Zv^}>g8ALxWS4`<Ga`4Xp}gy2q0rCU$66*oBXOOd7h{hw`YdXH4*DSK`62hsGmw"
    "BdoE5ey9>&=3g%X)z*T&74w{B$#o^^XS*(}V>4KT>%V-"
    "GIM&mja)5%;=lpVZ)=+Is)+?$4Hq#K$d)`W(wfV&pwe7IKhH7u92acX5h&Vb~4XbA#*xthsT78By_^2%m+DsADypJTf9FyzA}9;3%2-"
    "Ube}Eif2wjyxYLqVfQoWn{&b|n!3yjl49efp4qP0mUHWryUApz94Q=xaW$DIE!s<~`E*8F5)?Q2?rcFpg((>+JV(k?_0@!>K*5Tk^#v>YCKjEtE(Vuh2;g=;"
    "SyS|Hjk#)*C1?tK-=jEoORco0ckQq=u=e(uEAr<{h4$)*xx02D(Tp(cwCM$e(==2kMU00A;r!Xq+pIIO9I_oM1(3J*Cd|rkozd_=S699?K%MX^I-"
    "3IfG8&*sep;753RDCaGmPAxVvwpS?;eIOCMHlSuYxu*=Alj(7D$JnVM|DfwCnAxu#J_FiRM<uE;jiIwM}EQ`%-"
    "T#rM3JDjbbyIpC!Dkp2kC5KqXoinH(cvwgx&iH}4&>B3eXEr_Wqb``>@)d`o4O6=2oUxgK2hjbm>sAM_|H(ULE&$vRJQG=m&QH^95RK*~?N6{mF|%m;>vIL>"
    "?<uQdpE?BYsTI@m*9stQ*1;Jo$gP>9aSA^urtt<oZlDPeH2UYOqN5;s(1O*p7n>oGuUVUu4XZ+vo{8j0DYZG+6a1z&ZHE~@PM6)H5M!<Y*dMt@^&*aY1tNIH"
    "Z6JuwBzekwQ4a0?qC7|wH?#joq4-yt0FqzH~Bxu%m!31ElTj;Jfr(IRXjGqI)|TlA5U``cswNOQhDwy^^OFj3mJOyUaAozrz=F;tlhW=sq18-"
    "G~WK?|DGjDL4g<5gm40|yoSGdJ76KI-"
    "_}f%~_wdT{r?y71DP^gB)b_em$9rsh*A^d5YfusM{Ifd`#Arksb%e$PhjAfiZ`ECaZ2v$}X2d%>4?4~1>|6!$k638>L%paRyguo}x+(zpi(&b#Z_yq<ArUWX"
    "L?EnE&6(-"
    "|=?R8fTLI#SZv^sSD^fvp1Ucq)3_gSM`91DMPPks+KpyXBR25l6zX&V*@hbFvX<PC<}YQLtClu1>7xib9A7xp+OQG!D&Ss*e+^N8;z;iNKnyA9Rb1td|_lDL"
    "KYzkwW=AUaTSejLdYL^PA;e4^oBcV&mCuoBVBrWeio@mb8yM<qQ6<L}W-<aE|E5+U6W(8-"
    "1ehNfd=N3VSN@Iy{=NhyQV@uD@B`_AYn$1Qqs`2$q)meT%0=?==gox@|^ytWU0k!vA@5t*vQ5h%l(UJ&MkMc6C&l=8zapFLX>LH<k1q7k81+&@~wq1{?AYKq"
    "h6w^c8asddWDq4oF?5<1lLR%;@XPcDn&YrE%ga+sK0<F%4W$XxN6-"
    "xuM@kOn8Lt9BPg(8cW)96v~s9xiL8&<@vXH@E`l!57@xn4sa{S3aFdWDlBY@YLG)1^&qn^Q&51THw_J4!m+io$2{jF!`v9PlIiwqafJI9;szBR1Pi4dwl^r9"
    "8D;cxmVMksRZm()NQYf?25D=OPvT8@F`Q^QsYbzBD=o)BzGh4*+=8;jAO(zYzY(QosyS5nooYqeC9giG%ep_;uzaGNx`7kl@Vzm^^J#<6CA3y+6zq)@zmvvh"
    "lK-"
    "&oNSp0GANvU_CvO`4pA93@Q<7<MlA21;v0JxqoWvxpr2gKXSpU%pyk&j=%d$88{wK2Z>NW1LhEhOg6b4qG(48h>LS(EIn3W(E>zNAO!g;iVN7Gr~LYIa2aze"
    "mbcoabrVzBWnq~BIquc^p$O_lp+W7-41Tp39kM){plA_HiL#6r+T7a}fhO=Oz)=v*Hh`L?4<Bx|V8GGJDB*zM$Gk~ShtuRlefW)|a_?Ly=-"
    "B{F5;MllFqEBxmP{;)&lvW3$fv3t7oG(##ap?-zMOAUz>*qCfv00a&;8uKY|vT+*O;=6S=dI)q-!<Jz|U9c?Xp?Cvf^b{XA;mEXJD==;;>_XAun-bpO>>4%="
    "S%u@Ko?y7aHfzp1pNV2m;&Ja008e=t)Ass|&{J3>53Uo~s;2PCjeMbuB4L$mo!DD>LRA$r?MM&Kf`4Aaz~6qt=Jc-+*z&7)U%dOXS5JbzPJ-"
    "(i`viZGABD=sWQ=%Lg@an+rDA<QX~lLhf&1fqryBJxLvviuEo0!X!=fw;o-"
    "$UkmE@zI$dum2zlpAQp#C9aA&Jq*K8NPXrhn72SJe2V%G~5mDRvaiiK=Yr#Cb(*L=DsTMq|~1yuN&BFPnwQll!t>@;VxX+fJl_dDbk-"
    "%dx=$%#Rr4udMz#4}tfRWO62(pZt>GigGez@8bNSlDSv+@R~vQe2q}(6yd9Pgt9B5XO-!08;!HaO*zzuM4(OyTP?*`&xlum9Q#ds<j-"
    "Gz^X~t71wk8m_B+G?`2{(A*U9wbNW>yl!F@^z&SKrq%^&fpwP}hzwapp41s_QMdXP~y4%sp$%Skj{kuYozSD1n@8>;XA<hD$WsFLQA21l$cy;C*vLn=_q?&E"
    "0x;}v}wGZBpUgr@YmDKg^~3L(KlL}`RaYj@j=#JuC~!%pNcN+{}HxCc6;`(f117*=ViFS%~!$N??9mnuB-vwT|;f`cXj+_rh8vHM_Cnv^ohKZW&Z$du^e@7J"
    "rh{kgJUmM&Eat~1D<mk_W9&s&*a^Adtcl+%F1Ks`9KfXj|@wFVN`MCfF_x;YDc?p?FY&ORAX*RR{fXSQ_)uSaQNy|aZOoUSB^{Jg-"
    "3{CUhsQ%uCA(w?#Av?FQVy3Xg#ZLs<30<bwZo5#dGP#GqhNqT8y!VrzghcwG1amkO>H_eUk76k>7)NK^bQABHv2h2r`uOGqVPGLT}?XcrI7zjN87&obod<qi"
    "d3nmd%BI)53(}>{@ZqLlbQXS4ECSkk_0d6%-W|(xPi-MN3VZ6bl11?C!b#0BEAqKby23*k~mIQXa{3+YkC4Js%{mHv8UVi_7zWYC4)!&bDJr?2B8Vn5^YfK+"
    "$to~94>zv_S+gct%;wmtog;bYl|M~$TnG9vO7<JMuIRC4T=0i4R#D5J7jtJp7Ba0{kg(?b)8Yn(XIU{GMG8CkQt8L|iBItCXtA;OW^UYFdn%uGUFg|WulKn;"
    "VvPq)iQkiigK${v-@pF!uge=wOW)PrCvjnf%LPL+i!X@zSth-|E>>E+&X=Xfu)sQKr>GV02BzOXF14eMY^}PJM+X&+I1a+J9aZ;wVk*`Tq%3-"
    "DBTek;8$}Ggg<`wi4nh|wc^H6|7AzIbm#uM)xBiSOwW2vNYM1$6H_&gBaF2!xr64E$OWY`Aj&_8z2B`5<zN<^2e#_i4cFvv~>79}RLRiy=WMld?x;35PwSnu"
    "bESCFxIB$*$R_74S|&Q1(WZ4tW?%#BgppHqc((+uH+3tGnVFWbPkJd;1jGNA><waNK3JW4cqzrobWS;AT97g_0K&9!_5P3`km<sW|5ht_4ed&Ra*J(0~74ld"
    "g@JfzTUB7F)l1@5sJCm9H1#cCOnShk(6OA2oy3L&TdgeDZ0>507-"
    "oLsBZv9i2sk>n|RgTeQ$DZX4ec1E6CMzjNBV>)fViVi=FzbXXj#%Zp_%0zxk=AzAPEo>`UEXi`PD~H9xrGbe*l}Z(mdmO3pL8(<vU9CJ>6qEC|hdc}!16!7S"
    "pGq@!IZUZ&;r<sLUk;0pA@sB97Q)|GX`hnN#xQ5MjnyfUt~yc1oJB?RzN9#Xh%Y38!l5Y7;dC!YHpg=~t#X6=n>NtD+&RwgzIfGMeVEr3IEz$EaV9i_zVGL|"
    "MTGKJ0&m<wrR24zoaNKAgI1@=u?zLC*CD!&`i>gp<VdrsaqL^6#ndEmbk!LOt6!t}bOawsC=H6!vJi`+l!C*;yv6NWF4XjZ^1E-"
    ")L34LMBIe<@&JHYcWpuO?m}7)^sPUxmGbA%d5Bgc7%`Rta<H(uQT}w16L+lFY^PQblWKUx9j#0WXYO{#_9?rm=b?0po(YPjvMV6Qow)kU>#?RiLFj)8p6*ns"
    "aJ&&=`Aj0*K%>-RkH<z`iq%qra)?%>VgF`w+J4JzJ^ynmRk6=%gZGI*8aNrWBHEO9}-|WqM=X|pF{Oa*}|M|LTy-m9fwZJ#aFd*-"
    "&KoE4(4n2VE50vrfmNs+xxjS4AtcTT$(I0)%&8Lz6)8IerR{D$RX#?PfheI*7#*Nz7mU2DZA{Vd2SCmAU3teF)dC9t8`LI=Ew@haAbn7)5+m8^TbvA}p$<!8"
    "P#{o@368xTJV}USP7`tqbI`KZse$QsjYyjd7h+L%y-sqp+_i?V)LeZGFEHP$?tnK!u<?}a-kon_xKX}FRvya;hE6<{^wYn+>2n7dhT-"
    "_4n#M3I?0gZ#o5pTX40$)(o&6~&K8_WG`$~r+xX9a$FHI(N8VI()MHF{1eklU(=@$9$P+sTl|5h;UHw*GnJgKtrSLn*=lU&}#~p4$MKjQ=@MbM5RNKxA8MRf"
    "0LvBv4vu=(e%GyH~V@nb)uoNc6*w<a8J4GtGAYJFd&?J$rnb$pK@dTh{&BZqtp0P2C!*GCWglnXY7?^qrSl%O=N(vf+Sey56+*e)9N_KYP^_z4zO)p)_3A^7"
    "qz|NIo@9{u&e{lBED^N!YnCoiq8=Nxmxb#8_!y5LXyH3``yW0sjs+`Oa+YRqgV4s_-5t^s>GvJ{;2JJ^SyWZZ@tt62#h({Xm1-"
    ")jNia<@Q)CWp$po7guc3{X0w!rZ*GrP1p%zKT}Rm+Ag9Np4#Njr3m)y9C~Egxz!E(_unu@u278}2J@+<ESF99=-{z%J(-"
    "1#<2@^)dv{=yz3rU)#r^S@U%kHC%021GqhP$<)r|T|n=Zhf9_vvT9)d+wWo_Vguje*QyqK17-"
    "x<^WfI9S*3+kM}$TaCK(Gm@rn(cuSji^0*SiL>bt??8dE2pV^0Hf%es!F1vwqplHb`7VD_b+Cw<YSU$h%oceb7T@X`xa4r8hTKJ<QSHZXY+R<(@w(6F|MN{E"
    "W)y~fk-31Z%Z;>tZNN|^y6MlP&Qm>zRMQ7Ri&M}$WQW?&H=oF5^%Vt#8B<_7-"
    "J`o#h8(if?KDA(GdagJ+SKYR_h;r)`wQ>yp6c;I?CUe(%fKODF$gZ4ofDdAsZ)Wz=t5>c7uIf5g9$|4SLnhK#%ujL7YrZ40j^%or3Ucws{sgt^n3-"
    "Vnj=*qdKo_um3N~#1ux5;i9D!bx<i!U=K~UE4In3cG_>Kft!S6nhBpuM3Ke2MYCWcl!i2$J-SMVM%RNJ5q&FiCIv^T99ya<FY+P@X$iaRjk&r-"
    "r%9V(anIiT&E=-6yx@=Av@c%+@^`Z5`FW<;`8L=b7g(K}zmj)RbJGz%)2B)heuh93#8%7?V6m)RGSlA_IJ}U4;=3ad?y$0zrEJ_@J-mJjh6ax1cF1#$-"
    "n<3VEsJ!>vElX^-f9LpIEH9V&5!)w+&ZC9y{o9g24hNEk6yUCJ1jvYL~jQwn1-"
    "1`<%WTINh9`5I!F^qrLywro0yr6w&j4Ls>CW)DYZr~pU6X_{Zpa5qR_V*xY7k)LfRSgCkXqel4dmI+S3BOodTDjhM}uy^W{kvWyHU7C>dnWB{?ts<p*9xiJv"
    "E(R1FY;FLU#coBJvKdHd=^pZB3%^tj@$E72lV8lmS`Rl+~EMyjWRk%H)613n>tBn65wWA5%A0|Pfwlit^8;gL1K9mgPlXtSGLn>?o{_GlMX!2IY%Ndb{%qsD"
    "Qg&EvE-1QzNZRaPSG)lgMTNa1jef&l@7A+5*Z4HxEs)7cot`HR1h%E5Gw!SzLTQi6xbg&&w`J15N$1~d_EG5r@UdoEiJkA=!mvQ7I%-@-"
    "%~gce#SLwFol&*U6Bh6QWOOdrqYyJ;R5@^U}~N#K0osp{K8gy2+U>iZ(F-to|jus6<@E}_Y@1#jaz91OU-c$Ub-"
    "e{9LL{_r;4HeXhk`~&yBmEAje@1|AwXQBF~`tdip5sdI;A>$*3ygzTARC%|rVriV^>|BCn6n^MTi(+J?V&x7gCvnmmNqc_vOmXI<c<<q;8J(SjDI;k7pL_27"
    ">*KS2|G3D%|9ZM!epEQuH4_XeiaSkd#U>gXWEevh7VRdTKL`;^&FHt7#Vp}~R^k5As-2SIY6t~jB8Sw-W-"
    "?**ILD2huxWjcLjgU=4I)*~OG39P0(qdx>@mr2>+Ei^g`q(w3%hd8;A+{j&ARw9!Ia$B_vT8UXoC(@1n}T4U5yQN4W8#T@7czFky8<us`<%hun5a38uxH6fx"
    "}`7+1Xi{Q1#>{K#SY8{Km0e$l^H7FeQ0%5FwPAM7>SAaOH<0Fxz4bcJ?RD3Z*?p2ARoqY;NIkIgsxWK7Vs7Uz(1qwncaE8@%f!KIOYwkcR(d!Q{V{OX7!i)!"
    ")8+xztc!eU77Z8aF|qVw5He$az4mcIKTo8XdZY!nQtvxq5^pJQ1_PlZu3FDH<OXe|d|I$uUZ?E+<5b@KkPLdm>Vyu%$67v%S-"
    "yBuZ=ac<L;?4CLJgtXymZ$WWxXYWRkYr%K}dN%S-Sm(iPOK$}%bD=6|epifT4i_gap*%@gPXA80K8Smi9aA7*}8j!qsh+rE!%c;9*DnS-UzNs<DI(IIYGdKB"
    "Fa%>=Z^7UROQ|wi>KU>a5j?^R5!M5^x4$e*$jl0J{RS8Q^qYy2W?IUED08L@6toc`sT{~fiT0(q=3-"
    "8(*YkM*$GL5f3Z^zx?hwcyLF_|C3I#vZ;5=Z&=|5tWqIhSPDb)Ji!BY?9{8{w%C8iPk*K#%}G35FpUG9WjSJNQ*FRWf0b))bO6a^5(r*^yaHx*kN9m|1^wZ`"
    "^Zsv(~o`Pz);ube+kl6Ymcx*|CZGT&nQLA3I@_btzB<TP6YFdVqDmt!XL58B*Gd_7&w(?xn#+d1l2Vn$+AdO$bB5OH5Rv-U|=;FzkJ&kViE+M5X(1{X-"
    "?LTmgPtZYqwuR=peaLFsx>K}RmM4)0wRbmyKeY)>mS%wn%6TYby~@vny-w{%pe6wnxc@P_>+Ls<E@WFk6u076?x-"
    "Q9FS+`r&4{BKV>_7Bi<_a|B5+KuRqj0It|ZtLPG9f2m{90q$y;}ki#(x2g!r-UA89a5I$rYZSt_?A<>QN#t4tZz7+r0vDQ-qcMX3jzZcm>f4aWlK`4^ht%H3"
    "}r?Pl1!_DnLRu}<u#;okc70U@oQeD1%beY7iVBRP}$U^VK*>eH=XG`iy^t)lZKea?S#;)5x9>T7}L@k$s?&Pnup`Hq%4W*Mx#r~vl162$F~Rfvr{xKde%7>+"
    "aQ}0@)g?68$-Vu2g;!*ofN3?i%!{Z|IW{xuQeW{?<8fUX0lw>Zc_?oX!sUqsa;e+%8^EDU6DI`k<}o9HLPd@=!<dW9J6W@6&A#S%+WLyxTxe#&-"
    "gj)yb=bGQA7loRtXScwH%x@)@HghykL_%#71>~IC~=qqzF_^l|s3?Clmux2u-Y9l7+bc{Rm1<d(Lm18rMy_qtMVOlBV$2pK9Db|8a3-"
    "0NE<z3){xTbO&i+2vzq-<xchsD7(W{wybCyWc5~dj}@1xHjKFFNZ3dAOAu!laiok%0gi8Ez=l*r=t^%gC@ukTf-"
    ")0l2_r{iXTyLilB|$AK@GQr&tlI&w`=X<TmwNSn9wtgsBsCG$-L9q(iC_klUc_%Puzr5nDy6a1{Z4d%ud&h*#z#;yiON(f1M1!d-"
    "$q9{a}{xS6|PAfBfP6vftO&mt@@7n7N={20~bkc)RvgegM{dm8nRbc13*Ro;}Z2CO}>H$g{ywM_Y02LLW+izK8N)J>sl^kZ7R{iow+D+d(TTnRY?<yztyacg"
    "sO3%_@!}n6feH4X9S&e{(*bJhiJ+9kIYn^pbD-(?9-h{eQ>Ff3R2gD)1n3aypN+r))-"
    "_)I;Oq?Q6p&eI;bhgdhjI)Vh4?m&1YVhg3=YY&?o)C<kSbzUcEYmvhRV%CiBEk0mYUEzqzrECszlJt*2r_}=@KNqp@AW-&o-"
    "l3=qrAmOp#9)&zQv@S*L+&>_uQ)^2E@Ub7S(OxyWM!Vx%0pm?*EqwlmXtg#djoi;ommVb%QnY=PV0ae~W`;x&5$WbS2y0Ww?3oS_OOYiDrwMsEC|-"
    ";1fr6vIdog!o-qh`16+rkGKIK36_kNa5^YwY0<uZ%<-eBD)aQsou?1vRb9izqYq&ye}PAPW=TT~E~iSus;{6_FAF)D-"
    "r|NRn0I5c4h?p@tPQ5e#(B+dW;Nk0O`r-"
    "Ry1n8@l^_bcvx>UNOn<wj}ot!>JoKd4K~H{v4YvpbwPUBZr^Q2<M4#^i0LNTtNxsL&MPN7|{NSyjREXRN$N#sqJD_sIPEkNMgj?#I9RBMy$)KKicGCSEF0r`"
    "pr#bA5P=@!qYYSB!N^b;QOP6K@TuIu*~@S#KKRNXvdcfcseM82AEV+?ZL0>D*F$!lanEVJ&LYOUPIwijo)C$pxgde>ux3RH2@v=`iF-Wj!`)15OfI=ccZIN8"
    "&UDuTYt~KMT8PZ(Bvj5@IPAe&cxvD~uFg%!PJSzg1bY1y9&yi)d2JhCyS{51w6xeHR&LdI&Az9w(K7s8H3tk!H9`#~C>VbYG6=oiHv{Nit_p!xrXEoby#dG^"
    "IYE<!+u7rZ8Pj+p{IErd$Av(9=kHv0S<QE!!{twEd^AfBug@c01RP?YBf9p4Uthl7|6OVFf`L!{50=i_nrjsx&qbsP4VnFcD*tXBUF=anBn!V{>K>$vg$%-"
    "{<3EncCz?-K<P}T-R~Go_-qCE+Z@_x9#Ns-g93e12wPesuS{id8T*Wh0C{*61^8-"
    "0s1Bk9wDYxbc5_FEri{P*?Ux3fXsO1ttXuX<~BE5AMvA@XjE}eK9~F;o}M)Req79_Z3Llpo=o#d(dN|?v!={gt_Ug^ZsanU>D7}DaZr8IQV@GMYiy-"
    "91<%%%G=<ZfEL{LnSWTFQGi*ayZ%(0QbmIQ4Gu~oI4n<B@{w9^DhI^#62dE~<^)!7+(X1(4BobU?*+8kjP)mf6QI}$@$dNmXu9$~ZabEPr6Ccb8S$*}Wm?5a"
    "fLFNwZ?xcVI@{{G$*mwnZe)%t`1Al-r@BK5i?6G`UJlAUE?&eY-UKKSrtk8J=26jjlI~!2ELW10>KHc$AYNwu=UZb`4`QO5Jj$0Tn;=-"
    "7$6e+o?$kB{dg?@#WQV&l>Z^*S4mUBzo#fN_=zuFZDC|-"
    "uwr~|b8xOhF;?P7%y45cWjl+{=}&X{*Gg+h3L#Y>&xb;#g4ynImclmiz~7jQY<7zerA&)v>N<$51J9%N~pAc%GPmgDG|=ZNrBNn(>RFaYrj_KEn2Mi?7biK2"
    "WyIQsyzD@R59P2T%P)s&}Pr@35uA&jo}kINX9{u0<VR%L_6TijCOF$Ejp=8##u_+|UgmBzfRjDy(GEl0r{7#8xAj?f%QLQuBm(_)f)^A*W@dTLlN+CEsu;pM"
    "$j9&1xNYNyIqf;}aRE6wjxOo#-t#jco<HFESF{^GOgZ$DnUFaPxWzxabq>1=D~gH7q`p2E9*lXHmr@zS8Vq&Q&-"
    "?`enFJz<KgR?&y!NlryMvMQer=Whj#Cln3D{Yr=)AI<zo@kzH%5D9q7Au@71uuX473}Ib!5xyUQ73++6=66uKv`z9LWb)}I8+kR~&aJ!2d*Ri5+lYMa&Tb!N"
    "Bx@+{vL%y`O~eJ2upo2L;B*Ry2t)8=Q?>l<>Sr%B_CrMHvneG?*q&1r)jp8l!}CEK%&y!LhyFB$G7Dc6@mxjSY@C94_!zHOD2m5V>tNrK)Vtnx{o)VD&;QMz"
    ")6U!zc|X(Gv;Z?7ZxC1(uu(Lj+%+|5;<i_putI$EwzMd`=0tM}&Bwkvw(DV6uD4gGle^b|eY;>|5xXM4IEx946xD_!_7u>C_0)%Zar_Kp7i8l@<hcu5BQfk7"
    "=H;=-oPTPOXIFkDEDnV{gOou?4?>7S&XX9f2Nu|U%)@!A$u}4<q~8g%iA}{il+C*Ale{>TB?K&}OowUgM%(|nU<6o#GwI4N#ll>wc@vC;CbqQ|-(--y-"
    "_WRFHzt)uDxDij4P_KhPQ{w-qV+L5ONRweDByPIOc-t}&gF|-"
    "nkR(xv=9AcFdpK208Ps}?eq3#CzWV?;;2coq$3=QrKCXRax4#+GZ0TKv}R3^kZ#2?3Xb)Hxo=Xc^<B8~%p1t0vm6+e(o(yk;<B;|JB30$ZSd-"
    "ZnTP53O}4a?GBrhIE$_Mh=F4wB#EGv5&^}xGlNEan<eB$m{Rz3mD-Rhim21x3Dx_BefjYU_1jBDV-"
    "FP`PU{FUMis;+Kf956wL{;_zCAb)`)Vu8wRs^3Fo&beaE@RRM-69YVRSN`eKW4S)SR7QJ-VCTH*v^*3yo_Td=ip#jzsI@N=;4}BOH#ZrK;p|!U)!|jKKO8&K"
    "hmz}UO+6w*W>aA{QBPR@I}}7;Nt#sJ3%zw_6VN`*DXmeCoQ4d>XLSO`er~HoG{(Pdv!9}p20}8BN_Pzj{VUX-"
    "+~mp=$@l96i+#{AKS>E9)I#L|Kwl%>g((9Z@*rBf4+n7zWny<e}26x|L)_i|MJgI((yliy&IqV^KYJ7^0&Kx{g|)IdMwAE5^kW}!{I*30;!Dieg5D<Otr^bK"
    "Z)wm&BbljbIU%>P3@c!_QS-lik9exLWZRYZaIlFQOn<E#6oE_1b3ULNkk?Ygkr($`gTjVJ?4nQOB*lwFQN!+B2=?T<Wp&XeO!8f`091rjq3BB_2;XAw=fvSn"
    "+Aa6)#^_CYq3Yxo4xz|dQJPIzNg}Q8n>_Ec~EC!4C>T@deI?VeML=4hlX=30xK5E^Ufja1Z)vH_dg%ai^Kp0f0Liz*+W1cQV*poQ!GQS1ET_?i!tWxvv7$W5"
    "XzF3J0yL8mv-"
    "`~B(*+okIwC|{d@&X&Mry9r@+)F(@EsnS{mG8(9~*vJ!JuWqz3Eo?1ST3OcgHX2dn#{rtISRPNIONWjHOAEKe30?1q~(6iyQFJlS>%QSC^nDSXFnFMqrJcRO"
    "aj0VVKsk1fE)*w<ii#`LxSz{&epUyqdE{m?S<t6z=2zW#>mQTT;mh=V6e7wi@*3t9@H#%Oe7(PVXFf-"
    "d4C%dnuVmO8Mv!^#P2Qt06lh4)dl!I0&kyO~94cQdoO+M-"
    "#7rvJ`dwX`}Z*;i#37dODTDYvWYI;3LQa>b`RhSZ>L$~4UGjr+rXaBk0<sxkWKh6j3Jq!<SuS$vt;d0f_sb{1cusaUEUsc0DDa*9Z@tS8@kwzh|%({KU46QD"
    "n-lo1YyT6fSk&jgZSW+@nuCBta80_ak8JbhW%5VJ>M@?Tb|8mLhdlz-Shk@sMnshV;YGM+@rx`G<xc3q`zy@=Fyd*np>`Xw-RR9JS4C%IjVx_#VfM0|N1Hk1"
    "4rS0z_8#idBz99GTDdrCf{CcOC<E#Hi9&mnUe%DI}C2Ey9)gwde#ZBTiNULy-I5uzYMdCexK#4+2WXQrNCwq65iGt$a59N-"
    "#SDkL0lvn(^3H?otBEk>fZqnN_HZ~Vd+$qt<fV%pMQ%)9Jcm#o?xGsuopJ*8+YrC5{%JXNmCO)+GLsCbcmT-fd7!YS<CdUDz#h-"
    "E)R%a0V&dwIY=K8fG_fEn?tU-k8wK$lkGm#e|3@<-"
    "PZ#GSDuxpl}te;wqm;C2+DWfyq=pX>CYUdE*za#YO68wgNBqn3yG{3LERY?P`*Ty<OQX9DhP5Z1wfxdj@!vgc_e*P0Wf()vR92|k;JJHmoHmT2lm<0@@S#W%"
    "-p^@KOVEa2AYwQ-ibGG^dJZx@;Tl(&90Jg6#8X?e!}0|Uf6pDuW2ijCpnz>k>*0u|24GdRN7S;1P6dhA`OY<JvrXY(H_u+lkGU($+}oeny~E~23vHdwrO;mH"
    "<!$2qEFblQM`t7)|x$CbWoR|-mcak>+$RY<1|16Q_Xw}-ohOU*wk?850bZvZ`)m}9lWKi1v~E~dw5lvueZXLCN1o9wiL1+@ew`LY8qTPR~5hLsN88#5h;^-"
    "#_q?FW@AMrSLGUBJ`~$A;f%LRfU|=^I`y>AsRsU1XlFkIt|?Aqs_K#lE9~uQ(ie%-z8$g1h-"
    "Iad0wHmEnk}(PHL&=l`<}emE5$E$r8>`p=$m!%yF6Vt?+8oZ~~X8*v{<Ag=*a4An>pL%Nrnh35WxnD^4%7+;|HZ(t#cDm1+0j0atedljR=_~7cf9A+eU(l+b"
    "z5QF9zl9Z_X5Z-^6bT{{^N+&hr6c0M+X27VoBSpto+6$m$i^Tz1JoABO+-"
    "SN2AykZZxJpH{ghwZ!cEh_)gRC?=fw@=!DIB*x>=(ly4zD*B57{a6PvuOl*=7S3Fs-"
    "0~KkjB^Ii&ztw8E8Z!$x4b8b+Qbq6Z*T4#Z_4^a{TD;Kr51ClXc<8Txd*dQjapglUKw8wY!iQ^BL%N!H_43|7xAH2y9}NOI<Qhyk{^(m5Oqv1ClCYz&oIg!&"
    "E-"
    "S!dOB@iTwJ`qH6R%MkvV5r{=HjFjure4)V5BA*zUXT{(QFM)Y8R$wzz(Tz#nrOFy}zv2Y5=Z5OrLQtvvDto2#b3FH&UdBlwB&E=rh4@WLc>ZYKt=T2#<Qck)"
    "YkQS9JyoKz>?^H4q>k9qs_GblNC~ILSbIOF%487xTf}r#Cv@wJ45|g5AFz`;SzX>p4NB=r@q}b~okBT96;0S?=2Xy&?V~fvY+mI)58l+N(xYz;i<e4NNr1@I"
    "q-Wmj%RO7X!6#IuGt^mD&B>0}i_-"
    "+_gbu1D7A_NTn2LDRw0%WQb!A!Y(+^jkh(&XIRUYt|sn$tPm!lTbo7!#T4GAEI)uMxeqbK9C&OQ!r!&_G+v`68)YtZ(5EF+XId~zqsp@y1UsK}Iygoh}-"
    ")s4%XH-opjuViLWqzNKuym|nK{00B+8N2`VgE81@<!i6=u#oY5Ny5)Sy71OFc=hXU896+m`lr?6stbOgngWnUIuK68L7hxf54vDB$u>N1r-"
    "WHKw{Z}dMC#t)AKm`)Tmb|NXZe=aQHy4z%FEcn6v5j1+w`j<+}gEo^^|xOitOF@INIB~1?|nZY*<!SF@<X!9S;72-H})N_)9k{DVQqAy-WBM2m{%oApm+qFP"
    "%K-"
    "O$n0J`&FrUgIe2tG+@AdCGn&|;hvFBOxAGdUdDCqGK_<9Hv(NIInx^Sj~P0i;Aqsiuo3k^g1|`>|3FhmBoCg|4`k}sTc5mwBCPw2u9WtNug#ku(SFqT_fONv"
    "g*e~+ZHQCg0{r>yZ?Of+%XgNf^C3u`WjtMI6}=xC?^f$NmMImjeDh~JBT8R?dEz!@0aeb3TH)nC%N(aGjS_1}w`EJ8aoutfV<uN`yrGvMfzoVVsR!MB-I_DO"
    "2^Bqi0znSVIYT_so(U>@Cv<Jt@qVHoZ1K%SM^iTTD}erHq+-"
    ">Gm*lUyr&V!NtvEju=2}$B1*4hH27YJX{|Ys=kH{wQUHK8M`UEUY&%)!9fQpX!g1E@L62KKoi*wcmh;?ElJZbu1Kmkk5L<nc}#b1B<&9lw@?brYQvmdmUqkp"
    "*BCF)?x)!uyIoE%R73km1x5#P&~MVua68?qYXMgz5fxBFn!F08H+c=F^a$2P6g;)2cOJW|~Wa7yF5sNVeKsuk3oLW|Og(|@sDZ)^qj^VU7+)^})m5%Iw9qrp"
    "5)AYNQjlvM6sLLoO#GWh2gy7X1a&~N!vo3@(`^m|3_cg*=GLI$2b6U!+2Oxm&6GaDeouESMr9_KaPlN|adTo3$@D~YM#mWyH@QOh`Wt{yI$@#7#Le9r|JnWW"
    "RSkt-d6^x<=WN{3I%ke})mBRfMmyXwvYmjH?u#q#P}Gofqjquw5arg|VXJL#h1N3b6@unun`i-"
    "oblP=UxvFX^maiWI@h`;q}ZwS1?uU6&Jjn?}c6mcN3~@P1q@!Sn>wG?Tm?;k#e?lt?o4^;tV}J68Q@Ink@9FSQ4_3;NXXozh&JzSwLsO;-"
    "0Yz>o{#*JWmW^cR3WUeqWIW{m~+Q*lUP(bJkL)~kIK>n_%jqHW8oO_{jH&Bv=p%6yM^jAvC0D!Y_jFg4zLRicIa)vI>w&u^x72h#xc3hozt>B#U7VZBC>@rS"
    "5^P0`7X9p4r}w#*}rTpiIcT90%;LK=Ti_V=^IK*mDgM>Qe+CgToZt7jT}V=v<iZ@8A3hr<gXZ@}gD@4x*0!-e^?FaP}YKmYtk+ok?tNzUup1a(q^P>o-"
    "Y{Nd(d+9<JENTusLsI#E#2)BxRv_`#5OpN}UJCKWQaYGMUbWwF8W#l1?u2DM<mFBo6Z`J8}ilEJ3YdcKE19qUjJ?B?%2!+777I70N7@Ff%5qF&Mp^;XVr*>+"
    "Fx%}aunY!8(N^4wBh!c%zV^yvoMxk3{Lg5f2GrH-G&0ij~=K!GZymdi!=?NeO>fWaNewavE+h1EbQ2iJVKM0G0)h-0>;R3}#-"
    "K((plXsaUL3<Paayv^4(l840k}UX}Br-{P9bEOb2*(O`7v0GxtTlC2Q!@}Qv?Oo#SaW_e){tUqag;G}QYwI18;&4pm0arJd_z&45jnctF&R{M-"
    "5elEu>$kI_#^2v|Id$A{;$9M??1dLxjw|bevgmV?a48Dz^?P7q1&>)9VXMf1``bTXenJ@BJJScvU>DlNjhPO7?>ioWD~05Jyy;;<D20V>eUct8E1!9Eo}D`K"
    "8?jdN=5Ls8i>{`k8EVXdeR<qih$U7H`*f|-l~GiWY<R~)U(}_Ge;?ODAVpLPntJOTANtl!k@}S1^<-"
    "T)Q25vZI=ar73)g|r&z*JJ#E%VelE9SOZwoZPYn~Uwq81LSJDvNh^>f0|7~Y4gjE??u@Pjnb?0_nSwp0c%PAMmRLOu*bgW!!;IkN2)uA+NX;w{H8&AfeZwf<"
    "DwFk|TLySua)U4A-<NzjS;dZUA=@w?opM&<sG!A$E9#YWh-"
    "{jbh0vwVs8;@|Yn=Kt|>VZN;hD3WLpnJTH2#d;+3*hWV5TEn28UTM7SaeN^Szl=8Tc=Foe!(u)vq(8hL+zXXkh)d2ou|S&;I=?XSiVcn5^XYp!JQ6Ie;U#uc"
    "i7Q%7Gl$1xznVi9+6A3pA9?ud@lB-MjrRS{s`JXLhkd+e}6nozxyL0m>(HV`FcFBPG`|TrhDP0eg6*-"
    "I|dVe=D})ekUKxDz7#G1Qu(&K{HJ08=+_j|;mPv3tE&LdOl2ezb1`b`Vrwt)Gm7Ih<?myn-"
    "q0di`4`;UH{w7#22caiP6}e{W`Drq8Y6E75&BvVL*vJLE{Z%q)A2&e6RBM`o@u>0r)G3$ed*Vusudv{bB}GrJnD9!DucK?5SK{(1PrW<XbO8ZxJg7D5LE(Qm"
    "hfas*}oIo&$H)ezrPHi5fmy$DiMI{fzY@O%Icc<X3<pc;T#v$Z<y_^k7H6X6_-"
    "=#Z+3&H<F#@`Js)nHSrNKP>8?ww<|)HJopPOv3Z3b<*?G&BF`mwn+Ul3nv#`ZvgbFBJ5GlXg$6?)x1T5__?2(vL(RFQELU6!D_H0qCsMS0{RPM<TEDq7fA%T"
    "6ep_H6^HC(z!JB0QbcJrOho#Yg&Y)e#z{Vq~K@pAgcK=q^9<~2T_?mF7GBUa)ZZ|u$rS3u57+N-"
    "HSNzmTBFDmcI>qk+r|0glS_?FZov?DH*MAc*ZPxgm(u^(92<kUj<=OQq&^#t*0FV--"
    "%PYUsLeHuq@CDwNjxRrTV@?^W28!FY(Za_NIEz15GyDJkIzO%bJb0Vg>tC6={U26~Z`~`1Ce<t-"
    "zhYy9LavOj46mKCBLQih`G(a}xox$=6y)n1%j&Poim8FbuKf~s^xKk|$iSZDE?RN*Wm+E0z{mw_<bjw#Mg(i7tkr!~$U%36A$BxdkT(|);5PRwTx>;IlWZ2A"
    "}WxejHX(J$EBxg;AVbg3b7&gy-"
    "9ne^T;nKNNP<MJbe@Hc5F8pg+aglVytYVDbUL@1VIDL)(md6&akf8dK)F+;)Rko`1o9V{YLAHr4QFAkVOVtrM3ioH&_WVt{zY;Th?qm7aNs|64$t5n${uIw5"
    "kfiqDY%c(7qC&SlSN41~EO-"
    "@95hsRZwx&Y+<JAw>zo*`{!9iXlRgHtrW$4s(u)nT*R@H2XsupWLAFOGqSM_`?bg0XMFgPZg)<e)Hzxi5|`ko!+tR22UC{cjp9N^-"
    "oQWqZK8~KG6#O&$8as;<!1SjiE%=~OSzFcB~iBLUQtQIz6=d{~=eiwF+98_A=cC#ej7_fB&7O0vaH%L2GN^AlBe&)Em#s)7qj#z%LCKpK5Mf1sQ`^l~Alh+&"
    "Za12W`SodN|Hr~b<`ACGJq`DkVOW&}HXy1q|4u1dFTUGn@|9<_nK>zTgLg60exaYWJ3}}|4!j}*mN;nRh#-1W6fXnEKN<XPn{W&T<ulh4Q7wV+a?;iSjm=>-"
    "7y7j6*%a{V()G1%mO>($0$>6RY_!s<?rr#gU+t9)ZXg~)esSttmH*BX939p_1I=Z*rJKd~u>Ou14UQIOZtms>NgUN&1%$i74`^CCI(jTY{s6GBgZ1T`0fC8f"
    "cYN)x@^IxKr2WLN>pSZC<X0#Sp(;RAAVpIW5+in&6k-"
    "{q)EAP5TSe;Hg@17ddsK%bq6=hOlWJZEcPg5^lYZtbTD+L!anqx0CPR<yKx(M1C*ko75IP+mB`*Z^&VSx*@eO}Ma#z?T~Up4tMY7+MuD)EvRPFdGD)eK(9$m"
    "Gd^ZbfO{m-dxui#S|YRJ*O;{hBn9wdEYo{aq}=K?le5l*Zq<<tNI4s<5@_fvZWn*i!xD4DDQ-"
    "&!fEi*7vC2zumj#J<2<B_)M}9e<qUTHR&3mbfma6s~(4C8Yc$;gfUzCH6IzKP$MJF{^|2jNmX2Zgo?GS$jt#kUGkkyVcE2bBXGy@rX|;%vYDvfnm_h0Vq`;("
    "t7g{o<!Sfz(nI&xqtYx<y|Nli`{#aWmcl2Fa#)E)^}$g7%>{7AmbKM%OvOtXJyR9ejZ;*&lStd`P^!n7ZR|-"
    "_amv`_^e6{;iC|I_m_;7?5Wcn<9s^K^?MK8q=|gkVj1s(fx-8S|>;J>=|KiK9Q?AX=%3;S`pWu(Z>9{b2<gyhNA3f9IiO7}4`jw=Ergmkg-ohj>JW;948}xC"
    "n(sUYL_nhcA|FsK;Dd@>!#y7P;Q8`0da&#|v>l*%aLSwZIQg9~E;KU6T*|760)CE_}M4uaLiz7lVx9wpY@UCo;Q}csRcn;SsW!gvcB4uq~{Izn06Tk*{X0=a"
    "0cN^)vtqbTOz>&W*B4}tJ?@4-"
    "GykO=|@9?n6W3=)bR8%IyY_QJ|HT+7G4Qj_a|LP_0INb3=yW0~)j?ZNB*6?=b#ZPry=E}06Q@GJ}*i#Z(EG`Td#?cbq31?xvhMX(UG0Y;WR6mO4is~Hj$SF}"
    "DFRB#TQxX6@5=B2TA3Vubu!yP7-I+K^6d>VP@gzWZZKcL^W#YdST-"
    "O8Hd9B`khcwE?;JIxGv3y?Z!OlvXR0+A8#4Ghal6&Ti@Mv%fl)nESLCL5XwVPWga7x01FyPzE1+W7T?DZy8fYiyfBlzb<G*9>rtrKq`kxqIQYtGmc4Lw#u1X"
    "UX{PjncdJy0<oBz8Vf?|5C_&}9iXG2LA^H(g78jwhJO08y2g(p5^%{X78L)O6ne<(L2U$F@^rM^SH8PJMROH+rksdeX|>_`_X`doPIF-"
    "g7@c=5rL*r={9#xedNXlEUKzxfFs__rh<pbn3CUUo+p}+E`JQ&)Am1ez_^tJM9Q|4D*H8Lj#avtw&S!NiSj~mSWg}9lBUpq*n&eR}bnd)ipQM55nPnQ8+It&"
    "P=px;CfvJ&r<aB5ss<KoOp=vU`Wk5#)`uN9`X{6q#Wjpp0~u03iE3mB^0N0yp;3H^>r~Xy1XQgBUL`tW=0V!Zr3W&>7nS5=Ux)toy#AAnj}T9U2n5bu$l0n_"
    "18;Yb;_NHHR*6LY!zF~=k?{QMBBwW%*hO^Giy>zB~#tS8Zu$QhFR*j^Hr>_s7XVW%pls`Q4U&-"
    "nMgh9Onp%|3jsF~CBcn9$5M9Zd6_xL@#~G*8(nMFf4BIFOM%0aO$_r)tEP{I1iVCoZT=9wjQc#i8!;S_^;MqhFa2!&AlA5U42fR$szUcae)-MU<L>`HC*6-"
    "1S+n%7ZR13k8gi&KN1A&bALQSLFB0ceSNM6$(dhWzrkOZ$MNxp<<>h`IULIpkz)X3}qiDZT+E-"
    "Ixdn|IvBc$5cO0@IN&usG|EScK0JTvvD%b?b2;{~hDB9(;Qk70{7wvd>bHU`Ed9TR5psLem$ZOcGU{U|(m?<2B%8(<bLh?bO6^@DSpM>n`BoIGf6XcU{qK5a"
    "(G5I0mGke@e?K<D918fmPX1XIOF=&Oy51Z2SH|8l|UNHKh+THpbwELEGgY?L>hT0kZr3j37$dMJyXOPdkqq=EWUvA2BA6>pR^aB+yjN;sjJ0+pVhpYaNl1E@"
    "G;gc}%8_NUl+^hZjtR9>j0U%7q0Et0D&v{4brxwkU&E_^rC;?iyCAT2LnNJ|5y{vF|@3X_c3(szV{h(TGL|FXuF^f{@o^>CUG1qTc>g~#pIN%+<e`0?|g?oU"
    "+jDH8ig*)D@pojpfP7eqkFA5dx1D5G%gP8ac{MP^^0L`PkT>Jqz(TGS+_qeOa5bpZQW8VrhWFLM=d@$B91G_=}j$269vkM3kTK+Q(xX2YCi%&e<dQbc^S9~7"
    "s%Xg1oWf!r4*$I6@~-bz!ai<;+wOb9ru#xV?2*vLp+O8@!GKYXB{e|S|g`_~U`xgq6xe&^Z*>E*{=4%)}OVXS6<dHnahJ-AoL#Wgq7T5nz~QoEjEhmb6^+V;"
    "JSxKZR*069S)-0qS68LX2lIzC(l)5Eb>`NhY2(A}H(#$C4gM1s&p5%%B02_>@~m6cWw0or%hvR^={)GMYDncY+Oy;9^X67S=7LDR|9>8hbd=4^y^q-"
    "7fir(SX0X`PsR?P{%@XbGuptx-MZH%C|1YPeFy1aVI^zoP=E@KXiA3{k|Y)IvWW<F97=DAa)~n~Yo8)|>J;HX|o`mQ~*`t>|}Xx^~z<+exPlgsWVKe(qXQM0"
    "oQ}d#9Y8#DKc}WH|sLhMA=^o7@-%4BhCUKv4)NIO}2;c^4g|l-pJeD-5A&8CKTO&t?TYn5FvYWDQ9D&PoTHVc+i0UG-"
    "l|h7oEdsX7D6RCH=jBBDVj*rLeW65DNK`G%r(QS#{EkOBnCge1N^MO(ns(fB72)3v~@Pk7u(5<9gP<aEH}^4uzy{k95pzVd_P`P6VZ(mg-Zc40UIorTL@WTB"
    "|k*Xq6m(zJd8$zO8Sj!fmj*RHZdc{H{)d)_124<jp}g3=>;Lg&w{AXuJ>hVsq&YGjbnD}zt&xy7HS<<EC)^Fd{ASYK6)u|qKkZ4D&j)WnWC`*-"
    "rsuJq4J<IhO_0pma^i@?-{@h#^P&Gj-"
    "){Bu5FMm{;2NK#r#i>gL!d0(Th7(aW%;P&%><MaGIClhETu{aU$j36SvP{HfsjP96Ly3GZ>PLAU(Ya{Cl%FK9vhUaB#W(}?c><|3TxA8HB$VhIX1<b#4CKLO"
    "M{*+wfAzS0L4ye2zkPB*$zkS&2fBxm~f7}c|aapB|9lTO9aEdW9NmW0wCG05O$l4yZN;5>}B0GQ*iptGT(1$({_R`=NELcEw9uFbYLxWXbnZ2P{+n`egmzu("
    "2z(jleNq8m;;(-G#FrL?^x9<DFSe)=de?j374qYK(Q5e*cJPP9*Z3J|qEpO$q9ZA_VrwvL2zV`;G*xAj9DOlJVd-IfX>ivt(3wEAM?m^JNDyq7(9w`TuylQH"
    "qrcKg13~mC#iZy!GCJemhv6M`PY-F5x#Tz<K#IGasZ?EHaBF(V(dfJ}RY2`11%=v@46LIz@=}JHP@X)CxP2Kb>pOI|zYS$Mjt7$kVJ3CWN-"
    "@1kI(#BRNF*d6s&7~_xe|INI1W-"
    "igw?N|3h9o8XMG6Z{NPp%>4Y`LkwCK(joQ{JPFn$Z$FL*K|$Q51EN}ji)yENKVCQ7Qk;>BA5Q`>>Znmpm6Tc8L|Dy42EvX*2nNcnJ+HtK!dbmwiRHJS|N#6%"
    "ZNW(3dCP;YCk%C^>^(HjQ<rA?}p{bxjnZ-MzTZKG+3b%G2ZR8fJwDPHhJKnf=!%{gB;zkH>9Q98wwwP_?HbfbFU=D>?eFm~BPoa5bSvYlXgiHqa!o}|U!efj"
    "B!qJdHN#c{(2cnD^)c*;e$WXNKu(5A<S<i!zWkdMM}BpkmuG^04}=X`FSZg5F0%u1o=yeMxJU0>j5eS{3xUclJ9+F4RoIHJ41Lvcvt#Zo<_mU%Rcox~fihUs"
    "RK^s&%A!pZ%cXD_JqknHPQW*i6}*0U<aYGuK9(@fp4Bn@CD{U`mf^QtA+#%<XB(-"
    "hSlx5uGJr{HZK68uJG$I@ELno7o6Vt*GV8$AKUZhSHn+Rz@KF$XaiAZ9m}=pZ|?tFzw<(Ibk&97E7v<uj}&3j{0lXjc90e?Q;_t0d-Af_!#=G-"
    "33rJbEgGc2`#3O3rXwSe}BLX+h*HG!$ji5<TOl-"
    "^LF`mzP=5tIH$%G|28!oh_>;_BC^vu6<?AT4Y6*F)7J2pUErc`=pgB$zqNP$8U4Ly0An*D=v?!rn)AYw8IPI^<9J(d#zpScS31~@8Zkhq(vVRx;PSy{%vk+F"
    "Q3~;B!e_WZw|0j#8&N;-%NI%(-FK3FzftOMskHUf344ZGH5eKyz%u-"
    "8c~G?{baO(LWOtvC)i`NGXy)uZzOCcLkbv94Qzd6#|_Met%6~y+U|3r=$+=VI;h{B*1?uEq#bfT^&@<kK9V>_O8x#XzWnxwJm>31lHkP|<T-Flz=hT<-d-"
    "GB2W@hRH`zIn`!18VW}J^j;%B45j>?ln%|<G1$l^H#LQd9MPNph=RmoW!6Ig=FoT_kuA2tQA0NNsma53JEr-At+@BG=O&De4nUg5y8nY`I;87NL{(CK(%Ley"
    "jv?i|=|0sc66{+@|;Sl)Mlo{q`Y<)aI%6{(+j^3$Z=Jwtlwgdl4Q{kFh@A0<1-QleS+8S24Q@(|ydx2xO!1!Q>IOfMiVIb6H8^;g1SX~5IOaqeVD-cE(jOw`"
    "K}%{eLQ(lM122f7aPo3<go*3ul0?BeAQ60f^}pqa4?sRtr@BCZbh!R|r$?cNuG&x>aAhea4o|H`yZBa}xvzh$+AXicE{VnIF$9a6+}Zorn$ecSDlBxi|EGW@"
    "OV9VFIP(w0cWtZITAoB!}`wYnkNf0l=rm`ubz#hLqH-AhDrMJr4@#951!I{RJ1#Aete$?z~Jk}JY<5FcJsc|u0WX$LuDSDMF|CF>I2Sk*m#YtF2wSud~2=}3"
    "N3c4s?h<mS`fsDAF=<^@bySfQXA+^EP+;Ey79bi)+Tx|zbz_m{D5Q7?1z!#R#urclZN=|+Zjl>sb_(75DAf9AxJ;xTDS2eLIiddx!fXy#XNy%xa;*lNZ?*f`"
    "f1+A5TcQ=S@?ckEY028=2}P&&%aON)=1tRIEO8{E$Sb?5zl(igt=jsNufzx<K#@cyhjKSFa_DaO_dS6L5g`fv1R7ox)U^Kc(~*YKQ?J)6Fe2^Ki_aZ**j4nk"
    "_gFx9^cqp7l^?*ZZdD}xFllRFFcy|lGc_7J@BtBlNR%LQXg5^sU!_JcW(9r$x5=EhkagyQsJ@talo4;}i$i9Ycn9(GUh7=@O%2*Ui%Z%~LUrIe^u=$=A%>G-"
    "%uaOFGlim95=XSFtohP&yXMmE&f*3)XHAqQ3h5jjpK<vB~e{R+!zd6k;TjLDME?yJ8VkM^3gwcK7;gP8YImI;?tzmRgT@QbFwY2ulLPsJ`uMUaq?>dx_!_2_"
    "$)9GlQ77@3T4sd;$0(1cW5)Qx8c2R58a!?${IaCS4QZ~E8|H@DR~NWu8Am0wnU?z9-nQy}Dm>$h`C5)U$Whk*oPi_-"
    "F1%})GL`xdxJ_@NLLD@|I>eeNPu7O7Hd#@eX=_E+ShsKN$-"
    "fdU6F)hZ*5i5H27xZdI|e%`BwWwz5PP4N@6h?DkzJdDOah8~*t`g#i9_d=`<7w1T0IU0pQoX_E2*hlH3e_FgCm>53aiu82=7~vSl0tOr?PJ^`!jlBwfNO;kC"
    "P*1`~VdX&8?ap0TWp_v0?I}<9ymW3@d~Ainska-W+js$GYl@TU@Caj@4*&Wd==LoK*b2U97W5I#@BPr+KYss)w7`XDCzJ?*GK%xqS@+Ye%LRVS^BN3I-"
    "x2P9S%Oz6W{D<QRmg9|JtdD{DE+P@9rmJ$IZ8XNf>jll7sNqJy-FBb(t@AOi-"
    "($Zjophiiphq5gKFYiO<46851u^KiP|bOMsYWCtH|msd$Uh;BxQVJE|2$_HImBaeY@1}{;7$vRGmF{GDoeb&F0EVN#^@!p-"
    "K);E2K)tJN{MfkaW6UNAf~(L6C#j=mKmWEfSinB+%)R6@TK1>uD-"
    "GQi0|O^`o%|pO8+2UC_5P@bZQREQLPAjx^<RG*X6h2*f<zGf*-RQb?Wi2&k2xY%<2tT`wmVe#^e-Y;hXdXIm9DAMa4jWnod(mEgvlMRBuksU@}JWk~hHFEL-"
    "XHM#~K4`FN@5)>0f>FW}}#d<AJ4iF|QRB@9t0o&n2a`F>7#O+Wt=Or~w$Nk!l6hIQZgM(jJSbFI@WJENV-"
    "E|CF!rMb(g~|<GU_X86`JZ@}A6{Ue81x!bVgTic#2z-Sy&l^lUK-`kof-"
    "duVzl!0e6Nd|M&yw$nsn+e-r;k?*lw%9=hh|!|GQwyN0i5o_fD@e2JJP_#9StDqSbmV5$497a6!?VU-CPs90M5%w5h3uZ;<mMZ@n&p9ztQ)D0UCr&w5~Yia-"
    "dAR-cGD?uuGAeW3Iowj5UI{dW9w=heMux*O&<s48rhFEeZ|c^rvQ!!dA?-n-"
    "uoz&o_Is@#c6b{GpyS;_^$zbQImGO%uas9UOj<e<=$G1Ek7tUCh?ShoaqGk6-jeir%{gu^AhMNc4XEX-TdpH~1p<<1DkwGoyQTaxNSyXt0}ih@dW`yn^4P$f"
    "gF)~q28>WA-"
    "x=>!$6GbL))=SR{n<rm;ImcM0WYkpyj2#_9oeWP$wtXPHY4*16uowO%~n0MA<U`+()Zbd;oRoN&&c3e`UwXu_aoGb@ehn13p8dB@}AuCiAJDMq_{4P6H`~Fh"
    "6$$~PR`xW*!1g4@R<HqY-)PVryP^2$))p8%>9d{avaq+Y;SsNX%*SV{ni5gHd6E(n`ZDw=X^iWvORB10tuEsKqt)dLOIE0fGeL2lNka{<do0y-"
    "){B%1+>i(^spSkZr-%cOC5LHz~!w0`AblLp&%TJ$q)R*6V`OOcqz()Nr?eD7`Od)+v$*F|)1f0I?XxqCInZZs$wNk<hWf7Zj_~_=>j?7udb&$X{VW+-"
    "nkLa+>cdS?l?;Bt#uS0qEjr|CeYZtu`^Qe9csfG7%Qe-QgR9WAi2muvx1N}QP;iaU!%CLGx-UrAFcIp?+<K>l?JgNC@A_}(TcQ{+hB;>l|o2e=ZeEt2wDtWu"
    "9jq%X$nLC>VP7AJ`&d8hW<s8D~`U+blUrVAc#auDb1hRlc7)}Xd)@JKeEw7{;>>(lDXr2<*mn<}AwkJnzsC#K#P$Hm`cF@R%+6dC^eMpD7cujAneu+0oANon"
    "g&0%=K43qtGj8rdj+?L+T=9Rw@7R7IuB2+A>tDfdLBLGYDwArgRwGP{Jhu&ol1vL(BIYFl5H^{@MnWM;@-"
    "cpshw#{VFFrH?WaC$VnifBoTfHS0~#<K|LDqN%-rg8?<oR!=U@k`K&84a^5%6mWgnyQVQ&RncZk~v5rbM*R92;0d%yS%@z4D?)?%i4`?fP!G{<13|-"
    "a3ViQU>m}n!w_a=R2A%|kup}@zTz7ApU-;Y|2!xD9|qQauIVd+gpymqq<dAKf+m~QMM2Axtk~F5hZ2Er&T!#S+V!kcUz<=jyjOWEB$UXm?b}NW+z2kKY#F-"
    "p3mc`xXYy)3Ua5gp6a1XmvJMKpZ`{J2tM|tFm<#RLrE2uVeQZeEI_00)k40x9;XF_>G4ecKS0;Dxcr~t_CW9{G>@v1r%GBcXHh}Wj9#z;`wl0Eeng>}kH0Z3"
    "{obB++mX_*U+kB@O=+{X*D6&{kk%!}f7T<?d5nWnXSL2wIM>?%+dD$&%DN0fdZgOqD0;?AW6peAgf1?%*Q>}|<r(1eQN)U_naa=Do*p(cw^QhlIyR6oZjIgQ"
    "uI)#<8<ovDuz^h#A#0jydqbdW^!)@Uh_SAG#g(1{Ib8`|*?5os$H&GOv{b*gp`(><J1(c)>)agI<3W*P!m<YF@kN&cCwInc!ZW3<KZ&pu)ph(@;6u8jr-SGN"
    "75ig&Vf~54y=Ax;YWV~-sWa8zOd|b)+T{ETq>@PpoILdoVVLL9zW2vTiHwHA?jaQ1txpG&j2C%u-"
    "xc!eIer|)(PcQmPmZ2_LPA8`$Tz_0i#z(kdVqU4m>o0i>_!k6JH&MpVDl&OZ5t?yOZBcMmNzcQBk4)x$yHFAy7o2icAqO+zBUzk}d|s|BV1b$ZxL-Hm?;cV2"
    "k3y0AeSQ5Y#(i6b7gPK5?gZur^aU4pdk*9nqX#%#wy_EgO5ej2pFS#WRWsb%F}u}h0Az9kIw{6mSWpHLn*|1=#rA2kMPpd*#pyGE?>D%uFr>4V*kiI&Y5;@-"
    "T?GEDeXUJ80Jzc8F}o!8#<PK|u9J#lDa({_4_tf{=t<*r`Boh`!ELcQ$<Cd+Hya*^Xvzaw{Ha1u8n@9R@|>5mU?xtGi!h(++&(i3_z^AUBV3Y9!^Kkl*-"
    "pVAfX?w_#cSb0A_$jfD8Oe5eNRe=^1a14LX4vNN-"
    "8YAqH6A}dJ2AtNMQ9OHS761bq<qwP)n};oPxJ&l$wNWE%6}1gs(dzayi>k$DbDMn!9>uPz@r?*Kuq!^WG&z6<Rut^Do}A-<<`&{$p$8a!-"
    "hAr{rXTKwt@q`Z1w|rADcHMADK2o`PU}W*5~8LKCd#P?&i~5AStYhWa{YJK;LJ8Wy*-"
    "b4s5K)6e^PSw^s6hn|o(!LH`dWP}DV?Pv}xPF6^PcDN7Q3v0xF4U<vPAzfm97Zi5$s64hfaa()OEU+rMLXBEjh0;s3&G3QAjr@X-"
    "GHm>)QbX4?UINCw1CwqEv|znsw+iQ0OhutE`Z?e*>y!^7h-_6})X*f{#JwoUs~Dnu>_3_UJWV_cZq8Xq-iE)NFLv2CV$qgUD;i=iLR!u!4&x0{{RZs~^L@&="
    "PFfx)WchGaeb#MIu8DNheX{GU;Xq*^P%?9S+iMWzsNrRe$hYEB;?R^VF)Re=dC^~7A<5$XI{K(8i0_jU(;JakX3IR5DArLk+J_Ftfa8Z>(uBEgb!phkzVROC"
    "m7?f5_E|5JMAKqNcUDz>PNBp7@~2#BYP7zQfd$aI#a`O$1*tP}JIl!7Mqfz-"
    "d}ACX5dk+6Bg<MBO4|O?FeUJl|Cs?pR8dHmFFKFyF+Cwq?<^{4nQp&$Bvx`0WHXIjIc24OQOH$E3~WOgg)Y_}yt=o#83r}Ausza7VJNwZXS?t(K{sQ!Agc+~"
    "T+;H=jnPWh-A);ZMvKD@SY!!qGbm~3I)EolAC(JQ>?Kbs9x&~0w^rjFtOW4fW0|~$X9$yq>X@9(R*s+XVT_tP&ys9(7-"
    "d8yC#P*@y@0HZnv2bXnKA?3dUuq@Q;tDZ6u$VydjDzIf~<+E;0?ShxZh*goOc~bWJ!pmj>|ZlY2~(Piqv{5c2X~O60=u*O+94anmC+LP7l$SpFSympZeybRD"
    "RG1yUv*(+t9uJ;~(vMJRj68W5g<X&odgbg1`R8TIE0YeWSNMfHqOxdCAB(9pBW6|AU)*xC4cX2~xcj26kx_I+}<B+rpe&U|3mBV@5u8-=F@g{|8ivqB;"
)


# временно оккупированные: тревога там объявлена постоянно и ничего не значит, их не красим
NEUTRAL_OBLASTS = {"Автономна Республіка Крим", "Севастополь", "Луганська область"}

COLORS = {
    "bg": (20, 23, 31),
    "calm": (46, 56, 71),
    "neutral": (34, 40, 52),
    NONE: (47, 158, 68),
    RED: (224, 49, 49),
    YELLOW: (245, 159, 0),
    "line": (86, 98, 118),
    "mark": (255, 255, 255),
}


@lru_cache(maxsize=1)
def load_geo() -> dict:
    raw = zlib.decompress(base64.b85decode("".join(GEO_B85)))
    data = json.loads(raw)
    q = data["q"]

    def ring(flat: list[int]) -> list[tuple[float, float]]:
        x = y = 0
        pts = []
        for i in range(0, len(flat), 2):
            x += flat[i]
            y += flat[i + 1]
            pts.append((x / q, y / q))
        return pts

    units = [{"oblast": o, "raion": r, "rings": [ring(f) for f in rs]} for o, r, rs in data["u"]]
    outlines = [{"oblast": o, "rings": [ring(f) for f in rs]} for o, rs in data["o"]]
    return {"units": units, "outlines": outlines}


def _norm_name(name: str) -> str:
    n = name.lower().replace("’", "'").replace("ʼ", "'").strip()
    for w in ("м. ", "місто "):
        if n.startswith(w):
            n = n[len(w):]
    return n.strip()


def colors_from_alerts(records: Any, allowed_types=("AIR",)) -> dict[tuple[str, str], str]:
    """Список записей API (/alerts) -> {(область, район): red|yellow}. Громады на карте не показываем."""
    geo = load_geo()
    by_raion = {_norm_name(u["raion"]): u for u in geo["units"] if u["raion"]}
    by_oblast: dict[str, list[dict]] = {}
    for u in geo["units"]:
        by_oblast.setdefault(_norm_name(u["oblast"]), []).append(u)

    rank = {YELLOW: 1, RED: 2}
    out: dict[tuple[str, str], str] = {}

    def put(u: dict, level: str) -> None:
        key = (u["oblast"], u["raion"])
        if rank.get(level, 0) > rank.get(out.get(key, ""), 0):
            out[key] = level

    for rec in records if isinstance(records, list) else []:
        if not isinstance(rec, dict):
            continue
        level = compute_level([rec], allowed_types).level
        if level == NONE:
            continue
        rtype, name = rec.get("regionType"), _norm_name(str(rec.get("regionName", "")))
        if rtype == "State":
            for u in by_oblast.get(name, []):
                put(u, level)
        elif rtype == "District" and name in by_raion:
            put(by_raion[name], level)
    return out


def find_unit(region_name: str) -> dict | None:
    n = _norm_name(region_name)
    for u in load_geo()["units"]:
        if _norm_name(u["raion"]) == n or (not u["raion"] and _norm_name(u["oblast"]) == n):
            return u
    return None


def render_map(colors: dict[tuple[str, str], str], highlight: str = "", highlight_level: str = NONE,
               width: int = 1200) -> bytes:
    """Рисует PNG. highlight — название вашего района (он обводится белым). Текста на картинке нет."""
    from PIL import Image, ImageDraw

    geo = load_geo()
    ss = 2                                       # рисуем в 2 раза крупнее и уменьшаем: гладкие линии
    lon_min, lon_max, lat_min, lat_max = 22.0, 40.4, 44.2, 52.5
    kx = math.cos(math.radians(48.5))
    margin = 0.03
    span_x, span_y = (lon_max - lon_min) * kx, lat_max - lat_min
    w = width * ss
    scale = w * (1 - 2 * margin) / span_x
    h = int(span_y * scale + 2 * margin * w)

    def proj(p: tuple[float, float]) -> tuple[float, float]:
        return (margin * w + (p[0] - lon_min) * kx * scale, margin * w + (lat_max - p[1]) * scale)

    img = Image.new("RGB", (w, h), COLORS["bg"])
    d = ImageDraw.Draw(img)

    target = find_unit(highlight) if highlight else None
    for u in geo["units"]:
        key = (u["oblast"], u["raion"])
        if u["oblast"] in NEUTRAL_OBLASTS:
            fill = COLORS["neutral"]
        else:
            fill = COLORS.get(colors.get(key, ""), COLORS["calm"])
        for r in u["rings"]:
            pts = [proj(p) for p in r]
            d.polygon(pts, fill=fill, outline=COLORS["bg"], width=ss)
    for o in geo["outlines"]:
        for r in o["rings"]:
            d.line([proj(p) for p in r], fill=COLORS["line"], width=2 * ss, joint="curve")

    if target is not None:
        for r in target["rings"]:
            d.line([proj(p) for p in r], fill=COLORS["mark"], width=3 * ss, joint="curve")
        big = max(target["rings"], key=lambda r: len(r))
        cx = sum(p[0] for p in big) / len(big)
        cy = sum(p[1] for p in big) / len(big)
        x, y = proj((cx, cy))
        rad = 11 * ss
        d.ellipse([x - rad - 3 * ss, y - rad - 3 * ss, x + rad + 3 * ss, y + rad + 3 * ss], fill=COLORS["mark"])
        d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=COLORS.get(highlight_level, COLORS["calm"]))

    img = img.resize((width, h * width // w), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ============ watcher ============
"""Опрос API и отправка сообщений в каналы при смене уровня. У каждого канала свой район и своё оформление."""

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable


log = logging.getLogger(__name__)

Fetch = Callable[[str], Awaitable[Any]]
Send = Callable[..., Awaitable[None]]        # (chat_id, html_text, photo, button)
LoadTree = Callable[[], Awaitable[Any]]
FetchAll = Callable[[], Awaitable[Any]]


AIR_ONLY = ("AIR",)


class Watcher:
    CLEAR_CONFIRMATIONS = 2      # столько раз подряд API должен сказать «чисто»
    TREE_TTL = 3600
    ALL_TTL = 15

    def __init__(self, store: SettingsStore, fetch: Fetch, send: Send, load_tree: LoadTree, fetch_all: FetchAll | None = None):
        self.store = store
        self.fetch = fetch
        self.send = send
        self.load_tree = load_tree
        self.fetch_all = fetch_all
        self._clear_streak: dict[str, int] = {}
        self._tree: tuple[float, Any] = (0.0, None)
        self._all: tuple[float, Any] = (0.0, None)

    # ----- район -----
    async def _get_tree(self) -> Any:
        ts, tree = self._tree
        if tree is None or time.time() - ts > self.TREE_TTL:
            tree = await self.load_tree()
            self._tree = (time.time(), tree)
        return tree

    async def resolve_region(self, ch: Channel, query: str) -> Region | None:
        region = find_region(await self._get_tree(), query)
        if region is None:
            return None
        ch.region_query = query
        ch.region_id = region.id
        ch.region_name = region.name
        ch.last_level = NONE
        self._clear_streak.pop(ch.key, None)
        self.store.save()
        return region

    async def ensure_region(self, ch: Channel) -> None:
        if not ch.region_id and await self.resolve_region(ch, ch.region_query) is None:
            raise RuntimeError(f"Район «{ch.region_query}» не найден в API")

    # ----- текущий уровень -----
    async def current(self, ch: Channel) -> Level:
        await self.ensure_region(ch)
        return compute_level(await self.fetch(ch.region_id), AIR_ONLY)

    async def snapshot(self, ch: Channel) -> tuple[Level, set[str]]:
        """Воздушная тревога + какие ещё типы тревог сейчас активны."""
        await self.ensure_region(ch)
        payload = await self.fetch(ch.region_id)
        return compute_level(payload, AIR_ONLY), active_types(payload) & set(API_TYPES.values())

    # ----- оформление -----
    def format(self, ch: Channel, level: str, types: tuple[str, ...] = AIR_ONLY, reason: str = "") -> str:
        ctx = build_context(ch.region_name or ch.region_query, level, types, reason)
        return render_level(ch.levels[level], ctx, ch.style)

    def button(self, ch: Channel) -> tuple[str, str] | None:
        m = ch.map
        if m.get("button_on") and m.get("button_url"):
            return (m.get("button_text") or "🗺 Карта тривог", m["button_url"])
        return None

    async def _all_alerts(self) -> Any:
        ts, data = self._all
        if data is None or time.time() - ts > self.ALL_TTL:
            data = await self.fetch_all()
            self._all = (time.time(), data)
        return data

    async def map_image(self, ch: Channel, level: str, sample: bool = False) -> bytes:
        """Картинка карты тревог: вся страна + ваш район отмечен кружком и белой рамкой."""
        colors: dict = {}
        if sample:      # условный пример: две области под тревогой
            demo = {"Харківська область": RED, "Львівська область": YELLOW}
            colors = {(u["oblast"], u["raion"]): demo[u["oblast"]] for u in load_geo()["units"] if u["oblast"] in demo}
        elif self.fetch_all is not None:
            try:
                colors = colors_from_alerts(await self._all_alerts(), AIR_ONLY)
            except Exception as e:  # noqa: BLE001
                log.warning("Не получилось загрузить общую карту тревог (%s), рисую только ваш район", e)
        name = ch.region_name or ch.region_query
        unit = find_unit(name)
        if unit is not None:
            key = (unit["oblast"], unit["raion"])
            if level in (RED, YELLOW):
                colors[key] = level
            else:
                colors.pop(key, None)
        return await asyncio.to_thread(render_map, colors, name, level)

    async def attachment(self, ch: Channel, level: str) -> Any:
        """Что прикрепить к сообщению: нарисованная карта (байты), своё фото (file_id) или ничего."""
        if ch.map.get("render_on", {}).get(level):
            try:
                return await self.map_image(ch, level)
            except Exception:  # noqa: BLE001
                log.exception("Не удалось нарисовать карту")
        return ch.levels[level].get("photo", "")

    # ----- один цикл -----
    async def tick(self) -> list[tuple[str, str]]:
        """Возвращает [(ключ канала, отправленный уровень)]."""
        s = self.store.s
        groups: dict[str, list[Channel]] = {}
        for ch in [c for c in s.channels if c.enabled]:
            try:
                await self.ensure_region(ch)
            except Exception as e:  # noqa: BLE001
                log.warning("Канал %s: %s", ch.key, e)
                continue
            groups.setdefault(ch.region_id, []).append(ch)

        sent: list[tuple[str, str]] = []
        first_error: Exception | None = None
        for region_id, chans in groups.items():
            try:
                payload = await self.fetch(region_id)
                lvl = compute_level(payload, AIR_ONLY)
                active = active_types(payload)
            except Exception as e:  # noqa: BLE001
                log.warning("Район %s: ошибка запроса (%s)", region_id, e)
                first_error = first_error or e
                continue
            for ch in chans:
                for coro in (self._apply(ch, lvl), self._apply_types(ch, active)):
                    try:
                        done = await coro
                    except Exception:  # noqa: BLE001
                        log.exception("Канал %s: не удалось отправить", ch.key)
                        continue
                    for item in ([done] if isinstance(done, str) else done or []):
                        sent.append((ch.key, item))
        if first_error is not None:
            raise first_error
        return sent

    async def _apply(self, ch: Channel, lvl: Level) -> str | None:
        prev = ch.last_level
        if lvl.level == NONE and prev != NONE:
            self._clear_streak[ch.key] = self._clear_streak.get(ch.key, 0) + 1
            if self._clear_streak[ch.key] < self.CLEAR_CONFIRMATIONS:
                return None
        else:
            self._clear_streak[ch.key] = 0

        if lvl.level == prev:
            return None

        enabled = bool(ch.levels[lvl.level].get("enabled", True))
        if enabled:
            text = self.format(ch, lvl.level, lvl.types, lvl.reason)
            photo = await self.attachment(ch, lvl.level)
            await self.send(ch.id, text, photo, self.button(ch))
        ch.last_level = lvl.level
        self.store.save()
        return lvl.level if enabled else None

    async def _apply_types(self, ch: Channel, active: set[str]) -> list[str]:
        """Остальные типы тревог (артобстрел, уличные бои, химическая и радиационная угроза): тревога и отбой."""
        done: list[str] = []
        for key in TYPE_KEYS:
            api = API_TYPES[key]
            now = api in active
            prev = ch.last_types.get(key) == "active"
            streak_key = f"{ch.key}:{key}"
            if prev and not now:
                self._clear_streak[streak_key] = self._clear_streak.get(streak_key, 0) + 1
                if self._clear_streak[streak_key] < self.CLEAR_CONFIRMATIONS:
                    continue
            else:
                self._clear_streak[streak_key] = 0
            if now == prev:
                continue
            msg = key if now else f"{key}_clear"
            if ch.levels[msg].get("enabled", True):
                await self.send(ch.id, self.format(ch, msg, (api,)), await self.attachment(ch, msg), self.button(ch))
                done.append(msg)
            if now:
                ch.last_types[key] = "active"
            else:
                ch.last_types.pop(key, None)
            self.store.save()
        return done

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
"""Панель управления: всё кнопками. У каждого пользователя свои каналы и свои настройки.
Владельцы (ADMIN_IDS) выдают доступ. Помощники работают только со своими каналами и не выдают доступ."""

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
PLACEHOLDERS = "{region} — район, {time} — время, {date} — дата, {level} — уровень, {type} — тип тревоги"
STATE_NAME = {RED: "🔴 красный", YELLOW: "🟡 жёлтый", NONE: "🟢 тревоги нет"}

TYPE_META = {
    "artillery": ("🟠", "Артиллерийский обстрел"),
    "urban_fights": ("⚔️", "Уличные бои"),
    "chemical": ("☣️", "Химическая угроза"),
    "nuclear": ("☢️", "Радиационная угроза"),
}
for _t, (_icon, _name) in TYPE_META.items():
    LV_ICON[_t], LV_NAME[_t] = _icon, _name
    LV_ICON[f"{_t}_clear"], LV_NAME[f"{_t}_clear"] = "🟢", f"Отбой: {_name.lower()}"
API_TO_KEY = {v: k for k, v in API_TYPES.items()}

PENDING: dict[int, str] = {}     # запросы доступа, ждущие решения владельца: id -> имя


class Form(StatesGroup):
    text = State()
    photo = State()
    channel = State()
    region = State()
    footer = State()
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


def is_owner(event, admin_ids: set[int]) -> bool:
    return event.from_user.id in admin_ids


def own(store: SettingsStore, uid: int, key: str) -> Channel | None:
    """Канал можно трогать только его хозяину. Чужие каналы недоступны, даже владельцу бота."""
    ch = store.get(key)
    return ch if ch is not None and ch.owner == uid else None


async def show(event, text: str, kb: InlineKeyboardMarkup | None = None, fresh: bool = False) -> None:
    """Правит текущий экран (нажатие кнопки) или шлёт новый."""
    msg = event.message if isinstance(event, CallbackQuery) else event
    if isinstance(event, CallbackQuery) and not fresh:
        try:
            await msg.edit_text(text, reply_markup=kb, parse_mode="HTML")
            return
        except TelegramBadRequest as e:
            if "not modified" in str(e):
                return
    await msg.answer(text, reply_markup=kb, parse_mode="HTML")


def kb_of(builder: InlineKeyboardBuilder, *rows: int) -> InlineKeyboardMarkup:
    builder.adjust(*rows)
    return builder.as_markup()


# ================= главный экран: список каналов =================

def main_text(store: SettingsStore, uid: int, owner: bool) -> str:
    mine = store.of_user(uid)
    lines = [f"{'🟢' if c.enabled else '⏸'} {esc(c.title or c.id)} — {STATE_NAME[c.last_level]}" for c in mine]
    body = "\n".join(lines) if lines else "Пока нет ни одного канала. Нажмите «➕ Добавить канал»."
    return (
        "🛡 <b>Панель бота</b>\n"
        f"Ваша роль: {'владелец' if owner else 'помощник'}\n\n"
        "<b>Ваши каналы:</b>\n" + body + "\n\n"
        "Настройки каждого канала свои и не зависят от других пользователей."
    )


def main_kb(store: SettingsStore, uid: int, owner: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    mine = store.of_user(uid)
    for c in mine:
        kb.button(text=f"📢 {c.title or c.id}", callback_data=f"h:{c.key}:open")
    kb.button(text="➕ Добавить канал", callback_data="c:add")
    rows = [1] * len(mine) + [1]
    if owner:
        kb.button(text="⚙️ Частота проверки", callback_data="m:settings")
        kb.button(text="👥 Доступ (помощники)", callback_data="m:access")
        rows += [1, 1]
    return kb_of(kb, *rows)


async def show_main(event, store: SettingsStore, admin_ids: set[int], fresh: bool = False, prefix: str = "") -> None:
    uid, owner = event.from_user.id, event.from_user.id in admin_ids
    await show(event, prefix + main_text(store, uid, owner), main_kb(store, uid, owner), fresh=fresh)


# ================= экран канала =================

def channel_text(ch: Channel) -> str:
    return (
        f"📢 <b>{esc(ch.title or ch.id)}</b>\n\n"
        f"📍 Район: {esc(ch.region_name or ch.region_query)}\n"
        f"Сейчас: {STATE_NAME[ch.last_level]}\n"
        + "".join(f"Ещё активно: {LV_ICON[t]} {LV_NAME[t]}\n" for t in TYPE_KEYS if ch.last_types.get(t) == "active")
        + f"🔔 Отправка в канал: {'включена ✅' if ch.enabled else 'выключена ⏸'}"
    )


def channel_kb(ch: Channel) -> InlineKeyboardMarkup:
    k = ch.key
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Сообщения", callback_data=f"h:{k}:msgs")
    kb.button(text="🎨 Дизайн", callback_data=f"d:{k}:menu")
    kb.button(text="🗺 Карта", callback_data=f"p:{k}:menu")
    kb.button(text="📍 Район", callback_data=f"h:{k}:region")
    kb.button(text="📨 Тест в канал", callback_data=f"h:{k}:test")
    kb.button(text="🔎 Проверить сейчас", callback_data=f"h:{k}:check")
    kb.button(text=("⏸ Выключить отправку" if ch.enabled else "▶️ Включить отправку"), callback_data=f"h:{k}:toggle")
    kb.button(text="🗑 Удалить канал", callback_data=f"h:{k}:delete")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    return kb_of(kb, 2, 2, 2, 1, 1, 1)


async def show_channel(event, ch: Channel, fresh: bool = False, prefix: str = "") -> None:
    await show(event, prefix + channel_text(ch), channel_kb(ch), fresh=fresh)


async def no_channel(cb: CallbackQuery, store: SettingsStore, admin_ids: set[int]) -> None:
    await cb.answer("Канал не найден", show_alert=True)
    await show_main(cb, store, admin_ids)


def api_type_of(key: str) -> str:
    base = key[:-6] if key.endswith("_clear") else key
    return API_TYPES.get(base, "AIR")


def sample_ctx_text(ch: Channel, level: str) -> str:
    ctx = build_context(ch.region_name or ch.region_query, level, (api_type_of(level),))
    return render_level(ch.levels[level], ctx, ch.style)


# ================= экран сообщений (уровни) =================

def msgs_kb(ch: Channel) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for lv in LEVEL_KEYS:
        on = ch.levels[lv].get("enabled", True)
        kb.button(text=f"{LV_ICON[lv]} {LV_NAME[lv]}{'' if on else ' (выкл)'}", callback_data=f"l:{ch.key}:{lv}:open")
    kb.button(text="☢️ Другие типы тревог", callback_data=f"h:{ch.key}:types")
    kb.button(text="⬅️ Назад", callback_data=f"h:{ch.key}:open")
    return kb_of(kb, 1)


def types_kb(ch: Channel) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for t in TYPE_KEYS:
        for key, label in ((t, f"{LV_ICON[t]} {LV_NAME[t]}"), (f"{t}_clear", "🟢 Отбой")):
            on = ch.levels[key].get("enabled", True)
            kb.button(text=label + ("" if on else " (выкл)"), callback_data=f"l:{ch.key}:{key}:open")
    kb.button(text="⬅️ Назад", callback_data=f"h:{ch.key}:msgs")
    return kb_of(kb, *([2] * len(TYPE_KEYS)), 1)


def level_text(ch: Channel, lv: str) -> str:
    c = ch.levels[lv]
    upper = ", ЗАГЛАВНЫМИ" if c.get("upper") else ""
    return (
        f"{LV_ICON[lv]} <b>{LV_NAME[lv]}</b>\n\n"
        "<b>Как будет выглядеть:</b>\n"
        f"{sample_ctx_text(ch, lv)}\n\n"
        f"🖼 Своё фото: {'есть ✅' if c.get('photo') else 'нет'}\n"
        f"🔤 Заголовок: {name_of(TITLE_FMTS, c.get('title_fmt'))}{upper}\n"
        f"🔤 Остальной текст: {name_of(BODY_FMTS, c.get('body_fmt'))}\n"
        f"🔔 Отправка этого уровня: {'вкл ✅' if c.get('enabled', True) else 'выкл ⛔'}"
    )


def level_kb(ch: Channel, lv: str) -> InlineKeyboardMarkup:
    c, k = ch.levels[lv], ch.key
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Заголовок", callback_data=f"l:{k}:{lv}:title")
    kb.button(text="✏️ Текст под ним", callback_data=f"l:{k}:{lv}:body")
    kb.button(text="✏️ Весь текст сразу", callback_data=f"l:{k}:{lv}:text")
    kb.button(text="🖼 Своё фото", callback_data=f"l:{k}:{lv}:photo")
    kb.button(text="🔤 Шрифт и стиль", callback_data=f"l:{k}:{lv}:fmt")
    kb.button(text="👁 Предпросмотр", callback_data=f"l:{k}:{lv}:prev")
    kb.button(text="📨 Тест в канал", callback_data=f"t:{k}:{lv}")
    kb.button(text=("🔔 Выключить отправку" if c.get("enabled", True) else "🔕 Включить отправку"), callback_data=f"l:{k}:{lv}:toggle")
    rows = [2, 1, 2, 2, 1]
    if c.get("photo"):
        kb.button(text="🗑 Убрать своё фото", callback_data=f"l:{k}:{lv}:delphoto")
        rows.append(1)
    kb.button(text="↩️ Вернуть стандартный текст", callback_data=f"l:{k}:{lv}:reset")
    kb.button(text="⬅️ Назад", callback_data=f"h:{k}:types" if lv not in LEVEL_KEYS else f"h:{k}:msgs")
    return kb_of(kb, *rows, 1, 1)


async def show_level(event, ch: Channel, lv: str, fresh: bool = False) -> None:
    await show(event, level_text(ch, lv), level_kb(ch, lv), fresh=fresh)


# ================= шрифт и стиль =================

def fmt_text(ch: Channel, lv: str) -> str:
    ref = "red" if lv == "all" else lv
    title = "для всех уровней" if lv == "all" else LV_NAME[lv].lower()
    return (
        f"🔤 <b>Шрифт и стиль — {title}</b>\n\n"
        f"{sample_ctx_text(ch, ref)}\n\n"
        "Телеграм не позволяет менять сам шрифт, но можно выбрать начертание: жирный, курсив, подчёркнутый, моно (как печатная машинка) и цитату."
    )


def fmt_kb(ch: Channel, lv: str) -> InlineKeyboardMarkup:
    c = ch.levels["red" if lv == "all" else lv]
    k = ch.key
    kb = InlineKeyboardBuilder()
    for key, label in TITLE_FMTS:
        kb.button(text=("✓ " if c.get("title_fmt") == key else "") + label, callback_data=f"f:{k}:{lv}:t:{key}")
    for key, label in BODY_FMTS:
        kb.button(text=("✓ " if c.get("body_fmt") == key else "") + label, callback_data=f"f:{k}:{lv}:b:{key}")
    kb.button(text=f"ЗАГЛАВНЫЕ в заголовке: {'вкл ✅' if c.get('upper') else 'выкл'}", callback_data=f"f:{k}:{lv}:u")
    back = f"d:{k}:menu" if lv == "all" else f"l:{k}:{lv}:open"
    kb.button(text="⬅️ Назад", callback_data=back)
    return kb_of(kb, 3, 2, 3, 1, 1)


# ================= дизайн =================

def restyle_types(ch: Channel, src: dict) -> None:
    """Шрифт и стиль заголовка берём у красного уровня; тексты остальных типов не трогаем."""
    for key in MSG_KEYS:
        if key not in LEVEL_KEYS:
            ch.levels[key].update({k2: src.get(k2) for k2 in ("title_fmt", "body_fmt", "upper")})


def design_text(ch: Channel) -> str:
    st = ch.style
    return (
        "🎨 <b>Дизайн сообщений</b>\n\n"
        f"Рамка: {esc(st.get('frame') or 'нет')}\n"
        f"Подпись внизу: {esc(st.get('footer') or 'нет')}\n\n"
        "Выберите готовый дизайн или соберите свой: рамка, подпись, шрифт и тексты уровней. "
        "Свой набор можно сохранить как «Мой дизайн» и применять к другим каналам."
    )


def design_kb(store: SettingsStore, ch: Channel, uid: int) -> InlineKeyboardMarkup:
    k = ch.key
    kb = InlineKeyboardBuilder()
    kb.button(text="🎨 Готовые дизайны", callback_data=f"d:{k}:list")
    kb.button(text="🖼 Рамка", callback_data=f"d:{k}:frame")
    kb.button(text="✍️ Подпись внизу", callback_data=f"d:{k}:footer")
    kb.button(text="🔤 Шрифт для всех уровней", callback_data=f"f:{k}:all:open")
    rows = [1, 2, 1]
    if ch.style.get("footer"):
        kb.button(text="🗑 Убрать подпись", callback_data=f"d:{k}:delfooter")
        rows.append(1)
    kb.button(text="💾 Сохранить как «Мой дизайн»", callback_data=f"d:{k}:mysave")
    rows.append(1)
    if str(uid) in store.s.my_designs:
        kb.button(text="⭐ Применить «Мой дизайн»", callback_data=f"d:{k}:myapply")
        rows.append(1)
    kb.button(text="⬅️ Назад", callback_data=f"h:{k}:open")
    rows.append(1)
    return kb_of(kb, *rows)


def design_list_kb(ch: Channel) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, d in DESIGNS.items():
        kb.button(text=f"🎨 {d['name']}", callback_data=f"d:{ch.key}:view:{key}")
    kb.button(text="⬅️ Назад", callback_data=f"d:{ch.key}:menu")
    return kb_of(kb, 1)


def design_view_text(ch: Channel, key: str) -> str:
    d = DESIGNS[key]
    parts = [render_level(d["levels"][lv], build_context(ch.region_name or ch.region_query, lv, ("AIR",)), ch.style) for lv in LEVEL_KEYS]
    return f"🎨 <b>{esc(d['name'])}</b>\n\n" + "\n\n— — —\n\n".join(parts) + "\n\nФото и включение/выключение не изменятся."


def design_view_kb(ch: Channel, key: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Применить ко всем уровням", callback_data=f"d:{ch.key}:apply:{key}")
    kb.button(text="⬅️ Другие дизайны", callback_data=f"d:{ch.key}:list")
    return kb_of(kb, 1)


def frame_kb(ch: Channel) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i, (value, label) in enumerate(FRAMES):
        kb.button(text=("✓ " if ch.style.get("frame") == value else "") + label, callback_data=f"d:{ch.key}:setframe:{i}")
    kb.button(text="⬅️ Назад", callback_data=f"d:{ch.key}:menu")
    return kb_of(kb, 1)


# ================= карта =================

def map_text(ch: Channel) -> str:
    m = ch.map
    on = "  ".join(f"{LV_ICON[lv]} {'✅' if m['render_on'].get(lv) else '⛔'}" for lv in LEVEL_KEYS)
    return (
        "🗺 <b>Карта к сообщению</b>\n\n"
        "Бот сам рисует карту Украины: красным и жёлтым показано, где сейчас тревога, а ваш район отмечен кружком с белой рамкой. "
        "Картинка прикрепляется к сообщению.\n\n"
        f"Прикреплять к уровням: {on}\n"
        f"Кнопка-ссылка под сообщением: {'вкл ✅' if m['button_on'] else 'выкл'}\n\n"
        "Если карта включена, она заменяет своё фото уровня."
    )


def map_kb(ch: Channel) -> InlineKeyboardMarkup:
    m, k = ch.map, ch.key
    kb = InlineKeyboardBuilder()
    for lv in LEVEL_KEYS:
        kb.button(text=f"{LV_ICON[lv]} {'✅ с картой' if m['render_on'].get(lv) else '⛔ без карты'}", callback_data=f"p:{k}:il:{lv}")
    kb.button(text="👁 Пример: красный", callback_data=f"p:{k}:prev:red")
    kb.button(text="👁 Пример: жёлтый", callback_data=f"p:{k}:prev:yellow")
    kb.button(text=f"🔗 Кнопка-ссылка: {'вкл ✅' if m['button_on'] else 'выкл'}", callback_data=f"p:{k}:btn")
    kb.button(text=("✓ " if m["button_url"] == MAP_SITES["alerts"][1] else "") + "alerts.in.ua", callback_data=f"p:{k}:site:alerts")
    kb.button(text=("✓ " if m["button_url"] == MAP_SITES["ua"][1] else "") + "map.ukrainealarm.com", callback_data=f"p:{k}:site:ua")
    kb.button(text="⬅️ Назад", callback_data=f"h:{k}:open")
    return kb_of(kb, 1, 1, 1, 2, 1, 2, 1)


# ================= доступ =================

def access_text(store: SettingsStore, admin_ids: set[int]) -> str:
    owners = ", ".join(f"<code>{i}</code>" for i in sorted(admin_ids)) or "—"
    lines = [
        f"• {esc(store.s.manager_names.get(str(i), 'Помощник'))} — <code>{i}</code>, каналов: {len(store.of_user(i))}"
        for i in store.s.managers
    ] or ["Пока никого нет."]
    return (
        "👥 <b>Доступ к боту</b>\n\n"
        f"Владельцы: {owners}\n\n"
        "<b>Помощники:</b>\n" + "\n".join(lines) + "\n\n"
        "У каждого помощника свои каналы и свои настройки. Ваши он не видит, а вы не видите его. "
        "Помощник не может выдавать доступ другим. Если убрать помощника, его каналы тоже удалятся из бота."
    )


def access_kb(store: SettingsStore) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i in store.s.managers:
        kb.button(text=f"🗑 Убрать: {store.s.manager_names.get(str(i), i)}", callback_data=f"a:del:{i}")
    kb.button(text="➕ Добавить по ID", callback_data="a:add")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    return kb_of(kb, 1)


def cancel_kb(back: str = "m:main") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data=back)
    return kb.as_markup()


# ================= команды =================

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    await state.clear()
    uid = message.from_user.id
    if uid in admin_ids or uid in store.s.managers:
        await show_main(message, store, admin_ids, fresh=True)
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
    await show_main(message, store, admin_ids, fresh=True)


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
    action, s = parts[1], store.s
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
        s.my_designs.pop(str(uid), None)
        removed = store.remove_user_channels(uid)
        store.save()
        await show(cb, access_text(store, admin_ids), access_kb(store))
        await cb.answer(f"Доступ убран. Удалено каналов: {removed}", show_alert=True)
        try:
            await bot.send_message(uid, "Ваш доступ к боту отключён.")
        except Exception:  # noqa: BLE001
            pass
        return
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
        await show_main(cb, store, admin_ids)
    elif key == "settings" and owner:
        kb = InlineKeyboardBuilder()
        for n in INTERVALS:
            kb.button(text=("✓ " if store.s.poll_interval == n else "") + f"{n} сек", callback_data=f"s:int:{n}")
        kb.button(text="⬅️ Назад", callback_data="m:main")
        await show(cb, "⚙️ <b>Как часто проверять тревогу</b>\n\nОбщая настройка для всех каналов. Чем меньше число, тем быстрее сообщение, но больше запросов к сервису. Обычно хватает 20 секунд.", kb_of(kb, 4, 1))
    elif key == "access":
        if not owner:
            await cb.answer("Только для владельца", show_alert=True)
            return
        await show(cb, access_text(store, admin_ids), access_kb(store))
    await cb.answer()


@router.callback_query(F.data.startswith("s:int:"), Owner())
async def cb_interval(cb: CallbackQuery, store: SettingsStore):
    store.s.poll_interval = int(cb.data.split(":")[2])
    store.save()
    kb = InlineKeyboardBuilder()
    for n in INTERVALS:
        kb.button(text=("✓ " if store.s.poll_interval == n else "") + f"{n} сек", callback_data=f"s:int:{n}")
    kb.button(text="⬅️ Назад", callback_data="m:main")
    await show(cb, "⚙️ <b>Как часто проверять тревогу</b>\n\nСохранено ✅", kb_of(kb, 4, 1))
    await cb.answer()


# ================= добавление канала =================

@router.callback_query(F.data == "c:add", Admin())
async def cb_add_channel(cb: CallbackQuery, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    uid = cb.from_user.id
    limit = MAX_CHANNELS_OWNER if uid in admin_ids else MAX_CHANNELS_MANAGER
    if len(store.of_user(uid)) >= limit:
        await cb.answer(f"Можно подключить не больше {limit} каналов.", show_alert=True)
        return
    await state.set_state(Form.channel)
    await show(cb, (
        "📢 <b>Добавить канал</b>\n\n"
        "1. Добавьте этого бота в канал администратором (с правом публикации).\n"
        "2. Перешлите мне сюда любое сообщение из канала или напишите его имя, например @my_channel.\n\n"
        "Вы сами должны быть администратором этого канала."
    ), cancel_kb())
    await cb.answer()


@router.message(Form.channel, Admin())
async def got_channel(message: Message, state: FSMContext, store: SettingsStore, admin_ids: set[int], bot):
    uid = message.from_user.id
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
        bot_member = await bot.get_chat_member(chat.id, bot.id)
        user_member = await bot.get_chat_member(chat.id, uid)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не получилось получить доступ к каналу: {e}\nДобавьте бота в канал администратором и попробуйте ещё раз.")
        return
    if bot_member.status not in ("administrator", "creator"):
        await message.answer("Бот в канале не администратор. Сделайте его админом с правом публикации и попробуйте ещё раз.")
        return
    if user_member.status not in ("administrator", "creator"):
        await message.answer("Подключить канал может только его администратор.")
        return
    existing = store.by_chat(chat.id)
    if existing is not None:
        await message.answer("Этот канал уже добавлен вами." if existing.owner == uid else "Этот канал уже подключён другим пользователем.")
        return
    await state.clear()
    ch = store.add_channel(uid, str(chat.id), chat.title or str(chat.username or chat.id))
    await show_channel(message, ch, fresh=True, prefix="✅ Канал добавлен.\n\n")


# ================= канал: основные действия =================

@router.callback_query(F.data.startswith("h:"), Admin())
async def cb_channel(cb: CallbackQuery, state: FSMContext, store: SettingsStore, watcher: Watcher, admin_ids: set[int], bot):
    _, key, action = cb.data.split(":")[:3]
    ch = own(store, cb.from_user.id, key)
    if ch is None:
        await no_channel(cb, store, admin_ids)
        return
    await state.clear()
    k = ch.key

    if action == "open":
        await show_channel(cb, ch)
    elif action == "msgs":
        await show(cb, f"✏️ <b>Сообщения — {esc(ch.title)}</b>\n\nВыберите, какое сообщение настроить.", msgs_kb(ch))
    elif action == "types":
        await show(cb, (
            "☢️ <b>Другие типы тревог</b>\n\n"
            "Бот сам сообщает в канал, когда сервис объявляет в вашем районе артиллерийский обстрел, уличные бои, "
            "химическую или радиационную угрозу, и когда она заканчивается. "
            "У каждого типа свои тексты, фото и шрифт. Ненужное можно выключить внутри сообщения."
        ), types_kb(ch))
    elif action == "toggle":
        ch.enabled = not ch.enabled
        store.save()
        await show_channel(cb, ch)
    elif action == "region":
        kb = InlineKeyboardBuilder()
        kb.button(text=f"📍 {DEFAULT_REGION}", callback_data=f"h:{k}:regdef")
        kb.button(text="✍️ Другой район (ввести название)", callback_data=f"h:{k}:regtype")
        kb.button(text="⬅️ Назад", callback_data=f"h:{k}:open")
        await show(cb, f"📍 <b>Район</b>\n\nСейчас: {esc(ch.region_name or ch.region_query)}", kb_of(kb, 1))
    elif action == "regdef":
        await apply_region(cb, store, watcher, ch, DEFAULT_REGION)
        return
    elif action == "regtype":
        await state.set_state(Form.region)
        await state.update_data(key=k)
        await show(cb, "📍 Напишите название района по-украински, как на сайте тревог. Например: Ізмаїльський район", cancel_kb(f"h:{k}:open"))
    elif action == "check":
        try:
            lvl, others = await watcher.snapshot(ch)
        except Exception as e:  # noqa: BLE001
            await cb.answer(f"Ошибка запроса: {e}"[:190], show_alert=True)
            return
        extra = f"\n{lvl.reason}" if lvl.reason else ""
        more = "".join(f"\n{LV_ICON[API_TO_KEY[t]]} {LV_NAME[API_TO_KEY[t]]}" for t in sorted(others) if t in API_TO_KEY)
        await cb.answer(f"Сейчас: {STATE_NAME[lvl.level]}{extra}{more}"[:190], show_alert=True)
        return
    elif action == "test":
        kb = InlineKeyboardBuilder()
        for lv in LEVEL_KEYS:
            kb.button(text=f"{LV_ICON[lv]} Тест: {LV_NAME[lv].lower()}", callback_data=f"t:{k}:{lv}")
        kb.button(text="⬅️ Назад", callback_data=f"h:{k}:open")
        await show(cb, "📨 <b>Тест в канал</b>\n\nОтправит в канал пробное сообщение выбранного уровня, с вашим оформлением и картой. Внизу будет пометка, что это тест.", kb_of(kb, 1))
    elif action == "delete":
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Да, удалить", callback_data=f"h:{k}:deleteok")
        kb.button(text="↩️ Отмена", callback_data=f"h:{k}:open")
        await show(cb, f"🗑 Удалить канал «{esc(ch.title)}» из бота?\n\nВсе его настройки пропадут. Сам канал в Телеграме не затрагивается.", kb_of(kb, 1))
    elif action == "deleteok":
        store.remove_channel(k)
        await show_main(cb, store, admin_ids, prefix="🗑 Канал удалён.\n\n")
    await cb.answer()


async def apply_region(event, store: SettingsStore, watcher: Watcher, ch: Channel, query: str) -> None:
    is_cb = isinstance(event, CallbackQuery)

    async def say(text: str) -> None:
        if is_cb:
            await event.answer(text[:190], show_alert=True)
        else:
            await event.answer(text)

    try:
        region = await watcher.resolve_region(ch, query)
    except Exception as e:  # noqa: BLE001
        await say(f"Ошибка запроса: {e}")
        return
    if region is None:
        await say("Не нашёл такой район. Пишите по-украински, как на сайте тревог.")
        return
    await show_channel(event, ch, fresh=not is_cb, prefix=f"✅ Район: {esc(region.name)}\n\n")
    if is_cb:
        await event.answer()


@router.message(Form.region, F.text, Admin())
async def got_region(message: Message, state: FSMContext, store: SettingsStore, watcher: Watcher):
    key = (await state.get_data()).get("key")
    await state.clear()
    ch = own(store, message.from_user.id, key or "")
    if ch is None:
        await message.answer("Канал не найден. Откройте /menu")
        return
    await apply_region(message, store, watcher, ch, message.text.strip())


# ================= тест =================

@router.callback_query(F.data.startswith("t:"), Admin())
async def cb_test(cb: CallbackQuery, store: SettingsStore, watcher: Watcher, admin_ids: set[int], bot):
    _, key, lv = cb.data.split(":")
    ch = own(store, cb.from_user.id, key)
    if ch is None or lv not in MSG_KEYS:
        await no_channel(cb, store, admin_ids)
        return
    await cb.answer("Отправляю…")
    try:
        await watcher.ensure_region(ch)
        text = watcher.format(ch, lv) + "\n\n🧪 <i>Це тестове повідомлення</i>"
        await send_post(bot, ch.id, text, await watcher.attachment(ch, lv), watcher.button(ch))
    except Exception as e:  # noqa: BLE001
        await cb.message.answer(f"❌ Не отправилось: {esc(e)}", parse_mode="HTML")
        return
    await cb.message.answer(f"✅ Тест ({LV_NAME[lv].lower()}) отправлен в «{esc(ch.title)}»", parse_mode="HTML")


# ================= уровни сообщений =================

@router.callback_query(F.data.startswith("l:"), Admin())
async def cb_level(cb: CallbackQuery, state: FSMContext, store: SettingsStore, watcher: Watcher, admin_ids: set[int], bot):
    _, key, lv, action = cb.data.split(":")[:4]
    ch = own(store, cb.from_user.id, key)
    if ch is None or lv not in MSG_KEYS:
        await no_channel(cb, store, admin_ids)
        return
    c = ch.levels[lv]
    first, _, rest = c["text"].partition("\n")

    if action == "open":
        await state.clear()
        await show_level(cb, ch, lv)
    elif action in ("text", "title", "body"):
        await state.set_state(Form.text)
        await state.update_data(key=key, level=lv, mode=action)
        if action == "title":
            head, cur = "Отправьте новый заголовок (первую строку).", f"<code>{esc(first)}</code>"
        elif action == "body":
            head, cur = "Отправьте новый текст, который идёт под заголовком.", (f"<pre>{esc(rest)}</pre>" if rest else "(пусто)")
        else:
            head, cur = "Отправьте весь текст одним сообщением. Первая строка будет заголовком.", f"<pre>{esc(c['text'])}</pre>"
        await show(cb, (
            f"✏️ <b>{LV_NAME[lv]}</b>\n\n{head} Нажмите на текст ниже, чтобы скопировать, поправьте и отправьте мне.\n\n{cur}\n\n"
            "Подстановки, которые заменятся сами:\n" + esc(PLACEHOLDERS)
        ), cancel_kb(f"l:{key}:{lv}:open"))
    elif action == "photo":
        await state.set_state(Form.photo)
        await state.update_data(key=key, level=lv)
        await show(cb, f"🖼 <b>Своё фото — {LV_NAME[lv].lower()}</b>\n\nОтправьте мне картинку как фото (не как файл). Если для этого уровня включена карта, фото не используется: карта главнее.", cancel_kb(f"l:{key}:{lv}:open"))
    elif action == "delphoto":
        c["photo"] = ""
        store.save()
        await show_level(cb, ch, lv)
    elif action == "reset":
        c.update({k2: v for k2, v in copy.deepcopy(default_levels()[lv]).items() if k2 not in ("photo", "enabled")})
        store.save()
        await show_level(cb, ch, lv)
    elif action == "toggle":
        c["enabled"] = not c.get("enabled", True)
        store.save()
        await show_level(cb, ch, lv)
    elif action == "fmt":
        await show(cb, fmt_text(ch, lv), fmt_kb(ch, lv))
    elif action == "prev":
        await cb.answer("Готовлю предпросмотр…")
        try:
            await watcher.ensure_region(ch)
        except Exception:  # noqa: BLE001
            pass
        await send_post(bot, cb.message.chat.id, watcher.format(ch, lv), await watcher.attachment(ch, lv), watcher.button(ch))
        await show_level(cb, ch, lv, fresh=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("f:"), Admin())
async def cb_format(cb: CallbackQuery, store: SettingsStore, admin_ids: set[int]):
    parts = cb.data.split(":")
    key, lv, what = parts[1], parts[2], parts[3]
    ch = own(store, cb.from_user.id, key)
    if ch is None or (lv != "all" and lv not in MSG_KEYS):
        await no_channel(cb, store, admin_ids)
        return
    targets = list(MSG_KEYS) if lv == "all" else [lv]
    new_upper = not ch.levels[targets[0]].get("upper", False)
    for t in targets:
        c = ch.levels[t]
        if what == "t":
            c["title_fmt"] = parts[4]
        elif what == "b":
            c["body_fmt"] = parts[4]
        elif what == "u":
            c["upper"] = new_upper
    store.save()
    await show(cb, fmt_text(ch, lv), fmt_kb(ch, lv))
    await cb.answer()


# ================= дизайн =================

@router.callback_query(F.data.startswith("d:"), Admin())
async def cb_design(cb: CallbackQuery, state: FSMContext, store: SettingsStore, admin_ids: set[int]):
    parts = cb.data.split(":")
    key, action = parts[1], parts[2]
    uid = cb.from_user.id
    ch = own(store, uid, key)
    if ch is None:
        await no_channel(cb, store, admin_ids)
        return
    await state.clear()

    if action == "menu":
        await show(cb, design_text(ch), design_kb(store, ch, uid))
    elif action == "list":
        await show(cb, "🎨 <b>Готовые дизайны</b>\n\nВыберите, чтобы посмотреть. Ничего не изменится, пока не нажмёте «Применить».", design_list_kb(ch))
    elif action == "view" and parts[3] in DESIGNS:
        await show(cb, design_view_text(ch, parts[3]), design_view_kb(ch, parts[3]))
    elif action == "apply" and parts[3] in DESIGNS:
        for lv in LEVEL_KEYS:
            ch.levels[lv].update(copy.deepcopy(DESIGNS[parts[3]]["levels"][lv]))
        restyle_types(ch, DESIGNS[parts[3]]["levels"]["red"])
        store.save()
        await show(cb, f"✅ Дизайн «{esc(DESIGNS[parts[3]]['name'])}» применён.\n\n" + design_text(ch), design_kb(store, ch, uid))
    elif action == "frame":
        await show(cb, "🖼 <b>Рамка</b>\n\nЛиния сверху и снизу сообщения.", frame_kb(ch))
    elif action == "setframe":
        i = int(parts[3])
        if 0 <= i < len(FRAMES):
            ch.style["frame"] = FRAMES[i][0]
            store.save()
        await show(cb, "🖼 <b>Рамка</b>\n\nЛиния сверху и снизу сообщения.\n\n" + sample_ctx_text(ch, "red"), frame_kb(ch))
    elif action == "footer":
        await state.set_state(Form.footer)
        await state.update_data(key=key)
        cur = esc(ch.style.get("footer") or "нет")
        await show(cb, f"✍️ <b>Подпись внизу</b>\n\nОтправьте текст, который будет в конце каждого сообщения, например название канала или ссылку.\nСейчас: {cur}", cancel_kb(f"d:{key}:menu"))
    elif action == "delfooter":
        ch.style["footer"] = ""
        store.save()
        await show(cb, design_text(ch), design_kb(store, ch, uid))
    elif action == "mysave":
        store.s.my_designs[str(uid)] = {
            "levels": {lv: {k2: ch.levels[lv].get(k2) for k2 in ("text", "title_fmt", "body_fmt", "upper")} for lv in LEVEL_KEYS},
            "style": copy.deepcopy(ch.style),
        }
        store.save()
        await show(cb, "💾 Сохранено как «Мой дизайн» ✅ Его можно применить к любому вашему каналу.\n\n" + design_text(ch), design_kb(store, ch, uid))
    elif action == "myapply":
        mine = store.s.my_designs.get(str(uid))
        if not mine:
            await cb.answer("У вас ещё нет сохранённого дизайна", show_alert=True)
            return
        if mine:
            for lv in LEVEL_KEYS:
                if lv in mine["levels"]:
                    ch.levels[lv].update(copy.deepcopy(mine["levels"][lv]))
            if "red" in mine["levels"]:
                restyle_types(ch, mine["levels"]["red"])
            ch.style.update(copy.deepcopy(mine["style"]))
            store.save()
        await show(cb, "⭐ «Мой дизайн» применён ✅\n\n" + design_text(ch), design_kb(store, ch, uid))
    await cb.answer()


@router.message(Form.footer, F.text, Admin())
async def got_footer(message: Message, state: FSMContext, store: SettingsStore):
    key = (await state.get_data()).get("key")
    await state.clear()
    ch = own(store, message.from_user.id, key or "")
    if ch is None:
        await message.answer("Канал не найден. Откройте /menu")
        return
    ch.style["footer"] = message.text.strip()[:200]
    store.save()
    await show(message, design_text(ch), design_kb(store, ch, message.from_user.id), fresh=True)


# ================= карта =================

@router.callback_query(F.data.startswith("p:"), Admin())
async def cb_map(cb: CallbackQuery, state: FSMContext, store: SettingsStore, watcher: Watcher, admin_ids: set[int], bot):
    parts = cb.data.split(":")
    key, action = parts[1], parts[2]
    ch = own(store, cb.from_user.id, key)
    if ch is None:
        await no_channel(cb, store, admin_ids)
        return
    await state.clear()
    m = ch.map

    if action == "il" and parts[3] in LEVEL_KEYS:
        m["render_on"][parts[3]] = not m["render_on"].get(parts[3])
        store.save()
    elif action == "btn":
        m["button_on"] = not m["button_on"]
        store.save()
    elif action == "site" and parts[3] in MAP_SITES:
        m["button_url"] = MAP_SITES[parts[3]][1]
        store.save()
    elif action == "prev" and parts[3] in (RED, YELLOW):
        await cb.answer("Рисую карту…")
        try:
            await watcher.ensure_region(ch)
            img = await watcher.map_image(ch, parts[3], sample=True)
        except Exception as e:  # noqa: BLE001
            await cb.message.answer(f"❌ Не получилось нарисовать: {esc(e)}", parse_mode="HTML")
            return
        await send_post(bot, cb.message.chat.id, f"🗺 Пример карты: {LV_NAME[parts[3]].lower()}. Красные и жёлтые области — условный пример, ваш район отмечен кружком.", img)
        await show(cb, map_text(ch), map_kb(ch), fresh=True)
        return
    await show(cb, map_text(ch), map_kb(ch))
    await cb.answer()


# ================= ввод от пользователя =================

@router.message(Form.text, F.text, Admin())
async def got_text(message: Message, state: FSMContext, store: SettingsStore):
    data = await state.get_data()
    lv, mode = data.get("level"), data.get("mode", "text")
    await state.clear()
    ch = own(store, message.from_user.id, data.get("key") or "")
    if ch is None or lv not in MSG_KEYS:
        return
    c = ch.levels[lv]
    first, _, rest = c["text"].partition("\n")
    new = message.text.strip()
    if mode == "title":
        c["text"] = new.replace("\n", " ") + ("\n" + rest if rest else "")
    elif mode == "body":
        c["text"] = first + ("\n" + new if new else "")
    else:
        c["text"] = new
    store.save()
    await show_level(message, ch, lv, fresh=True)


@router.message(Form.photo, F.photo, Admin())
async def got_photo(message: Message, state: FSMContext, store: SettingsStore):
    data = await state.get_data()
    lv = data.get("level")
    await state.clear()
    ch = own(store, message.from_user.id, data.get("key") or "")
    if ch is not None and lv in MSG_KEYS:
        ch.levels[lv]["photo"] = message.photo[-1].file_id
        store.save()
        await show_level(message, ch, lv, fresh=True)


@router.message(Form.photo, Admin())
async def need_photo(message: Message):
    await message.answer("Нужно отправить именно фото (не файл). Попробуйте ещё раз или нажмите «Отмена» выше.")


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
import re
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
    # берём из строки только числа: подойдёт и «711826556», и «ID:711826556», и несколько через запятую
    admin_ids = {int(x) for x in re.findall(r"-?\d+", os.environ.get("ADMIN_IDS", ""))}
    if not admin_ids:
        log.warning("ADMIN_IDS пуст: владельца нет, панель никому не доступна. Напишите боту /id и впишите свой ID в ADMIN_IDS.")

    store = SettingsStore(Path(os.environ.get("DATA_DIR", "./data")) / "settings.json")
    bot = Bot(token)

    async with aiohttp.ClientSession() as session:
        client = AlarmClient(session, api_key)
        log.info("Источник данных: %s", client.source)

        async def send(channel: str, text: str, photo: str = "", button=None) -> None:
            await send_post(bot, channel, text, photo, button)

        watcher = Watcher(store, client.region_alerts, send, client.regions, client.all_alerts)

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
