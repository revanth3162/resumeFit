from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, SecretStr


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    anthropic_api_key: SecretStr
    claude_model: str = "claude-haiku-5-5"
    claude_fallback_model: str = "claude-sonnet-5-5"
    chars_per_line: int = Field(default=100, gt=0)
    experience_line_budget: int = Field(default=18, gt=0)


settings = Settings()
