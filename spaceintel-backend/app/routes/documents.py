from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from app.services.pdf_processor import extract_text_from_pdf, chunk_text
from app.services.vector_store import add_chunks_to_index, delete_document_vectors
from app.services.summarizer import summarize_document
from app.services.comparator import compare_documents
from app.services.report_generator import generate_chat_report
from app.core.security import get_current_user
import os
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploaded_pdfs")
MANIFEST_FILE = os.path.join(BASE_DIR, "documents_manifest.json")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def validate_filename(filename: str) -> str:
    if not filename or filename != filename.replace("\\", "/").split("/")[-1]:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if (filename in {".", ".."} or len(filename) > 200 or filename.rstrip(" .") != filename
            or any(ord(char) < 32 or char in '<>:"|?*' for char in filename)):
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")
    return filename

def load_manifest() -> list:
    if os.path.exists(MANIFEST_FILE):
        try:
            with open(MANIFEST_FILE, "r") as f:
                content = f.read().strip()
                if not content:
                    return []
                return json.loads(content)
        except Exception:
            return []
    return []

def save_manifest(docs: list):
    with open(MANIFEST_FILE, "w") as f:
        json.dump(docs, f, indent=2)

router = APIRouter(prefix="/documents", tags=["Documents"])

# ── UPLOAD ──
@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    filename = validate_filename(file.filename)

    user_id = current_user["id"]
    print(f"[UPLOAD] user_id={user_id} filename={filename}")

    safe_filename = f"{user_id}_{filename}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds 20 MB limit")
    try:
        result = extract_text_from_pdf(file_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Could not read PDF") from exc
    pages = result["pages"]
    total_pages = result["total_pages"]
    metadata = result["metadata"]

    chunks = chunk_text(pages)

    if not chunks:
        raise HTTPException(status_code=400, detail="Could not extract text from PDF")

    for chunk in chunks:
        chunk["user_id"] = user_id
        chunk["filename"] = filename

    add_chunks_to_index(chunks)
    with open(file_path, "wb") as f:
        f.write(file_bytes)

    manifest = load_manifest()
    manifest = [
        d for d in manifest
        if not (d["filename"] == filename and d.get("user_id") == user_id)
    ]
    manifest.append({
        "filename": filename,
        "safe_filename": safe_filename,
        "user_id": user_id,
        "total_pages": total_pages,
        "total_chunks": len(chunks),
        "metadata": metadata,
    })
    save_manifest(manifest)

    print(f"[UPLOAD] saved. total manifest entries={len(manifest)}")

    return {
        "filename": filename,
        "total_pages": total_pages,
        "total_chunks": len(chunks),
        "metadata": metadata,
    }

# ── LIST ──
@router.get("/list")
def list_documents(current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    print(f"[LIST] user_id={user_id}")
    manifest = load_manifest()
    filtered = [d for d in manifest if d.get("user_id") == user_id]
    print(f"[LIST] returning {len(filtered)} docs")
    return filtered

# ── DELETE ──
@router.delete("/delete/{filename}")
def delete_document(filename: str, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    manifest = load_manifest()
    entry = next(
        (d for d in manifest if d["filename"] == filename and d.get("user_id") == user_id),
        None
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Document not found")

    delete_document_vectors(user_id, filename)
    safe_filename = entry.get("safe_filename", f"{user_id}_{filename}")
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    if os.path.exists(file_path):
        os.remove(file_path)

    manifest = [
        d for d in manifest
        if not (d["filename"] == filename and d.get("user_id") == user_id)
    ]
    save_manifest(manifest)
    return {"message": "Deleted successfully"}

# ── SUMMARIZE ──
@router.get("/summarize/{filename}")
def summarize_doc(
    filename: str,
    language: str = Query(default="en"),
    current_user: dict = Depends(get_current_user)
):
    user_id = current_user["id"]
    manifest = load_manifest()
    entry = next(
        (d for d in manifest if d["filename"] == filename and d.get("user_id") == user_id),
        None
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Document not found")
    result = summarize_document(filename, user_id=user_id, language=language)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result

# ── COMPARE ──
class CompareRequest(BaseModel):
    filename1: str
    filename2: str
    language: str = "en"

@router.post("/compare")
def compare_docs(req: CompareRequest, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    owned = {d["filename"] for d in load_manifest() if d.get("user_id") == user_id}
    if req.filename1 not in owned or req.filename2 not in owned:
        raise HTTPException(status_code=404, detail="One or both documents not found")
    result = compare_documents(req.filename1, req.filename2, user_id=user_id, language=req.language)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result

# ── SERVE PDF ──
@router.get("/pdf/{filename}")
def serve_pdf(
    filename: str,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["id"]
    validate_filename(filename)
    entry = next(
        (d for d in load_manifest() if d.get("user_id") == user_id and d["filename"] == filename),
        None,
    )
    if not entry:
        raise HTTPException(status_code=404, detail="File not found")
    safe_filename = entry.get("safe_filename", f"{user_id}_{filename}")
    file_path = os.path.join(UPLOAD_DIR, safe_filename)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(file_path, media_type="application/pdf")

# ── EXPORT REPORT ──
class ExportRequest(BaseModel):
    messages: list

@router.post("/export-report")
def export_report(request: ExportRequest, current_user: dict = Depends(get_current_user)):
    pdf_bytes = generate_chat_report(request.messages)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=spaceintel_report.pdf"}
    )
