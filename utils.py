import re
import logging
from logging.handlers import RotatingFileHandler
from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeChat

# =====================================================
# ✅ ВАЛИДАТОРЫ (ПРОВЕРКА ДАННЫХ)
# =====================================================

def normalize_phone(text):
    """
    Приводит номер к формату 7XXXXXXXXXX.
    Убирает скобки, тире, пробелы.
    Меняет 8 на 7 в начале, если номер российский.
    """
    # Удаляем все нецифровые символы
    clean = re.sub(r'\D', '', text)
    
    # Если номер начинается с 8 и длина 11 (8900...) -> меняем 8 на 7
    if len(clean) == 11 and clean.startswith('8'):
        return '7' + clean[1:]
    
    # Если номер без кода страны и длина 10 (900...) -> добавляем 7
    if len(clean) == 10:
        return '7' + clean
        
    return clean

def is_valid_name(text):
    """
    Имя должно содержать только буквы (рус/англ), пробелы и дефис.
    Минимум 2 символа.
    """
    if len(text) < 2: return False
    # Regex: Начало строки, [символы], конец строки. \s - пробел.
    pattern = r'^[A-Za-zА-Яа-яЁё\s-]+$'
    return re.match(pattern, text) is not None

def is_valid_email(text):
    """
    Простая проверка формата email (наличие символов, @, точки).
    """
    pattern = r'^[\w\.-]+@[\w\.-]+\.\w+$'
    return re.match(pattern, text) is not None

# =====================================================
# 📋 МЕНЮ КОМАНД (КНОПКА "МЕНЮ")
# =====================================================

# 1. Команды для ОБЫЧНЫХ ПОЛЬЗОВАТЕЛЕЙ
users_commands = [
    BotCommand(command='/start', description='🎁 Получить купон'),
    BotCommand(command='/restart', description='🔄 Сброс (если завис)'),
    BotCommand(command='/delete_me', description='🗑 Удалить данные'),
    BotCommand(command='/help', description='❓ Справка')
]

# 2. Команды для ПРОДАВЦА (Кассира)
sellers_commands = [
    BotCommand(command='/start', description='🏠 Главная'),
    BotCommand(command='/check', description='🔍 Проверить купон'),
    BotCommand(command='/restart', description='🔄 Сброс'),
    BotCommand(command='/help', description='❓ Справка')
]

# 3. Команды для АДМИНА (Владельца)
admins_commands = [
    # Главная
    BotCommand(command='/start', description='🏠 Главная'),
    
    # Управление
    BotCommand(command='/settings', description='⚙️ Управление акциями'),
    BotCommand(command='/check', description='🔍 Проверить купон'), 
    BotCommand(command='/export', description='📦 Скачать базу'),
    BotCommand(command='/send', description='📢 Рассылка'),
    
    # Персонал
    BotCommand(command='/add_seller', description='👤 Добавить продавца'),
    BotCommand(command='/del_seller', description='🚫 Удалить продавца'),
    BotCommand(command='/add_admin', description='➕ Добавить админа'),
    BotCommand(command='/del_admin', description='➖ Удалить админа'),
    BotCommand(command='/admins', description='👮‍♂️ Список персонала'),
    
    # Служебные
    BotCommand(command='/restart', description='🔄 Сброс')
]

async def update_user_menu(bot: Bot, user_id: int, role: str):
    """
    Меняет меню для конкретного пользователя.
    role: 'owner', 'admin' -> Полное меню.
    role: 'seller' -> Меню продавца.
    role: None -> Удаляет персональное меню (возвращается стандартное).
    """
    try:
        if role in ['admin', 'owner']:
            await bot.set_my_commands(
                commands=admins_commands,
                scope=BotCommandScopeChat(chat_id=user_id)
            )
        elif role == 'seller':
            await bot.set_my_commands(
                commands=sellers_commands,
                scope=BotCommandScopeChat(chat_id=user_id)
            )
        else:
            # Удаляем персональную настройку, чтобы вернулось дефолтное меню
            await bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=user_id))
    except Exception as e:
        logging.error(f"Failed to update menu for {user_id}: {e}")

# =====================================================
# 📝 ЛОГГИРОВАНИЕ
# =====================================================

def setup_logging():
    """
    Настраивает запись логов в файл bot.log и вывод в консоль.
    Использует ротацию: когда файл достигает 5 МБ, он архивируется.
    Хранится до 2 старых файлов.
    """
    log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    
    # 1. Лог в файл (макс 5 МБ, храним 2 старых копии)
    file_handler = RotatingFileHandler(
        "bot.log", 
        maxBytes=5*1024*1024, 
        backupCount=2, 
        encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter(log_format))
    
    # 2. Лог в консоль (черный экран)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(logging.Formatter(log_format))
    
    # Применяем настройки
    logging.basicConfig(
        level=logging.INFO, 
        handlers=[file_handler, stream_handler]
    )