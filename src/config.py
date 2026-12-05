from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    gemini_api_key: str
    llm_model: str = "gemini-3.5-flash"
    fallback_model: str = "gemini-3.5-flash-lite"
    chars_per_line: int = Field(default=100, gt=0)
    experience_line_budget: int = Field(default=15, gt=0)


settings = Settings()
