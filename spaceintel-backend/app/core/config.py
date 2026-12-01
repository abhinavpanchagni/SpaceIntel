from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str
    REDIS_URL: str = "redis://localhost:6379/0"
    QDRANT_URL: str = "http://localhost:6333"
    CORS_ORIGINS: str = "http://localhost:3000"
    SECRET_KEY: str
    GROQ_API_KEY: str = ""
    COHERE_API_KEY: str = ""
    TESSERACT_CMD: str = ""
    POPPLER_PATH: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    LANGCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str = "spaceintel"

    model_config = {"env_file": ".env", "extra": "ignore"}

settings = Settings()
