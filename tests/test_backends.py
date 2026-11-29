import asyncio
import importlib.util
import io
import zipfile
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pytest
import typer
from fastapi import BackgroundTasks, UploadFile
from typer.testing import CliRunner

from furigana.backends import SudachiBackend
from furiganalyse.__main__ import main
from furiganalyse.app import furiganalyse_task, jobs, task_handler
from furiganalyse.params import (
    Backend,
    FuriganaMode,
    OutputFormat,
    SudachiDictType,
    SudachiSplitMode,
    WritingMode,
    build_backend,
    get_default_backend,
    get_default_sudachi_dict_type,
    get_default_sudachi_split_mode,
)
from furiganalyse.parsing import create_parsed_furigana_html, process_tree

HAS_SUDACHI = (
    importlib.util.find_spec("sudachipy") is not None
    and importlib.util.find_spec("sudachidict_core") is not None
)

requires_sudachi = pytest.mark.skipif(
    not HAS_SUDACHI,
    reason="sudachipy and sudachidict_core are not installed",
)

XHTML_TEMPLATE = """<?xml version='1.0' encoding='utf-8'?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ja" class="hltr">
{}
</html>"""


class TestBackendParams:
    def test_default_backend_is_mecab(self, monkeypatch):
        monkeypatch.delenv("FURIGANALYSE_BACKEND", raising=False)
        assert get_default_backend() == Backend.mecab

    def test_default_backend_from_env(self, monkeypatch):
        monkeypatch.setenv("FURIGANALYSE_BACKEND", "SUDACHI")
        assert get_default_backend() == Backend.sudachi

    def test_invalid_backend_env_raises(self, monkeypatch):
        monkeypatch.setenv("FURIGANALYSE_BACKEND", "invalid")
        with pytest.raises(ValueError):
            get_default_backend()

    def test_default_sudachi_options(self, monkeypatch):
        monkeypatch.delenv("FURIGANALYSE_SUDACHI_DICT_TYPE", raising=False)
        monkeypatch.delenv("FURIGANALYSE_SUDACHI_SPLIT_MODE", raising=False)
        assert get_default_sudachi_dict_type() == SudachiDictType.core
        assert get_default_sudachi_split_mode() == SudachiSplitMode.C

    def test_sudachi_options_from_env(self, monkeypatch):
        monkeypatch.setenv("FURIGANALYSE_SUDACHI_DICT_TYPE", "SMALL")
        monkeypatch.setenv("FURIGANALYSE_SUDACHI_SPLIT_MODE", "a")
        assert get_default_sudachi_dict_type() == SudachiDictType.small
        assert get_default_sudachi_split_mode() == SudachiSplitMode.A

    def test_build_backend_mecab(self):
        assert build_backend(Backend.mecab) == "mecab"

    def test_build_backend_sudachi_default(self):
        assert (
            build_backend(
                Backend.sudachi,
                sudachi_dict_type=SudachiDictType.core,
                sudachi_split_mode=SudachiSplitMode.C,
            )
            == "sudachi"
        )

    def test_build_backend_sudachi_custom_is_cached(self):
        build_backend.cache_clear()
        b1 = build_backend(
            Backend.sudachi,
            sudachi_dict_type=SudachiDictType.core,
            sudachi_split_mode=SudachiSplitMode.A,
        )
        b2 = build_backend(
            Backend.sudachi,
            sudachi_dict_type=SudachiDictType.core,
            sudachi_split_mode=SudachiSplitMode.A,
        )
        assert isinstance(b1, SudachiBackend)
        assert b1.dict_type == "core"
        assert b1.split_mode == "A"
        assert b1 is b2


class TestParsingBackendErrors:
    def test_unknown_backend_raises_value_error(self):
        with pytest.raises(ValueError, match="Unknown backend"):
            create_parsed_furigana_html("私は学生です", backend="unknown")

    def test_import_error_propagates(self):
        with patch(
            "furiganalyse.parsing.create_furigana_html",
            side_effect=ImportError("sudachipy is required"),
        ):
            with pytest.raises(ImportError, match="sudachipy"):
                create_parsed_furigana_html("私は学生です", backend="sudachi")


@requires_sudachi
class TestSudachiParsing:
    @pytest.mark.parametrize(
        ("xml_str", "mode", "expected_xml_str"),
        [
            (
                "<body>私は学生です</body>",
                "add",
                "<body><ruby>私<rt>わたくし</rt></ruby>は<ruby>学生<rt>がくせい</rt></ruby>です</body>",
            ),
            (
                "<body>大人<ruby><rb>達</rb><rt>あああ</rt></ruby>の間に</body>",
                "replace",
                "<body><ruby>大人<rt>おとな</rt></ruby><ruby>達<rt>たち</rt></ruby>の<ruby>間<rt>あいだ</rt></ruby>に</body>",
            ),
            (
                "<body>&gt;ファスト&amp;スロー&lt;：&apos;あなた&apos;の意思&quot;は&quot;</body>",
                "add",
                "<body>&gt;ファスト&amp;スロー&lt;：&apos;あなた&apos;の<ruby>意思<rt>いし</rt></ruby>&quot;は&quot;</body>",
            ),
            (
                "<body>はじめに、<ruby>第一<rt>ファースト</rt></ruby>歩。</body>",
                "remove",
                "<body>はじめに、第一歩。</body>",
            ),
        ],
    )
    def test_process_tree_with_sudachi(self, xml_str, mode, expected_xml_str):
        tree = ET.fromstring(XHTML_TEMPLATE.format(xml_str))
        process_tree(tree, mode, backend="sudachi")
        expected_tree = ET.fromstring(XHTML_TEMPLATE.format(expected_xml_str))
        assert ET.tostring(tree, encoding="unicode") == ET.tostring(
            expected_tree, encoding="unicode"
        )

    def test_process_tree_sudachi_exclude_words(self):
        tree = ET.fromstring(XHTML_TEMPLATE.format("<body>私は学生です</body>"))
        process_tree(tree, "add", exclude_words={"私"}, backend="sudachi")
        expected_tree = ET.fromstring(
            XHTML_TEMPLATE.format("<body>私は<ruby>学生<rt>がくせい</rt></ruby>です</body>")
        )
        assert ET.tostring(tree, encoding="unicode") == ET.tostring(
            expected_tree, encoding="unicode"
        )

    def test_process_tree_sudachi_split_modes(self):
        tree_a = ET.fromstring(XHTML_TEMPLATE.format("<body>選挙管理委員会</body>"))
        process_tree(
            tree_a,
            "add",
            backend=SudachiBackend(dict_type="core", split_mode="A"),
        )
        expected_a = ET.fromstring(
            XHTML_TEMPLATE.format(
                "<body><ruby>選挙<rt>せんきょ</rt></ruby><ruby>管理<rt>かんり</rt></ruby>"
                "<ruby>委員<rt>いいん</rt></ruby><ruby>会<rt>かい</rt></ruby></body>"
            )
        )
        assert ET.tostring(tree_a, encoding="unicode") == ET.tostring(
            expected_a, encoding="unicode"
        )

        tree_c = ET.fromstring(XHTML_TEMPLATE.format("<body>選挙管理委員会</body>"))
        process_tree(
            tree_c,
            "add",
            backend=SudachiBackend(dict_type="core", split_mode="C"),
        )
        expected_c = ET.fromstring(
            XHTML_TEMPLATE.format(
                "<body><ruby>選挙管理委員会<rt>せんきょかんりいいんかい</rt></ruby></body>"
            )
        )
        assert ET.tostring(tree_c, encoding="unicode") == ET.tostring(
            expected_c, encoding="unicode"
        )


def _create_minimal_epub(path, body_html: str):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("chapter1.xhtml", XHTML_TEMPLATE.format(body_html))


class TestCliAndApiBackendWiring:
    def test_main_uses_env_default_backend(self, tmp_path, monkeypatch):
        input_epub = tmp_path / "in.epub"
        output_epub = tmp_path / "out.epub"
        _create_minimal_epub(input_epub, "<body>選挙管理委員会</body>")
        monkeypatch.setenv("FURIGANALYSE_BACKEND", "sudachi")
        monkeypatch.setenv("FURIGANALYSE_SUDACHI_SPLIT_MODE", "A")

        with patch("furiganalyse.__main__.process_epub_file") as mock_process:
            main(str(input_epub), str(output_epub))

        assert mock_process.call_count == 1
        passed_backend = mock_process.call_args.kwargs["backend"]
        assert isinstance(passed_backend, SudachiBackend)
        assert passed_backend.dict_type == "core"
        assert passed_backend.split_mode == "A"

    @requires_sudachi
    def test_cli_end_to_end_sudachi_split_mode(self, tmp_path):
        input_epub = tmp_path / "in.epub"
        output_epub = tmp_path / "out.epub"
        _create_minimal_epub(input_epub, "<body>選挙管理委員会</body>")

        cli_app = typer.Typer()
        cli_app.command()(main)
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            [
                str(input_epub),
                str(output_epub),
                "--backend",
                "sudachi",
                "--sudachi-dict-type",
                "core",
                "--sudachi-split-mode",
                "A",
            ],
        )

        assert result.exit_code == 0, result.output
        assert output_epub.exists()
        with zipfile.ZipFile(output_epub, "r") as zf:
            content = zf.read("chapter1.xhtml").decode("utf-8")
        assert "<ruby>選挙<rt>せんきょ</rt></ruby>" in content
        assert "<ruby>管理<rt>かんり</rt></ruby>" in content

    def test_furiganalyse_task_forwards_backend_options(self, tmp_path):
        with patch("furiganalyse.app.main") as mock_main:
            furiganalyse_task(
                task_folder=tmp_path,
                filename="book.epub",
                output_format=OutputFormat.epub.value,
                furigana_mode=FuriganaMode.add.value,
                writing_mode=WritingMode.horizontal_tb.value,
                backend=Backend.sudachi.value,
                sudachi_dict_type=SudachiDictType.small.value,
                sudachi_split_mode=SudachiSplitMode.A.value,
            )

        assert mock_main.call_count == 1
        kwargs = mock_main.call_args.kwargs
        assert kwargs["backend"] == Backend.sudachi
        assert kwargs["sudachi_dict_type"] == SudachiDictType.small
        assert kwargs["sudachi_split_mode"] == SudachiSplitMode.A

    def test_furiganalyse_task_defaults_to_none_backend(self, tmp_path):
        with patch("furiganalyse.app.main") as mock_main:
            furiganalyse_task(
                task_folder=tmp_path,
                filename="book.epub",
                output_format=OutputFormat.epub.value,
                furigana_mode=FuriganaMode.add.value,
                writing_mode=WritingMode.horizontal_tb.value,
            )

        kwargs = mock_main.call_args.kwargs
        assert kwargs["backend"] is None
        assert kwargs["sudachi_dict_type"] is None
        assert kwargs["sudachi_split_mode"] is None

    def test_submit_handler_forwards_backend_params(self, tmp_path, monkeypatch):
        monkeypatch.setattr("furiganalyse.app.OUTPUT_FOLDER", str(tmp_path))
        bg = BackgroundTasks()
        upload = UploadFile(filename="book.epub", file=io.BytesIO(b"dummy"))

        response = asyncio.run(
            task_handler(
                background_tasks=bg,
                file=upload,
                furigana_mode="add",
                writing_mode="horizontal-tb",
                of="epub",
                known_words_list="",
                custom_word_list=None,
                custom_word_list_limit=0,
                backend=Backend.sudachi,
                sudachi_dict_type=SudachiDictType.core,
                sudachi_split_mode=SudachiSplitMode.B,
                redirect=False,
            )
        )

        uid = response["uid"]
        try:
            assert len(bg.tasks) == 1
            task_args = bg.tasks[0].args
            assert task_args[-3:] == ("sudachi", "core", "B")
        finally:
            jobs.pop(uid, None)
