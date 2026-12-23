import asyncio
import logging
import sys

# Сторонние библиотеки
import sentry_sdk
from aiohttp import web
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommandScopeDefault
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

# Импорты настроек
from config import (
    TOKEN, ADMIN_ID, RATE_LIMIT,
    SENTRY_DSN, REDIS_URL, 
    USE_WEBHOOK, WEBHOOK_URL, WEBHOOK_PATH, WEB_SERVER_HOST, WEB_SERVER_PORT
)

# Импорты базы и логики
from database import create_table, add_admin_db
from middlewares import AntiFloodMiddleware
from handlers import user, admin
from utils import users_commands, update_user_menu, setup_logging

# 1. Инициализация Sentry (Мониторинг ошибок)
if SENTRY_DSN:
    sentry_sdk.init(dsn=SENTRY_DSN, traces_sample_rate=1.0)

async def on_startup(bot: Bot):
    """Действия при старте бота"""
    
    # 1. Создаем таблицы БД
    await create_table()
    logging.info("💾 База данных проверена.")

    # 2. Устанавливаем меню для обычных юзеров
    await bot.set_my_commands(users_commands, scope=BotCommandScopeDefault())
    
    # 3. Гарантируем права Владельца
    if ADMIN_ID:
        await add_admin_db(ADMIN_ID, role='owner', comment="Owner (System)")
        try:
            await update_user_menu(bot, ADMIN_ID, role='owner')
            logging.info(f"👑 Права владельца подтверждены для ID: {ADMIN_ID}")
        except Exception as e:
            logging.warning(f"⚠️ Не удалось обновить меню владельца: {e}")

    # 4. Настройка Вебхука (если включен)
    if USE_WEBHOOK:
        logging.info(f"🌐 Установка вебхука: {WEBHOOK_URL}")
        await bot.set_webhook(WEBHOOK_URL)

async def on_shutdown(bot: Bot):
    """Действия при остановке"""
    logging.warning("🛑 Бот останавливается...")
    # Если был вебхук, можно его удалить (не обязательно, но полезно для тестов)
    # await bot.delete_webhook()

async def main():
    # 1. Настройка логов
    setup_logging()
    logger = logging.getLogger(__name__)

    # 2. Настройка Хранилища (FSM)
    if REDIS_URL:
        storage = RedisStorage.from_url(REDIS_URL)
        logger.info("✅ FSM: Используется Redis")
    else:
        storage = MemoryStorage()
        logger.warning("⚠️ FSM: Используется оперативная память (RAM)")

    # 3. Инициализация объектов
    bot = Bot(token=TOKEN)
    dp = Dispatcher(storage=storage)

    # 4. Настройка Планировщика (Scheduler)
    scheduler = AsyncIOScheduler()
    scheduler.start()
    # "Приклеиваем" шедулер к боту, чтобы доступ к нему был в хендлерах
    bot.scheduler = scheduler
    logger.info("✅ Scheduler: Запущен")

    # 5. Подключение Middleware и Роутеров
    dp.message.middleware(AntiFloodMiddleware(RATE_LIMIT))
    
    # Порядок важен: Админ перехватывает команды первым
    dp.include_router(admin.admin_router)
    dp.include_router(user.user_router)
    
    # Регистрируем функции старта/стопа
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    # 6. ЗАПУСК БОТА
    if USE_WEBHOOK:
        # --- РЕЖИМ WEBHOOK (СЕРВЕР) ---
        logger.info(f"🚀 Запуск в режиме WEBHOOK на порту {WEB_SERVER_PORT}")
        
        app = web.Application()
        
        # Обработчик запросов от Telegram
        webhook_requests_handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
        )
        # Регистрируем путь (например, /webhook/123:ABC...)
        webhook_requests_handler.register(app, path=WEBHOOK_PATH)
        
        # Настройка приложения aiogram
        setup_application(app, dp, bot=bot)
        
        # Запуск aiohttp сервера
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host=WEB_SERVER_HOST, port=WEB_SERVER_PORT)
        await site.start()
        
        # Бесконечный цикл, чтобы программа не закрылась
        await asyncio.Event().wait()
        
    else:
        # --- РЕЖИМ POLLING (ЛОКАЛЬНО) ---
        logger.info("🚀 Запуск в режиме POLLING")
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        # Фикс для Windows (чтобы не было ошибки EventLoop при закрытии)
        if sys.platform == 'win32':
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот выключен пользователем")