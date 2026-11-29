"""Shared CSV discovery and Java-style sheet exclusions."""

from pathlib import Path

from .sqpack import FormatError


LANGUAGES = {"ja": 1, "en": 2, "de": 3, "fr": 4, "chs": 5, "cht": 6, "ko": 7, "tc": 8}
TARGET_ONLY_TABLES = frozenset({"charamakename", "creditlisttext", "creditcast", "weburl", "quest/006/tstpln905_00659"})


def csv_paths(root: Path):
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"CSV directory does not exist: {root}")
    paths = {}
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() != ".csv":
            continue
        table = path.relative_to(root).with_suffix("").as_posix().lower()
        if table in paths:
            raise FormatError(f"duplicate CSV paths for {table}: {paths[table]} and {path}")
        paths[table] = path
    if not paths:
        raise FormatError(f"no CSV files found in {root}")
    return paths


def table_name(name: str) -> str:
    name = name.lower().replace("\\", "/").strip("/ ")
    return name.removeprefix("exd/").removesuffix(".csv").removesuffix(".exh")


def select_tables(paths, included=(), excluded=()):
    tables = {table_name(name) for name in included} if included else paths
    exclusions = {table_name(name) for name in excluded} - {""}
    return sorted(
        name for name in tables
        if name not in TARGET_ONLY_TABLES
        and not any(name == key or name.startswith(key + "/") for key in exclusions)
    )
