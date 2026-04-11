import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.openai_image import ImageEditError, edit_image


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AI Photo Editor MVP")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/outputs", StaticFiles(directory=OUTPUT_DIR), name="outputs")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/edit")
async def create_edit(
    image: UploadFile = File(...),
    prompt: str = Form(...),
) -> dict[str, str]:
    if not prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt is required.")

    if not image.filename:
        raise HTTPException(status_code=400, detail="Image file is required.")

    suffix = Path(image.filename).suffix or ".png"
    upload_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"

    with upload_path.open("wb") as buffer:
        shutil.copyfileobj(image.file, buffer)

    try:
        output_path = edit_image(upload_path, prompt.strip(), OUTPUT_DIR)
    except ImageEditError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "message": "Image edited successfully.",
        "input_image_url": f"/uploads/{upload_path.name}",
        "output_image_url": f"/outputs/{output_path.name}",
        "prompt": prompt.strip(),
    }
