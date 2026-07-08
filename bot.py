import asyncio
import os
import logging
import sys
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from aiogram.types import InputMediaPhoto, InputMediaVideo, InputMediaDocument, KeyboardButton, ReplyKeyboardMarkup
from dotenv import load_dotenv

# Загружаем переменные из .env файла
load_dotenv()

# --- НАСТРОЙКИ ИЗ ПЕРЕМЕННЫХ ОКРУЖЕНИЯ ---
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не найден в переменных окружения!")

CHANNEL_ID = int(os.getenv("CHANNEL_ID", "-1003971973429"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "7801573094"))
CHANNEL_LINK = os.getenv("CHANNEL_LINK", "https://t.me/your_channel")
DB_FILE = os.getenv("DB_FILE", "data/users_db.txt")
# ------------------------------------------

# Создаем папку для данных если её нет
os.makedirs(os.path.dirname(DB_FILE) if os.path.dirname(DB_FILE) else ".", exist_ok=True)

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

GIVEAWAY = {"active": False, "platform": "", "slot": "", "places": 0, "prize_per_one": 0, "end_time": None}
PARTICIPANTS = {}

class AdminStates(StatesGroup):
    get_platform = State()
    get_slot = State()
    get_places = State()
    get_prize = State()
    get_duration = State()

class UserStates(StatesGroup):
    get_id = State()
    get_bet = State()
    get_currency = State()
    get_win = State()
    get_screenshot = State()
    get_video = State()

# ===================== ФУНКЦИИ =====================

async def check_subscription(user_id: int) -> bool:
    """Проверка подписки на канал"""
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["creator", "administrator", "member"]
    except Exception:
        return False

def check_multiaccount(tg_id: int, platform_id: str) -> bool:
    """Проверка на мультиаккаунт"""
    if not os.path.exists(DB_FILE):
        return False
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                parts = line.strip().split("|")
                if len(parts) != 2:
                    continue
                saved_tg, saved_platform = parts
                if str(tg_id) == saved_tg or platform_id.strip().lower() == saved_platform.strip().lower():
                    return True
    except Exception:
        return False
    return False

def save_user(tg_id: int, platform_id: str):
    """Сохранение пользователя"""
    try:
        with open(DB_FILE, "a", encoding="utf-8") as f:
            f.write(f"{tg_id}|{platform_id.strip().lower()}\n")
    except Exception as e:
        logger.error(f"Ошибка сохранения пользователя: {e}")

# ===================== КНОПКИ ДЛЯ АДМИНА =====================

def get_admin_keyboard():
    """Главная админ-панель с кнопками"""
    builder = ReplyKeyboardBuilder()
    builder.add(
        KeyboardButton(text="🚀 ЗАПУСТИТЬ РОЗЫГРЫШ"),
        KeyboardButton(text="⏹ ОСТАНОВИТЬ РОЗЫГРЫШ"),
        KeyboardButton(text="📊 СТАТУС РОЗЫГРЫША"),
        KeyboardButton(text="👥 УЧАСТНИКИ")
    )
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_cancel_keyboard():
    """Кнопка отмены для админа"""
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="❌ ОТМЕНА"))
    return builder.as_markup(resize_keyboard=True)

# ===================== ОБРАБОТЧИК /start =====================

@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    """Главный обработчик /start"""
    user_id = message.from_user.id
    
    # Если это админ - показываем админ-панель
    if user_id == ADMIN_ID:
        await message.answer(
            f"👋 Привет, Админ!\n\n"
            f"🤖 Бот для розыгрышей заносов\n"
            f"📢 Канал: {CHANNEL_LINK}\n\n"
            f"Используй кнопки для управления:",
            reply_markup=get_admin_keyboard()
        )
        return
    
    # Проверяем активность розыгрыша
    if not GIVEAWAY["active"] or (GIVEAWAY["end_time"] and datetime.now() > GIVEAWAY["end_time"]):
        GIVEAWAY["active"] = False
        await message.answer(
            f"❌ Активных конкурсов сейчас нет.\n\n"
            f"📢 Подпишись на канал: {CHANNEL_LINK}\n"
            f"🔔 Когда начнется новый розыгрыш - ты узнаешь первым!"
        )
        return
    
    # ПРОВЕРКА ПОДПИСКИ!
    if not await check_subscription(user_id):
        kb = InlineKeyboardBuilder()
        kb.add(
            types.InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_LINK),
            types.InlineKeyboardButton(text="✅ Проверить подписку", callback_data="check_sub")
        )
        await message.answer(
            f"❌ Для участия в розыгрыше нужно подписаться на канал!\n\n"
            f"📢 Канал: {CHANNEL_LINK}\n\n"
            f"👇 Подпишись и нажми 'Проверить подписку':",
            reply_markup=kb.as_markup()
        )
        return
    
    # Если подписка есть - начинаем сбор данных
    await message.answer(
        f"🎰 <b>РОЗЫГРЫШ ЗАНОСОВ</b>\n\n"
        f"🏢 Платформа: <b>{GIVEAWAY['platform']}</b>\n"
        f"🎰 Слот: <b>{GIVEAWAY['slot']}</b>\n"
        f"💰 Призовых мест: <b>{GIVEAWAY['places']}</b>\n"
        f"💵 Приз: <b>{GIVEAWAY['prize_per_one']}</b>\n\n"
        f"📝 <b>ШАГ 1:</b> Введи свой <b>ID аккаунта</b> на платформе:",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="❌ Отмена")]],
            resize_keyboard=True
        )
    )
    await state.set_state(UserStates.get_id)

# ===================== ПРОВЕРКА ПОДПИСКИ (callback) =====================

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery, state: FSMContext):
    """Проверка подписки по кнопке"""
    user_id = callback.from_user.id
    
    if await check_subscription(user_id):
        # Подписка есть - начинаем сбор данных
        await callback.message.edit_text(
            f"✅ <b>Подписка подтверждена!</b>\n\n"
            f"🎰 <b>РОЗЫГРЫШ ЗАНОСОВ</b>\n"
            f"🏢 Платформа: <b>{GIVEAWAY['platform']}</b>\n"
            f"🎰 Слот: <b>{GIVEAWAY['slot']}</b>\n\n"
            f"📝 <b>ШАГ 1:</b> Введи свой <b>ID аккаунта</b> на платформе:",
            parse_mode="HTML"
        )
        await state.set_state(UserStates.get_id)
    else:
        await callback.answer("❌ Ты не подписан на канал! Подпишись и попробуй снова.", show_alert=True)

# ===================== СБОР ДАННЫХ ОТ ПОЛЬЗОВАТЕЛЯ =====================

@dp.message(F.text == "❌ Отмена")
async def cancel_user_participation(message: types.Message, state: FSMContext):
    """Отмена участия"""
    await state.clear()
    await message.answer(
        "❌ Участие отменено!",
        reply_markup=types.ReplyKeyboardRemove()
    )

@dp.message(UserStates.get_id)
async def user_get_id(message: types.Message, state: FSMContext):
    """ШАГ 1: Получение ID аккаунта"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    pid = message.text.strip()
    
    # Проверка на мультиаккаунт
    if check_multiaccount(message.from_user.id, pid):
        await message.answer(
            "❌ Ты уже участвуешь в этом розыгрыше!\n"
            "Один аккаунт - одна заявка."
        )
        return
    
    await state.update_data(platform_id=pid)
    await message.answer(
        f"✅ ID сохранен: <b>{pid}</b>\n\n"
        f"💰 <b>ШАГ 2:</b> Введи сумму твоей <b>СТАВКИ</b> (только число):",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="❌ Отмена")]],
            resize_keyboard=True
        )
    )
    await state.set_state(UserStates.get_bet)

@dp.message(UserStates.get_bet)
async def user_get_bet(message: types.Message, state: FSMContext):
    """ШАГ 2: Получение ставки"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    try:
        float(message.text.strip())
        await state.update_data(bet=message.text.strip())
        
        # Выбор валюты
        builder = InlineKeyboardBuilder()
        builder.add(
            types.InlineKeyboardButton(text="RUB 🇷🇺", callback_data="curr_RUB"),
            types.InlineKeyboardButton(text="USD 💵", callback_data="curr_USD"),
            types.InlineKeyboardButton(text="EUR 💶", callback_data="curr_EUR"),
            types.InlineKeyboardButton(text="USDT 🪙", callback_data="curr_USDT")
        )
        builder.adjust(2)
        
        await message.answer(
            f"💱 <b>ШАГ 3:</b> Выбери <b>ВАЛЮТУ</b> ставки:",
            parse_mode="HTML",
            reply_markup=builder.as_markup()
        )
        await state.set_state(UserStates.get_currency)
        
    except ValueError:
        await message.answer(
            "❌ Введи корректное число!\n"
            "Например: 1000",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="❌ Отмена")]],
                resize_keyboard=True
            )
        )

@dp.callback_query(UserStates.get_currency, F.data.startswith("curr_"))
async def user_get_currency(callback: types.CallbackQuery, state: FSMContext):
    """ШАГ 3: Получение валюты"""
    currency = callback.data.split("_")[1]
    await state.update_data(currency=currency)
    
    await callback.message.edit_text(
        f"🏆 <b>ШАГ 4:</b> Напиши сумму <b>ОБЩЕГО ВЫИГРЫША</b> (числом):\n\n"
        f"💡 Например: 5000",
        parse_mode="HTML"
    )
    await state.set_state(UserStates.get_win)
    await callback.answer()

@dp.message(UserStates.get_win)
async def user_get_win(message: types.Message, state: FSMContext):
    """ШАГ 4: Получение выигрыша"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    try:
        float(message.text.strip())
        await state.update_data(win=message.text.strip())
        
        await message.answer(
            f"📸 <b>ШАГ 5:</b> Отправь <b>СКРИНШОТ</b> заноса\n\n"
            f"На скриншоте должно быть видно:\n"
            f"✅ Платформу (например, 1Win)\n"
            f"✅ Слот (название игры)\n"
            f"✅ Сумму ставки\n"
            f"✅ Сумму выигрыша\n\n"
            f"📤 Отправь скриншот:",
            parse_mode="HTML",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="❌ Отмена")]],
                resize_keyboard=True
            )
        )
        await state.set_state(UserStates.get_screenshot)
        
    except ValueError:
        await message.answer(
            "❌ Введи корректное число!\n"
            "Например: 5000"
        )

@dp.message(UserStates.get_screenshot, F.photo)
async def user_get_screenshot(message: types.Message, state: FSMContext):
    """ШАГ 5: Получение скриншота"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    await state.update_data(screenshot_id=message.photo[-1].file_id)
    
    await message.answer(
        f"🎥 <b>ШАГ 6 (последний!):</b> Отправь <b>ВИДЕО</b> или <b>РЕПЛЕЙ</b> заноса\n\n"
        f"В видео должно быть видно:\n"
        f"✅ Процесс игры\n"
        f"✅ Момент выигрыша\n"
        f"✅ Сумму выигрыша\n\n"
        f"📤 Отправь видео или реплей:",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="❌ Отмена")]],
            resize_keyboard=True
        )
    )
    await state.set_state(UserStates.get_video)

@dp.message(UserStates.get_screenshot)
async def user_screenshot_invalid(message: types.Message):
    """Неверный формат скриншота"""
    await message.answer(
        "❌ Отправь именно <b>ФОТО</b> (скриншот)!\n\n"
        "Нажми на скрепку 📎 → выбери 'Фото' и отправь скриншот.",
        parse_mode="HTML"
    )

@dp.message(UserStates.get_video, F.video | F.document)
async def user_get_video(message: types.Message, state: FSMContext):
    """ШАГ 6: Получение видео"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    data = await state.get_data()
    tg_id = message.from_user.id
    pid = data['platform_id']
    
    # Проверка на мультиаккаунт
    if check_multiaccount(tg_id, pid):
        await message.answer("❌ Ошибка! Ты уже участвуешь.")
        await state.clear()
        return
    
    # Сохраняем пользователя
    save_user(tg_id, pid)
    
    username = f"@{message.from_user.username}" if message.from_user.username else "нет юзернейма"
    video_id = message.video.file_id if message.video else message.document.file_id
    
    # Добавляем участника
    PARTICIPANTS[str(tg_id)] = {
        "name": message.from_user.full_name,
        "username": username,
        "pid": pid
    }
    
    # Формируем отчет для админа
    report_text = (
        f"🎯 <b>НОВАЯ ЗАЯВКА НА КОНКУРС</b>\n\n"
        f"👤 Игрок: {message.from_user.full_name} ({username})\n"
        f"🆔 ID платформы: <code>{pid}</code>\n"
        f"🎰 Условия: {GIVEAWAY['platform']} | {GIVEAWAY['slot']}\n\n"
        f"💰 Ставка: <b>{data['bet']} {data['currency']}</b>\n"
        f"🏆 Выигрыш: <b>{data['win']} {data['currency']}</b>\n\n"
        f"📊 Всего участников: {len(PARTICIPANTS)}"
    )
    
    try:
        # Отправляем скриншот + видео админу
        media = [InputMediaPhoto(media=data['screenshot_id'], caption=report_text, parse_mode="HTML")]
        if message.document:
            media.append(InputMediaDocument(media=video_id))
        else:
            media.append(InputMediaVideo(media=video_id))
        
        await bot.send_media_group(chat_id=ADMIN_ID, media=media)
        
        # Уведомление админу
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=f"✅ Заявка от {message.from_user.full_name} принята!\n"
                 f"👥 Участников: {len(PARTICIPANTS)}"
        )
        
    except Exception as e:
        logger.error(f"Ошибка отправки админу: {e}")
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=f"⚠️ Ошибка отправки заявки от @{username}\n\n{report_text}",
            parse_mode="HTML"
        )
    
    # Ответ пользователю
    await message.answer(
        f"🎉 <b>СПАСИБО ЗА УЧАСТИЕ!</b>\n\n"
        f"✅ Твоя заявка отправлена на проверку.\n"
        f"📊 Твой ID: <code>{pid}</code>\n"
        f"💰 Ставка: {data['bet']} {data['currency']}\n"
        f"🏆 Выигрыш: {data['win']} {data['currency']}\n\n"
        f"📢 Результаты розыгрыша будут опубликованы в канале.\n"
        f"🔔 Подпишись и следи за новостями!",
        parse_mode="HTML",
        reply_markup=types.ReplyKeyboardRemove()
    )
    await state.clear()

@dp.message(UserStates.get_video)
async def user_video_invalid(message: types.Message):
    """Неверный формат видео"""
    await message.answer(
        "❌ Отправь именно <b>ВИДЕО</b> или <b>ДОКУМЕНТ</b> (реплей)!\n\n"
        "Нажми на скрепку 📎 → выбери 'Видео' или 'Документ' и отправь.",
        parse_mode="HTML"
    )

# ===================== ОСТАЛЬНЫЕ ХЕНДЛЕРЫ АДМИНА =====================

@dp.message(F.text == "🚀 ЗАПУСТИТЬ РОЗЫГРЫШ")
async def start_giveaway_button(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ У вас нет прав!")
        return
    
    if GIVEAWAY["active"]:
        await message.answer("❌ Розыгрыш уже активен! Сначала остановите текущий.")
        return
    
    await message.answer(
        "1️⃣ Введи название <b>ПЛАТФОРМЫ</b> (например: 1Win, BetBoom, и т.д.):",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(AdminStates.get_platform)

@dp.message(AdminStates.get_platform)
async def adm_platform(message: types.Message, state: FSMContext):
    if message.text == "❌ ОТМЕНА":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())
        return
    
    await state.update_data(platform=message.text.strip())
    await message.answer(
        "2️⃣ Введи название <b>СЛОТА</b> (или 'Любой'):",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(AdminStates.get_slot)

@dp.message(AdminStates.get_slot)
async def adm_slot(message: types.Message, state: FSMContext):
    if message.text == "❌ ОТМЕНА":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())
        return
    
    await state.update_data(slot=message.text.strip())
    await message.answer(
        "3️⃣ Сколько <b>ПРИЗОВЫХ МЕСТ</b>? (число):",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(AdminStates.get_places)

@dp.message(AdminStates.get_places)
async def adm_places(message: types.Message, state: FSMContext):
    if message.text == "❌ ОТМЕНА":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Пиши только числом!", reply_markup=get_cancel_keyboard())
        return
    
    await state.update_data(places=int(message.text))
    await message.answer(
        "4️⃣ Какой <b>ПРИЗ</b> на одного? (только число):",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(AdminStates.get_prize)

@dp.message(AdminStates.get_prize)
async def adm_prize(message: types.Message, state: FSMContext):
    if message.text == "❌ ОТМЕНА":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Пиши только числом!", reply_markup=get_cancel_keyboard())
        return
    
    await state.update_data(prize=int(message.text))
    
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="⏰ 1 час", callback_data="duration_1h"),
        types.InlineKeyboardButton(text="⏰ 2 часа", callback_data="duration_2h"),
        types.InlineKeyboardButton(text="⏰ 12 часов", callback_data="duration_12h"),
        types.InlineKeyboardButton(text="⏰ 1 день", callback_data="duration_1d")
    )
    builder.adjust(2)
    
    await message.answer(
        "5️⃣ Выбери <b>ДЛИТЕЛЬНОСТЬ</b> конкурса:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(AdminStates.get_duration)

@dp.callback_query(F.data.startswith("duration_"))
async def adm_duration(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ У вас нет прав!", show_alert=True)
        return
    
    duration = callback.data.split("_")[1]
    now = datetime.now()
    
    if duration == "1h":
        end = now + timedelta(hours=1)
        duration_text = "1 час"
    elif duration == "2h":
        end = now + timedelta(hours=2)
        duration_text = "2 часа"
    elif duration == "12h":
        end = now + timedelta(hours=12)
        duration_text = "12 часов"
    else:
        end = now + timedelta(days=1)
        duration_text = "1 день"
    
    data = await state.get_data()
    total_prize = data['places'] * data['prize']
    
    GIVEAWAY.update({
        "active": True,
        "platform": data['platform'],
        "slot": data['slot'],
        "places": data['places'],
        "prize_per_one": data['prize'],
        "end_time": end
    })
    
    PARTICIPANTS.clear()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    
    post = (
        f"🔥 <b>НОВЫЙ РОЗЫГРЫШ ЗАНОСОВ!</b> 🔥\n\n"
        f"🏢 <b>Платформа:</b> {GIVEAWAY['platform']}\n"
        f"🎰 <b>Слот:</b> {GIVEAWAY['slot']}\n"
        f"⏳ <b>До конца:</b> {end.strftime('%d.%m %H:%M')}\n\n"
        f"💰 <b>Призовых мест:</b> {GIVEAWAY['places']}\n"
        f"💵 <b>Каждому призеру:</b> {GIVEAWAY['prize_per_one']}\n"
        f"🏆 <b>Общий фонд:</b> {total_prize}\n\n"
        f"👇 Скорее заноси и жми кнопку ниже!"
    )
    
    kb = InlineKeyboardBuilder()
    kb.add(types.InlineKeyboardButton(
        text="🚀 Участвовать",
        url=f"https://t.me/{(await bot.get_me()).username}?start=go"
    ))
    
    try:
        await bot.send_message(
            chat_id=CHANNEL_ID,
            text=post,
            reply_markup=kb.as_markup(),
            parse_mode="HTML"
        )
        
        await callback.message.answer(
            f"✅ <b>Розыгрыш успешно запущен!</b>\n\n"
            f"📊 Статистика:\n"
            f"🏢 Платформа: {GIVEAWAY['platform']}\n"
            f"🎰 Слот: {GIVEAWAY['slot']}\n"
            f"💰 Призов: {GIVEAWAY['places']}\n"
            f"💵 Приз: {GIVEAWAY['prize_per_one']}\n"
            f"⏰ Длительность: {duration_text}\n"
            f"👥 Участников: 0\n\n"
            f"📢 Пост отправлен в канал!",
            parse_mode="HTML",
            reply_markup=get_admin_keyboard()
        )
        
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=f"📢 <b>Розыгрыш запущен!</b>\nБюджет: {total_prize}",
            parse_mode="HTML"
        )
        
    except Exception as e:
        logger.error(f"Ошибка отправки: {e}")
        await callback.message.answer(
            f"❌ Ошибка отправки в канал!\n{e}",
            reply_markup=get_admin_keyboard()
        )
    
    await state.clear()
    await callback.answer()

# ===================== ОСТАНОВКА И РАСПРЕДЕЛЕНИЕ МЕСТ =====================

@dp.message(F.text == "⏹ ОСТАНОВИТЬ РОЗЫГРЫШ")
async def stop_giveaway_button(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ У вас нет прав!")
        return
    
    if not GIVEAWAY["active"]:
        await message.answer("❌ Розыгрыш не активен!")
        return
    
    GIVEAWAY["active"] = False
    
    if not PARTICIPANTS:
        await message.answer("🛑 Розыгрыш остановлен. Участников не было.", reply_markup=get_admin_keyboard())
        return
    
    await message.answer(
        "🛑 Розыгрыш остановлен!\n\n"
        "Теперь нужно распределить места. Выбери игрока:",
        reply_markup=get_admin_keyboard()
    )
    
    builder = InlineKeyboardBuilder()
    for tg_id, info in PARTICIPANTS.items():
        username = info.get('username', 'нет юзернейма')
        builder.add(types.InlineKeyboardButton(
            text=f"👤 {info['pid']} ({username})",
            callback_data=f"setplace_{tg_id}"
        ))
    builder.adjust(1)
    await message.answer("👇 Список участников:", reply_markup=builder.as_markup())

@dp.message(F.text == "📊 СТАТУС РОЗЫГРЫША")
async def status_giveaway_button(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ У вас нет прав!")
        return
    
    if not GIVEAWAY["active"]:
        await message.answer(
            "❌ Розыгрыш НЕ АКТИВЕН\n\n"
            "Нажми '🚀 ЗАПУСТИТЬ РОЗЫГРЫШ' чтобы начать!",
            reply_markup=get_admin_keyboard()
        )
        return
    
    time_left = ""
    if GIVEAWAY["end_time"]:
        delta = GIVEAWAY["end_time"] - datetime.now()
        if delta.total_seconds() > 0:
            hours = delta.seconds // 3600
            minutes = (delta.seconds % 3600) // 60
            time_left = f"⏳ Осталось: {hours}ч {minutes}м"
        else:
            time_left = "⏰ Время вышло! Останови розыгрыш."
    
    status_text = (
        f"📊 <b>СТАТУС РОЗЫГРЫША</b>\n\n"
        f"🏢 Платформа: {GIVEAWAY['platform']}\n"
        f"🎰 Слот: {GIVEAWAY['slot']}\n"
        f"💰 Призовых мест: {GIVEAWAY['places']}\n"
        f"💵 Приз на одного: {GIVEAWAY['prize_per_one']}\n"
        f"👥 Участников: {len(PARTICIPANTS)}\n"
        f"{time_left}\n\n"
        f"📌 Статус: {'🟢 Активен' if GIVEAWAY['active'] else '🔴 Остановлен'}"
    )
    await message.answer(status_text, parse_mode="HTML", reply_markup=get_admin_keyboard())

@dp.message(F.text == "👥 УЧАСТНИКИ")
async def participants_button(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ У вас нет прав!")
        return
    
    if not PARTICIPANTS:
        await message.answer("📭 Пока нет участников.", reply_markup=get_admin_keyboard())
        return
    
    text = "👥 <b>СПИСОК УЧАСТНИКОВ</b>\n\n"
    for i, (tg_id, info) in enumerate(PARTICIPANTS.items(), 1):
        username = info.get('username', 'нет юзернейма')
        text += f"{i}. ID: <code>{info['pid']}</code> (@{username})\n"
    
    await message.answer(text, parse_mode="HTML", reply_markup=get_admin_keyboard())

@dp.callback_query(F.data.startswith("setplace_"))
async def choose_place_for_user(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ У вас нет прав!", show_alert=True)
        return
    
    user_id = callback.data.split("_")[1]
    
    if user_id not in PARTICIPANTS:
        await callback.answer("❌ Участник не найден!", show_alert=True)
        return
    
    builder = InlineKeyboardBuilder()
    for i in range(1, GIVEAWAY["places"] + 1):
        builder.add(types.InlineKeyboardButton(
            text=f"🏆 {i} место",
            callback_data=f"saveplace_{user_id}_{i}"
        ))
    builder.add(types.InlineKeyboardButton(
        text="📢 Опубликовать итоги",
        callback_data="publish_results"
    ))
    builder.adjust(1)
    
    info = PARTICIPANTS[user_id]
    await callback.message.edit_text(
        f"🎯 Выбери место для ID: <code>{info['pid']}</code>\n"
        f"👤 Игрок: {info.get('username', 'нет юзернейма')}",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("saveplace_"))
async def save_place(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ У вас нет прав!", show_alert=True)
        return
    
    try:
        _, user_id, place = callback.data.split("_")
        PARTICIPANTS[user_id]["final_place"] = int(place)
        
        builder = InlineKeyboardBuilder()
        for tg_id, info in PARTICIPANTS.items():
            status = f" -> {info['final_place']} место" if "final_place" in info else ""
            builder.add(types.InlineKeyboardButton(
                text=f"👤 {info['pid']}{status}",
                callback_data=f"setplace_{tg_id}"
            ))
        builder.add(types.InlineKeyboardButton(
            text="📢 ЗАВЕРШИТЬ И ОПУБЛИКОВАТЬ",
            callback_data="publish_results"
        ))
        builder.adjust(1)
        
        await callback.message.edit_text(
            f"✅ Место сохранено!\n\n"
            f"Назначь другие места или опубликуй итоги:",
            reply_markup=builder.as_markup()
        )
        
    except Exception as e:
        logger.error(f"Ошибка сохранения места: {e}")
        await callback.answer("❌ Ошибка!", show_alert=True)
    
    await callback.answer()

@dp.callback_query(F.data == "publish_results")
async def publish_to_channel(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ У вас нет прав!", show_alert=True)
        return
    
    results = {}
    for tg_id, info in PARTICIPANTS.items():
        if "final_place" in info:
            results[info["final_place"]] = {
                "pid": info['pid'],
                "username": info.get('username', 'нет юзернейма')
            }
    
    if not results:
        await callback.answer("❌ Места не назначены!", show_alert=True)
        return
    
    results_text = (
        f"🏆 <b>ИТОГИ РОЗЫГРЫША ЗАНОСОВ!</b> 🏆\n\n"
        f"🏢 Платформа: {GIVEAWAY['platform']}\n"
        f"🎰 Слот: {GIVEAWAY['slot']}\n\n"
    )
    
    emojis = {1: "🥇", 2: "🥈", 3: "🥉"}
    for place in sorted(results.keys()):
        info = results[place]
        emoji = emojis.get(place, f"🏅 {place}")
        results_text += f"{emoji} <b>{place} место:</b> {info['pid']} (@{info['username']}) — Приз: {GIVEAWAY['prize_per_one']}\n"
    
    results_text += f"\n🎉 <b>Поздравляем победителей!</b>"
    
    try:
        await bot.send_message(
            chat_id=CHANNEL_ID,
            text=results_text,
            parse_mode="HTML"
        )
        
        await callback.message.edit_text(
            f"✅ Итоги опубликованы в канале!\n\n{results_text}",
            parse_mode="HTML"
        )
        
        PARTICIPANTS.clear()
        await callback.message.answer(
            "🏁 Розыгрыш завершен!",
            reply_markup=get_admin_keyboard()
        )
        
    except Exception as e:
        logger.error(f"Ошибка публикации: {e}")
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)
    
    await callback.answer()

# ===================== ЗАПУСК БОТА =====================

async def main():
    logger.info("🤖 Бот запущен на Railway!")
    logger.info(f"Админ: {ADMIN_ID}")
    logger.info(f"Канал: {CHANNEL_ID}")
    
    try:
        await bot.send_message(
            chat_id=ADMIN_ID,
            text="✅ Бот запущен!\n\n"
                 "Используй кнопки для управления:",
            reply_markup=get_admin_keyboard()
        )
    except Exception as e:
        logger.error(f"Не удалось отправить сообщение админу: {e}")
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Бот остановлен")