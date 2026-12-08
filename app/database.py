import logging
import secrets
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import asyncpg

from app.config import settings
from app.utils import current_month_key, today_tashkent

logger = logging.getLogger(__name__)


def _clean_neon_dsn(raw_url: str) -> str:
    dsn = raw_url.strip()
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://") :]
    parsed = urlparse(dsn)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params.pop("channel_binding", None)
    params.pop("sslmode", None)
    return urlunparse(parsed._replace(query=urlencode(params)))


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS admin_users (
    telegram_id BIGINT PRIMARY KEY,
    username TEXT DEFAULT '',
    full_name TEXT DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bot_users (
    telegram_id BIGINT PRIMARY KEY,
    username TEXT DEFAULT '',
    full_name TEXT DEFAULT '',
    last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS students (
    id SERIAL PRIMARY KEY,
    student_telegram_id BIGINT,
    full_name TEXT NOT NULL,
    student_phone TEXT NOT NULL,
    parent_phone TEXT NOT NULL,
    parent_telegram_id BIGINT,
    parent_link_token TEXT UNIQUE NOT NULL,
    grade TEXT NOT NULL,
    math_level TEXT NOT NULL,
    group_name TEXT DEFAULT 'Umumiy',
    monthly_fee INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | approved | rejected
    admin_note TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_at TIMESTAMPTZ
);

-- Bitta Telegram akkauntdan 2-3 ta farzand qo'shish uchun eski UNIQUE cheklovini olib tashlaymiz
ALTER TABLE students DROP CONSTRAINT IF EXISTS students_student_telegram_id_key;

CREATE INDEX IF NOT EXISTS idx_students_student_tg ON students (student_telegram_id);
CREATE INDEX IF NOT EXISTS idx_students_parent_phone ON students (parent_phone);
CREATE INDEX IF NOT EXISTS idx_students_parent_tg ON students (parent_telegram_id);
CREATE INDEX IF NOT EXISTS idx_students_status ON students (status);

CREATE TABLE IF NOT EXISTS daily_logs (
    id SERIAL PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    log_date DATE NOT NULL,
    attendance TEXT NOT NULL DEFAULT 'present',
    homework TEXT NOT NULL DEFAULT 'done',
    note TEXT DEFAULT '',
    notified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (student_id, log_date)
);

CREATE INDEX IF NOT EXISTS idx_daily_logs_date ON daily_logs (log_date);

CREATE TABLE IF NOT EXISTS payments (
    id SERIAL PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    month_key TEXT NOT NULL,
    amount INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'unpaid',
    paid_at TIMESTAMPTZ,
    last_reminded_at TIMESTAMPTZ,
    note TEXT DEFAULT '',
    UNIQUE (student_id, month_key)
);

CREATE INDEX IF NOT EXISTS idx_payments_month ON payments (month_key);

CREATE TABLE IF NOT EXISTS notification_logs (
    id SERIAL PRIMARY KEY,
    student_id INTEGER REFERENCES students(id) ON DELETE SET NULL,
    recipient_telegram_id BIGINT NOT NULL,
    notif_type TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database:
    def __init__(self) -> None:
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        dsn = _clean_neon_dsn(settings.database_url)
        use_ssl = "localhost" not in dsn and "127.0.0.1" not in dsn
        self.pool = await asyncpg.create_pool(
            dsn=dsn,
            ssl="require" if use_ssl else None,
            min_size=1,
            max_size=5,
            max_inactive_connection_lifetime=60,
            command_timeout=30,
        )
        async with self.pool.acquire() as conn:
            await conn.execute(SCHEMA_SQL)
            await conn.execute(
                """
                INSERT INTO app_settings (key, value)
                VALUES ('auto_payment_reminder', 'true')
                ON CONFLICT (key) DO NOTHING
                """
            )
        logger.info("Neon PostgreSQL bazasiga ulandi.")

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            self.pool = None

    # --- Bot Users ---
    async def upsert_bot_user(
        self, telegram_id: int, username: str = "", full_name: str = ""
    ) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO bot_users (telegram_id, username, full_name, last_seen)
                VALUES ($1, $2, $3, NOW())
                ON CONFLICT (telegram_id)
                DO UPDATE SET
                    username = EXCLUDED.username,
                    full_name = EXCLUDED.full_name,
                    last_seen = NOW()
                """,
                telegram_id,
                (username or "").lstrip("@").lower(),
                full_name or "",
            )

    async def list_recent_bot_users(self, limit: int = 15) -> list[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM bot_users ORDER BY last_seen DESC LIMIT $1", limit
            )
            return [dict(r) for r in rows]

    async def find_bot_user(self, query: str) -> dict | None:
        q = query.strip().lstrip("@").lower()
        async with self.pool.acquire() as conn:
            if q.isdigit():
                row = await conn.fetchrow(
                    "SELECT * FROM bot_users WHERE telegram_id=$1", int(q)
                )
            else:
                row = await conn.fetchrow(
                    "SELECT * FROM bot_users WHERE LOWER(username)=$1", q
                )
            return dict(row) if row else None

    # --- Admins ---
    async def register_admin_user(
        self, telegram_id: int, username: str = "", full_name: str = ""
    ) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO admin_users (telegram_id, username, full_name, updated_at)
                VALUES ($1, $2, $3, NOW())
                ON CONFLICT (telegram_id)
                DO UPDATE SET username=EXCLUDED.username, full_name=EXCLUDED.full_name, updated_at=NOW()
                """,
                telegram_id,
                username or "",
                full_name or "",
            )

    async def remove_admin_user(self, telegram_id: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM admin_users WHERE telegram_id=$1", telegram_id
            )

    async def is_logged_in_admin(self, telegram_id: int) -> bool:
        async with self.pool.acquire() as conn:
            val = await conn.fetchval(
                "SELECT 1 FROM admin_users WHERE telegram_id=$1", telegram_id
            )
            return val is not None

    async def get_all_admin_ids(self) -> list[int]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("SELECT telegram_id FROM admin_users")
            return [r["telegram_id"] for r in rows]

    # --- Settings ---
    async def get_setting(self, key: str, default: str = "") -> str:
        async with self.pool.acquire() as conn:
            val = await conn.fetchval("SELECT value FROM app_settings WHERE key=$1", key)
            return val if val is not None else default

    async def set_setting(self, key: str, value: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO app_settings (key, value) VALUES ($1, $2)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                key,
                value,
            )

    # --- Students ---
    async def get_student_by_telegram_id(self, tg_id: int) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM students WHERE student_telegram_id=$1 ORDER BY id DESC LIMIT 1",
                tg_id,
            )
            return dict(row) if row else None

    async def get_student_by_id(self, student_id: int) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM students WHERE id=$1", student_id)
            return dict(row) if row else None

    async def set_student_parent(
        self, student_id: int, parent_telegram_id: int | None
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE students
                SET parent_telegram_id=$2
                WHERE id=$1
                RETURNING *
                """,
                student_id,
                parent_telegram_id,
            )
            return dict(row) if row else None

    async def create_or_update_student_registration(
        self,
        student_telegram_id: int,
        full_name: str,
        student_phone: str,
        parent_phone: str,
        grade: str,
        math_level: str,
    ) -> dict:
        """Har safar yangi o'quvchi (farzand) yozuvini qo'shadi — bitta akkauntdan 2-3 farzand qo'shish mumkin."""
        token = secrets.token_urlsafe(8)
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO students (
                    student_telegram_id, full_name, student_phone,
                    parent_phone, parent_telegram_id, parent_link_token,
                    grade, math_level, monthly_fee, status
                )
                VALUES ($1, $2, $3, $4, NULL, $5, $6, $7, $8, 'pending')
                RETURNING *
                """,
                student_telegram_id,
                full_name,
                student_phone,
                parent_phone,
                token,
                grade,
                math_level,
                settings.default_monthly_fee,
            )
            return dict(row)

    async def add_student_manually(
        self,
        full_name: str,
        student_phone: str,
        parent_phone: str,
        grade: str,
        math_level: str,
        group_name: str = "Umumiy",
        monthly_fee: int | None = None,
    ) -> dict:
        token = secrets.token_urlsafe(8)
        fee = monthly_fee if monthly_fee is not None else settings.default_monthly_fee
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO students (
                    student_telegram_id, full_name, student_phone,
                    parent_phone, parent_telegram_id, parent_link_token,
                    grade, math_level, group_name, monthly_fee, status, approved_at
                )
                VALUES (NULL, $1, $2, $3, NULL, $4, $5, $6, $7, $8, 'approved', NOW())
                RETURNING *
                """,
                full_name,
                student_phone,
                parent_phone,
                token,
                grade,
                math_level,
                group_name,
                fee,
            )
            await conn.execute(
                """
                INSERT INTO payments (student_id, month_key, amount, status)
                VALUES ($1, $2, $3, 'unpaid')
                ON CONFLICT (student_id, month_key) DO NOTHING
                """,
                row["id"],
                current_month_key(),
                fee,
            )
            return dict(row)

    async def delete_student(self, student_id: int) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "DELETE FROM students WHERE id=$1 RETURNING *", student_id
            )
            return dict(row) if row else None

    async def link_parent_by_token(self, token: str, parent_tg_id: int) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE students
                SET parent_telegram_id=$2
                WHERE parent_link_token=$1 AND status='approved'
                RETURNING *
                """,
                token,
                parent_tg_id,
            )
            return dict(row) if row else None

    async def get_children_of_parent(self, parent_tg_id: int) -> list[dict]:
        """Ota-onaga bog'langan YOKI shu akkauntdan ro'yxatdan o'tkazilgan barcha farzandlarni qaytaradi."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM students
                WHERE parent_telegram_id=$1 OR student_telegram_id=$1
                ORDER BY id ASC
                """,
                parent_tg_id,
            )
            return [dict(r) for r in rows]

    async def list_students(self, status: str | None = None) -> list[dict]:
        async with self.pool.acquire() as conn:
            if status and status != "all":
                rows = await conn.fetch(
                    "SELECT * FROM students WHERE status=$1 ORDER BY id DESC",
                    status,
                )
            else:
                rows = await conn.fetch("SELECT * FROM students ORDER BY id DESC")
            return [dict(r) for r in rows]

    async def get_distinct_groups(self) -> list[str]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT DISTINCT group_name FROM students WHERE status='approved' ORDER BY group_name"
            )
            return [r["group_name"] for r in rows if r["group_name"]]

    async def approve_student(
        self,
        student_id: int,
        group_name: str | None = None,
        monthly_fee: int | None = None,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE students
                SET status='approved',
                    approved_at=NOW(),
                    group_name=COALESCE($2, group_name),
                    monthly_fee=COALESCE($3, monthly_fee)
                WHERE id=$1
                RETURNING *
                """,
                student_id,
                group_name,
                monthly_fee,
            )
            if not row:
                return None
            await conn.execute(
                """
                INSERT INTO payments (student_id, month_key, amount, status)
                VALUES ($1, $2, $3, 'unpaid')
                ON CONFLICT (student_id, month_key) DO NOTHING
                """,
                student_id,
                current_month_key(),
                row["monthly_fee"],
            )
            return dict(row)

    async def reject_student(self, student_id: int, reason: str = "") -> dict | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE students
                SET status='rejected', admin_note=$2
                WHERE id=$1
                RETURNING *
                """,
                student_id,
                reason,
            )
            return dict(row) if row else None

    async def update_student_field(self, student_id: int, field: str, value) -> dict | None:
        allowed = {
            "full_name",
            "student_phone",
            "parent_phone",
            "grade",
            "math_level",
            "group_name",
            "monthly_fee",
        }
        if field not in allowed:
            raise ValueError(f"Ruxsat etilmagan maydon: {field}")
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                f"UPDATE students SET {field}=$2 WHERE id=$1 RETURNING *",
                student_id,
                value,
            )
            return dict(row) if row else None

    # --- Daily Logs & Student Statistics ---
    async def get_daily_logs_for_date(self, log_date: date) -> list[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    s.id AS student_id,
                    s.full_name,
                    s.grade,
                    s.group_name,
                    s.parent_phone,
                    s.parent_telegram_id,
                    s.parent_link_token,
                    d.id AS log_id,
                    d.attendance,
                    d.homework,
                    COALESCE(d.note, '') AS note,
                    d.notified_at
                FROM students s
                LEFT JOIN daily_logs d
                    ON d.student_id = s.id AND d.log_date = $1
                WHERE s.status = 'approved'
                ORDER BY s.group_name ASC, s.full_name ASC
                """,
                log_date,
            )
            return [dict(r) for r in rows]

    async def upsert_daily_log(
        self,
        student_id: int,
        log_date: date,
        attendance: str,
        homework: str,
        note: str = "",
    ) -> dict:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO daily_logs (student_id, log_date, attendance, homework, note, updated_at)
                VALUES ($1, $2, $3, $4, $5, NOW())
                ON CONFLICT (student_id, log_date)
                DO UPDATE SET
                    attendance = EXCLUDED.attendance,
                    homework = EXCLUDED.homework,
                    note = EXCLUDED.note,
                    updated_at = NOW()
                RETURNING *
                """,
                student_id,
                log_date,
                attendance,
                homework,
                note,
            )
            return dict(row)

    async def mark_daily_log_notified(self, student_id: int, log_date: date) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE daily_logs SET notified_at = NOW() WHERE student_id=$1 AND log_date=$2",
                student_id,
                log_date,
            )

    async def get_recent_logs_for_student(self, student_id: int, limit: int = 5) -> list[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM daily_logs WHERE student_id=$1 ORDER BY log_date DESC LIMIT $2",
                student_id,
                limit,
            )
            return [dict(r) for r in rows]

    async def get_student_stats(self, student_id: int) -> dict:
        """Farzandning umumiy davomat va uyga vazifa statistikasini hisoblaydi."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    COUNT(*) AS total_lessons,
                    COUNT(*) FILTER (WHERE attendance = 'present') AS present_cnt,
                    COUNT(*) FILTER (WHERE attendance = 'late') AS late_cnt,
                    COUNT(*) FILTER (WHERE attendance = 'absent') AS absent_cnt,
                    COUNT(*) FILTER (WHERE homework = 'done') AS hw_done,
                    COUNT(*) FILTER (WHERE homework = 'partial') AS hw_partial,
                    COUNT(*) FILTER (WHERE homework = 'not_done') AS hw_not_done,
                    COUNT(*) FILTER (WHERE homework = 'none') AS hw_none
                FROM daily_logs
                WHERE student_id = $1
                """,
                student_id,
            )
            return dict(row) if row else {
                "total_lessons": 0,
                "present_cnt": 0,
                "late_cnt": 0,
                "absent_cnt": 0,
                "hw_done": 0,
                "hw_partial": 0,
                "hw_not_done": 0,
                "hw_none": 0,
            }

    # --- Payments ---
    async def ensure_month_payments(self, month_key: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO payments (student_id, month_key, amount, status)
                SELECT id, $1, monthly_fee, 'unpaid'
                FROM students
                WHERE status = 'approved'
                ON CONFLICT (student_id, month_key) DO NOTHING
                """,
                month_key,
            )

    async def get_payments_for_month(self, month_key: str) -> list[dict]:
        await self.ensure_month_payments(month_key)
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    p.id AS payment_id,
                    p.student_id,
                    p.month_key,
                    p.amount,
                    p.status,
                    p.paid_at,
                    p.last_reminded_at,
                    s.full_name,
                    s.grade,
                    s.group_name,
                    s.parent_phone,
                    s.parent_telegram_id,
                    s.student_telegram_id
                FROM payments p
                JOIN students s ON s.id = p.student_id
                WHERE p.month_key = $1 AND s.status = 'approved'
                ORDER BY p.status DESC, s.full_name ASC
                """,
                month_key,
            )
            return [dict(r) for r in rows]

    async def toggle_payment_status(self, student_id: int, month_key: str) -> dict | None:
        await self.ensure_month_payments(month_key)
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE payments
                SET status = CASE WHEN status='paid' THEN 'unpaid' ELSE 'paid' END,
                    paid_at = CASE WHEN status='paid' THEN NULL ELSE NOW() END
                WHERE student_id=$1 AND month_key=$2
                RETURNING *
                """,
                student_id,
                month_key,
            )
            return dict(row) if row else None

    async def mark_payment_reminded(self, student_id: int, month_key: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE payments SET last_reminded_at = NOW() WHERE student_id=$1 AND month_key=$2",
                student_id,
                month_key,
            )

    # --- Broadcast Recipients ---
    async def get_broadcast_recipients(
        self, target: str, group_name: str | None = None
    ) -> list[int]:
        ids: set[int] = set()
        async with self.pool.acquire() as conn:
            if target == "group" and group_name:
                rows = await conn.fetch(
                    """
                    SELECT student_telegram_id, parent_telegram_id
                    FROM students
                    WHERE status='approved' AND group_name=$1
                    """,
                    group_name,
                )
                for r in rows:
                    if r["student_telegram_id"]:
                        ids.add(r["student_telegram_id"])
                    if r["parent_telegram_id"]:
                        ids.add(r["parent_telegram_id"])
            else:
                rows = await conn.fetch(
                    "SELECT student_telegram_id, parent_telegram_id FROM students WHERE status='approved'"
                )
                for r in rows:
                    if target in ("students", "all") and r["student_telegram_id"]:
                        ids.add(r["student_telegram_id"])
                    if target in ("parents", "all") and r["parent_telegram_id"]:
                        ids.add(r["parent_telegram_id"])
        return list(ids)

    # --- Logs & Stats ---
    async def log_notification(
        self,
        student_id: int | None,
        recipient_telegram_id: int,
        notif_type: str,
        status: str,
        detail: str = "",
    ) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO notification_logs
                    (student_id, recipient_telegram_id, notif_type, status, detail)
                VALUES ($1, $2, $3, $4, $5)
                """,
                student_id,
                recipient_telegram_id,
                notif_type,
                status,
                detail,
            )

    async def get_dashboard_stats(self) -> dict:
        today = today_tashkent()
        month_key = current_month_key()
        await self.ensure_month_payments(month_key)
        async with self.pool.acquire() as conn:
            total_approved = await conn.fetchval(
                "SELECT COUNT(*) FROM students WHERE status='approved'"
            )
            pending_count = await conn.fetchval(
                "SELECT COUNT(*) FROM students WHERE status='pending'"
            )
            parents_linked = await conn.fetchval(
                "SELECT COUNT(*) FROM students WHERE status='approved' AND parent_telegram_id IS NOT NULL"
            )
            present_today = await conn.fetchval(
                "SELECT COUNT(*) FROM daily_logs WHERE log_date=$1 AND attendance IN ('present', 'late')",
                today,
            )
            unpaid_this_month = await conn.fetchval(
                """
                SELECT COUNT(*) FROM payments p
                JOIN students s ON s.id = p.student_id
                WHERE p.month_key=$1 AND p.status != 'paid' AND s.status='approved'
                """,
                month_key,
            )
            auto_reminder = await self.get_setting("auto_payment_reminder", "true")

        return {
            "total_approved": total_approved or 0,
            "pending_count": pending_count or 0,
            "parents_linked": parents_linked or 0,
            "present_today": present_today or 0,
            "unpaid_this_month": unpaid_this_month or 0,
            "today": today.isoformat(),
            "month_key": month_key,
            "auto_payment_reminder": auto_reminder == "true",
        }


db = Database()
