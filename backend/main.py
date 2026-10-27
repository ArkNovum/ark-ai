
from fastapi import FastAPI

app = FastAPI(
    title="ARK AI API",
    description="API central de ARK AI",
    version="0.1.0",
)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "project": "ARK AI",
        "version": "0.1.0",
    }
