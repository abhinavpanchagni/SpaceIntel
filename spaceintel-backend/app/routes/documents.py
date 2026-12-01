import uuid

from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel

from app.core.database import SessionLocal
from app.core.security import get_current_user
from app.models.document import Document, DocumentChunk, UploadPart
from app.services.pdf_processor import extract_text_from_pdf, chunk_text
from app.services.vector_store import add_chunks_to_index, delete_document_vectors
from app.services.summarizer import summarize_document
from app.services.comparator import compare_documents
from app.services.report_generator import generate_chat_report

router = APIRouter(prefix="/documents", tags=["Documents"])
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
PART_BYTES = 1024 * 1024


def validate_filename(filename: str) -> str:
    if not filename or filename != filename.replace("\\", "/").split("/")[-1]:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if (filename in {".", ".."} or len(filename) > 200 or filename.rstrip(" .") != filename
            or any(ord(char) < 32 or char in '<>:"|?*' for char in filename)):
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")
    return filename


def _owned(db, user_id, filename):
    return db.query(Document).filter_by(user_id=str(user_id), filename=filename).first()


def _index_pdf(file_bytes: bytes, filename: str, user_id: str):
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds 20 MB limit")
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF")
    try:
        result = extract_text_from_pdf(file_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Could not read PDF") from exc
    chunks = chunk_text(result["pages"])
    if not chunks:
        raise HTTPException(status_code=400, detail="Could not extract text from PDF")
    for chunk in chunks:
        chunk["user_id"] = user_id
        chunk["filename"] = filename
    add_chunks_to_index(chunks)
    with SessionLocal() as db:
        doc = _owned(db, user_id, filename)
        if doc:
            db.query(DocumentChunk).filter_by(document_id=doc.id).delete()
        else:
            doc = Document(user_id=user_id, filename=filename)
            db.add(doc)
        doc.content = file_bytes
        doc.total_pages = result["total_pages"]
        doc.total_chunks = len(chunks)
        doc.document_metadata = result["metadata"]
        db.flush()
        db.add_all(DocumentChunk(document_id=doc.id, page_number=c["page_number"],
                                 chunk_index=c["chunk_index"], text=c["text"]) for c in chunks)
        db.commit()
    return {"filename": filename, "total_pages": result["total_pages"],
            "total_chunks": len(chunks), "metadata": result["metadata"]}


@router.post("/upload")
async def upload_document(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    filename = validate_filename(file.filename)
    return _index_pdf(await file.read(MAX_UPLOAD_BYTES + 1), filename, str(current_user["id"]))


class StartUpload(BaseModel):
    filename: str


@router.post("/uploads")
def start_upload(request: StartUpload, current_user: dict = Depends(get_current_user)):
    validate_filename(request.filename)
    return {"upload_id": str(uuid.uuid4()), "part_size": PART_BYTES}


@router.put("/uploads/{upload_id}/parts/{part_number}")
async def upload_part(upload_id: uuid.UUID, part_number: int, file: UploadFile = File(...),
                      current_user: dict = Depends(get_current_user)):
    if part_number < 0 or part_number >= 20:
        raise HTTPException(status_code=400, detail="Invalid part number")
    content = await file.read(PART_BYTES + 1)
    if not content or len(content) > PART_BYTES:
        raise HTTPException(status_code=413, detail="Upload part exceeds 1 MB")
    with SessionLocal() as db:
        part = db.query(UploadPart).filter_by(user_id=str(current_user["id"]),
                                               upload_id=str(upload_id), part_number=part_number).first()
        if part:
            part.content = content
        else:
            db.add(UploadPart(user_id=str(current_user["id"]), upload_id=str(upload_id),
                              part_number=part_number, content=content))
        db.commit()
    return {"part_number": part_number}


class FinishUpload(BaseModel):
    filename: str
    parts: int


@router.post("/uploads/{upload_id}/complete")
def complete_upload(upload_id: uuid.UUID, request: FinishUpload,
                    current_user: dict = Depends(get_current_user)):
    filename = validate_filename(request.filename)
    if request.parts < 1 or request.parts > 20:
        raise HTTPException(status_code=400, detail="Invalid part count")
    user_id = str(current_user["id"])
    with SessionLocal() as db:
        rows = db.query(UploadPart).filter_by(user_id=user_id, upload_id=str(upload_id)).order_by(
            UploadPart.part_number).all()
        if len(rows) != request.parts or [row.part_number for row in rows] != list(range(request.parts)):
            raise HTTPException(status_code=400, detail="Upload is incomplete")
        file_bytes = b"".join(row.content for row in rows)
    result = _index_pdf(file_bytes, filename, user_id)
    with SessionLocal() as db:
        db.query(UploadPart).filter_by(user_id=user_id, upload_id=str(upload_id)).delete()
        db.commit()
    return result


@router.get("/list")
def list_documents(current_user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        docs = db.query(Document).filter_by(user_id=str(current_user["id"])).order_by(Document.id.desc()).all()
        return [{"filename": d.filename, "user_id": d.user_id, "total_pages": d.total_pages,
                 "total_chunks": d.total_chunks, "metadata": d.document_metadata} for d in docs]


@router.delete("/delete/{filename}")
def delete_document(filename: str, current_user: dict = Depends(get_current_user)):
    validate_filename(filename)
    user_id = str(current_user["id"])
    with SessionLocal() as db:
        doc = _owned(db, user_id, filename)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        delete_document_vectors(user_id, filename)
        db.query(DocumentChunk).filter_by(document_id=doc.id).delete()
        db.delete(doc)
        db.commit()
    return {"message": "Deleted successfully"}


@router.get("/summarize/{filename}")
def summarize_doc(filename: str, language: str = Query(default="en"),
                  current_user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        if not _owned(db, current_user["id"], filename):
            raise HTTPException(status_code=404, detail="Document not found")
    result = summarize_document(filename, user_id=str(current_user["id"]), language=language)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result


class CompareRequest(BaseModel):
    filename1: str
    filename2: str
    language: str = "en"


@router.post("/compare")
def compare_docs(req: CompareRequest, current_user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        if not _owned(db, current_user["id"], req.filename1) or not _owned(db, current_user["id"], req.filename2):
            raise HTTPException(status_code=404, detail="One or both documents not found")
    result = compare_documents(req.filename1, req.filename2, user_id=str(current_user["id"]), language=req.language)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result


@router.get("/pdf/{filename}")
def serve_pdf(filename: str, current_user: dict = Depends(get_current_user)):
    validate_filename(filename)
    with SessionLocal() as db:
        doc = _owned(db, current_user["id"], filename)
        if not doc:
            raise HTTPException(status_code=404, detail="File not found")
        content = doc.content
    return Response(content=content, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})


@router.get("/pdf/{filename}/info")
def pdf_info(filename: str, current_user: dict = Depends(get_current_user)):
    validate_filename(filename)
    with SessionLocal() as db:
        doc = _owned(db, current_user["id"], filename)
        if not doc:
            raise HTTPException(status_code=404, detail="File not found")
        size = len(doc.content)
    return {"size": size, "part_size": PART_BYTES, "parts": (size + PART_BYTES - 1) // PART_BYTES}


@router.get("/pdf/{filename}/parts/{part_number}")
def pdf_part(filename: str, part_number: int, current_user: dict = Depends(get_current_user)):
    validate_filename(filename)
    if part_number < 0 or part_number >= 20:
        raise HTTPException(status_code=400, detail="Invalid part number")
    with SessionLocal() as db:
        doc = _owned(db, current_user["id"], filename)
        if not doc:
            raise HTTPException(status_code=404, detail="File not found")
        content = doc.content[part_number * PART_BYTES:(part_number + 1) * PART_BYTES]
    if not content:
        raise HTTPException(status_code=404, detail="Part not found")
    return Response(content=content, media_type="application/octet-stream")


class ExportRequest(BaseModel):
    messages: list


@router.post("/export-report")
def export_report(request: ExportRequest, current_user: dict = Depends(get_current_user)):
    pdf_bytes = generate_chat_report(request.messages)
    return Response(content=pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=spaceintel_report.pdf"})
