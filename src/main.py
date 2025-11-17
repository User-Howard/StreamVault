import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI
from fastapi.exceptions import HTTPException
from pydantic import BaseModel, HttpUrl
from sqlalchemy import select

from .core import VideoDownloader
from .database import DownloadTask, create_default_user, get_session, init_db
from .models import DOWNLOADS_DIR, TEMP_DIR, TaskStatus, VideoInfo
from .services.sync import (CreateEvent, UpdateErrorEvent, UpdateFileEvent,
                            UpdateStatusEvent, db_sync, sync_queue)
from .utils import get_logger, get_video_info


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with get_session() as session:
        _ = create_default_user(session, username="admin", password="admin123")
    get_logger().info("Database initialized，default user: admin/admin123")

    db_sync_task = asyncio.create_task(db_sync())

    yield

    db_sync_task.cancel()
    try:
        await db_sync_task
    except asyncio.CancelledError:
        ...


app = FastAPI(lifespan=lifespan)

@app.get("/")
def root():
    print("Hello from youtube-downloader!")


class DownloadRequest(BaseModel):
    url: HttpUrl

class TaskControlRequest(BaseModel):
    task_id: str

class TaskResponse(BaseModel):
    task_id: str
    title: str
    status: TaskStatus
    progress: float | None = None
    download_url: str | None = None
    error_message: str | None = None


download_executor = ThreadPoolExecutor(max_workers=5)

downloader_db: dict[str, VideoDownloader] = {}

@app.post("/download")
async def start_download(
    request: DownloadRequest, background_tasks: BackgroundTasks
) -> TaskResponse:
    task_id = str(uuid4())[:6]
    video_info = get_video_info(request.url) or VideoInfo(title="Unknown")
    await sync_queue.put(
        CreateEvent(
            task_id=task_id,
            url=str(request.url),
            user_id=12,
            title=video_info.title,
        ))
    background_tasks.add_task(download_video_task, task_id, str(request.url))
    return TaskResponse(task_id=task_id, title=video_info.title, status=TaskStatus.PENDING)

@app.get("/tasks")
async def list_tasks() -> dict[str, Any]:
    with get_session() as session:
        tasks = session.scalars(select(DownloadTask)).all()

    all_tasks: dict[str, Any] = {}
    for task in tasks:
        all_tasks[task.id] = {
            "title": task.title or "Unknown",
            "status": task.status.value,
            "progress": task.progress,
        }

    return {
        "tasks": all_tasks,
    }

@app.delete("/task/{task_id}")
async def cancel_task(
    task_id: str,
):
    if task_id not in downloader_db:
        raise HTTPException(status_code=404, detail="Task not found")
    cancel_download(downloader_db[task_id])


@app.get("/task/{task_id}")
async def check_task(
    task_id: str
):
    with get_session() as session:
        stmt = select(DownloadTask).where(DownloadTask.id == task_id)
        task = session.scalar(stmt)

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    return TaskResponse(
        task_id=task.id,
        title=task.title or "Unknown",
        status=task.status,
        progress=task.progress,
        download_url=task.file_path,
        error_message=task.error,
    )


async def _emit_error(task_id: str, error: str):
    await sync_queue.put(
        UpdateErrorEvent(
            task_id=task_id,
            error=error,
        )
    )

async def _emit_status(task_id: str, status: TaskStatus):
    await sync_queue.put(
        UpdateStatusEvent(
            task_id=task_id,
            status=status,
        )
    )

async def _emit_file(task_id: str, file_path: Path):
    await sync_queue.put(
        UpdateFileEvent(
            task_id=task_id,
            file_path=file_path,
        )
    )

async def download_video_task(task_id: str, url: str):
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        loop = asyncio.get_running_loop()
        downloader = VideoDownloader(task_id, url, loop)
        downloader_db[task_id] = downloader

        await sync_queue.put(
            UpdateStatusEvent(
                task_id=task_id,
                status=TaskStatus.DOWNLOADING
            ))
        temp_download_path = TEMP_DIR / f"{task_id}.mp4"
        await sync_queue.put(
            UpdateFileEvent(
                task_id=task_id,
                file_path=temp_download_path
            ))

        loop = asyncio.get_event_loop()
        success = await loop.run_in_executor(
            download_executor, downloader.download, task_id
        )
        if success:
            with get_session() as session:
                stmt = select(DownloadTask).where(DownloadTask.id == task_id)
                db_task = session.scalar(stmt)

            title = (db_task.title if db_task and db_task.title else None) or "Unknown"

            temp_file = TEMP_DIR / f"{task_id}.mp4"

            safe_title = "".join(c for c in title if c.isalnum() or c in " ._-").strip()
            if not safe_title:
                safe_title = f"video_{task_id}"

            # Destination file in downloads directory
            final_file = DOWNLOADS_DIR / f"{safe_title}.mp4"

            # Move file from temp to final location
            if temp_file.exists():
                temp_file.rename(final_file)

                await _emit_file(task_id, final_file)
                await _emit_status(task_id, TaskStatus.COMPLETED)
                get_logger().info(f"Moved file from {temp_file} to {final_file}")
            else:
                await _emit_status(task_id, TaskStatus.FAILED)
                await _emit_error(task_id, f"Downloaded file not found at {temp_file}")

        else:
            await _emit_status(task_id, TaskStatus.FAILED)
            await _emit_error(task_id, "Download process returned failure")

    except Exception as e:
        await _emit_status(task_id, TaskStatus.FAILED)
        await _emit_error(task_id, str(e))
        print(f"Download task {task_id} failed with error: {e}")

def cancel_download(downloader: VideoDownloader):
    downloader.cancel()
