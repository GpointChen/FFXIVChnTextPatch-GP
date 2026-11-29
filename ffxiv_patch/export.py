"""Export patch-compatible UTF-8 string CSVs directly from a game archive."""

import csv
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory

from .excel import Sheet, exd_rows, export_cell, is_protected_column
from .selection import TARGET_ONLY_TABLES
from .sqpack import ExdPack, FormatError


def export_csv(source: Path, output: Path, language: str, language_id: int, tables):
    source, output = source.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(source):
        raise FormatError("CSV output must be a new directory outside the source directory")
    exported = 0
    skipped = []
    with TemporaryDirectory(dir=output.parent, prefix=".ffxiv-export-") as scratch:
        stage = Path(scratch) / "rawexd"
        stage.mkdir()
        with ExdPack(source) as pack:
            root = pack.read("exd/root.exl").decode("utf-8-sig").splitlines()
            if not root or not root[0].startswith("EXLT,"):
                raise FormatError("invalid EXL header")
            available = {}
            for line in root[1:]:
                if not line:
                    continue
                name = line.split(",", 1)[0]
                if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_/-]*", name) or "//" in name or name.endswith("/"):
                    raise FormatError(f"invalid EXL sheet path {name!r}")
                available[name.lower()] = name
            selected = sorted({name.lower() for name in tables}) if tables else sorted(available)
            if missing := set(selected) - available.keys():
                raise FormatError(f"unknown EXL sheets: {', '.join(sorted(missing))}")
            for key in selected:
                name = available[key]
                if key in TARGET_ONLY_TABLES:
                    skipped.append(name)
                    continue
                sheet = Sheet.read(pack.read(f"exd/{name}.exh"))
                columns = tuple(
                    (index, offset) for index, offset in sheet.string_columns
                    if not is_protected_column(key, index)
                )
                offsets = tuple(offset for _, offset in columns)
                if sheet.variant != 1 or language_id not in sheet.languages or not offsets:
                    if tables:
                        raise FormatError(f"{name}: no exportable variant-1 text in {language}")
                    skipped.append(name)
                    continue
                path = stage.joinpath(*PurePosixPath(name).parts).with_suffix(".csv")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["key", *(index for index, _ in columns)])
                    writer.writerow(["#", *("" for _ in offsets)])
                    writer.writerow(["offset", *offsets])
                    writer.writerow(["int32", *("str" for _ in offsets)])
                    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
                    for page in sheet.pages:
                        page_path = f"exd/{name}_{page}_{language}.exd"
                        for row_id, row in exd_rows(pack.read(page_path)):
                            try:
                                cells = [export_cell(value) for value in sheet.strings(row, offsets)]
                            except ValueError as error:
                                raise FormatError(f"{page_path} row {row_id}: {error}") from error
                            writer.writerow([row_id, *cells])
                exported += 1
        if not exported:
            raise FormatError(f"no exportable text found for {language}")
        stage.rename(output)
    return exported, skipped
