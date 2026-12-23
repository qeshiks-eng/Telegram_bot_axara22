import aiosqlite
import logging
from config import (
    DB_NAME, 
    ADMIN_ID as OWNER_ID, 
    DEFAULT_PRIVACY_LINK, 
    DEFAULT_PROMO_PREFIX, 
    DEFAULT_PROMO_DURATION
)

logger = logging.getLogger(__name__)

async def create_table():
    async with aiosqlite.connect(DB_NAME) as db:
        # 1. Таблица лидов
        # Добавили mailing_consent (1 = согласен, 0 = нет)
        await db.execute('''
            CREATE TABLE IF NOT EXISTS leads (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                phone TEXT, 
                email TEXT,
                promo_code TEXT,
                expires_at TEXT,
                campaign_slug TEXT,
                is_used INTEGER DEFAULT 0,
                used_at TEXT,
                mailing_consent INTEGER DEFAULT 0
            )
        ''')
        
        # 2. История
        await db.execute('''
            CREATE TABLE IF NOT EXISTS history (
                user_id INTEGER,
                campaign_slug TEXT,
                promo_code TEXT,
                PRIMARY KEY (user_id, campaign_slug)
            )
        ''')
        
        # 3. Админы
        await db.execute('''
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                role TEXT,
                comment TEXT
            )
        ''')
        
        # 4. Кампании
        await db.execute('''
            CREATE TABLE IF NOT EXISTS campaigns (
                slug TEXT PRIMARY KEY,
                prefix TEXT,
                duration INTEGER,
                is_active INTEGER DEFAULT 0,
                total_limit INTEGER DEFAULT 1000,
                used_count INTEGER DEFAULT 0,
                image_id TEXT
            )
        ''')

        # 5. Настройки
        await db.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        
        # --- ИНИЦИАЛИЗАЦИЯ ---
        await db.execute(
            "INSERT OR IGNORE INTO campaigns (slug, prefix, duration, is_active, total_limit, used_count, image_id) VALUES (?, ?, ?, ?, ?, ?, ?)", 
            ('default', DEFAULT_PROMO_PREFIX, DEFAULT_PROMO_DURATION, 1, 100000, 0, None)
        )
        await db.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", 
            ('privacy_link', DEFAULT_PRIVACY_LINK)
        )
        
        await db.commit()

# =====================================================
# 👤 РАБОТА С ЛИДАМИ
# =====================================================

async def add_lead(user_id, username, full_name, phone, email, promo_code, expires_at, campaign_slug, mailing_consent):
    """Добавляет лида с учетом согласия на рассылку"""
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            # 1. Сохраняем в leads
            await db.execute(
                """
                INSERT OR REPLACE INTO leads 
                (user_id, username, full_name, phone, email, promo_code, expires_at, campaign_slug, is_used, mailing_consent) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """, 
                (user_id, username, full_name, phone, email, promo_code, expires_at, campaign_slug, int(mailing_consent))
            )
            # 2. Сохраняем в историю
            await db.execute(
                "INSERT OR IGNORE INTO history (user_id, campaign_slug, promo_code) VALUES (?, ?, ?)", 
                (user_id, campaign_slug, promo_code)
            )
            await db.commit()
            logger.info(f"💾 DB: Lead {user_id} saved. Consent: {mailing_consent}")
    except Exception as e:
        logger.error(f"❌ DB ERROR: {e}")
        raise e

async def get_lead(user_id):
    """Возвращает данные пользователя, включая статус подписки на рассылку"""
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT full_name, phone, email, mailing_consent FROM leads WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            if row:
                return {
                    'full_name': row[0], 
                    'phone': row[1], 
                    'email': row[2],
                    'mailing_consent': row[3]
                }
            return None

async def is_phone_taken(phone, current_user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM leads WHERE phone = ? AND user_id != ?", (phone, current_user_id)) as cursor:
            return await cursor.fetchone() is not None

async def is_email_taken(email, current_user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM leads WHERE email = ? AND user_id != ?", (email, current_user_id)) as cursor:
            return await cursor.fetchone() is not None

async def check_user_participation(user_id, campaign_slug):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM history WHERE user_id = ? AND campaign_slug = ?", (user_id, campaign_slug)) as cursor:
            return await cursor.fetchone() is not None

async def check_phone_exists(phone):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM leads WHERE phone = ?", (phone,)) as cursor:
            return await cursor.fetchone() is not None

async def get_lead_by_code(promo_code):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT * FROM leads WHERE promo_code = ?", (promo_code,)) as cursor:
            row = await cursor.fetchone()
            if not row: return None
            # Индексы сместились из-за новой колонки в create_table, но SELECT * берет всё
            # Лучше обращаться по именам, но в sqlite3 row[i].
            # Порядок в create_table: 
            # 0:id, 1:user, 2:name, 3:phone, 4:email, 5:code, 6:expires, 7:slug, 8:is_used, 9:used_at, 10:consent
            return {
                'user_id': row[0], 'full_name': row[2], 'phone': row[3],
                'promo_code': row[5], 'expires_at': row[6],
                'is_used': row[8], 'used_at': row[9]
            }

async def mark_code_used(promo_code, timestamp):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE leads SET is_used = 1, used_at = ? WHERE promo_code = ?", (timestamp, promo_code))
        await db.commit()

async def get_all_leads():
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT * FROM leads") as cursor:
            return await cursor.fetchall()

async def get_all_users_ids():
    """
    🔥 ВОЗВРАЩАЕТ ТОЛЬКО ТЕХ, КТО СОГЛАСИЛСЯ НА РАССЫЛКУ
    mailing_consent = 1
    """
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM leads WHERE mailing_consent = 1") as cursor:
            return [row[0] for row in await cursor.fetchall()]

async def delete_user(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM leads WHERE user_id = ?", (user_id,))
        await db.commit()

# =====================================================
# 🔢 ГЕНЕРАЦИЯ, ИСТОРИЯ, КАМПАНИИ
# =====================================================

async def get_history_record(user_id, campaign_slug):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT promo_code FROM history WHERE user_id = ? AND campaign_slug = ?", (user_id, campaign_slug)) as cursor:
            row = await cursor.fetchone()
            if row: return {'promo_code': row[0]}
            return None

async def get_next_promo_number(slug: str):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT used_count, total_limit FROM campaigns WHERE slug = ?", (slug,)) as cursor:
            row = await cursor.fetchone()
            if not row: return None
            used, total = row
            if used >= total: return None
            next_num = used + 1
            await db.execute("UPDATE campaigns SET used_count = ? WHERE slug = ?", (next_num, slug))
            await db.commit()
            return next_num

async def add_or_update_campaign(slug, prefix, duration, total_limit, image_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT is_active, used_count FROM campaigns WHERE slug = ?", (slug,)) as cursor:
            row = await cursor.fetchone()
            status = row[0] if row else 0
            current_used = row[1] if row else 0
        await db.execute(
            "INSERT OR REPLACE INTO campaigns (slug, prefix, duration, is_active, total_limit, used_count, image_id) VALUES (?, ?, ?, ?, ?, ?, ?)", 
            (slug, prefix, int(duration), status, int(total_limit), current_used, image_id)
        )
        await db.commit()

async def set_active_campaign(slug):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE campaigns SET is_active = 0")
        await db.execute("UPDATE campaigns SET is_active = 1 WHERE slug = ?", (slug,))
        await db.commit()

async def get_active_campaign():
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT slug, prefix, duration, image_id FROM campaigns WHERE is_active = 1") as cursor:
            row = await cursor.fetchone()
            if row: return {'slug': row[0], 'prefix': row[1], 'duration': row[2], 'image_id': row[3]}
            return None

async def get_all_campaigns():
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT slug, prefix, duration, is_active, total_limit, used_count FROM campaigns") as cursor:
            rows = await cursor.fetchall()
            return [{'slug': r[0], 'prefix': r[1], 'duration': r[2], 'is_active': r[3], 'limit': r[4], 'used': r[5]} for r in rows]

async def delete_campaign(slug):
    if slug == 'default': return
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM campaigns WHERE slug = ?", (slug,))
        await db.commit()

async def get_campaign(slug):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT slug, prefix, duration, image_id, total_limit, used_count FROM campaigns WHERE slug = ?", (slug,)) as cursor:
            row = await cursor.fetchone()
            if row: return {'slug': row[0], 'prefix': row[1], 'duration': row[2], 'image_id': row[3], 'limit': row[4], 'used': row[5]}
            return None

# =====================================================
# ⚙️ НАСТРОЙКИ И АДМИНЫ
# =====================================================

async def get_privacy_link():
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT value FROM settings WHERE key = 'privacy_link'") as cursor:
            row = await cursor.fetchone()
            return row[0] if row else DEFAULT_PRIVACY_LINK

async def set_privacy_link(link):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('privacy_link', ?)", (link,))
        await db.commit()

async def get_settings():
    async with aiosqlite.connect(DB_NAME) as db:
        link = await get_privacy_link()
        camp = await get_active_campaign()
        if not camp: camp = {'prefix': 'НЕТ', 'duration': 0}
        return {'link': link, 'prefix': camp['prefix'], 'duration': camp['duration']}

async def add_admin_db(user_id, role="admin", comment=""):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO admins (user_id, role, comment) VALUES (?, ?, ?)", (user_id, role, comment))
        await db.commit()

async def remove_admin_db(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        await db.commit()

async def get_admins_list():
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id, role FROM admins") as cursor:
            rows = await cursor.fetchall()
            return [{'id': r[0], 'role': r[1]} for r in rows]

async def get_user_role(user_id):
    if user_id == OWNER_ID: return 'owner'
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT role FROM admins WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            if row: return row[0]
            return None