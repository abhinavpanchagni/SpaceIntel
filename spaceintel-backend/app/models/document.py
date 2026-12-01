from sqlalchemy import Column, Integer, String, LargeBinary, JSON, Text, ForeignKey, UniqueConstraint
from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    filename = Column(String(200), nullable=False)
    content = Column(LargeBinary, nullable=False)
    total_pages = Column(Integer, nullable=False)
    total_chunks = Column(Integer, nullable=False)
    document_metadata = Column(JSON, nullable=False, default=dict)
    __table_args__ = (UniqueConstraint("user_id", "filename"),)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)


class UploadPart(Base):
    __tablename__ = "upload_parts"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    upload_id = Column(String(36), nullable=False, index=True)
    part_number = Column(Integer, nullable=False)
    content = Column(LargeBinary, nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "upload_id", "part_number"),)
