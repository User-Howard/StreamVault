import asyncio
from datetime import datetime
from enum import Enum
from multiprocessing import get_logger
from pathlib import Path
from typing import override

from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.util.typing import Literal

from ..database import DownloadTask, get_session
from ..models import TaskStatus


class SyncEventType(Enum):
    """Types of synchronization events"""
    CREATE = "create"
    UPDATE_PROGRESS = "update_progress"
    UPDATE_STATUS = "update_status"
    UPDATE_ERROR = "update_error"
    UPDATE_FILE = "update_file"

class SyncEventBase(BaseModel):
    task_id: str

    def execute(self, session: Session) -> None:
        raise NotImplementedError


class CreateEvent(SyncEventBase):
    event_type: Literal[SyncEventType.CREATE] = SyncEventType.CREATE
    url: str
    user_id: int
    title: str | None = None

    @override
    def execute(self, session: Session) -> None:
        task = DownloadTask(
            id=self.task_id,
            url=self.url,
            user_id=self.user_id,
            title=self.title,
            status=TaskStatus.PENDING,
            progress=0.0,
        )
        session.add(task)


class UpdateProgressEvent(SyncEventBase):
    event_type: Literal[SyncEventType.UPDATE_PROGRESS] = SyncEventType.UPDATE_PROGRESS
    task_id: str
    progress: float

    @override
    def execute(self, session: Session) -> None:
        task = session.query(DownloadTask).filter(DownloadTask.id==self.task_id).first()
        if task:
            task.progress = self.progress


class UpdateStatusEvent(SyncEventBase):
    event_type: Literal[SyncEventType.UPDATE_STATUS] = SyncEventType.UPDATE_STATUS
    status: TaskStatus

    @override
    def execute(self, session: Session) -> None:
        task = session.query(DownloadTask).filter(
            DownloadTask.id == self.task_id
        ).first()

        if not task:
            return

        task.status = self.status
        if self.status == TaskStatus.DOWNLOADING:
            task.started_at = datetime.now()
        elif self.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
            task.completed_at = datetime.now()


class UpdateErrorEvent(SyncEventBase):
    event_type: Literal[SyncEventType.UPDATE_ERROR] = SyncEventType.UPDATE_ERROR
    error: str
    increment_retry: bool = True

    @override
    def execute(self, session: Session) -> None:
        task = session.query(DownloadTask).filter(
            DownloadTask.id == self.task_id
        ).first()

        if not task:
            return

        task.error = self.error
        if self.increment_retry:
            task.retry_count += 1


class UpdateFileEvent(SyncEventBase):
    event_type: Literal[SyncEventType.UPDATE_FILE] = SyncEventType.UPDATE_FILE
    file_path: Path
    calculate_size: bool = True

    @override
    def execute(self, session: Session) -> None:
        task = session.query(DownloadTask).filter(
            DownloadTask.id == self.task_id
        ).first()

        if task:
            task.file_path = str(self.file_path)

            if self.calculate_size:
                try:
                    task.file_size = Path(self.file_path).stat().st_size
                except Exception as e:
                    get_logger().warning(f"Failed to get file size: {e}")
                    ...


SyncEvent = CreateEvent | UpdateProgressEvent | UpdateStatusEvent | UpdateErrorEvent | UpdateFileEvent


sync_queue: asyncio.Queue[SyncEvent] = asyncio.Queue()

async def db_sync():
    """
    Background task that processes sync events from the queue.
    Runs continuously until cancelled.
    """
    logger = get_logger()
    logger.info("Database sync service started")

    try:
        while True:
            event = await sync_queue.get()
            with get_session() as session:
                try:
                    event.execute(session)
                    session.commit()
                except Exception as e:
                    session.rollback()
                    logger.error(f"Failed to process sync event {event}: {e}")

    except asyncio.CancelledError:
        logger.info("Database sync service shutting down...")

        remaining_count = sync_queue.qsize()
        logger.info(f"Processing {remaining_count} remaining queued events...")
        remaining_events: list[SyncEvent] = []
        while not sync_queue.empty():
            try:
                remaining_events.append(sync_queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        with get_session() as session:
            for event in remaining_events:
                try:
                    event.execute(session)
                    session.commit()
                except Exception as e:
                    session.rollback()
                    logger.error(f"Failed to execute remaining event: {e}")
            logger.info(f"Processed {len(remaining_events)} remaining events")

        logger.info("Database sync service stopped")
        raise
