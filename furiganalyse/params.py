import os
from enum import Enum
from functools import lru_cache

from furigana.backends import BackendLike, SudachiBackend


class FuriganaMode(str, Enum):
    add = "add"
    replace = "replace"
    remove = "remove"


class OutputFormat(str, Enum):
    epub = "epub"
    mobi = "mobi"
    azw3 = "azw3"
    many_txt = "many_txt"
    single_txt = "single_txt"
    apkg = "apkg"
    html = "html"


class WritingMode(str, Enum):
    horizontal_tb = "horizontal-tb"
    vertical_rl = "vertical-rl"
    vertical_lr = "vertical-lr"


class Backend(str, Enum):
    mecab = "mecab"
    sudachi = "sudachi"


class SudachiDictType(str, Enum):
    small = "small"
    core = "core"
    full = "full"


class SudachiSplitMode(str, Enum):
    A = "A"
    B = "B"
    C = "C"


def get_default_backend() -> Backend:
    """Return the default tokenizer backend, honoring FURIGANALYSE_BACKEND."""
    value = os.environ.get("FURIGANALYSE_BACKEND", Backend.mecab.value).strip().lower()
    return Backend(value)


def get_default_sudachi_dict_type() -> SudachiDictType:
    """Return the default Sudachi dictionary type, honoring FURIGANALYSE_SUDACHI_DICT_TYPE."""
    value = (
        os.environ.get("FURIGANALYSE_SUDACHI_DICT_TYPE", SudachiDictType.core.value)
        .strip()
        .lower()
    )
    return SudachiDictType(value)


def get_default_sudachi_split_mode() -> SudachiSplitMode:
    """Return the default Sudachi split mode, honoring FURIGANALYSE_SUDACHI_SPLIT_MODE."""
    value = (
        os.environ.get("FURIGANALYSE_SUDACHI_SPLIT_MODE", SudachiSplitMode.C.value)
        .strip()
        .upper()
    )
    return SudachiSplitMode(value)


@lru_cache(maxsize=16)
def build_backend(
    backend: Backend = Backend.mecab,
    sudachi_dict_type: SudachiDictType = SudachiDictType.core,
    sudachi_split_mode: SudachiSplitMode = SudachiSplitMode.C,
) -> BackendLike:
    """Resolve backend enum and options into a furigana BackendLike argument.

    Caches configured backend instances so dictionaries are not reloaded repeatedly.
    """
    if backend == Backend.mecab:
        return Backend.mecab.value
    if backend == Backend.sudachi:
        if (
            sudachi_dict_type == SudachiDictType.core
            and sudachi_split_mode == SudachiSplitMode.C
        ):
            return Backend.sudachi.value
        return SudachiBackend(
            dict_type=sudachi_dict_type.value,
            split_mode=sudachi_split_mode.value,
        )
    raise ValueError(f"Unsupported backend: {backend!r}")