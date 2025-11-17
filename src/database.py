"""Database configuration and initialization"""
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import final

from sqlalchemy import Column, DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import (DeclarativeBase, Mapped, Session, mapped_column,
                            relationship, sessionmaker)

from .models import TaskStatus

# SQLite database configuration (can be easily replaced with PostgreSQL)
DATABASE_URL = "sqlite:///./streamvault.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

class Base(DeclarativeBase):
    ...


@final
class User(Base):
    """User table - Simple authentication system"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=datetime.now)

    tasks = relationship("DownloadTask", back_populates="user")


@final
class DownloadTask(Base):
    """Download task table - Persists all download records"""
    __tablename__ = "download_tasks"

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Basic task information
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[TaskStatus] = mapped_column(SQLEnum(TaskStatus), default=TaskStatus.PENDING, nullable=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0)

    # Video information
    title: Mapped[str] = mapped_column(String(255), nullable=True)
    duration: Mapped[int] = mapped_column(Integer, nullable=True)
    uploader: Mapped[str] = mapped_column(String(100), nullable=True)
    view_count: Mapped[int] = mapped_column(Integer, nullable=True)
    upload_date: Mapped[str] = mapped_column(String(20), nullable=True)

    # File information
    file_path: Mapped[str] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    # Error handling
    error: Mapped[str] = mapped_column(String(1000), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    # Relationships
    user = relationship("User", back_populates="tasks")


def init_db():
    """Initialize database: Create all tables"""
    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Dependency injection: Get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@contextmanager
def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def create_default_user(db: Session, username: str = "admin", password: str = "admin123"):
    """Create default user (for development)"""
    from .services.auth import get_password_hash

    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user:
        return existing_user

    new_user = User(
        username=username,
        hashed_password=get_password_hash(password),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user
