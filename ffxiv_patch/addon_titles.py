"""Verified row pairs for bilingual Addon window titles."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

from .excel import CsvSheet, Sheet, encode_cell, exd_rows
from .install import game_data
from .sqpack import ExdPack, FormatError


CATALOG = Path("resource/addon-title-pairs.json")
HAN = re.compile(r"[\u3400-\u9fff]")


@dataclass(frozen=True)
class AddonTitle:
    main_row: int
    subtitle_row: int
    target_main: str
    target_subtitle: str
    legacy_english: str | None = None
    alternate_target: tuple[str, str] | None = None

    def simplified(self, sheet: CsvSheet | None) -> str | None:
        if sheet is None or self.main_row not in sheet.rows or self.subtitle_row not in sheet.rows:
            return None
        if sheet.string_columns.keys() != {0} or sheet.cell(self.subtitle_row, 0):
            return None
        main = sheet.cell(self.main_row, 0)
        return main if HAN.search(main) else None


def match_titles(target: Path, source: CsvSheet, catalog: Path = CATALOG):
    try:
        rules = [AddonTitle(**entry) for entry in json.loads(catalog.read_text(encoding="utf-8"))]
    except (TypeError, ValueError) as error:
        raise FormatError(f"{catalog}: invalid Addon title catalog") from error
    used_rows = set()
    for title in rules:
        if title.main_row == title.subtitle_row or used_rows.intersection((title.main_row, title.subtitle_row)):
            raise FormatError(f"{catalog}: Addon title pairs overlap at {title.main_row}/{title.subtitle_row}")
        used_rows.update((title.main_row, title.subtitle_row))

    directory, version = game_data(target)
    originals = {}
    with ExdPack(directory) as pack:
        sheet = Sheet.read(pack.read("exd/Addon.exh"))
        if sheet.variant != 1 or 1 not in sheet.languages or sheet.string_offsets != (0,):
            raise FormatError("target Addon has an unsupported Japanese text layout")
        for page in sheet.pages:
            for key, row in exd_rows(pack.read(f"exd/Addon_{page}_ja.exd")):
                if key in used_rows:
                    originals[key] = next(sheet.strings(row, (0,)))

    matched = {}
    skipped = []
    for title in rules:
        if not (originals.get(title.main_row) or originals.get(title.subtitle_row)
                or source.cell(title.main_row, 0) or source.cell(title.subtitle_row, 0)):
            continue
        original = originals.get(title.main_row), originals.get(title.subtitle_row)
        acceptable = [(title.target_main, title.target_subtitle)]
        if title.alternate_target:
            acceptable.append(title.alternate_target)
        if not any(original == (encode_cell(main), encode_cell(subtitle)) for main, subtitle in acceptable):
            reason = "target_title_changed"
        elif title.simplified(source) is None:
            reason = "source_title_layout_changed"
        else:
            matched[title.main_row] = title
            continue
        skipped.append({"main_row": title.main_row, "subtitle_row": title.subtitle_row, "reason": reason})
    return matched, {"target_version": version, "matched_pairs": len(matched), "skipped_pairs": skipped}
