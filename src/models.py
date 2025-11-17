from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

DOWNLOADS_DIR = Path("downloads")
TEMP_DIR = Path("tmp/downloads")


class TaskStatus(str, Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VideoInfo(BaseModel):
    title: str
    duration: Optional[int] = None
    uploader: Optional[str] = None
    platform: Optional[str] = None
    view_count: Optional[int] = None
    upload_date: Optional[str] = None

