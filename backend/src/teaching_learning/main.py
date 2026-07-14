from fastapi import FastAPI

app = FastAPI(title="TeachingLearning API", version="0.1.0")


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "teaching-learning-api"}
