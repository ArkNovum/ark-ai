
from fastapi import FastAPI

from app.api.health import router as health_router

app = FastAPI(
    title="ARK AI API",
    description="API central de ARK AI",
    version="0.1.0",
)

app.include_router(health_router)
