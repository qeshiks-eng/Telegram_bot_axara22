import os
from dotenv import load_dotenv

# Загружаем переменные из файла .env
load_dotenv()

# =====================================================
# 🤖 ОСНОВНЫЕ НАСТРОЙКИ БОТА
# =====================================================
TOKEN = os.getenv("BOT_TOKEN")

# ID Владельца (Супер-админа)
try:
    ADMIN_ID = int(os.getenv("ADMIN_ID", 0))
except ValueError:
    ADMIN_ID = 0

# Настройки канала (Обязательная подписка)
CHANNEL_ID = "@axara22"
CHANNEL_URL = "https://t.me/axara22"

# База данных и анти-спам
DB_NAME = 'leads.db'
RATE_LIMIT = 0.8  # Секунд между сообщениями

# =====================================================
# ⚙️ ЗАВОДСКИЕ НАСТРОЙКИ (DEFAULTS)
# =====================================================
# Эти значения записываются в БД при первом старте.
# В дальнейшем бот берет их из базы (таблица settings/campaigns).

DEFAULT_PRIVACY_LINK = "https://axara22.ru/politika-konfidencialnosti"
DEFAULT_PROMO_PREFIX = "AXARA" 
DEFAULT_PROMO_DURATION = 24  # Часов

# =====================================================
# 🏗 ИНФРАСТРУКТУРА (СЕРВЕР)
# =====================================================

# 1. Redis (Хранилище состояний FSM)
# Если в .env нет REDIS_URL, бот будет использовать оперативную память
REDIS_URL = os.getenv("REDIS_URL", "")  # Пример: "redis://localhost:6379/0"

# 2. Sentry (Мониторинг ошибок)
# Если пусто - мониторинг выключен
SENTRY_DSN = os.getenv("SENTRY_DSN", "")

# 3. WEBHOOK (Режим работы)
# Если в .env написано USE_WEBHOOK=True, бот запустит веб-сервер.
# Если False или пусто - бот запустит обычный Polling.
USE_WEBHOOK = os.getenv("USE_WEBHOOK", "False").lower() == "true"

# Публичный адрес сервера (HTTPS)
WEBHOOK_HOST = os.getenv("WEBHOOK_HOST", "https://your-domain.com")
# Путь, на который Телеграм будет слать обновления
WEBHOOK_PATH = f"/webhook/{TOKEN}"
# Полный URL для регистрации вебхука
WEBHOOK_URL = f"{WEBHOOK_HOST}{WEBHOOK_PATH}"

# Настройки внутреннего сервера (aiohttp)
WEB_SERVER_HOST = "0.0.0.0"
WEB_SERVER_PORT = 8080