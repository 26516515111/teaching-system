from fastapi import FastAPI

from teaching_learning.approvals.router import router as approvals_router
from teaching_learning.artifacts.router import router as artifacts_router
from teaching_learning.assessments.router import router as assessments_router
from teaching_learning.courses.router import router as courses_router
from teaching_learning.identity.router import router as identity_router
from teaching_learning.knowledge.router import router as knowledge_router
from teaching_learning.knowledge.upload_limit import DocumentUploadBodyLimitMiddleware
from teaching_learning.tasks.router import router as tasks_router

app = FastAPI(title="TeachingLearning API", version="0.1.0")
app.add_middleware(DocumentUploadBodyLimitMiddleware)
app.include_router(approvals_router)
app.include_router(artifacts_router)
app.include_router(assessments_router)
app.include_router(identity_router)
app.include_router(courses_router)
app.include_router(knowledge_router)
app.include_router(tasks_router)


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "teaching-learning-api"}
