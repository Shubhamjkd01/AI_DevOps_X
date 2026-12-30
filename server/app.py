import logging
import sys
import os
from dotenv import load_dotenv

load_dotenv(override=True)

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, File, UploadFile

app = FastAPI(
    title="AI_DevOps_X",
    description="CI/CD failure fixer using LangGraph and Gemma 4.",
    version="1.0.0",
)


@app.get("/")
async def root():
    return {"status": "online", "message": "AI_DevOps_X backend is running."}


@app.get("/health")
async def health():
    from services.llm import get_last_model_used, get_active_model_name

    return {
        "status": "healthy",
        "model_used": get_last_model_used(),
        "primary_model": get_active_model_name(),
    }


@app.post("/api/v1/analyze-screenshot")
async def analyze_screenshot_endpoint(file: UploadFile = File(...)):
    """Multimodal CI failure screenshot analysis using Gemma 4."""
    try:
        contents = await file.read()
        from services.llm import analyze_screenshot_with_gemma

        analysis, model_used = analyze_screenshot_with_gemma(contents)
        return {
            "status": "success",
            "model_used": model_used,
            "filename": file.filename,
            "analysis": analysis,
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


from routes.webhooks import router as webhook_router

app.include_router(webhook_router, prefix="/api/v1")
app.include_router(webhook_router, prefix="")


def main():
    import uvicorn

    uvicorn.run("server.app:app", host="0.0.0.0", port=7860)


if __name__ == "__main__":
    main()
