import asyncio
import base64
import logging
import os
import random
import shutil
import string
import traceback
from pathlib import Path
from typing import Dict, Optional
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, Depends, File, Form, FastAPI, HTTPException, Request, status, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.cors import CORSMiddleware

from furiganalyse.__main__ import main, SUPPORTED_INPUT_EXTS
from furiganalyse.job_runner import get_job_timeout, run_job
from furiganalyse.known_words import list_available_word_lists
from furiganalyse.params import (
    Backend,
    FuriganaMode,
    OutputFormat,
    SudachiDictType,
    SudachiSplitMode,
    WritingMode,
)


class Job(BaseModel):
    uid: UUID = Field(default_factory=uuid4)
    status: str = "in_progress"
    result: str = None


jobs: Dict[UUID, Job] = {}

# Jobs waiting or running, with the client who submitted each of them
pending_jobs: Dict[UUID, str] = {}
MAX_PENDING_JOBS = int(os.environ.get("FURIGANALYSE_MAX_PENDING_JOBS", 20))
MAX_PENDING_JOBS_PER_CLIENT = int(os.environ.get("FURIGANALYSE_MAX_PENDING_JOBS_PER_CLIENT", 2))

# Conversions are CPU-bound
running_jobs_semaphore = asyncio.Semaphore(os.cpu_count() or 1)


templates = Jinja2Templates(directory="./furiganalyse/templates")

# Get the root path from environment variable, default to empty for local development
root_path = os.getenv("ROOT_PATH", "")
app = FastAPI(root_path=root_path)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[""],
    allow_credentials=True,
    allow_methods=[""],
    allow_headers=["*"],
)
app.mount("/assets", StaticFiles(directory="assets"), name="assets")

OUTPUT_FOLDER = '/tmp/furiganalysed/'
Path(OUTPUT_FOLDER).mkdir(exist_ok=True)

# Maximum size for custom word list uploads (1MB)
MAX_WORD_LIST_SIZE = 1 * 1024 * 1024


def validate_word_list_file(contents: bytes) -> tuple[bool, str]:
    """
    Validate a custom word list file.

    Returns:
        A tuple of (is_valid, error_message).
        If valid, error_message is empty.
    """
    if len(contents) > MAX_WORD_LIST_SIZE:
        return False, f"Word list file too large. Maximum size is {MAX_WORD_LIST_SIZE // 1024}KB."

    try:
        contents.decode("utf-8")
    except UnicodeDecodeError:
        return False, "Word list file must be UTF-8 encoded text."

    return True, ""


@app.get("/", response_class=HTMLResponse)
def get_root(request: Request):
    return templates.TemplateResponse(
        request,
        "upload.html",
        {
            "supported_input_exts": SUPPORTED_INPUT_EXTS,
            "known_words_lists": list_available_word_lists(),
        },
    )


def get_client(request: Request) -> str:
    # X-Real-IP is set by our reverse proxy, which must be the only way to reach this app from the outside
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def check_pending_jobs(client: str = Depends(get_client)) -> str:
    """
    Refuse new jobs when too many are already waiting or running, so that nobody can clog the queue.
    """
    if list(pending_jobs.values()).count(client) >= MAX_PENDING_JOBS_PER_CLIENT:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"You already have {MAX_PENDING_JOBS_PER_CLIENT} conversions in progress, "
            "please try again once one of them is done.",
        )
    if len(pending_jobs) >= MAX_PENDING_JOBS:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Too many conversions are in progress, please try again later.",
        )
    return client


@app.post("/submit")
async def task_handler(
    background_tasks: BackgroundTasks,
    file: UploadFile,
    furigana_mode: str = Form(),
    writing_mode: str = Form(),
    of: str = Form(),
    known_words_list: str = Form(default=""),
    custom_word_list: UploadFile = File(default=None),
    custom_word_list_limit: int = Form(default=0),
    backend: Optional[Backend] = Form(default=None),
    sudachi_dict_type: Optional[SudachiDictType] = Form(default=None),
    sudachi_split_mode: Optional[SudachiSplitMode] = Form(default=None),
    redirect: bool = Form(default=True),
    client: str = Depends(check_pending_jobs),
):
    new_task = Job()
    jobs[new_task.uid] = new_task

    # Free up some space if necessary
    cleanup_output_folder()

    # Write uploaded file to a temporary file
    task_folder = os.path.join(OUTPUT_FOLDER, str(new_task.uid))
    Path(task_folder).mkdir(exist_ok=True)
    # Sanitize filename to prevent path traversal attacks
    safe_filename = os.path.basename(file.filename)
    if not safe_filename:
        safe_filename = "uploaded_file"
    tmpfile = os.path.join(task_folder, safe_filename)
    contents = file.file.read()
    with open(tmpfile, 'wb') as f:
        f.write(contents)

    # Handle custom word list upload
    custom_word_list_path = None
    if known_words_list == "__custom__":
        # Clear the special marker value
        known_words_list = ""
        if custom_word_list and custom_word_list.filename:
            word_list_contents = custom_word_list.file.read()
            is_valid, error_message = validate_word_list_file(word_list_contents)
            if not is_valid:
                # Clean up task folder on validation error
                shutil.rmtree(task_folder)
                del jobs[new_task.uid]
                if redirect:
                    return JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={"error": error_message},
                    )
                else:
                    return {"error": error_message}

            custom_word_list_path = os.path.join(task_folder, "custom_word_list.txt")
            with open(custom_word_list_path, 'wb') as f:
                f.write(word_list_contents)

    pending_jobs[new_task.uid] = client
    background_tasks.add_task(
        start_furiganalyse_task,
        new_task.uid,
        task_folder,
        safe_filename,
        of,
        furigana_mode,
        writing_mode,
        known_words_list,
        custom_word_list_path,
        custom_word_list_limit,
        backend.value if backend is not None else None,
        sudachi_dict_type.value if sudachi_dict_type is not None else None,
        sudachi_split_mode.value if sudachi_split_mode is not None else None,
    )

    if redirect:
        return RedirectResponse(f"/jobs/{new_task.uid}", status_code=status.HTTP_302_FOUND)
    else:
        return {"uid": new_task.uid}


@app.get("/jobs/{uid}", response_class=HTMLResponse)
def get_download(request: Request, uid: UUID):
    return templates.TemplateResponse(request, "download.html", {"uid": uid})


def furiganalyse_task(
    task_folder: Path,
    filename: str,
    output_format: str,
    furigana_mode: str,
    writing_mode: str,
    known_words_list: str = "",
    custom_word_list_path: str = None,
    custom_word_list_limit: int = 0,
    backend: Optional[str] = None,
    sudachi_dict_type: Optional[str] = None,
    sudachi_split_mode: Optional[str] = None,
) -> str:
    input_filepath = os.path.join(task_folder, filename)
    output_filename = generate_output_filename(filename, output_format)
    output_filepath = os.path.join(task_folder, output_filename)
    path_hash = encode_filepath(output_filepath)

    try:
        main(
            input_filepath,
            output_filepath,
            furigana_mode=FuriganaMode(furigana_mode),
            output_format=OutputFormat(output_format),
            writing_mode=WritingMode(writing_mode),
            known_words_list=known_words_list if known_words_list else None,
            custom_word_list_path=custom_word_list_path,
            custom_word_list_limit=custom_word_list_limit if custom_word_list_limit > 0 else None,
            backend=Backend(backend) if backend else None,
            sudachi_dict_type=SudachiDictType(sudachi_dict_type) if sudachi_dict_type else None,
            sudachi_split_mode=SudachiSplitMode(sudachi_split_mode) if sudachi_split_mode else None,
        )
    except Exception:
        logging.error("Error while processing %s: %s", input_filepath, traceback.format_exc())
        raise

    return path_hash


@app.get("/jobs/{uid}/status")
async def status_handler(uid: UUID):
    job = jobs.get(uid)
    if not job:
        return Response("Uid not found!", status_code=404)
    return jobs[uid]


@app.get('/jobs/{uid}/file')
def get_file(uid: UUID):
    job = jobs.get(uid)
    if not job:
        return Response("Uid not found!", status_code=404)

    if job.status != "complete":
        return Response("Job not completed yet!", status_code=400)

    if not job.result:
        return Response("Something went wrong!", status_code=500)

    path_hash = job.result
    file_path = decode_filepath(path_hash)
    filename = os.path.basename(file_path)
    return FileResponse(path=file_path, filename=filename)


OUTPUT_FORMAT_TO_EXTENSION = {
    OutputFormat.epub: ".epub",
    OutputFormat.mobi: ".mobi",
    OutputFormat.azw3: ".azw3",
    OutputFormat.many_txt: ".zip",
    OutputFormat.single_txt: ".txt",
    OutputFormat.apkg: ".apkg",
    OutputFormat.html: ".html",
}


def generate_output_filename(input_filename: str, output_format: OutputFormat) -> str:
    filename_without_ext = os.path.splitext(input_filename)[0]
    extension = OUTPUT_FORMAT_TO_EXTENSION[output_format]
    output_filename = "furiganalysed_" + filename_without_ext + extension
    return output_filename

def generate_random_key(length):
    return ''.join(random.choice(string.ascii_lowercase + string.digits) for _ in range(length))


def encode_filepath(filepath):
    return str(base64.urlsafe_b64encode(filepath.encode("utf-8")), "utf-8")


def decode_filepath(hashed_path):
    return str(base64.urlsafe_b64decode(hashed_path.encode("utf-8")), "utf-8")


def cleanup_output_folder(force: bool = False):
    """
    Keep the total size of output folder below a threshold, thrashing from the older files when needed.
    """
    size_threshold = int(os.environ.get("FURIGANALYSE_CLEANUP_THRESHOLD_IN_MB", 100)) * 1_000_000

    output_folder = Path(OUTPUT_FOLDER)
    paths = sorted(output_folder.iterdir(), key=os.path.getctime)

    path_and_sizes = []
    total_size = 0
    for path in paths:
        size = sum(f.stat().st_size for f in path.glob('**/*') if f.is_file())
        path_and_sizes.append((path, size))
        total_size += size

    if total_size < size_threshold and not force:
        return

    for path, size in path_and_sizes:
        uid = UUID(os.path.basename(path))
        if uid in pending_jobs:
            continue

        logging.info(f"Removing {path} to free up space")
        if uid in jobs:
            logging.info(f"Deleting associated job {uid}")
            del jobs[uid]

        shutil.rmtree(path)
        total_size -= size
        if total_size < size_threshold and not force:
            break


async def start_furiganalyse_task(uid: UUID, task_folder: str, filename: str, output_format: str, *args) -> None:
    job = jobs[uid]
    try:
        async with running_jobs_semaphore:
            await run_job(
                furiganalyse_task,
                (task_folder, filename, output_format, *args),
                temp_folder=os.path.join(task_folder, "tmp"),
                timeout=get_job_timeout(),
            )
        output_filename = generate_output_filename(filename, output_format)
        job.result = encode_filepath(os.path.join(task_folder, output_filename))
        job.status = "complete"
    except Exception as e:
        logging.error("Error occured for job %s: %s", uid, e)
        job.status = "error"
    finally:
        pending_jobs.pop(uid, None)
