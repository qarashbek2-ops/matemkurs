import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

DEFAULT_BOT_TOKEN = "9119820665:AAFAOgamD97OqEELn4ms4SBn_9mjo1j1-Lk"
DEFAULT_ADMIN_PASSWORD = "matemkurs26"
CREATOR_NAME = "Abdullayev Nurbek"
CREATOR_USERNAME = "@Abdullayev24"


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_password: str
    database_url: str
    webhook_url: str
    webhook_secret: str
    center_name: str
    default_monthly_fee: int
    auto_payment_reminder_day: int
    creator_name: str = CREATOR_NAME
    creator_username: str = CREATOR_USERNAME
    timezone: str = "Asia/Tashkent"


def load_settings() -> Settings:
    bot_token = os.getenv("BOT_TOKEN", DEFAULT_BOT_TOKEN).strip()
    if not bot_token:
        raise RuntimeError("BOT_TOKEN kiritilmagan!")

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL (Neon PostgreSQL) kiritilmagan!")

    admin_password = os.getenv("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD).strip()
    webhook_url = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")
    webhook_secret = os.getenv("WEBHOOK_SECRET", "oquv_markaz_secret_2026").strip()
    center_name = os.getenv("CENTER_NAME", "Matematika O'quv Markazi").strip()

    try:
        default_fee = int(os.getenv("DEFAULT_MONTHLY_FEE", "400000"))
    except ValueError:
        default_fee = 400000

    try:
        reminder_day = int(os.getenv("AUTO_PAYMENT_REMINDER_DAY", "25"))
        if not 1 <= reminder_day <= 28:
            reminder_day = 25
    except ValueError:
        reminder_day = 25

    return Settings(
        bot_token=bot_token,
        admin_password=admin_password,
        database_url=database_url,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        center_name=center_name,
        default_monthly_fee=default_fee,
        auto_payment_reminder_day=reminder_day,
    )


settings = load_settings()
