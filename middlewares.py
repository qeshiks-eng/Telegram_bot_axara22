import time
import logging
from typing import Dict, Any, Callable, Awaitable
from aiogram import BaseMiddleware, types

# Создаем логгер для этого файла
logger = logging.getLogger(__name__)

class AntiFloodMiddleware(BaseMiddleware):
    def __init__(self, limit: float):
        """
        limit: Минимальное время в секундах между сообщениями
        """
        self.limit = limit
        # Память: {user_id: timestamp_последнего_сообщения}
        self.last_time: Dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[types.Message, Dict[str, Any]], Awaitable[Any]],
        event: types.Message,
        data: Dict[str, Any]
    ) -> Any:
        # Работаем только с реальными сообщениями от пользователей
        # (игнорируем обновления типа "edited_message" или системные события без юзера)
        if not isinstance(event, types.Message) or not event.from_user:
            return await handler(event, data)
        
        user_id = event.from_user.id
        now = time.time()
        
        # Проверяем, писал ли пользователь недавно
        if user_id in self.last_time:
            if now - self.last_time[user_id] < self.limit:
                # 🔥 СПАМ ДЕТЕКТЕД
                # Мы просто игнорируем это сообщение (не передаем его дальше в handler)
                # И пишем в лог, чтобы админ видел
                logger.warning(f"SPAM DETECTED: User {user_id} шлет сообщения слишком часто!")
                return 
        
        # Обновляем время последнего сообщения
        self.last_time[user_id] = now
        
        # Передаем управление дальше (к хендлерам)
        return await handler(event, data)