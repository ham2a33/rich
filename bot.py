"""
MLBB Boost Telegram Bot — single-file version (aiogram 3.x)
Run: python bot.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv

# ── Paths & config ──────────────────────────────────────────────────────────

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "photos"
DB_PATH = BASE_DIR / "bot.db"

logging.basicConfig(level=logging.INFO, stream=sys.stdout)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_chat_id: int
    booster_group_id: int
    kaspi_card_number: str
    rank_tier_price: int = 500
    star_price: int = 200
    mpp_point_price: int = 100
    bonus_per_order: int = 50
    bonus_reward_threshold: int = 500
    vip_order_threshold: int = 5


def get_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "")
    if not token:
        raise ValueError("BOT_TOKEN is not set in .env")
    return Settings(
        bot_token=token,
        admin_chat_id=int(os.getenv("ADMIN_CHAT_ID", "0")),
        booster_group_id=int(os.getenv("BOOSTER_GROUP_ID", "0")),
        kaspi_card_number=os.getenv("KASPI_CARD_NUMBER", ""),
    )


RANKS = [
    ("warrior", "⚔️ Warrior"),
    ("elite", "🛡 Elite"),
    ("master", "🎯 Master"),
    ("grandmaster", "👑 Grandmaster"),
    ("epic", "💎 Epic"),
    ("legend", "🔥 Legend"),
    ("mythic", "🏆 Mythic"),
]
RANK_INDEX = {key: idx for idx, (key, _) in enumerate(RANKS)}
RANK_LABELS = {key: label for key, label in RANKS}

ORDER_CAPTION = (
    "✨ СТАРТ БУСТА ЗА 3 ШАГА 🏅\n\n"
    "1️⃣ Рассчитайте цену и параметры заказа\n"
    "2️⃣ Отправьте заказ — примут за 1-3 минуты\n"
    "3️⃣ Подтвердите оплату и следите за прогрессом в чате\n\n"
    "🎮 Нужен кастомный формат? Напишите @admin — подберём решение за пару сообщений."
)

PHOTO_FILES = [
    "main_menu.jpg",
    "order.jpg",
    "payment.jpg",
    "profile.jpg",
    "top_boosters.jpg",
    "reviews.jpg",
    "bonus.jpg",
]

# ── Placeholder banners ─────────────────────────────────────────────────────


def ensure_photos() -> None:
    PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    missing = [f for f in PHOTO_FILES if not (PHOTOS_DIR / f).exists()]
    if not missing:
        return
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        logger.warning("Pillow not installed — add banner images to %s", PHOTOS_DIR)
        return

    titles = {
        "main_menu.jpg": "MLBB PRO BOOST",
        "order.jpg": "ORDER BOOST",
        "payment.jpg": "PAYMENT",
        "profile.jpg": "MY PROFILE",
        "top_boosters.jpg": "TOP BOOSTERS",
        "reviews.jpg": "REVIEWS",
        "bonus.jpg": "MY BONUSES",
    }
    for name in missing:
        img = Image.new("RGB", (1280, 720), color="#1a1a2e")
        draw = ImageDraw.Draw(img)
        draw.rectangle([(40, 40), (1240, 680)], outline="#7C3AED", width=6)
        title = titles.get(name, "BANNER")
        try:
            font = ImageFont.truetype("arial.ttf", 64)
        except OSError:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), title, font=font)
        draw.text(
            ((1280 - bbox[2] + bbox[0]) / 2, 320),
            title,
            fill="#8B5CF6",
            font=font,
        )
        img.save(PHOTOS_DIR / name, quality=90)
        logger.info("Created placeholder: %s", name)


# ── Database ────────────────────────────────────────────────────────────────


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                service TEXT NOT NULL,
                details TEXT NOT NULL,
                price INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_payment',
                booster_id INTEGER,
                booster_username TEXT,
                payment_file_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS user_bonuses (
                user_id INTEGER PRIMARY KEY,
                bonus_points INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await db.commit()


async def create_order(
    user_id: int,
    username: str | None,
    service: str,
    details: dict[str, Any],
    price: int,
) -> int:
    now = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO orders (user_id, username, service, details, price, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending_payment', ?)
            """,
            (user_id, username, service, json.dumps(details, ensure_ascii=False), price, now),
        )
        await db.commit()
        return cursor.lastrowid


async def get_order(order_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
        row = await cursor.fetchone()
        if not row:
            return None
        data = dict(row)
        data["details"] = json.loads(data["details"])
        return data


async def update_order(order_id: int, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [order_id]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE orders SET {columns} WHERE id = ?", values)
        await db.commit()


async def count_user_orders(user_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT COUNT(*) FROM orders WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        return row[0] if row else 0


async def get_user_bonus_points(user_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT bonus_points FROM user_bonuses WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else 0


async def add_bonus_points(user_id: int, points: int) -> int:
    current = await get_user_bonus_points(user_id)
    new_total = current + points
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO user_bonuses (user_id, bonus_points) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET bonus_points = excluded.bonus_points
            """,
            (user_id, new_total),
        )
        await db.commit()
    return new_total


# ── Pricing ─────────────────────────────────────────────────────────────────


def calculate_rank_price(current_rank: str, desired_rank: str, settings: Settings) -> int:
    diff = RANK_INDEX[desired_rank] - RANK_INDEX[current_rank]
    return diff * settings.rank_tier_price if diff > 0 else 0


def calculate_stars_price(stars: int, settings: Settings) -> int:
    return stars * settings.star_price


def calculate_mpp_price(mpp: int, settings: Settings) -> int:
    return mpp * settings.mpp_point_price


# ── Helpers ───────────────────────────────────────────────────────────────────


def display_name(user) -> str:
    if user.username:
        return f"@{user.username}"
    return user.full_name or "Игрок"


def user_status(total_orders: int) -> str:
    settings = get_settings()
    if total_orders >= settings.vip_order_threshold:
        return "VIP"
    if total_orders >= 1:
        return "Постоянный"
    return "Новичок"


def format_order_details(order: dict) -> str:
    service, details = order["service"], order["details"]
    if service == "rank":
        return (
            f"📈 Ранг буст\n"
            f"Текущий: {details['current_label']}\n"
            f"Желаемый: {details['desired_label']}"
        )
    if service == "stars":
        return f"⭐ Звёзды: {details['stars']} шт."
    if service == "mpp":
        return f"🎯 MPP: {details['mpp']} очков"
    return str(details)


async def send_photo_screen(
    target: Message | Bot,
    chat_id: int | None,
    photo: str,
    caption: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message:
    photo_path = PHOTOS_DIR / photo
    if not photo_path.exists():
        raise FileNotFoundError(f"Banner not found: {photo_path}")
    file = FSInputFile(photo_path)
    if isinstance(target, Message):
        return await target.answer_photo(photo=file, caption=caption, reply_markup=reply_markup)
    if chat_id is None:
        raise ValueError("chat_id is required when using Bot directly")
    return await target.send_photo(
        chat_id=chat_id, photo=file, caption=caption, reply_markup=reply_markup
    )


# ── Keyboards ───────────────────────────────────────────────────────────────


def _btn(text: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("🚀 Заказать буст", "menu:order")],
            [_btn("🏆 Топ бустеров", "menu:top_boosters"), _btn("🎁 Мои бонусы", "menu:bonuses")],
            [_btn("⭐ Отзывы", "menu:reviews"), _btn("👤 Мой профиль", "menu:profile")],
        ]
    )


def back_to_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("◀️ Главное меню", "menu:main")]])


def service_type_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("📈 Ранг буст", "order:service:rank")],
            [_btn("⭐ Звёзды", "order:service:stars")],
            [_btn("🎯 MPP (Mythic Points)", "order:service:mpp")],
            [_btn("◀️ Назад", "menu:main")],
        ]
    )


def rank_kb(prefix: str, exclude_below: int | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for idx, (key, label) in enumerate(RANKS):
        if exclude_below is not None and idx <= exclude_below:
            continue
        row.append(_btn(label, f"{prefix}:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("◀️ Назад", "menu:order")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def stars_count_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for n in [1, 3, 5, 10, 15, 20, 30, 50]:
        row.append(_btn(f"⭐ {n}", f"order:stars:{n}"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("◀️ Назад", "menu:order")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def mpp_count_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for n in [10, 25, 50, 100, 200, 500]:
        row.append(_btn(f"🎯 {n} MPP", f"order:mpp:{n}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("◀️ Назад", "menu:order")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def order_confirm_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("💳 Перейти к оплате", f"order:pay:{order_id}")],
            [_btn("◀️ Отмена", "menu:main")],
        ]
    )


def payment_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("◀️ Отмена заказа", f"order:cancel:{order_id}")],
            [_btn("🏠 Главное меню", "menu:main")],
        ]
    )


def admin_order_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _btn("✅ Подтвердить", f"admin:confirm:{order_id}"),
                _btn("❌ Отклонить", f"admin:reject:{order_id}"),
            ]
        ]
    )


def claim_order_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn("🎮 Взять заказ", f"booster:claim:{order_id}")]]
    )


# ── FSM ─────────────────────────────────────────────────────────────────────


class OrderStates(StatesGroup):
    choosing_service = State()
    choosing_current_rank = State()
    choosing_desired_rank = State()
    choosing_stars = State()
    choosing_mpp = State()
    awaiting_payment = State()


# ── Handlers ────────────────────────────────────────────────────────────────

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    name = message.from_user.first_name if message.from_user else "Игрок"
    caption = (
        f"🏆 MLBB PRO BOOST\n\n"
        f"Привет, {name}! Добро пожаловать в сервис профессионального бустинга.\n\n"
        f"С чего начнём?"
    )
    await send_photo_screen(message, None, "main_menu.jpg", caption, main_menu_kb())


@router.callback_query(F.data == "menu:main")
async def show_main_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    name = callback.from_user.first_name
    caption = (
        f"🏆 MLBB PRO BOOST\n\n"
        f"Привет, {name}! Добро пожаловать в сервис профессионального бустинга.\n\n"
        f"С чего начнём?"
    )
    await send_photo_screen(callback.message, None, "main_menu.jpg", caption, main_menu_kb())


@router.callback_query(F.data == "menu:top_boosters")
async def show_top_boosters(callback: CallbackQuery) -> None:
    await callback.answer()
    caption = (
        "🏆 ТОП БУСТЕРОВ\n\n"
        "1. @ProBooster — 847 заказов ⭐ 4.98\n"
        "2. @MythicKing — 612 заказов ⭐ 4.96\n"
        "3. @LegendCarry — 534 заказа ⭐ 4.95\n"
        "4. @StarGrinder — 489 заказов ⭐ 4.94\n"
        "5. @EpicMaster — 401 заказ ⭐ 4.93\n\n"
        "Все бустеры проходят проверку и работают с гарантией результата."
    )
    await send_photo_screen(callback.message, None, "top_boosters.jpg", caption, back_to_menu_kb())


@router.callback_query(F.data == "menu:reviews")
async def show_reviews(callback: CallbackQuery) -> None:
    await callback.answer()
    caption = (
        "⭐ ОТЗЫВЫ КЛИЕНТОВ\n\n"
        "💬 @user123: «Буст с Legend до Mythic за 2 дня — всё чётко!»\n"
        "💬 @mlbb_fan: «Оплата через Kaspi, подтвердили за минуту. Рекомендую!»\n"
        "💬 @carry_me: «MPP накрутили быстро, бустер на связи 24/7.»\n\n"
        "Более 2000 успешных заказов. Ваш отзыв — после завершения буста!"
    )
    await send_photo_screen(callback.message, None, "reviews.jpg", caption, back_to_menu_kb())


@router.callback_query(F.data == "menu:bonuses")
async def show_bonuses(callback: CallbackQuery) -> None:
    await callback.answer()
    settings = get_settings()
    points = await get_user_bonus_points(callback.from_user.id)
    remainder = settings.bonus_reward_threshold - (points % settings.bonus_reward_threshold)
    if remainder == settings.bonus_reward_threshold:
        remainder = 0
    caption = (
        "🎁 МОИ БОНУСЫ\n\n"
        f"💎 Текущий баланс: {points} баллов\n"
        f"🎯 До следующей награды: {remainder} баллов\n\n"
        f"За каждый подтверждённый заказ — +{settings.bonus_per_order} баллов.\n"
        f"Награда каждые {settings.bonus_reward_threshold} баллов: скидка 10% на следующий заказ!"
    )
    await send_photo_screen(callback.message, None, "bonus.jpg", caption, back_to_menu_kb())


@router.callback_query(F.data == "menu:profile")
async def show_profile(callback: CallbackQuery) -> None:
    await callback.answer()
    user = callback.from_user
    total = await count_user_orders(user.id)
    caption = (
        "👤 МОЙ ПРОФИЛЬ\n\n"
        f"🆔 Пользователь: {display_name(user)}\n"
        f"📦 Всего заказов: {total}\n"
        f"🏅 Статус: {user_status(total)}\n\n"
        "VIP-статус открывается после 5+ подтверждённых заказов."
    )
    await send_photo_screen(callback.message, None, "profile.jpg", caption, back_to_menu_kb())


@router.callback_query(F.data == "menu:order")
async def start_order(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(OrderStates.choosing_service)
    await send_photo_screen(callback.message, None, "order.jpg", ORDER_CAPTION, service_type_kb())


@router.callback_query(F.data == "order:service:rank")
async def select_rank_service(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.update_data(service="rank")
    await state.set_state(OrderStates.choosing_current_rank)
    await send_photo_screen(
        callback.message, None, "order.jpg",
        ORDER_CAPTION + "\n\n📍 Шаг 1/2: выберите текущий ранг",
        rank_kb("order:current"),
    )


@router.callback_query(F.data.startswith("order:current:"))
async def select_current_rank(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    rank_key = callback.data.split(":")[-1]
    await state.update_data(current_rank=rank_key)
    await state.set_state(OrderStates.choosing_desired_rank)
    await send_photo_screen(
        callback.message, None, "order.jpg",
        ORDER_CAPTION + f"\n\n📍 Текущий ранг: {RANK_LABELS[rank_key]}\n📍 Шаг 2/2: выберите желаемый ранг",
        rank_kb("order:desired", exclude_below=RANK_INDEX[rank_key]),
    )


@router.callback_query(F.data.startswith("order:desired:"))
async def select_desired_rank(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    desired_key = callback.data.split(":")[-1]
    data = await state.get_data()
    current_key = data["current_rank"]
    settings = get_settings()
    price = calculate_rank_price(current_key, desired_key, settings)
    if price <= 0:
        await callback.answer("Желаемый ранг должен быть выше текущего!", show_alert=True)
        return

    details = {
        "current_rank": current_key,
        "desired_rank": desired_key,
        "current_label": RANK_LABELS[current_key],
        "desired_label": RANK_LABELS[desired_key],
    }
    order_id = await create_order(
        callback.from_user.id, callback.from_user.username, "rank", details, price
    )
    await state.clear()
    caption = (
        "📋 СВОДКА ЗАКАЗА\n\n"
        f"{format_order_details({'service': 'rank', 'details': details})}\n\n"
        f"💰 Стоимость: {price:,} KZT\n\n"
        "Нажмите «Перейти к оплате» для продолжения."
    )
    await send_photo_screen(callback.message, None, "order.jpg", caption, order_confirm_kb(order_id))


@router.callback_query(F.data == "order:service:stars")
async def select_stars_service(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(OrderStates.choosing_stars)
    await send_photo_screen(
        callback.message, None, "order.jpg",
        ORDER_CAPTION + "\n\n⭐ Выберите количество звёзд",
        stars_count_kb(),
    )


@router.callback_query(F.data.startswith("order:stars:"))
async def select_stars_count(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    stars = int(callback.data.split(":")[-1])
    settings = get_settings()
    price = calculate_stars_price(stars, settings)
    details = {"stars": stars}
    order_id = await create_order(
        callback.from_user.id, callback.from_user.username, "stars", details, price
    )
    await state.clear()
    caption = (
        "📋 СВОДКА ЗАКАЗА\n\n"
        f"⭐ Звёзды: {stars} шт.\n\n"
        f"💰 Стоимость: {price:,} KZT\n\n"
        "Нажмите «Перейти к оплате» для продолжения."
    )
    await send_photo_screen(callback.message, None, "order.jpg", caption, order_confirm_kb(order_id))


@router.callback_query(F.data == "order:service:mpp")
async def select_mpp_service(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(OrderStates.choosing_mpp)
    await send_photo_screen(
        callback.message, None, "order.jpg",
        ORDER_CAPTION + "\n\n🎯 Выберите количество MPP",
        mpp_count_kb(),
    )


@router.callback_query(F.data.startswith("order:mpp:"))
async def select_mpp_count(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    mpp = int(callback.data.split(":")[-1])
    settings = get_settings()
    price = calculate_mpp_price(mpp, settings)
    details = {"mpp": mpp}
    order_id = await create_order(
        callback.from_user.id, callback.from_user.username, "mpp", details, price
    )
    await state.clear()
    caption = (
        "📋 СВОДКА ЗАКАЗА\n\n"
        f"🎯 MPP: {mpp} очков\n\n"
        f"💰 Стоимость: {price:,} KZT\n\n"
        "Нажмите «Перейти к оплате» для продолжения."
    )
    await send_photo_screen(callback.message, None, "order.jpg", caption, order_confirm_kb(order_id))


@router.callback_query(F.data.startswith("order:cancel:"))
async def cancel_order(callback: CallbackQuery) -> None:
    await callback.answer()
    order_id = int(callback.data.split(":")[-1])
    await update_order(order_id, status="cancelled")
    await send_photo_screen(
        callback.message, None, "main_menu.jpg",
        "❌ Заказ отменён.\n\nВы можете оформить новый заказ в любое время.",
        back_to_menu_kb(),
    )


@router.callback_query(F.data.startswith("order:pay:"))
async def start_payment(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    order_id = int(callback.data.split(":")[-1])
    order = await get_order(order_id)
    if not order or order["user_id"] != callback.from_user.id:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] == "cancelled":
        await callback.answer("Этот заказ уже отменён.", show_alert=True)
        return

    settings = get_settings()
    await state.set_state(OrderStates.awaiting_payment)
    await state.update_data(order_id=order_id)
    caption = (
        "💳 ОПЛАТА ЗАКАЗА\n\n"
        f"📋 Заказ #{order_id}\n"
        f"{format_order_details(order)}\n\n"
        f"💰 Сумма: {order['price']:,} KZT\n\n"
        f"🏦 Переведите на Kaspi:\n<code>{settings.kaspi_card_number}</code>\n\n"
        "📸 После оплаты отправьте скриншот перевода в этот чат."
    )
    await send_photo_screen(callback.message, None, "payment.jpg", caption, payment_kb(order_id))


@router.message(OrderStates.awaiting_payment, F.photo)
async def receive_payment_screenshot(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    order_id = data.get("order_id")
    if not order_id:
        await state.clear()
        return

    order = await get_order(order_id)
    if not order or order["user_id"] != message.from_user.id:
        await state.clear()
        return

    photo = message.photo[-1]
    await update_order(order_id, status="payment_sent", payment_file_id=photo.file_id)
    await state.clear()

    settings = get_settings()
    admin_caption = (
        "🆕 НОВЫЙ ЗАКАЗ\n\n"
        f"👤 Клиент: {display_name(message.from_user)}\n"
        f"🆔 User ID: {message.from_user.id}\n"
        f"📋 Заказ #{order_id}\n"
        f"{format_order_details(order)}\n\n"
        f"💰 Сумма: {order['price']:,} KZT"
    )
    await bot.send_photo(
        chat_id=settings.admin_chat_id,
        photo=photo.file_id,
        caption=admin_caption,
        reply_markup=admin_order_kb(order_id),
    )
    await send_photo_screen(
        message, None, "payment.jpg",
        f"✅ Скриншот получен!\n\nЗаказ #{order_id} отправлен на проверку.\n"
        "Ожидайте подтверждения оплаты — обычно это занимает 1-3 минуты.",
        back_to_menu_kb(),
    )


@router.message(OrderStates.awaiting_payment)
async def payment_expect_photo(message: Message) -> None:
    await send_photo_screen(
        message, None, "payment.jpg",
        "📸 Пожалуйста, отправьте скриншот оплаты как фото.\n\n"
        "Перейдите в галерею и выберите изображение чека Kaspi.",
    )


@router.callback_query(F.data.startswith("admin:confirm:"))
async def admin_confirm_order(callback: CallbackQuery, bot: Bot) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await get_order(order_id)
    if not order:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] not in ("payment_sent", "pending_payment"):
        await callback.answer("Заказ уже обработан.", show_alert=True)
        return

    settings = get_settings()
    if callback.message.chat.id != settings.admin_chat_id:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await update_order(order_id, status="confirmed")
    await add_bonus_points(order["user_id"], settings.bonus_per_order)

    await send_photo_screen(
        bot, order["user_id"], "payment.jpg",
        "✅ Оплата подтверждена! Ваш заказ принят.",
    )

    booster_caption = (
        "🎮 НОВЫЙ ЗАКАЗ ДЛЯ БУСТЕРОВ\n\n"
        f"📋 Заказ #{order_id}\n"
        f"👤 Клиент: @{order['username'] or 'без username'}\n"
        f"{format_order_details(order)}\n\n"
        f"💰 Сумма: {order['price']:,} KZT"
    )
    payment_file_id = order.get("payment_file_id")
    if payment_file_id:
        await bot.send_photo(
            chat_id=settings.booster_group_id,
            photo=payment_file_id,
            caption=booster_caption,
            reply_markup=claim_order_kb(order_id),
        )
    else:
        await send_photo_screen(
            bot, settings.booster_group_id, "order.jpg",
            booster_caption, claim_order_kb(order_id),
        )

    await callback.answer("Заказ подтверждён!")
    if callback.message.caption:
        await callback.message.edit_caption(
            caption=callback.message.caption + "\n\n✅ Подтверждено", reply_markup=None
        )


@router.callback_query(F.data.startswith("admin:reject:"))
async def admin_reject_order(callback: CallbackQuery, bot: Bot) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await get_order(order_id)
    if not order:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] not in ("payment_sent", "pending_payment"):
        await callback.answer("Заказ уже обработан.", show_alert=True)
        return

    settings = get_settings()
    if callback.message.chat.id != settings.admin_chat_id:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await update_order(order_id, status="rejected")
    await send_photo_screen(
        bot, order["user_id"], "payment.jpg",
        "❌ Оплата не подтверждена.\n\n"
        "Свяжитесь с поддержкой @admin, если считаете это ошибкой.",
    )
    await callback.answer("Заказ отклонён.")
    if callback.message.caption:
        await callback.message.edit_caption(
            caption=callback.message.caption + "\n\n❌ Отклонено", reply_markup=None
        )


@router.callback_query(F.data.startswith("booster:claim:"))
async def booster_claim_order(callback: CallbackQuery, bot: Bot) -> None:
    order_id = int(callback.data.split(":")[-1])
    order = await get_order(order_id)
    if not order:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] != "confirmed":
        await callback.answer("Этот заказ уже взят или недоступен.", show_alert=True)
        return

    booster = callback.from_user
    await update_order(
        order_id, status="claimed",
        booster_id=booster.id, booster_username=booster.username,
    )
    booster_name = display_name(booster)
    await send_photo_screen(
        bot, order["user_id"], "order.jpg",
        f"🎮 Ваш заказ #{order_id} взят в работу!\n\n"
        f"Бустер: {booster_name}\n"
        "Скоро с вами свяжутся в личных сообщениях.",
    )
    await callback.answer("Заказ закреплён за вами!")
    if callback.message.caption:
        await callback.message.edit_caption(
            caption=callback.message.caption + f"\n\n🎮 Взял: {booster_name}", reply_markup=None
        )


# ── Entry point ─────────────────────────────────────────────────────────────


async def main() -> None:
    ensure_photos()
    await init_db()

    settings = get_settings()
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    logger.info("Bot started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
