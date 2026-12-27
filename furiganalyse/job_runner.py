import asyncio
import logging
import multiprocessing
import os
import shutil
import signal
import tempfile
from typing import Callable

DEFAULT_JOB_TIMEOUT_IN_SECONDS = 15 * 60

# Processes are forked from a clean server process, in which the app is already imported so that they start fast
_context = multiprocessing.get_context("forkserver")
_context.set_forkserver_preload(["furiganalyse.app"])


class JobFailedError(RuntimeError):
    pass


class JobTimeoutError(JobFailedError):
    pass


def get_job_timeout() -> int:
    return int(os.environ.get("FURIGANALYSE_JOB_TIMEOUT_IN_SECONDS", DEFAULT_JOB_TIMEOUT_IN_SECONDS))


async def run_job(fn: Callable, args: tuple, temp_folder: str, timeout: float) -> None:
    """
    Run fn(*args) in its own process, and kill it along with any converter it started if it takes too long.

    :param temp_folder: folder for all the temporary files of the job, deleted once it is over
    """
    os.makedirs(temp_folder, exist_ok=True)
    process = _context.Process(target=_run_in_child, args=(fn, args, temp_folder), daemon=False)
    try:
        await asyncio.to_thread(process.start)
        await asyncio.to_thread(process.join, timeout)
        if process.is_alive():
            raise JobTimeoutError(f"Job killed after {timeout} seconds")
        if process.exitcode != 0:
            raise JobFailedError(f"Job failed with exit code {process.exitcode}")
    finally:
        _kill(process)
        await asyncio.to_thread(shutil.rmtree, temp_folder, ignore_errors=True)


def _run_in_child(fn: Callable, args: tuple, temp_folder: str) -> None:
    # Lead a new process group, which the converters started by this process will belong to
    os.setpgid(0, 0)
    # Used by this process, and by the converters through the environment variable
    os.environ["TMPDIR"] = temp_folder
    tempfile.tempdir = temp_folder
    logging.basicConfig(level=logging.INFO)
    fn(*args)


def _kill(process: multiprocessing.Process) -> None:
    if process.pid is None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        # Everything is over already, or the process did not have time to create its group
        pass
    if process.is_alive():
        process.kill()
    process.join()
