import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from furiganalyse import app as app_module
from furiganalyse.job_runner import JobFailedError, JobTimeoutError, run_job


def write_temp_file(output):
    with tempfile.NamedTemporaryFile(delete=False) as fd:
        Path(output).write_text(fd.name)


def fail():
    raise ValueError("oops")


def start_converter_and_hang(pid_file):
    converter = subprocess.Popen(["sleep", "60"])
    Path(pid_file).write_text(str(converter.pid))
    converter.wait()


def is_running(pid):
    try:
        # A killed process may stay as a zombie when nothing reaps it
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def run(fn, *args, temp_folder, timeout=30):
    asyncio.run(run_job(fn, args, str(temp_folder), timeout))


def test_temporary_files_are_removed(tmp_path):
    run(write_temp_file, str(tmp_path / "out"), temp_folder=tmp_path / "tmp")
    assert os.path.dirname((tmp_path / "out").read_text()) == str(tmp_path / "tmp")
    assert not (tmp_path / "tmp").exists()


def test_failure_is_reported(tmp_path):
    with pytest.raises(JobFailedError):
        run(fail, temp_folder=tmp_path / "tmp")


def test_timeout_kills_the_converter_too(tmp_path):
    pid_file = tmp_path / "pid"
    start = time.monotonic()
    with pytest.raises(JobTimeoutError):
        run(start_converter_and_hang, str(pid_file), temp_folder=tmp_path / "tmp", timeout=8)
    assert time.monotonic() - start < 30
    time.sleep(0.2)
    assert not is_running(int(pid_file.read_text()))
    assert not (tmp_path / "tmp").exists()


@pytest.fixture
def pending_jobs(monkeypatch, tmp_path):
    pending = {}
    monkeypatch.setattr(app_module, "pending_jobs", pending)
    monkeypatch.setattr(app_module, "OUTPUT_FOLDER", str(tmp_path))
    return pending


def submit(ip):
    return TestClient(app_module.app).post(
        "/submit",
        files={"file": ("book.epub", b"not an epub")},
        data={"furigana_mode": "add", "writing_mode": "horizontal-tb", "of": "epub", "redirect": "false"},
        headers={"X-Real-IP": ip},
    )


def test_limit_per_client(pending_jobs):
    pending_jobs.update({uuid4(): "1.1.1.1" for _ in range(app_module.MAX_PENDING_JOBS_PER_CLIENT)})
    assert submit("1.1.1.1").status_code == 429
    assert submit("2.2.2.2").status_code == 200


def test_global_limit(pending_jobs):
    pending_jobs.update({uuid4(): str(i) for i in range(app_module.MAX_PENDING_JOBS)})
    assert submit("1.1.1.1").status_code == 503


def test_failed_job_frees_its_slot(pending_jobs):
    response = submit("1.1.1.1")
    uid = response.json()["uid"]
    assert TestClient(app_module.app).get(f"/jobs/{uid}/status").json()["status"] == "error"
    assert not pending_jobs


def test_cleanup_keeps_pending_jobs(pending_jobs, tmp_path):
    pending, done = uuid4(), uuid4()
    pending_jobs[pending] = "1.1.1.1"
    for uid in (pending, done):
        (tmp_path / str(uid)).mkdir()
    app_module.cleanup_output_folder(force=True)
    assert (tmp_path / str(pending)).exists()
    assert not (tmp_path / str(done)).exists()
