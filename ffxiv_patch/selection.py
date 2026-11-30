"""Shared CSV discovery and Java-style sheet exclusions."""

from dataclasses import dataclass
from pathlib import Path

from .sqpack import FormatError


LANGUAGES = {"ja": 1, "en": 2, "de": 3, "fr": 4, "chs": 5, "cht": 6, "ko": 7, "tc": 8}
TARGET_ONLY_TABLES = frozenset({"charamakename", "creditlisttext", "creditcast", "weburl", "quest/006/tstpln905_00659"})
PROTECTED_COLUMNS = {
    "quest": frozenset(map(str, range(50, 100))),
    "customtalk": frozenset(map(str, range(3, 33))),
    "completion": frozenset({"2", "4"}),
    "ktgtypewordtextdata": frozenset({"1"}),
    "aetheryte": frozenset({"17"}),
    "classjob": frozenset({"30"}),
}


@dataclass(frozen=True)
class Protection:
    tables: frozenset[str]
    columns: dict[str, frozenset[str]]

    def blocks_column(self, table: str, index: int | str) -> bool:
        return str(index).strip() in self.columns.get(table.lower(), ())


DEFAULT_PROTECTION = Protection(TARGET_ONLY_TABLES, PROTECTED_COLUMNS)
NO_PROTECTION = Protection(frozenset(), {})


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


def select_tables(paths, included=(), excluded=(), *, protection=DEFAULT_PROTECTION):
    tables = {table_name(name) for name in included} if included else paths
    exclusions = {table_name(name) for name in excluded} - {""}
    return sorted(
        name for name in tables
        if name not in protection.tables
        and not any(name == key or name.startswith(key + "/") for key in exclusions)
    )
