import shutil
import zipfile

import pytest

from furiganalyse.__main__ import convert_inputfile_if_not_epub
from furiganalyse.html_input import remove_external_resources

SECRET = b"SECRET-CONTENT"
PNG_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

needs_pandoc = pytest.mark.skipif(shutil.which("pandoc") is None, reason="requires pandoc")


def convert(tmp_path, head="", body=""):
    html_path = tmp_path / "input.html"
    html_path.write_text(
        f"<html><head><title>題名</title>{head}</head><body><p>漢字を読む</p>{body}</body></html>",
        encoding="utf-8",
    )
    epub_path = convert_inputfile_if_not_epub(str(html_path), ".html", str(tmp_path))
    with zipfile.ZipFile(epub_path) as zip_file:
        return {name: zip_file.read(name) for name in zip_file.namelist()}


@needs_pandoc
@pytest.mark.parametrize("head, body", [
    ("", "<img src='{path}'>"),
    ("", "<img src='file://{path}'>"),
    ("", "<table><tr><td><a href='#'><img src='{path}'></a></td></tr></table>"),
    ("", "<figure><img src='{path}'><figcaption>x</figcaption></figure>"),
    ("", "<picture><source srcset='{path}'><img src='{path}'></picture>"),
    ("", "<iframe src='{path}'></iframe>"),
    ("", "<video src='{path}' poster='{path}'></video>"),
    ("", "<svg><image href='{path}'/></svg>"),
    ("<meta name='cover-image' content='{path}'>", ""),
    ("<meta name='css' content='{path}'>", ""),
    ("<meta name='stylesheet' content='{path}'>", ""),
    ("<link rel='stylesheet' href='{path}'>", ""),
])
def test_html_input_cannot_embed_local_files(tmp_path, head, body):
    secret_path = tmp_path / "secret.png"
    secret_path.write_bytes(SECRET)

    files = convert(tmp_path, head.format(path=secret_path), body.format(path=secret_path))

    assert not [name for name, content in files.items() if SECRET in content]
    assert any("漢字を読む".encode() in content for content in files.values())


@needs_pandoc
def test_html_input_keeps_embedded_images(tmp_path):
    files = convert(tmp_path, body=f"<img src='data:image/png;base64,{PNG_BASE64}'>")
    assert any(name.endswith(".png") for name in files)


def test_remove_external_resources():
    text = {"t": "Str", "c": "description"}
    blocks = [
        {"t": "Para", "c": [{"t": "Image", "c": [["", [], []], [text], ["http://localhost/x.png", ""]]}]},
        {"t": "RawBlock", "c": ["html", "<img src='/etc/passwd'>"]},
    ]
    assert remove_external_resources(blocks) == [{"t": "Para", "c": [text]}]
