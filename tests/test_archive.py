import struct
import zipfile

import pytest

from furiganalyse import archive
from furiganalyse.__main__ import main
from furiganalyse.archive import UnsafeArchiveError, safe_extract
from furiganalyse.params import OutputFormat


def write_zip(path, files, compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", compression) as zip_out:
        for name, content in files.items():
            zip_out.writestr(name, content)
    return str(path)


def assert_rejected(path, tmp_path, message):
    output = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError, match=message):
        safe_extract(path, str(output))
    assert not output.exists()


def test_normal_archive_is_extracted(tmp_path):
    path = write_zip(tmp_path / "a.epub", {"mimetype": "application/epub+zip", "text/a.xhtml": "<html/>"})
    safe_extract(path, str(tmp_path / "out"))
    assert (tmp_path / "out/text/a.xhtml").read_text() == "<html/>"


def test_total_size_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("FURIGANALYSE_MAX_UNZIPPED_SIZE_IN_MB", "1")
    path = write_zip(tmp_path / "a.epub", {f"{i}.jpg": bytes(600_000) for i in range(2)})
    assert_rejected(path, tmp_path, "too large once unzipped")


def test_total_text_size_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("FURIGANALYSE_MAX_TEXT_SIZE_IN_MB", "1")
    path = write_zip(tmp_path / "a.epub", {f"{i}.xhtml": bytes(600_000) for i in range(2)})
    assert_rejected(path, tmp_path, "too much text")


@pytest.mark.parametrize("name", ["a.xhtml", "a.HTML", "style.css"])
def test_text_file_size_limit(tmp_path, name):
    path = write_zip(tmp_path / "a.epub", {name: bytes(10_000_001)})
    assert_rejected(path, tmp_path, "per text file")


def test_large_image_is_allowed(tmp_path):
    path = write_zip(tmp_path / "a.epub", {"a.jpg": bytes(10_000_001)})
    safe_extract(path, str(tmp_path / "out"))


def test_file_count_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_FILES", 2)
    path = write_zip(tmp_path / "a.epub", {f"{i}.txt": "" for i in range(3)})
    assert_rejected(path, tmp_path, "Too many files")


@pytest.mark.parametrize("compression", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_unusual_compression_is_rejected(tmp_path, compression):
    path = write_zip(tmp_path / "a.epub", {"a.xhtml": "<html/>"}, compression)
    assert_rejected(path, tmp_path, "Unsupported compression")


def test_lying_about_the_size_does_not_bypass_the_limits(tmp_path):
    path = tmp_path / "a.epub"
    write_zip(path, {"a.xhtml": bytes(20_000_000)})
    data = path.read_bytes()
    real_size = struct.pack("<L", 20_000_000)
    assert data.count(real_size) == 2  # local header and central directory
    path.write_bytes(data.replace(real_size, struct.pack("<L", 1000)))

    with pytest.raises(zipfile.BadZipFile):
        safe_extract(str(path), str(tmp_path / "out"))
    assert (tmp_path / "out/a.xhtml").stat().st_size <= 1000


def test_main_rejects_zip_bomb(tmp_path):
    path = write_zip(tmp_path / "a.epub", {"a.xhtml": bytes(50_000_000)})
    with pytest.raises(UnsafeArchiveError):
        main(path, str(tmp_path / "out.epub"))
    assert not (tmp_path / "out.epub").exists()


def test_main_reports_silent_calibre_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("furiganalyse.__main__.capybre.convert", lambda *args, **kwargs: None)
    path = write_zip(tmp_path / "a.epub", {"mimetype": "application/epub+zip"})
    with pytest.raises(RuntimeError, match="no output file"):
        main(path, str(tmp_path / "out.mobi"), output_format=OutputFormat.mobi)
