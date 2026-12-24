"""Run the repository's FastAPI app against the synthetic presentation inbox."""
import os
from pathlib import Path

import uvicorn
from fastapi import HTTPException
from fastapi.responses import FileResponse

from app.core.config import settings
from app.main import app
from app.workflows.rakesh_doc_intel.tools import read_document

HERE = Path(__file__).resolve().parent


@app.get("/demo/ocr")
def preview_ocr():
    """Use the same document reader as the agent, without a model call."""
    text = read_document.invoke({"path": "outage.png"})
    if text.startswith("Error:"):
        raise HTTPException(status_code=422, detail=text)
    return {"source": "outage.png", "text": text}


@app.get("/demo/recorded")
def recorded():
    """Replay the saved synthetic response for an offline presentation."""
    return FileResponse(HERE / "recorded/response.json", media_type="application/json")


if __name__ == "__main__":
    # Load the root .env before selecting the dedicated relative inbox.
    os.chdir(HERE)
    settings.tracelog_dir = "tracelogs"
    if settings.max_cost_usd is None or settings.max_cost_usd > 0.40:
        settings.max_cost_usd = 0.40
    uvicorn.run(app, host="127.0.0.1", port=8015)
