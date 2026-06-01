from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite+aiosqlite:///./csauto.db"
    groq_api_key: str = ""
    api_key: str = "dev-secret-key"
    confidence_threshold: float = 0.70
    hitl_timeout_hours: int = 24

    class Config:
        env_file = ".env"


settings = Settings()
