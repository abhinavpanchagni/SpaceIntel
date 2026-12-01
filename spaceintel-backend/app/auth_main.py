from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.database import Base, engine
from app.models import user  # Register the users table.
from app.routes.auth import router as auth_router
from app.routes.news import router as news_router


app = FastAPI(title="SpaceIntel Authentication API")
app.include_router(auth_router)
app.include_router(news_router)


@app.on_event("startup")
def create_auth_tables():
    Base.metadata.create_all(bind=engine)


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}
