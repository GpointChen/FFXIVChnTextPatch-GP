"""Build a staged text archive using the same layout as the historical patch."""

from hashlib import sha256
import csv
from pathlib import Path
from shutil import copyfile
import struct
from tempfile import TemporaryDirectory

from .excel import CsvSheet, Sheet, translated_page
from .install import archive_hashes, write_manifest
from .selection import DEFAULT_PROTECTION
from .simplified import Simplified
from .sqpack import ExdPack, FormatError, MissingPackEntry, standard_entry, texture_entry


def build(
    source: Path, output: Path, tables, language: str, language_id: int, selected: bool,
    *, font_dir: Path | None = None, target_version: str | None = None, text: bool = True,
    notify=print, simplify: bool = False, protection=DEFAULT_PROTECTION,
):
    source = source.resolve()
    output = output.resolve()
    if output.exists() or output.is_relative_to(source):
        raise FormatError("output must be a new directory outside the source directory")
    if not output.parent.is_dir():
        raise FormatError(f"output parent does not exist: {output.parent}")

    archives = ({"0a0000"} if text else set()) | ({"000000"} if font_dir else set())
    if not archives:
        raise FormatError("select text, font, or both")
    baseline = archive_hashes(source, archives)
    convert = Simplified() if text and simplify else None
    with TemporaryDirectory(dir=output.parent, prefix=".ffxiv-patch-") as scratch:
        stage = Path(scratch) / "sqpack"
        stage.mkdir()
        font_count = stage_fonts(source, stage, font_dir, notify) if font_dir else 0
        pages, replacements = (
            stage_text(source, stage, tables, language, language_id, selected, notify,
                       convert=convert, protection=protection)
            if text else (0, 0)
        )
        write_manifest(source, stage, target_version, baseline)
        stage.rename(output)
    return pages, replacements, font_count


def stage_text(source, stage, tables, language, language_id, selected, notify, *, convert=None, protection=DEFAULT_PROTECTION):
    expected_pages = {}
    replacements = 0
    for file in source.glob("0a0000.win32.dat[0-7]"):
        copyfile(file, stage / file.name)
    copyfile(source / "0a0000.win32.index2", stage / "0a0000.win32.index2")
    with ExdPack(source) as pack, (stage / "0a0000.win32.dat0").open("r+b") as dat:
        index = bytearray(pack.index)
        dat.seek(0, 2)
        if dat.tell() % 128:
            raise FormatError("source dat0 is not aligned to 128 bytes")
        tables = [(table, path) for table, path in tables if table.lower() not in protection.tables]
        for current, (table, csv_path) in enumerate(tables, 1):
            notify(f"Text {current}/{len(tables)}: {table}")
            try:
                sheet = Sheet.read(pack.read(f"exd/{table}.exh"))
            except MissingPackEntry:
                if selected:
                    raise
                continue
            if sheet.variant != 1 or language_id not in sheet.languages:
                if selected:
                    raise FormatError(f"{table}: unsupported EXH variant or language")
                continue
            try:
                translations = CsvSheet.read(csv_path)
            except (ValueError, OSError, csv.Error) as error:
                if selected:
                    raise FormatError(f"{table}: {error}") from error
                notify(f"Skipping unreadable CSV {table}: {error}")
                continue
            if translations.has_subrows:
                if selected:
                    raise FormatError(f"{table}: subrows are unsupported")
                notify(f"Skipping CSV with subrows: {table}")
                continue
            translations.exclude_protected_columns(table, sheet, protection=protection)
            try:
                if not translations.string_columns.keys() & set(sheet.string_offsets):
                    if selected:
                        raise FormatError("no matching string columns")
                    continue
                for page in sheet.pages:
                    path = f"exd/{table}_{page}_{language}.exd"
                    try:
                        _, position = pack.entry(path)
                        raw_page = pack.read(path)
                    except MissingPackEntry:
                        if selected:
                            raise
                        notify(f"Skipping missing EXD page {path}")
                        continue
                    translated, count = translated_page(raw_page, sheet, translations, convert=convert)
                    locator = dat.tell() // 8
                    if locator > 0xFFFFFFFF:
                        raise FormatError("appended data cannot be addressed by the index")
                    dat.write(standard_entry(translated))
                    struct.pack_into("<I", index, position, locator)
                    expected_pages[path] = sha256(translated).digest()
                    replacements += count
            except (ValueError, OSError) as error:
                raise FormatError(f"{table}: {error}") from error
    if not expected_pages:
        raise FormatError("no pages were selected for the text archive")
    (stage / "0a0000.win32.index").write_bytes(index)
    notify(f"Verifying {len(expected_pages)} EXD pages")
    with ExdPack(stage) as staged_pack:
        for path, expected_hash in expected_pages.items():
            if sha256(staged_pack.read(path)).digest() != expected_hash:
                raise FormatError(f"{path}: staged EXD differs from the generated page")
    return len(expected_pages), replacements


def stage_fonts(source: Path, stage: Path, directory: Path, notify) -> int:
    resources = sorted(path for path in directory.iterdir() if path.is_file())
    if not resources:
        raise FormatError(f"no font resources found in {directory}")
    for file in source.glob("000000.win32.dat[0-7]"):
        copyfile(file, stage / file.name)
    copyfile(source / "000000.win32.index2", stage / "000000.win32.index2")
    expected = {}
    with ExdPack(source, "000000") as pack, (stage / "000000.win32.dat0").open("r+b") as dat:
        index = bytearray(pack.index)
        dat.seek(0, 2)
        for current, file in enumerate(resources, 1):
            notify(f"Font {current}/{len(resources)}: {file.name}")
            path = f"common/font/{file.name.lower()}"
            if path in expected:
                raise FormatError(f"duplicate font path {path}")
            _, position = pack.entry(path)
            locator = dat.tell() // 8
            if dat.tell() % 128 or locator > 0xFFFFFFFF:
                raise FormatError("font archive has an invalid append position")
            data = file.read_bytes()
            dat.write(texture_entry(data) if file.suffix.lower() == ".tex" else standard_entry(data))
            struct.pack_into("<I", index, position, locator)
            expected[path] = sha256(data).digest()
    (stage / "000000.win32.index").write_bytes(index)
    with ExdPack(stage, "000000") as staged:
        for path, expected_hash in expected.items():
            if sha256(staged.read(path)).digest() != expected_hash:
                raise FormatError(f"{path}: staged font differs from the resource")
    return len(expected)
