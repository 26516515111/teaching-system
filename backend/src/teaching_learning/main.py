from fastapi import FastAPI

from teaching_learning.identity.router import router as identity_router

app = FastAPI(title="TeachingLearning API", version="0.1.0")
app.include_router(identity_router)


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "teaching-learning-api"}
