"""Настройки приложения. Всё берётся из переменных окружения (см. .env.example)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _database_url(production: bool) -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        if production:
            raise RuntimeError("DATABASE_URL не задан")
        return "sqlite:///./local.db"  # удобно для быстрого локального старта
    # Render/Heroku отдают postgres:// или postgresql:// — SQLAlchemy нужен драйвер psycopg (v3)
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Settings:
    def __init__(self) -> None:
        self.env = os.getenv("ENV", "development").strip().lower()
        self.production = self.env == "production"
        self.database_url = _database_url(self.production)
        self.tmdb_key = os.getenv("TMDB_API_KEY", "").strip()
        self.admin_usernames = {
            u.strip().lower()
            for u in os.getenv("ADMIN_USERNAMES", "").split(",")
            if u.strip()
        }
        # False: новые концовки попадают на модерацию (кроме концовок админов)
        self.auto_approve = _env_bool("AUTO_APPROVE_ENDINGS", False)
        self.session_days = int(os.getenv("SESSION_DAYS", "30"))
        self.cookie_secure = _env_bool("COOKIE_SECURE", self.production)
        self.seed_demo = _env_bool("SEED_DEMO", True)

        # ИИ-концовки. Два варианта подключения (достаточно одного):
        #   1) ANTHROPIC_API_KEY — Claude через API Anthropic;
        #   2) AI_API_KEY + AI_BASE_URL + AI_MODEL — любой OpenAI-совместимый сервис
        #      (Groq, Google Gemini, OpenRouter, DeepSeek и т. п.).
        anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        generic_key = os.getenv("AI_API_KEY", "").strip()
        self.ai_provider = ""
        self.ai_key = ""
        self.ai_base_url = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
        self.ai_model = os.getenv("AI_MODEL", "").strip()
        if anthropic_key:
            self.ai_provider, self.ai_key = "anthropic", anthropic_key
            self.ai_model = self.ai_model or "claude-sonnet-5-5"
        elif generic_key and self.ai_base_url and self.ai_model:
            self.ai_provider, self.ai_key = "openai", generic_key
        # защита бюджета: сколько обращений к ИИ допускается за 24 часа
        self.ai_daily_limit = int(os.getenv("AI_DAILY_LIMIT", "100"))

    @property
    def ai_enabled(self) -> bool:
        return bool(self.ai_provider)


settings = Settings()
