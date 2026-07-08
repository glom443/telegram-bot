import asyncio
import os
import logging
import sys
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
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

# Хранилище данных розыгрыша
GIVEAWAY = {
    "active": False,      # Активен ли розыгрыш
    "platform": "",       # Платформа (1Win, BetBoom...)
    "slot": "",           # Слот (Lucky Jet, Aviator...)
    "places": 0,          # Количество призовых мест
    "prizes": [],         # Призы для каждого места [5000, 3000, 1000]
    "end_time": None      # Время окончания
}

# Участники: {tg_id: {pid, bet, win, currency, x, name, username, screenshot, video, status}}
PARTICIPANTS = {}

# ===================== СОСТОЯНИЯ ДЛЯ АДМИНА =====================
class AdminStates(StatesGroup):
    get_platform = State()   # Ввод платформы
    get_slot = State()       # Ввод слота
    get_places = State()     # Ввод количества мест
    get_prizes = State()     # Ввод призов
    get_duration = State()   # Выбор длительности
    edit_bet = State()       # Редактирование ставки
    edit_win = State()       # Редактирование выигрыша

# ===================== СОСТОЯНИЯ ДЛЯ ПОЛЬЗОВАТЕЛЯ =====================
class UserStates(StatesGroup):
    get_id = State()         # Ввод ID аккаунта
    get_bet = State()        # Ввод ставки
    get_currency = State()   # Выбор валюты
    get_win = State()        # Ввод выигрыша
    get_screenshot = State() # Отправка скриншота
    get_video = State()      # Отправка видео

# ===================== ФУНКЦИИ =====================

async def check_subscription(user_id: int) -> bool:
    """Проверка подписки на канал"""
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ["creator", "administrator", "member"]
    except Exception:
        return False

def check_multiaccount(tg_id: int, platform_id: str) -> bool:
    """Проверка на мультиаккаунт (один ID платформы = один участник)"""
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
    """Сохранение пользователя в БД (защита от мультиаккаунта)"""
    try:
        with open(DB_FILE, "a", encoding="utf-8") as f:
            f.write(f"{tg_id}|{platform_id.strip().lower()}\n")
    except Exception as e:
        logger.error(f"Ошибка сохранения пользователя: {e}")

def calculate_x(bet: float, win: float) -> int:
    """
    РАСЧЕТ ИКСОВ (ГЛАВНАЯ ФУНКЦИЯ!)
    
    Принцип: ИКСЫ = ВЫИГРЫШ / СТАВКА
    - int() - округляет вниз до целого числа
    - Пример: 24240 / 8 = 3030 X
    - Пример: 45000 / 20 = 2250 X
    - Пример: 40000 / 8 = 5000 X
    """
    if bet <= 0:
        return 0
    return int(win // bet)  # Целочисленное деление (округляет вниз)

# ===================== КНОПКИ ДЛЯ АДМИНА =====================

def get_admin_keyboard():
    """Главная админ-панель"""
    builder = ReplyKeyboardBuilder()
    builder.add(
        KeyboardButton(text="🚀 ЗАПУСТИТЬ РОЗЫГРЫШ"),
        KeyboardButton(text="⏹ ОСТАНОВИТЬ РОЗЫГРЫШ"),
        KeyboardButton(text="📊 СТАТУС"),
        KeyboardButton(text="👥 ЗАЯВКИ"),
        KeyboardButton(text="🏆 ИТОГИ")
    )
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_cancel_keyboard():
    """Кнопка отмены"""
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="❌ ОТМЕНА"))
    return builder.as_markup(resize_keyboard=True)

# ===================== КОМАНДА /start =====================

@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    """Обработчик команды /start"""
    user_id = message.from_user.id
    
    # Если админ - показываем админ-панель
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
            f"📢 Подпишись на канал: {CHANNEL_LINK}"
        )
        return
    
    # Проверка подписки
    if not await check_subscription(user_id):
        kb = InlineKeyboardBuilder()
        kb.add(
            types.InlineKeyboardButton(text="📢 Подписаться", url=CHANNEL_LINK),
            types.InlineKeyboardButton(text="✅ Проверить", callback_data="check_sub")
        )
        await message.answer(
            f"❌ Подпишись на канал!\n\n"
            f"📢 {CHANNEL_LINK}",
            reply_markup=kb.as_markup()
        )
        return
    
    # Начинаем сбор данных
    await message.answer(
        f"🎰 <b>РОЗЫГРЫШ ЗАНОСОВ</b>\n\n"
        f"🏢 Платформа: <b>{GIVEAWAY['platform']}</b>\n"
        f"🎰 Слот: <b>{GIVEAWAY['slot']}</b>\n"
        f"💰 Мест: <b>{GIVEAWAY['places']}</b>\n\n"
        f"📝 Введи свой <b>ID аккаунта</b>:",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="❌ Отмена")]],
            resize_keyboard=True
        )
    )
    await state.set_state(UserStates.get_id)

# ===================== ПРОВЕРКА ПОДПИСКИ =====================

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery, state: FSMContext):
    """Проверка подписки по кнопке"""
    if await check_subscription(callback.from_user.id):
        await callback.message.edit_text(
            f"✅ Подписка подтверждена!\n\n"
            f"🎰 <b>РОЗЫГРЫШ ЗАНОСОВ</b>\n"
            f"🏢 Платформа: <b>{GIVEAWAY['platform']}</b>\n"
            f"🎰 Слот: <b>{GIVEAWAY['slot']}</b>\n\n"
            f"📝 Введи свой <b>ID аккаунта</b>:",
            parse_mode="HTML"
        )
        await state.set_state(UserStates.get_id)
    else:
        await callback.answer("❌ Ты не подписан!", show_alert=True)

# ===================== ОТМЕНА =====================

@dp.message(F.text == "❌ Отмена")
async def cancel_user(message: types.Message, state: FSMContext):
    """Отмена участия"""
    await state.clear()
    await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())

@dp.message(F.text == "❌ ОТМЕНА")
async def cancel_admin(message: types.Message, state: FSMContext):
    """Отмена действия админа"""
    await state.clear()
    await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())

# ===================== СБОР ДАННЫХ ОТ УЧАСТНИКА =====================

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
        await message.answer("❌ Ты уже участвуешь в этом розыгрыше!")
        return
    
    await state.update_data(platform_id=pid)
    await message.answer(
        f"✅ ID сохранен: <b>{pid}</b>\n\n"
        f"💰 Введи сумму <b>СТАВКИ</b> (число):\n"
        f"💡 Например: 8",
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
        bet = float(message.text.strip().replace(',', '.'))
        if bet <= 0:
            await message.answer("❌ Ставка должна быть больше 0!")
            return
        
        await state.update_data(bet=bet)
        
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
            f"💱 Выбери <b>ВАЛЮТУ</b>:",
            parse_mode="HTML",
            reply_markup=builder.as_markup()
        )
        await state.set_state(UserStates.get_currency)
        
    except ValueError:
        await message.answer("❌ Введи корректное число!")

@dp.callback_query(UserStates.get_currency, F.data.startswith("curr_"))
async def user_get_currency(callback: types.CallbackQuery, state: FSMContext):
    """ШАГ 3: Получение валюты"""
    currency = callback.data.split("_")[1]
    await state.update_data(currency=currency)
    
    await callback.message.edit_text(
        f"🏆 Введи сумму <b>ВЫИГРЫША</b> (число):\n"
        f"💡 Например: 24240",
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
        win = float(message.text.strip().replace(',', '.'))
        if win <= 0:
            await message.answer("❌ Выигрыш должен быть больше 0!")
            return
        
        await state.update_data(win=win)
        
        await message.answer(
            f"📸 Отправь <b>СКРИНШОТ</b> заноса\n\n"
            f"Должно быть видно:\n"
            f"✅ Платформу\n"
            f"✅ Слот\n"
            f"✅ Ставку\n"
            f"✅ Выигрыш",
            parse_mode="HTML",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="❌ Отмена")]],
                resize_keyboard=True
            )
        )
        await state.set_state(UserStates.get_screenshot)
        
    except ValueError:
        await message.answer("❌ Введи корректное число!")

@dp.message(UserStates.get_screenshot, F.photo)
async def user_get_screenshot(message: types.Message, state: FSMContext):
    """ШАГ 5: Получение скриншота"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    await state.update_data(screenshot_id=message.photo[-1].file_id)
    
    await message.answer(
        f"🎥 Отправь <b>ВИДЕО</b> или <b>РЕПЛЕЙ</b> заноса",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="❌ Отмена")]],
            resize_keyboard=True
        )
    )
    await state.set_state(UserStates.get_video)

@dp.message(UserStates.get_screenshot)
async def user_screenshot_invalid(message: types.Message):
    await message.answer("❌ Отправь именно ФОТО!")

@dp.message(UserStates.get_video, F.video | F.document)
async def user_get_video(message: types.Message, state: FSMContext):
    """ШАГ 6: Получение видео - ЗАВЕРШЕНИЕ ЗАЯВКИ"""
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=types.ReplyKeyboardRemove())
        return
    
    data = await state.get_data()
    tg_id = message.from_user.id
    pid = data['platform_id']
    bet = data['bet']
    win = data['win']
    currency = data['currency']
    
    # 🔥 ГЛАВНОЕ: РАСЧЕТ ИКСОВ!
    x = calculate_x(bet, win)
    
    if check_multiaccount(tg_id, pid):
        await message.answer("❌ Ошибка! Ты уже участвуешь.")
        await state.clear()
        return
    
    save_user(tg_id, pid)
    
    username = f"@{message.from_user.username}" if message.from_user.username else "нет юзернейма"
    video_id = message.video.file_id if message.video else message.document.file_id
    
    # Сохраняем участника в БД с иксами
    PARTICIPANTS[str(tg_id)] = {
        "pid": pid,
        "bet": bet,
        "win": win,
        "currency": currency,
        "x": x,  # 🔥 ЗДЕСЬ ИКСЫ!
        "name": message.from_user.full_name,
        "username": username,
        "screenshot": data['screenshot_id'],
        "video": video_id,
        "status": "pending"  # pending, approved, rejected
    }
    
    # Отчет админу
    report_text = (
        f"🎯 <b>НОВАЯ ЗАЯВКА</b>\n\n"
        f"👤 {message.from_user.full_name} ({username})\n"
        f"🆔 ID: <code>{pid}</code>\n"
        f"🎰 {GIVEAWAY['platform']} | {GIVEAWAY['slot']}\n\n"
        f"💰 Ставка: <b>{bet} {currency}</b>\n"
        f"🏆 Выигрыш: <b>{win} {currency}</b>\n"
        f"🔥 <b>ИКСЫ: {x}X</b>\n\n"
        f"👥 Всего: {len(PARTICIPANTS)}"
    )
    
    try:
        media = [InputMediaPhoto(media=data['screenshot_id'], caption=report_text, parse_mode="HTML")]
        if message.document:
            media.append(InputMediaDocument(media=video_id))
        else:
            media.append(InputMediaVideo(media=video_id))
        
        await bot.send_media_group(chat_id=ADMIN_ID, media=media)
        
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=f"✅ Заявка от {message.from_user.full_name}\n🔥 {x}X"
        )
        
    except Exception as e:
        logger.error(f"Ошибка: {e}")
    
    await message.answer(
        f"🎉 <b>ЗАЯВКА ПРИНЯТА!</b>\n\n"
        f"✅ ID: <code>{pid}</code>\n"
        f"💰 Ставка: {bet} {currency}\n"
        f"🏆 Выигрыш: {win} {currency}\n"
        f"🔥 <b>ИКСЫ: {x}X</b>\n\n"
        f"📢 Жди результатов!",
        parse_mode="HTML",
        reply_markup=types.ReplyKeyboardRemove()
    )
    await state.clear()

@dp.message(UserStates.get_video)
async def user_video_invalid(message: types.Message):
    await message.answer("❌ Отправь ВИДЕО или ДОКУМЕНТ!")

# ===================== АДМИН: ЗАПУСК РОЗЫГРЫША =====================

@dp.message(F.text == "🚀 ЗАПУСТИТЬ РОЗЫГРЫШ")
async def start_giveaway(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    
    if GIVEAWAY["active"]:
        await message.answer("❌ Розыгрыш уже активен!")
        return
    
    await message.answer(
        "1️⃣ Название <b>ПЛАТФОРМЫ</b>:",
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
        "2️⃣ Название <b>СЛОТА</b> (или 'Любой'):",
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
        "3️⃣ Сколько <b>ПРИЗОВЫХ МЕСТ</b>?",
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
        await message.answer("❌ Пиши только числом!")
        return
    
    places = int(message.text)
    await state.update_data(places=places)
    
    await message.answer(
        f"💰 <b>Призы для каждого места</b>\n\n"
        f"Введи через запятую (от 1-го к последнему):\n"
        f"<b>Пример:</b> 5000, 3000, 1000\n\n"
        f"Всего мест: {places}",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(AdminStates.get_prizes)

@dp.message(AdminStates.get_prizes)
async def adm_prizes(message: types.Message, state: FSMContext):
    if message.text == "❌ ОТМЕНА":
        await state.clear()
        await message.answer("❌ Отменено!", reply_markup=get_admin_keyboard())
        return
    
    prizes_text = message.text.strip()
    prizes_list = [p.strip() for p in prizes_text.split(",")]
    
    data = await state.get_data()
    places = data.get('places', 0)
    
    if len(prizes_list) != places:
        await message.answer(
            f"❌ Нужно {places} призов, а ты ввел {len(prizes_list)}!\n"
            f"Пример: {', '.join(['1000' for _ in range(places)])}",
            reply_markup=get_cancel_keyboard()
        )
        return
    
    try:
        prizes_int = [int(p) for p in prizes_list]
    except ValueError:
        await message.answer("❌ Все призы должны быть числами!")
        return
    
    await state.update_data(prizes=prizes_int)
    
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="1 час", callback_data="dur_1h"),
        types.InlineKeyboardButton(text="2 часа", callback_data="dur_2h"),
        types.InlineKeyboardButton(text="12 часов", callback_data="dur_12h"),
        types.InlineKeyboardButton(text="1 день", callback_data="dur_1d")
    )
    builder.adjust(2)
    
    await message.answer(
        "⏰ Выбери <b>ДЛИТЕЛЬНОСТЬ</b>:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(AdminStates.get_duration)

@dp.callback_query(AdminStates.get_duration, F.data.startswith("dur_"))
async def adm_duration(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    dur = callback.data.split("_")[1]
    now = datetime.now()
    
    if dur == "1h":
        end = now + timedelta(hours=1)
        dur_text = "1 час"
    elif dur == "2h":
        end = now + timedelta(hours=2)
        dur_text = "2 часа"
    elif dur == "12h":
        end = now + timedelta(hours=12)
        dur_text = "12 часов"
    else:
        end = now + timedelta(days=1)
        dur_text = "1 день"
    
    data = await state.get_data()
    prizes = data['prizes']
    total_prize = sum(prizes)
    
    # ЗАПУСКАЕМ РОЗЫГРЫШ
    GIVEAWAY.update({
        "active": True,
        "platform": data['platform'],
        "slot": data['slot'],
        "places": data['places'],
        "prizes": prizes,
        "end_time": end
    })
    
    # Очищаем старых участников
    PARTICIPANTS.clear()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    
    # Пост в канал
    prizes_text = "\n".join([f"🏆 {i+1} место: {p}" for i, p in enumerate(prizes)])
    
    post = (
        f"🔥 <b>НОВЫЙ РОЗЫГРЫШ ЗАНОСОВ!</b> 🔥\n\n"
        f"🏢 <b>Платформа:</b> {GIVEAWAY['platform']}\n"
        f"🎰 <b>Слот:</b> {GIVEAWAY['slot']}\n"
        f"⏳ <b>До конца:</b> {end.strftime('%d.%m %H:%M')}\n\n"
        f"💰 <b>ПРИЗЫ:</b>\n{prizes_text}\n\n"
        f"🏆 <b>Общий фонд:</b> {total_prize}\n\n"
        f"👇 Скорее заноси и жми кнопку!"
    )
    
    kb = InlineKeyboardBuilder()
    kb.add(types.InlineKeyboardButton(
        text="🚀 Участвовать",
        url=f"https://t.me/{(await bot.get_me()).username}?start=go"
    ))
    
    try:
        await bot.send_message(CHANNEL_ID, post, reply_markup=kb.as_markup(), parse_mode="HTML")
        
        await callback.message.answer(
            f"✅ <b>Розыгрыш запущен!</b>\n\n"
            f"🏢 {GIVEAWAY['platform']} | {GIVEAWAY['slot']}\n"
            f"💰 Мест: {GIVEAWAY['places']}\n"
            f"💵 Призы: {', '.join(map(str, prizes))}\n"
            f"⏰ {dur_text}\n\n"
            f"📢 Пост отправлен в канал!",
            parse_mode="HTML",
            reply_markup=get_admin_keyboard()
        )
        
    except Exception as e:
        logger.error(f"Ошибка: {e}")
        await callback.message.answer(f"❌ Ошибка: {e}")
    
    await state.clear()
    await callback.answer()

# ===================== АДМИН: СТАТУС =====================

@dp.message(F.text == "📊 СТАТУС")
async def status_giveaway(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    
    if not GIVEAWAY["active"]:
        await message.answer(
            "❌ Розыгрыш НЕ АКТИВЕН",
            reply_markup=get_admin_keyboard()
        )
        return
    
    time_left = ""
    if GIVEAWAY["end_time"]:
        delta = GIVEAWAY["end_time"] - datetime.now()
        if delta.total_seconds() > 0:
            h = delta.seconds // 3600
            m = (delta.seconds % 3600) // 60
            time_left = f"⏳ Осталось: {h}ч {m}м"
        else:
            time_left = "⏰ Время вышло!"
    
    # Подсчет участников по статусам
    pending = sum(1 for p in PARTICIPANTS.values() if p['status'] == 'pending')
    approved = sum(1 for p in PARTICIPANTS.values() if p['status'] == 'approved')
    rejected = sum(1 for p in PARTICIPANTS.values() if p['status'] == 'rejected')
    
    await message.answer(
        f"📊 <b>СТАТУС РОЗЫГРЫША</b>\n\n"
        f"🏢 {GIVEAWAY['platform']}\n"
        f"🎰 {GIVEAWAY['slot']}\n"
        f"💰 Мест: {GIVEAWAY['places']}\n"
        f"💵 Призы: {', '.join(map(str, GIVEAWAY['prizes']))}\n"
        f"{time_left}\n\n"
        f"👥 Участников: {len(PARTICIPANTS)}\n"
        f"⏳ Ожидают: {pending}\n"
        f"✅ Одобрены: {approved}\n"
        f"❌ Отклонены: {rejected}\n"
        f"📌 {'🟢 Активен' if GIVEAWAY['active'] else '🔴 Остановлен'}",
        parse_mode="HTML",
        reply_markup=get_admin_keyboard()
    )

# ===================== АДМИН: ЗАЯВКИ =====================

@dp.message(F.text == "👥 ЗАЯВКИ")
async def manage_applications(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    
    if not PARTICIPANTS:
        await message.answer("📭 Пока нет заявок.", reply_markup=get_admin_keyboard())
        return
    
    builder = InlineKeyboardBuilder()
    for tg_id, info in PARTICIPANTS.items():
        status_emoji = "⏳" if info['status'] == "pending" else "✅" if info['status'] == "approved" else "❌"
        builder.add(types.InlineKeyboardButton(
            text=f"{status_emoji} {info['pid']} - {info['x']}X",
            callback_data=f"manage_{tg_id}"
        ))
    builder.adjust(1)
    
    await message.answer(
        f"👥 <b>ВСЕ ЗАЯВКИ</b>\n\n"
        f"Всего: {len(PARTICIPANTS)}\n"
        f"⏳ - ожидает\n"
        f"✅ - одобрена\n"
        f"❌ - отклонена\n\n"
        f"Выбери заявку:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )

@dp.callback_query(F.data.startswith("manage_"))
async def manage_single(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    tg_id = callback.data.split("_")[1]
    info = PARTICIPANTS[tg_id]
    
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="✏️ Изменить ставку", callback_data=f"editbet_{tg_id}"),
        types.InlineKeyboardButton(text="✏️ Изменить выигрыш", callback_data=f"editwin_{tg_id}"),
        types.InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve_{tg_id}"),
        types.InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_{tg_id}"),
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_applications")
    )
    builder.adjust(2)
    
    status_text = "⏳ Ожидает" if info['status'] == "pending" else "✅ Одобрена" if info['status'] == "approved" else "❌ Отклонена"
    
    await callback.message.edit_text(
        f"👤 <b>ЗАЯВКА</b>\n\n"
        f"🆔 ID: <code>{info['pid']}</code>\n"
        f"👤 {info['name']} ({info['username']})\n"
        f"💰 Ставка: <b>{info['bet']} {info['currency']}</b>\n"
        f"🏆 Выигрыш: <b>{info['win']} {info['currency']}</b>\n"
        f"🔥 <b>ИКСЫ: {info['x']}X</b>\n"
        f"📌 Статус: {status_text}\n\n"
        f"Выбери действие:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await callback.answer()

@dp.callback_query(F.data == "back_to_applications")
async def back_to_applications(callback: types.CallbackQuery):
    await manage_applications(callback.message)
    await callback.answer()

# ===================== АДМИН: РЕДАКТИРОВАНИЕ =====================

@dp.callback_query(F.data.startswith("editbet_"))
async def edit_bet(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    tg_id = callback.data.split("_")[1]
    await state.update_data(edit_tg_id=tg_id)
    
    await callback.message.edit_text(
        f"✏️ Введи <b>НОВУЮ СТАВКУ</b>\n\n"
        f"Текущая: {PARTICIPANTS[tg_id]['bet']}",
        parse_mode="HTML"
    )
    await state.set_state(AdminStates.edit_bet)
    await callback.answer()

@dp.message(AdminStates.edit_bet)
async def save_new_bet(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    
    try:
        new_bet = float(message.text.strip().replace(',', '.'))
        if new_bet <= 0:
            await message.answer("❌ Ставка должна быть > 0!")
            return
        
        data = await state.get_data()
        tg_id = data['edit_tg_id']
        
        old_bet = PARTICIPANTS[tg_id]['bet']
        win = PARTICIPANTS[tg_id]['win']
        
        PARTICIPANTS[tg_id]['bet'] = new_bet
        # 🔥 ПЕРЕСЧЕТ ИКСОВ!
        PARTICIPANTS[tg_id]['x'] = calculate_x(new_bet, win)
        
        await message.answer(
            f"✅ Ставка изменена!\n"
            f"Было: {old_bet}\n"
            f"Стало: {new_bet}\n"
            f"🔥 Новые иксы: {PARTICIPANTS[tg_id]['x']}X",
            reply_markup=get_admin_keyboard()
        )
        
        await manage_applications(message)
        
    except ValueError:
        await message.answer("❌ Введи корректное число!")
    
    await state.clear()

@dp.callback_query(F.data.startswith("editwin_"))
async def edit_win(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    tg_id = callback.data.split("_")[1]
    await state.update_data(edit_tg_id=tg_id)
    
    await callback.message.edit_text(
        f"✏️ Введи <b>НОВЫЙ ВЫИГРЫШ</b>\n\n"
        f"Текущий: {PARTICIPANTS[tg_id]['win']}",
        parse_mode="HTML"
    )
    await state.set_state(AdminStates.edit_win)
    await callback.answer()

@dp.message(AdminStates.edit_win)
async def save_new_win(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    
    try:
        new_win = float(message.text.strip().replace(',', '.'))
        if new_win <= 0:
            await message.answer("❌ Выигрыш должен быть > 0!")
            return
        
        data = await state.get_data()
        tg_id = data['edit_tg_id']
        
        old_win = PARTICIPANTS[tg_id]['win']
        bet = PARTICIPANTS[tg_id]['bet']
        
        PARTICIPANTS[tg_id]['win'] = new_win
        # 🔥 ПЕРЕСЧЕТ ИКСОВ!
        PARTICIPANTS[tg_id]['x'] = calculate_x(bet, new_win)
        
        await message.answer(
            f"✅ Выигрыш изменен!\n"
            f"Было: {old_win}\n"
            f"Стало: {new_win}\n"
            f"🔥 Новые иксы: {PARTICIPANTS[tg_id]['x']}X",
            reply_markup=get_admin_keyboard()
        )
        
        await manage_applications(message)
        
    except ValueError:
        await message.answer("❌ Введи корректное число!")
    
    await state.clear()

# ===================== АДМИН: ОДОБРЕНИЕ/ОТКЛОНЕНИЕ =====================

@dp.callback_query(F.data.startswith("approve_"))
async def approve_app(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    tg_id = callback.data.split("_")[1]
    PARTICIPANTS[tg_id]['status'] = "approved"
    
    try:
        await bot.send_message(
            chat_id=int(tg_id),
            text=f"✅ <b>ЗАЯВКА ОДОБРЕНА!</b>\n\n"
                 f"🔥 Иксы: {PARTICIPANTS[tg_id]['x']}X\n"
                 f"📊 ID: {PARTICIPANTS[tg_id]['pid']}\n\n"
                 f"Ожидай результатов розыгрыша!",
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    await callback.message.edit_text(
        f"✅ Заявка одобрена!\n"
        f"ID: {PARTICIPANTS[tg_id]['pid']}\n"
        f"🔥 {PARTICIPANTS[tg_id]['x']}X"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("reject_"))
async def reject_app(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    tg_id = callback.data.split("_")[1]
    PARTICIPANTS[tg_id]['status'] = "rejected"
    
    try:
        await bot.send_message(
            chat_id=int(tg_id),
            text=f"❌ <b>ЗАЯВКА ОТКЛОНЕНА</b>\n\n"
                 f"Причина: несоответствие данных или подозрение на фотошоп.\n\n"
                 f"Если это ошибка - свяжись с администратором.",
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    await callback.message.edit_text(
        f"❌ Заявка отклонена!\n"
        f"ID: {PARTICIPANTS[tg_id]['pid']}"
    )
    await callback.answer()

# ===================== АДМИН: ОСТАНОВКА И ИТОГИ =====================

@dp.message(F.text == "⏹ ОСТАНОВИТЬ РОЗЫГРЫШ")
async def stop_giveaway(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    
    if not GIVEAWAY["active"]:
        await message.answer("❌ Розыгрыш не активен!")
        return
    
    GIVEAWAY["active"] = False
    
    if not PARTICIPANTS:
        await message.answer("🛑 Участников нет.", reply_markup=get_admin_keyboard())
        return
    
    await message.answer(
        "🛑 Розыгрыш остановлен!\n\n"
        "🔥 Переходи к итогам - кнопка '🏆 ИТОГИ'",
        reply_markup=get_admin_keyboard()
    )

@dp.message(F.text == "🏆 ИТОГИ")
async def show_results(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    
    if not PARTICIPANTS:
        await message.answer("📭 Нет участников!", reply_markup=get_admin_keyboard())
        return
    
    # 🔥 ГЛАВНОЕ: СОРТИРОВКА ПО ИКСАМ (ОТ БОЛЬШЕГО К МЕНЬШЕМУ)
    sorted_participants = sorted(
        PARTICIPANTS.items(),
        key=lambda x: x[1]['x'],
        reverse=True  # ← ЧЕМ БОЛЬШЕ ИКС, ТЕМ ВЫШЕ МЕСТО!
    )
    
    # Оставляем только одобренных
    approved = [(tg_id, info) for tg_id, info in sorted_participants if info['status'] == 'approved']
    
    if not approved:
        await message.answer("❌ Нет одобренных заявок!", reply_markup=get_admin_keyboard())
        return
    
    results_text = f"🏆 <b>РЕЗУЛЬТАТЫ РОЗЫГРЫША</b>\n\n"
    results_text += f"🏢 {GIVEAWAY['platform']} | {GIVEAWAY['slot']}\n\n"
    
    emojis = {1: "🥇", 2: "🥈", 3: "🥉"}
    prizes = GIVEAWAY['prizes']
    
    # Назначаем места и призы
    for i, (tg_id, info) in enumerate(approved[:GIVEAWAY['places']], 1):
        place = i
        prize = prizes[place-1] if place <= len(prizes) else 0
        emoji = emojis.get(place, f"🏅 {place}")
        
        results_text += f"{emoji} <b>{place} место:</b>\n"
        results_text += f"   ID: <code>{info['pid']}</code>\n"
        results_text += f"   👤 {info['username']}\n"
        results_text += f"   💰 Ставка: {info['bet']} {info['currency']}\n"
        results_text += f"   🏆 Выигрыш: {info['win']} {info['currency']}\n"
        results_text += f"   🔥 <b>{info['x']}X</b>\n"
        results_text += f"   🎁 Приз: {prize}\n\n"
    
    results_text += f"\n🎉 <b>Поздравляем победителей!</b>"
    
    # Кнопка для публикации в канал
    builder = InlineKeyboardBuilder()
    builder.add(types.InlineKeyboardButton(
        text="📢 Опубликовать в канал",
        callback_data="publish_results"
    ))
    
    await message.answer(
        results_text,
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )

# ===================== ПУБЛИКАЦИЯ ИТОГОВ =====================

@dp.callback_query(F.data == "publish_results")
async def publish_results(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Нет прав!", show_alert=True)
        return
    
    # Сортируем по иксам
    sorted_participants = sorted(
        PARTICIPANTS.items(),
        key=lambda x: x[1]['x'],
        reverse=True
    )
    
    approved = [(tg_id, info) for tg_id, info in sorted_participants if info['status'] == 'approved']
    
    if not approved:
        await callback.answer("❌ Нет одобренных заявок!", show_alert=True)
        return
    
    results_text = f"🏆 <b>ИТОГИ РОЗЫГРЫША ЗАНОСОВ!</b> 🏆\n\n"
    results_text += f"🏢 {GIVEAWAY['platform']} | {GIVEAWAY['slot']}\n\n"
    
    emojis = {1: "🥇", 2: "🥈", 3: "🥉"}
    prizes = GIVEAWAY['prizes']
    
    for i, (tg_id, info) in enumerate(approved[:GIVEAWAY['places']], 1):
        place = i
        prize = prizes[place-1] if place <= len(prizes) else 0
        emoji = emojis.get(place, f"🏅 {place}")
        
        results_text += f"{emoji} <b>{place} место:</b> {info['pid']} (@{info['username']})\n"
        results_text += f"   🔥 <b>{info['x']}X</b> | 🎁 Приз: {prize}\n\n"
    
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
    logger.info("🤖 Бот запущен!")
    logger.info(f"Админ: {ADMIN_ID}")
    logger.info(f"Канал: {CHANNEL_ID}")
    
    try:
        await bot.send_message(
            chat_id=ADMIN_ID,
            text="✅ Бот запущен!",
            reply_markup=get_admin_keyboard()
        )
    except Exception as e:
        logger.error(f"Ошибка: {e}")
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Бот остановлен")