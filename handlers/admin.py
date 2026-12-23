import re
import csv
import asyncio
import logging
from datetime import datetime
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery

from config import ADMIN_ID as OWNER_ID
from database import (
    get_all_leads, get_all_users_ids, get_user_role, 
    add_admin_db, remove_admin_db, get_admins_list,
    get_privacy_link, set_privacy_link,
    get_all_campaigns, add_or_update_campaign, delete_campaign, set_active_campaign,
    get_lead_by_code, mark_code_used
)
from utils import update_user_menu

logger = logging.getLogger(__name__)
admin_router = Router()

# --- СОСТОЯНИЯ (FSM) ---
class BroadcastState(StatesGroup):
    waiting_for_message = State()

class LinkState(StatesGroup):
    waiting_for_link = State()

class CheckCodeState(StatesGroup):
    waiting_for_code = State()

class CampaignState(StatesGroup):
    waiting_for_slug = State()
    waiting_for_prefix = State()
    waiting_for_duration = State()
    waiting_for_limit = State()
    waiting_for_image = State()

# --- ПРОВЕРКА ДОСТУПА ---
async def check_access(user_id):
    """Доступ для Владельца и Админа"""
    role = await get_user_role(user_id)
    return role in ['owner', 'admin']

async def check_access_any(user_id):
    """Доступ для всех сотрудников (включая продавца)"""
    role = await get_user_role(user_id)
    return role in ['owner', 'admin', 'seller']

# =====================================================
# 1. УПРАВЛЕНИЕ ПЕРСОНАЛОМ (ТОЛЬКО ВЛАДЕЛЕЦ)
# =====================================================

async def manage_staff(message: types.Message, role_to_add: str = None, is_delete: bool = False):
    """Универсальная функция добавления/удаления"""
    if message.from_user.id != OWNER_ID:
        logger.warning(f"SECURITY: User {message.from_user.id} tried staff management.")
        return

    try:
        target_id = int(message.text.split()[1])
    except (IndexError, ValueError):
        cmd = message.text.split()[0]
        await message.answer(f"⚠️ Ошибка. Пример: `{cmd} 12345678`", parse_mode="Markdown")
        return

    if is_delete:
        await remove_admin_db(target_id)
        # Сбрасываем меню на обычное (role=None)
        await update_user_menu(message.bot, target_id, role=None)
        
        try: await message.bot.send_message(target_id, "❌ Вы были удалены из списка сотрудников.")
        except: pass
        
        await message.answer(f"❌ Сотрудник `{target_id}` удален.", parse_mode="Markdown")
        logger.info(f"OWNER: Removed staff {target_id}")
    else:
        await add_admin_db(target_id, role=role_to_add)
        # Устанавливаем спец. меню
        await update_user_menu(message.bot, target_id, role=role_to_add)
        
        role_name = "Администратор" if role_to_add == 'admin' else "Продавец"
        try: await message.bot.send_message(target_id, f"👑 Вам выданы права: **{role_name}**! Нажмите /start для обновления меню.")
        except: await message.answer("⚠️ Сотрудник добавлен, но уведомление не доставлено (бот заблокирован).")
        
        await message.answer(f"✅ Назначен {role_name}: `{target_id}`.", parse_mode="Markdown")
        logger.info(f"OWNER: Added {role_name} {target_id}")

@admin_router.message(Command("add_admin"))
async def cmd_add_admin(message: types.Message):
    await manage_staff(message, role_to_add='admin')

@admin_router.message(Command("del_admin"))
async def cmd_del_admin(message: types.Message):
    await manage_staff(message, is_delete=True)

@admin_router.message(Command("add_seller"))
async def cmd_add_seller(message: types.Message):
    await manage_staff(message, role_to_add='seller')

@admin_router.message(Command("del_seller"))
async def cmd_del_seller(message: types.Message):
    await manage_staff(message, is_delete=True)

@admin_router.message(Command("admins"))
async def cmd_list_staff(message: types.Message):
    if message.from_user.id != OWNER_ID: return
    staff = await get_admins_list()
    if not staff:
        await message.answer("Список сотрудников пуст.")
        return
    text = "👥 **Сотрудники:**\n"
    for s in staff:
        icon = "👮‍♂️" if s['role'] == 'admin' else "🛒"
        text += f"{icon} `{s['id']}` — {s['role'].upper()}\n"
    await message.answer(text, parse_mode="Markdown")


# =====================================================
# 2. МЕНЮ НАСТРОЕК (ВЛАДЕЛЕЦ + АДМИНЫ)
# =====================================================

async def get_settings_keyboard():
    link = await get_privacy_link()
    text = (
        "⚙️ **Панель управления**\n"
        "Управление акциями, лимитами и правилами.\n\n"
        f"📄 Правила: {link}"
    )
    kb = [
        [InlineKeyboardButton(text="📂 Управление Акциями", callback_data="manage_campaigns")],
        [InlineKeyboardButton(text="🔍 Проверить купон", callback_data="check_code_menu")],
        [InlineKeyboardButton(text="📄 Изменить Ссылку", callback_data="set_link")],
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="refresh_main")]
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=kb)

@admin_router.message(Command("settings"))
async def cmd_settings(message: types.Message):
    if not await check_access(message.from_user.id): return
    text, reply_markup = await get_settings_keyboard()
    await message.answer(text, reply_markup=reply_markup, parse_mode="Markdown", disable_web_page_preview=True)

@admin_router.callback_query(F.data == "refresh_main")
async def refresh_main_handler(callback: CallbackQuery):
    if not await check_access(callback.from_user.id): return
    text, reply_markup = await get_settings_keyboard()
    # 🔥 FIX: Защита от ошибки "message is not modified"
    try: 
        await callback.message.edit_text(text, reply_markup=reply_markup, parse_mode="Markdown", disable_web_page_preview=True)
    except Exception: 
        pass
    await callback.answer("Обновлено")

@admin_router.callback_query(F.data == "set_link")
async def start_set_link(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите новую ссылку (http...):")
    await state.set_state(LinkState.waiting_for_link)
    await callback.answer()

@admin_router.message(LinkState.waiting_for_link)
async def process_set_link(message: types.Message, state: FSMContext):
    if message.text.startswith('/'): await state.clear(); await message.answer("Отмена."); return
    await set_privacy_link(message.text)
    await message.answer("✅ Ссылка обновлена.")
    await state.clear()
    await cmd_settings(message)


# =====================================================
# 3. УПРАВЛЕНИЕ КАМПАНИЯМИ (ВЛАДЕЛЕЦ + АДМИНЫ)
# =====================================================

@admin_router.callback_query(F.data == "manage_campaigns")
async def manage_campaigns_handler(callback: CallbackQuery):
    if not await check_access(callback.from_user.id): return
    campaigns = await get_all_campaigns()
    
    text = "📂 **Список Акций:**\n\n"
    kb = []
    
    for c in campaigns:
        slug = c['slug']
        status = "✅ АКТИВНА" if c['is_active'] else "zzz Архив"
        
        stats = f"[{c['used']}/{c['limit']}]"
        if c['used'] >= c['limit']: stats = "⛔️ SOLD OUT"
        
        info = f"{status} | {slug.upper()} | {stats}"
        text += f"{info}\n"
        
        row = []
        if not c['is_active']:
            row.append(InlineKeyboardButton(text=f"🚀 Включить {slug}", callback_data=f"activate_{slug}"))
            row.append(InlineKeyboardButton(text=f"🗑 Удалить", callback_data=f"del_camp_{slug}"))
        kb.append(row)
            
    kb.append([InlineKeyboardButton(text="➕ Создать новую акцию", callback_data="new_campaign")])
    kb.append([InlineKeyboardButton(text="🔙 Назад", callback_data="refresh_main")])
    
    # 🔥 FIX: Защита от ошибки редактирования
    try:
        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb), parse_mode="Markdown")
    except Exception:
        pass

@admin_router.callback_query(F.data.startswith("activate_"))
async def activate_campaign_handler(callback: CallbackQuery):
    slug = callback.data.split("activate_")[1]
    await set_active_campaign(slug)
    await callback.answer(f"Акция {slug} запущена!")
    await manage_campaigns_handler(callback)

@admin_router.callback_query(F.data.startswith("del_camp_"))
async def delete_campaign_handler(callback: CallbackQuery):
    slug = callback.data.split("del_camp_")[1]
    await delete_campaign(slug)
    await callback.answer("Удалено.")
    await manage_campaigns_handler(callback)

# --- МАСТЕР СОЗДАНИЯ АКЦИИ ---

@admin_router.callback_query(F.data == "new_campaign")
async def start_new_campaign(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите системный ID акции (slug), например: `winter25`\n(Только латинские буквы и цифры)")
    await state.set_state(CampaignState.waiting_for_slug)
    await callback.answer()

@admin_router.message(CampaignState.waiting_for_slug)
async def process_slug(message: types.Message, state: FSMContext):
    if message.text.startswith('/'): await state.clear(); return
    slug = message.text.strip().lower()
    
    if not re.match(r'^[a-z0-9]+$', slug):
        await message.answer("⚠️ Ошибка! ID только латиница/цифры. Пример: `sale2025`")
        return

    await state.update_data(slug=slug)
    await message.answer("Введите НАЗВАНИЕ кода (Префикс).\n✅ Можно русские буквы.\nПример: `1000 РУБЛЕЙ`")
    await state.set_state(CampaignState.waiting_for_prefix)

@admin_router.message(CampaignState.waiting_for_prefix)
async def process_prefix(message: types.Message, state: FSMContext):
    if message.text.startswith('/'): await state.clear(); return
    
    prefix = message.text.strip().upper()
    # Разрешаем латиницу, кириллицу, цифры, пробелы
    if not re.match(r'^[A-Z0-9А-Я\s]+$', prefix):
        await message.answer("⚠️ Префикс может содержать буквы, цифры и пробелы.")
        return

    await state.update_data(prefix=prefix)
    await message.answer("Срок действия в ЧАСАХ (число):")
    await state.set_state(CampaignState.waiting_for_duration)

@admin_router.message(CampaignState.waiting_for_duration)
async def process_duration(message: types.Message, state: FSMContext):
    if message.text.startswith('/'): await state.clear(); return
    if not message.text.isdigit(): await message.answer("Число!"); return
    await state.update_data(duration=int(message.text))
    await message.answer("Лимит купонов (число):")
    await state.set_state(CampaignState.waiting_for_limit)

@admin_router.message(CampaignState.waiting_for_limit)
async def process_limit(message: types.Message, state: FSMContext):
    if message.text.startswith('/'): await state.clear(); return
    if not message.text.isdigit(): await message.answer("Число!"); return
    await state.update_data(limit=int(message.text))
    await message.answer("Отправьте КАРТИНКУ (флаер) для этой акции:")
    await state.set_state(CampaignState.waiting_for_image)

@admin_router.message(CampaignState.waiting_for_image, F.photo)
async def process_image(message: types.Message, state: FSMContext):
    image_id = message.photo[-1].file_id
    d = await state.get_data()
    await add_or_update_campaign(d['slug'], d['prefix'], d['duration'], d['limit'], image_id)
    await message.answer(f"✅ Акция `{d['slug']}` создана!\nКод: `{d['prefix']}-001`\nЗапустите её в меню.")
    await state.clear()
    await cmd_settings(message)

@admin_router.message(CampaignState.waiting_for_image)
async def process_image_error(message: types.Message):
    if message.text and message.text.startswith('/'): return
    await message.answer("Пожалуйста, отправьте картинку.")


# =====================================================
# 🔥 ТЕРМИНАЛ ПРОВЕРКИ (ВСЕ РОЛИ)
# =====================================================

# 1. Запуск через кнопку
@admin_router.callback_query(F.data == "check_code_menu")
async def start_check_code_button(callback: CallbackQuery, state: FSMContext):
    if not await check_access_any(callback.from_user.id):
        await callback.answer("Нет прав", show_alert=True)
        return
        
    await callback.message.answer("⌨️ Введите код купона (например: `1000 РУБЛЕЙ-001`):\nДля выхода отправьте /settings или /start")
    await state.set_state(CheckCodeState.waiting_for_code)
    await callback.answer()

# 2. Обработка ввода (Потоковая)
@admin_router.message(CheckCodeState.waiting_for_code)
async def process_check_code_input(message: types.Message, state: FSMContext):
    # Выход по команде
    if message.text.startswith('/'):
        await state.clear()
        # Если это команда /settings и у юзера есть права - открываем настройки
        if message.text == '/settings' and await check_access(message.from_user.id):
            await cmd_settings(message)
        # Если это продавец, он не имеет доступа к settings
        elif message.text == '/start':
            pass # start обработается в user.py
        else:
            await message.answer("Режим проверки завершен.")
        return 

    code = message.text.strip().upper()
    await check_logic(message, code)
    # state НЕ сбрасываем, ждем следующий код

# 3. Запуск через команду
@admin_router.message(Command("check"))
async def cmd_check_code(message: types.Message, state: FSMContext):
    if not await check_access_any(message.from_user.id): return
    
    args = message.text.split(' ', 1)
    if len(args) == 1:
        await message.answer("⌨️ Введите код купона:")
        await state.set_state(CheckCodeState.waiting_for_code)
        return

    code = args[1].strip().upper()
    await check_logic(message, code)

# 4. Логика проверки
async def check_logic(message: types.Message, code: str):
    lead = await get_lead_by_code(code)
    
    if not lead:
        await message.answer(f"❌ Код `{code}` НЕ НАЙДЕН.\nСканируйте следующий:", parse_mode="Markdown")
        return

    try:
        expires_dt = datetime.strptime(lead['expires_at'], "%d.%m.%Y %H:%M")
        is_expired = datetime.now() > expires_dt
    except: is_expired = False 

    status_text = ""
    kb = None

    if lead['is_used']:
        status_text = f"⚠️ <b>УЖЕ ИСПОЛЬЗОВАН</b>\nДата: {lead['used_at']}"
    elif is_expired:
        status_text = f"❌ <b>ИСТЕК</b>\nДо: {lead['expires_at']}"
    else:
        status_text = "✅ <b>ВАЛИДЕН (АКТИВЕН)</b>"
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🔥 ПОГАСИТЬ КОД", callback_data=f"redeem_{code}")
        ]])

    info = (
        f"🔍 <b>Проверка:</b> <code>{code}</code>\n"
        f"👤 {lead['full_name']}\n"
        f"\n{status_text}"
    )
    await message.answer(info, parse_mode="HTML", reply_markup=kb)

@admin_router.callback_query(F.data.startswith("redeem_"))
async def redeem_code_handler(callback: CallbackQuery):
    if not await check_access_any(callback.from_user.id): return

    code = callback.data.split("redeem_")[1]
    lead = await get_lead_by_code(code)
    if lead['is_used']:
        await callback.answer("Уже погашен!", show_alert=True)
        await callback.message.edit_reply_markup(reply_markup=None)
        return

    now_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    await mark_code_used(code, now_str)
    
    await callback.message.edit_text(
        f"✅ <b>УСПЕШНО ПОГАШЕНО</b>\nКод: {code}\nВремя: {now_str}\nКассир: {callback.from_user.full_name}",
        parse_mode="HTML"
    )
    await callback.answer("Готово!")
    logger.info(f"REDEEM: {callback.from_user.id} погасил {code}")


# =====================================================
# 4. EXPORT & SEND (Владелец + Админ)
# =====================================================

@admin_router.message(Command("export"))
async def cmd_export(message: types.Message):
    if not await check_access(message.from_user.id): return
    await message.answer("Формирую файл...")
    leads = await get_all_leads()
    file_path = "leads.csv"
    with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(["ID", "User", "Name", "Phone", "Email", "Code", "Expires", "Campaign", "Is Used", "Used At", "Mailing Consent"])
        writer.writerows(leads)
    await message.answer_document(FSInputFile(file_path))

@admin_router.message(Command("send"))
async def cmd_send(message: types.Message, state: FSMContext):
    if not await check_access(message.from_user.id): return
    await message.answer("Пришлите сообщение для рассылки (только подписчикам):")
    await state.set_state(BroadcastState.waiting_for_message)

@admin_router.message(BroadcastState.waiting_for_message)
async def broadcast(message: types.Message, state: FSMContext):
    if message.text == '/cancel': await state.clear(); return
    ids = await get_all_users_ids()
    await message.answer(f"Рассылка на {len(ids)} человек...")
    count = 0
    for uid in ids:
        try: await message.copy_to(uid); count+=1; await asyncio.sleep(0.05)
        except: pass
    await message.answer(f"Готово. Доставлено: {count}")
    await state.clear()