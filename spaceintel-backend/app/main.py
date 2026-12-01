from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from app.core.database import Base, engine
from app.core.config import settings
from app.models import user, chat_history, document
from app.routes import auth, documents, query, stream, news
from app.routes.history import router as history_router
from app.services.cache import redis_client
from app.services.vector_store import vector_health


app = FastAPI(title="SpaceIntel API")

@app.on_event("startup")
def create_tables():
    Base.metadata.create_all(bind=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(news.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(stream.router)
app.include_router(history_router)

@app.get("/")
def root():
    return {"message": "SpaceIntel API is running"}


@app.get("/health")
def health():
    services = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        services["database"] = "ok"
    except Exception:
        services["database"] = "unavailable"
    try:
        redis_client.ping()
        services["redis"] = "ok"
    except Exception:
        services["redis"] = "unavailable"
    try:
        if not vector_health():
            raise RuntimeError("Vector index unavailable")
        services["vector"] = "ok"
    except Exception:
        services["vector"] = "unavailable"
    ready = all(value == "ok" for value in services.values())
    return JSONResponse({"status": "ok" if ready else "degraded", "services": services}, status_code=200 if ready else 503)
