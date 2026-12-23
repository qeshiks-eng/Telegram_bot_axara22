import re
import logging
import aiosqlite
from datetime import datetime, timedelta

from aiogram import Router, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile

from config import CHANNEL_ID, CHANNEL_URL
from database import (
    add_lead, delete_user, get_active_campaign, get_privacy_link, get_lead,
    is_phone_taken, is_email_taken, check_phone_exists,
    get_next_promo_number, get_history_record, check_user_participation
)
from utils import normalize_phone, is_valid_name, is_valid_email

logger = logging.getLogger(__name__)
user_router = Router()

class Form(StatesGroup):
    name = State()
    phone = State()
    email = State()

# =====================================================
# 1. КОМАНДЫ /start, /restart, /help, /delete_me
# =====================================================

@user_router.message(Command("restart"))
async def cmd_restart(message: types.Message, state: FSMContext):
    """
    Принудительный сброс состояния.
    """
    await state.clear()
    await message.answer(
        "🔄 <b>Перезагрузка выполнена.</b>\n"
        "Все текущие действия отменены.\n\n"
        "Нажмите /start, чтобы начать заново.",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="HTML"
    )
    logger.info(f"RESTART: User {message.from_user.id} выполнил сброс.")

@user_router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    logger.info(f"START: User {message.from_user.id} запустил бота.")
    
    # 1. Проверяем, есть ли активная акция
    campaign = await get_active_campaign()
    if not campaign:
        await message.answer("⛔️ На данный момент нет активных акций. Загляните позже!")
        return

    # 2. ВОССТАНОВЛЕНИЕ: Проверяем, получал ли он уже код в ЭТОЙ акции
    history_record = await get_history_record(message.from_user.id, campaign['slug'])
    
    if history_record:
        promo_code = history_record['promo_code']
        image_id = campaign.get('image_id')
        
        caption = (
            f"✋ Вы уже участвуете в акции **{campaign['slug'].upper()}**!\n"
            f"Ваш купон восстановлен:\n\n"
            f"🎉 <code>{promo_code}</code>\n"
            f"ℹ️ Покажите это сообщение на кассе."
        )
        
        if image_id:
            try:
                await message.answer_photo(image_id, caption=caption, parse_mode="HTML")
            except Exception as e:
                logger.error(f"Error sending recovery photo: {e}")
                await message.answer(caption, parse_mode="HTML")
        else:
            await message.answer(caption, parse_mode="HTML")
        return

    # Если не получал - сохраняем текущую акцию в память
    await state.update_data(active_campaign=campaign)

    # 3. Проверка на "Старого клиента" (есть ли данные в leads)
    existing_data = await get_lead(message.from_user.id)
    
    if existing_data:
        msg_text = (
            f"С возвращением, <b>{existing_data['full_name']}</b>! 👋\n\n"
            f"Вы хотите принять участие в акции: <b>{campaign['slug'].upper()}</b>.\n"
            f"Мы нашли ваши данные:\n"
            f"📞 Телефон: {existing_data['phone']}\n"
            f"📧 Email: {existing_data['email']}\n\n"
            f"Использовать их или ввести новые?"
        )
        kb = [
            [InlineKeyboardButton(text="✅ Использовать эти данные", callback_data="use_saved_data")],
            [InlineKeyboardButton(text="✏️ Ввести новые", callback_data="reset_data")]
        ]
        await message.answer(msg_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb), parse_mode="HTML")
        
        # Сохраняем данные в стейт, включая согласие на рассылку
        await state.update_data(
            full_name=existing_data['full_name'],
            phone=existing_data['phone'],
            email=existing_data['email'],
            mailing_consent=existing_data.get('mailing_consent', 0)
        )
        return

    # 4. Если совсем новичок - запускаем анкету
    await start_registration_flow(message)

async def start_registration_flow(message: types.Message):
    privacy_link = await get_privacy_link()
    kb = [
        [InlineKeyboardButton(text="✅ Я даю согласие", callback_data="agree_policy")],
        [InlineKeyboardButton(text="📄 Читать Политику", url=privacy_link)]
    ]
    await message.answer(
        "Привет! 👋\nДля получения купона подтвердите согласие на обработку персональных данных (152-ФЗ).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
        parse_mode="Markdown"
    )

@user_router.message(Command("help"))
async def cmd_help(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🆘 <b>Справка</b>\n\n"
        "1. /start - Получить купон\n"
        "2. /restart - Сброс (если бот завис)\n"
        "3. /delete_me - Удалить данные\n\n"
        "Купон выдается один раз на одну акцию.",
        parse_mode="HTML"
    )

@user_router.message(Command("delete_me"))
async def cmd_delete_me(message: types.Message, state: FSMContext):
    await delete_user(message.from_user.id)
    await state.clear()
    await message.answer("Ваши персональные данные удалены.\n(История полученных кодов сохранена в архиве).")
    logger.info(f"DELETE: User {message.from_user.id} удалил свои данные.")

# =====================================================
# 2. НОВЫЙ ШАГ: СОГЛАСИЕ НА РАССЫЛКУ
# =====================================================

@user_router.callback_query(F.data == "agree_policy")
async def agree_policy_handler(callback: types.CallbackQuery):
    """Срабатывает после согласия с 152-ФЗ. Спрашиваем про рассылку."""
    await callback.message.delete()
    
    kb = [
        [InlineKeyboardButton(text="✅ Да, хочу узнавать об акциях", callback_data="mailing_yes")],
        [InlineKeyboardButton(text="❌ Нет, спасибо", callback_data="mailing_no")]
    ]
    
    await callback.message.answer(
        "📩 <b>Разрешите отправлять вам уведомления?</b>\n\n"
        "Мы будем писать только о новых скидках и акциях.\n"
        "Никакого спама, обещаем!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
        parse_mode="HTML"
    )

@user_router.callback_query(F.data.in_({"mailing_yes", "mailing_no"}))
async def mailing_choice_handler(callback: types.CallbackQuery, state: FSMContext):
    """Обрабатывает выбор рассылки и показывает кнопку 'Получить купон'"""
    await callback.message.delete()
    
    consent = 1 if callback.data == "mailing_yes" else 0
    await state.update_data(mailing_consent=consent)
    
    text_reply = "Отлично! 👍" if consent else "Хорошо, без рассылок."
    
    # Показываем главную кнопку
    kb = [[KeyboardButton(text="🎁 Получить купон")]]
    await callback.message.answer(
        f"{text_reply}\nТеперь нажмите кнопку внизу:", 
        reply_markup=ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)
    )

# =====================================================
# 3. ЛОГИКА ВЫБОРА (СТАРЫЙ КЛИЕНТ)
# =====================================================

@user_router.callback_query(F.data == "use_saved_data")
async def use_saved_handler(callback: types.CallbackQuery):
    await callback.message.delete()
    kb = [
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_URL)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")]
    ]
    await callback.message.answer("Отлично! Остался последний шаг.\nПодпишитесь на канал.", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

@user_router.callback_query(F.data == "reset_data")
async def reset_data_handler(callback: types.CallbackQuery):
    await callback.message.delete()
    await start_registration_flow(callback.message)

# =====================================================
# 4. АНКЕТА
# =====================================================

@user_router.message(F.text == "🎁 Получить купон")
async def start_form(message: types.Message, state: FSMContext):
    # Проверка на наличие акции
    campaign = await get_active_campaign()
    if not campaign:
        await message.answer("Акция завершена.", reply_markup=ReplyKeyboardRemove())
        return
    
    if await check_user_participation(message.from_user.id, campaign['slug']):
        await message.answer("Вы уже участвовали в этой акции.", reply_markup=ReplyKeyboardRemove())
        return

    await state.set_state(Form.name)
    await message.answer("Как к вам обращаться?", reply_markup=ReplyKeyboardRemove())

# --- ИМЯ ---
@user_router.message(StateFilter(Form.name))
async def process_name(message: types.Message, state: FSMContext):
    if message.text.startswith('/'):
        await state.clear(); await message.answer("Ввод отменен."); return

    if not message.text:
        await message.answer("Пожалуйста, введите имя текстом.")
        return

    name = message.text.strip()
    if not is_valid_name(name):
        await message.answer("Имя должно содержать только буквы (мин 2 символа).")
        return
    await state.update_data(full_name=name)
    await state.set_state(Form.phone)
    await message.answer("Введите ваш номер телефона.")

# --- ТЕЛЕФОН ---
@user_router.message(StateFilter(Form.phone))
async def process_phone(message: types.Message, state: FSMContext):
    if message.text.startswith('/'):
        await state.clear(); await message.answer("Ввод отменен."); return

    if not message.text:
        await message.answer("Пожалуйста, введите номер телефона текстом.")
        return

    raw_phone = message.text.strip()
    if re.search(r'[a-zA-Zа-яА-Я]', raw_phone):
        await message.answer("В номере не должно быть букв.")
        return
    
    norm_phone = normalize_phone(raw_phone)
    if len(norm_phone) != 11 or not norm_phone.startswith('7'):
        await message.answer("Нужен номер РФ (+7/8...).")
        return
    
    if await is_phone_taken(norm_phone, message.from_user.id):
        await message.answer("⛔️ Этот номер телефона уже занят другим пользователем.")
        return

    await state.update_data(phone=norm_phone) 
    await state.set_state(Form.email)
    await message.answer("Напишите e-mail.")

# --- EMAIL ---
@user_router.message(StateFilter(Form.email))
async def process_email(message: types.Message, state: FSMContext):
    if message.text.startswith('/'):
        await state.clear(); await message.answer("Ввод отменен."); return

    if not message.text:
        await message.answer("Пожалуйста, пришлите email текстом.")
        return

    email = message.text.strip()
    if not is_valid_email(email):
        await message.answer("Некорректный e-mail.")
        return
    
    if await is_email_taken(email, message.from_user.id):
        await message.answer("⛔️ Этот e-mail уже занят другим пользователем.")
        return

    await state.update_data(email=email)
    
    kb = [
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_URL)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")]
    ]
    await message.answer("Подпишитесь на канал для получения купона.", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

# =====================================================
# 5. ФИНАЛ: ВЫДАЧА
# =====================================================

@user_router.callback_query(F.data == "check_sub")
async def check_subscription(callback: types.CallbackQuery, state: FSMContext, bot):
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=callback.from_user.id)
    except Exception as e:
        await callback.message.answer(f"Ошибка проверки канала: {e}")
        return

    if member.status in ["creator", "administrator", "member"]:
        data = await state.get_data()
        
        # Восстановление данных при сбое
        if not data.get('full_name'):
             existing = await get_lead(callback.from_user.id)
             if existing:
                 data.update(existing)
                 camp = await get_active_campaign()
                 if camp: data['active_campaign'] = camp
             else:
                 await callback.message.answer("Данные устарели. Введите /start снова.")
                 return

        campaign = data.get('active_campaign')
        if not campaign:
            campaign = await get_active_campaign()
        
        if not campaign:
            await callback.message.answer("К сожалению, акция завершена!")
            return

        slug = campaign['slug']
        prefix = campaign['prefix']
        duration = campaign['duration']
        image_id = campaign.get('image_id')
        
        # Получаем статус согласия на рассылку (по умолчанию 0)
        mailing_consent = data.get('mailing_consent', 0)

        # 🔥 ГЕНЕРАЦИЯ УНИКАЛЬНОГО НОМЕРА
        promo_number = await get_next_promo_number(slug)
        
        if promo_number is None:
            await callback.message.answer("😢 К сожалению, все купоны по этой акции уже разобрали! Следите за новостями.")
            await state.clear()
            return

        # Формируем код
        promo_text = f"{prefix}-{promo_number:03d}"
        expires_str = (datetime.now() + timedelta(hours=duration)).strftime("%d.%m.%Y %H:%M")

        try:
            # Записываем в базу, включая mailing_consent
            await add_lead(
                callback.from_user.id, 
                callback.from_user.username or "NoUsername", 
                data['full_name'], 
                data['phone'], 
                data['email'],
                promo_text,
                expires_str,
                slug,
                mailing_consent # <--- Передаем согласие
            )
        except aiosqlite.IntegrityError:
            await callback.answer("Ошибка записи БД.", show_alert=True)
            return

        # Отправка результата
        caption = (
            f"🎉 <b>Ваш купон:</b> <code>{promo_text}</code>\n"
            f"⏳ <b>Действует до:</b> {expires_str}\n"
            f"ℹ️ Покажите это изображение на кассе."
        )
        
        if image_id:
            try:
                await callback.message.answer_photo(image_id, caption=caption, parse_mode="HTML")
            except:
                await callback.message.answer(caption, parse_mode="HTML")
        else:
            await callback.message.answer(caption, parse_mode="HTML")
        
        logger.info(f"SUCCESS: User {callback.from_user.id} получил код {promo_text}.")
        await state.clear()
        await callback.message.edit_reply_markup(reply_markup=None)
    else:
        await callback.answer("❌ Вы пока не подписались!", show_alert=True)

# Хендлер для неизвестных сообщений
@user_router.message()
async def unknown_message(message: types.Message):
    if message.chat.type == 'private':
        await message.answer("Я вас не понимаю 🤷‍♂️\nНажмите /start или /restart.")