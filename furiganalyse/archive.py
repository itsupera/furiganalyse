import os
import zipfile

# An EPUB is a zip archive, so a tiny upload can expand to an enormous size ("zip bomb").
# Default limits on the total size once unzipped, can be raised for big local files.
# Text has a lower limit because it is much slower to process than images (about 1 second per MB).
DEFAULT_MAX_UNZIPPED_SIZE_IN_MB = 500
DEFAULT_MAX_TEXT_SIZE_IN_MB = 50
MAX_FILES = 10_000

# Text files are parsed in memory, which takes about 40 times their size.
# Real chapters are usually well below 1MB.
MAX_TEXT_FILE_SIZE_IN_MB = 10
TEXT_EXTS = {".html", ".xhtml", ".htm", ".xml", ".css", ".opf", ".ncx"}

# The only ones allowed in an EPUB. Python does not bound memory usage when decompressing the others.
ALLOWED_COMPRESSION_METHODS = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}


class UnsafeArchiveError(ValueError):
    """The archive exceeds our limits, so we refuse to extract it."""


def safe_extract(archive_path: str, output_folder: str) -> None:
    """
    Extract an untrusted EPUB archive, after checking that its content is within limits.

    The checks rely on the sizes declared in the archive: this is safe because zipfile
    never extracts more than the declared size of a file.
    """
    with zipfile.ZipFile(archive_path, "r") as archive:
        check_archive(archive)
        archive.extractall(output_folder)


def check_archive(archive: zipfile.ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_FILES:
        raise UnsafeArchiveError(f"Too many files in the archive: {len(infos)} (maximum is {MAX_FILES})")

    max_size_in_mb = int(
        os.environ.get("FURIGANALYSE_MAX_UNZIPPED_SIZE_IN_MB", DEFAULT_MAX_UNZIPPED_SIZE_IN_MB)
    )
    if sum(info.file_size for info in infos) > max_size_in_mb * 1_000_000:
        raise UnsafeArchiveError(f"The archive is too large once unzipped (maximum is {max_size_in_mb}MB)")

    max_text_size_in_mb = int(os.environ.get("FURIGANALYSE_MAX_TEXT_SIZE_IN_MB", DEFAULT_MAX_TEXT_SIZE_IN_MB))
    if sum(info.file_size for info in infos if is_text(info)) > max_text_size_in_mb * 1_000_000:
        raise UnsafeArchiveError(f"The archive contains too much text (maximum is {max_text_size_in_mb}MB)")

    for info in infos:
        if info.compress_type not in ALLOWED_COMPRESSION_METHODS:
            raise UnsafeArchiveError(f"Unsupported compression method for {info.filename!r}")

        if is_text(info) and info.file_size > MAX_TEXT_FILE_SIZE_IN_MB * 1_000_000:
            raise UnsafeArchiveError(
                f"{info.filename!r} is too large (maximum is {MAX_TEXT_FILE_SIZE_IN_MB}MB per text file)"
            )


def is_text(info: zipfile.ZipInfo) -> bool:
    return os.path.splitext(info.filename)[1].lower() in TEXT_EXTS
