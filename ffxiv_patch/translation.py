"""Prepare and approve changes over the previous reviewed Traditional Chinese CSVs."""

from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .addon_titles import HAN, match_titles
from .embedded_text import translate_conditionals
from .excel import CsvSheet, Sheet, check_payloads, encode_cell, exd_rows, export_cell, payload_spans, write_string_csv
from .install import file_hash, game_data, write_json
from .review_overrides import read_overrides, source_digest
from .selection import LANGUAGES, TARGET_ONLY_TABLES, csv_paths, select_tables
from .sqpack import ExdPack, FormatError, MissingPackEntry


RSV_PLACEHOLDER = re.compile(r"_rsv_[A-Za-z0-9_-]+")
APPROVED_TERMS_SECTION = "## 審校定稿詞形"
TARGET_FALLBACKS = Path(__file__).resolve().parents[1] / "resource" / "target-text-fallbacks.json"
KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")


class Traditional:
    def __init__(self, dictionaries: Path):
        chars = "".join((dictionaries / "trad.txt").read_text(encoding="utf-8-sig").splitlines())
        first, last = ord("一"), ord("龥")
        if len(chars) != last - first + 1:
            raise FormatError(f"{dictionaries}: unexpected character mapping length {len(chars)}")
        self.characters = {first + i: value for i, value in enumerate(chars)}
        self.phrases = {}
        self.approved_terms = {}
        approved_section = False
        for line in (dictionaries / "traditional.txt").read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("##"):
                approved_section = line == APPROVED_TERMS_SECTION
            source, separator, target = line.partition("=")
            if separator and source and not source.startswith("#") and target:
                self.phrases[source] = target
                if approved_section:
                    self.approved_terms[source] = target
        terms = sorted(self.approved_terms, key=len, reverse=True)
        self.approved_pattern = re.compile("|".join(map(re.escape, terms))) if terms else None
        self.longest = max(map(len, self.phrases), default=0)
        self.prefixes = {word[0] for word in self.phrases}

    def normalize_approved(self, value: str) -> str:
        if self.approved_pattern is None:
            return value
        return self.approved_pattern.sub(lambda match: self.approved_terms[match[0]], value)

    def text(self, value: str) -> str:
        output = []
        position = 0
        while position < len(value):
            letter = value[position]
            if letter in self.prefixes:
                for end in range(min(position + self.longest, len(value)), position, -1):
                    if (replacement := self.phrases.get(value[position:end])) is not None:
                        output.append(replacement)
                        position = end
                        break
                else:
                    output.append(letter.translate(self.characters))
                    position += 1
            else:
                output.append(letter.translate(self.characters))
                position += 1
        return self.normalize_approved("".join(output))

    def cell(self, value: str) -> str:
        return export_cell(translate_conditionals(encode_cell(value), self.text))


def read_sheet(path, table=None):
    if path is None:
        return None
    sheet = CsvSheet.read(path)
    if sheet.has_subrows:
        raise FormatError(f"{path}: translation review supports variant-1 CSVs")
    if table is not None:
        sheet.exclude_protected_columns(table)
    return sheet


def has_cell(sheet, row, offset):
    return sheet is not None and row in sheet.rows and offset in sheet.string_columns


def review_hash(cells):
    original = [{key: value for key, value in cell.items() if key != "decision"} for cell in cells]
    return sha256(json.dumps(original, sort_keys=True).encode("ascii")).hexdigest()


def prepare(
    new: Path, output: Path, dictionaries: Path, *, previous=None, approved=None,
    tables=(), source_version=None, target=None, reviewed_overrides=None,
):
    sources = csv_paths(new)
    first = csv_paths(previous) if previous else {}
    final = csv_paths(approved) if approved else {}
    selected = select_tables(sources, tables)
    if unknown := set(selected) - sources.keys():
        raise FormatError(f"unknown CSV tables: {', '.join(sorted(unknown))}")
    output = output.resolve()
    if output.exists() or any(
        output.is_relative_to(root.resolve()) for root in (new, previous, approved, target) if root
    ):
        raise FormatError("translation output must be a new directory outside its inputs")
    converter = Traditional(dictionaries)
    overrides = read_overrides(reviewed_overrides) if reviewed_overrides is not None else {}
    fallbacks = read_overrides(TARGET_FALLBACKS) if target is not None and TARGET_FALLBACKS.is_file() else {}
    counts = Counter()
    with TemporaryDirectory(dir=output.parent, prefix=".ffxiv-translation-") as work:
        stage = Path(work) / "review-run"
        stage.mkdir()
        hashes = {}
        title_report = {}
        for table in selected:
            reviewed_cells = overrides.get(table, {})
            fallback_cells = fallbacks.get(table, {})
            current = read_sheet(sources[table], table)
            if not current.string_columns:
                continue
            baseline = read_sheet(first.get(table), table)
            old_final = read_sheet(final.get(table), table)
            checks_target = any(decision.target_sha256 for decision in reviewed_cells.values())
            original_target = (
                target_strings(target, table, menu_only=table == "customtalk" and not (checks_target or fallback_cells))
                if target is not None and (checks_target or fallback_cells or table in {"customtalk", "fate"}) else {}
            )
            english_menu = (
                target_strings(target, table, language="en", menu_only=True)
                if target is not None and table == "customtalk" else {}
            )
            titles = {}
            blocked_titles = set()
            if table == "addon" and target is not None:
                titles, title_report = match_titles(target, current)
                blocked_titles = {
                    pair[key] for pair in title_report["skipped_pairs"] for key in ("main_row", "subtitle_row")
                }
            subtitles = {title.subtitle_row: title for title in titles.values()}
            name = sources[table].relative_to(new.resolve())
            proposed = {}
            review = []
            for row in current.rows:
                for offset in current.string_columns:
                    if row in titles:
                        proposed[row, offset] = ""
                        counts["addon_preserved_main_titles"] += 1
                        continue
                    latest = current.cell(row, offset)
                    menu = table == "customtalk" and current.column_key(offset) == "64"
                    english_only_menu = menu and not original_target.get((row, offset))
                    if english_only_menu:
                        if not english_menu.get((row, offset)):
                            if latest:
                                counts["target_menu_unavailable" if target is None else "empty_target_menu"] += 1
                            proposed[row, offset] = ""
                            continue
                    if RSV_PLACEHOLDER.fullmatch(latest):
                        proposed[row, offset] = ""
                        counts["runtime_placeholders"] += 1
                        continue
                    same_schema = same_translation_column(table, offset, current, baseline)
                    old = baseline.cell(row, offset) if has_cell(baseline, row, offset) else None
                    fixed = old_final.cell(row, offset) if has_cell(old_final, row, offset) else None
                    if english_only_menu and fixed == "":
                        fixed = None
                    if table == "fate" and not fixed and latest:
                        if original_target.get((row, offset)) == encode_cell(latest):
                            proposed[row, offset] = ""
                            counts["target_japanese_unchanged"] += 1
                            continue
                    title = subtitles.get(row)
                    if title is not None:
                        latest = current.cell(title.main_row, offset)
                        if same_schema and (prior_title := title.simplified(baseline)) is not None:
                            old = prior_title
                        if not fixed:
                            fixed = None
                            if has_cell(old_final, title.main_row, offset):
                                old_main = old_final.cell(title.main_row, offset)
                                if HAN.search(old_main):
                                    fixed = old_main
                        counts["addon_subtitles"] += 1
                    if fixed is not None:
                        fixed = converter.normalize_approved(fixed)
                    same_approved_column = fixed is not None and same_translation_column(
                        table, offset, current, old_final
                    )
                    if row in blocked_titles:
                        proposed[row, offset] = ""
                        counts["addon_title_layout"] += 1
                        review.append({
                            "row": row, "offset": offset, "reason": "addon_title_layout",
                            "old_simplified": old, "new_simplified": latest, "old_approved": fixed,
                            "candidate": "", "contains_payload": bool(tuple(payload_spans(encode_cell(latest)))),
                            "decision": None,
                        })
                        continue
                    stale_override = False
                    if override := reviewed_cells.get((row, offset)):
                        reviewed = None
                        if override.column == current.column_key(offset) and override.source_sha256 == source_digest(latest):
                            reviewed_source = latest
                            if override.source_offset is not None:
                                reviewed_source = current.cell(row, override.source_offset)
                            if override.alternate_source_sha256 is None or (
                                override.source_offset in current.string_columns
                                and source_digest(reviewed_source) == override.alternate_source_sha256
                            ):
                                reviewed = apply_reviewed_decision(
                                    override, reviewed_source, converter, original_target.get((row, offset))
                                )
                        if reviewed is not None:
                            proposed[row, offset] = reviewed
                            counts["reviewed_overrides"] += 1
                            continue
                        counts["stale_reviewed_overrides"] += 1
                        stale_override = True
                    elif not latest and (fallback := fallback_cells.get((row, offset))):
                        if fallback.column == current.column_key(offset) and fallback.source_sha256 == source_digest(latest):
                            reviewed = apply_reviewed_decision(fallback, latest, converter, original_target.get((row, offset)))
                            if reviewed is not None:
                                proposed[row, offset] = reviewed
                                counts["target_text_fallbacks"] += 1
                                continue
                    if not stale_override and same_approved_column and old is not None and same_schema and (
                        encode_cell(latest) == encode_cell(old)
                    ):
                        proposed[row, offset] = fixed
                        counts["retained_approved"] += 1
                        continue
                    if not stale_override and not latest and not fixed and not old:
                        continue
                    candidate = converter.cell(latest)
                    if not stale_override and same_approved_column and baseline is None and encode_cell(fixed) == encode_cell(candidate):
                        proposed[row, offset] = fixed
                        counts["matches_approved"] += 1
                        continue
                    if stale_override:
                        reason = "stale_reviewed_override"
                    elif (old is not None and not same_schema) or (fixed is not None and not same_approved_column):
                        reason = "schema"
                    elif not latest:
                        reason = "cleared"
                    elif old is not None:
                        reason = "changed" if encode_cell(latest) != encode_cell(old) else "unreviewed"
                    else:
                        reason = "unknown_baseline" if fixed is not None else "added"
                    proposed[row, offset] = candidate
                    counts[reason] += 1
                    review.append({
                        "row": row, "offset": offset, "reason": reason, "old_simplified": old,
                        "new_simplified": latest, "old_approved": fixed, "candidate": candidate,
                        "contains_payload": bool(tuple(payload_spans(encode_cell(latest)))),
                        **({"review_priority": "low"} if latest.startswith("●") else {}),
                        "decision": None,
                    })
                    if title is not None:
                        review[-1]["simplified_source_row"] = title.main_row
            removed = []
            if old_final is not None:
                for row in old_final.rows:
                    for offset in old_final.string_columns:
                        fixed = old_final.cell(row, offset)
                        if fixed and not has_cell(current, row, offset):
                            removed.append({"row": row, "offset": offset, "old_approved": fixed})
            if removed:
                counts["removed_from_selected_tables"] += len(removed)
            candidate_file = stage / "candidate" / name
            write_string_csv(stage / "source" / name, current)
            write_string_csv(candidate_file, current, proposed)
            if review or removed:
                report_file = (stage / "review" / name).with_suffix(".json")
                report_file.parent.mkdir(parents=True, exist_ok=True)
                write_json(report_file, {"table": table, "cells": review, "removed": removed})
            hashes[name.as_posix()] = {
                "sha256": file_hash(candidate_file),
                "review_count": len(review),
                "review_sha256": review_hash(review),
            }
        if not hashes:
            raise FormatError("no string CSVs were prepared")
        if reviewed_overrides is not None:
            total_overrides = sum(len(overrides.get(table, {})) for table in selected)
            unmatched = total_overrides - counts["reviewed_overrides"] - counts["stale_reviewed_overrides"]
            if unmatched:
                counts["unmatched_reviewed_overrides"] = unmatched
        write_json(stage / "translation.json", {
            "format": 1, "files": hashes, "counts": counts,
            "source_version": source_version,
            **({"reviewed_overrides_sha256": file_hash(reviewed_overrides)} if reviewed_overrides is not None else {}),
            **({"target_fallbacks_sha256": file_hash(TARGET_FALLBACKS)} if counts["target_text_fallbacks"] else {}),
            **({"addon_titles": title_report} if title_report else {}),
            "dictionaries": {name: file_hash(dictionaries / name) for name in ("trad.txt", "traditional.txt")},
            "removed_tables": sorted(final.keys() - sources.keys() - TARGET_ONLY_TABLES) if not tables else [],
        })
        stage.rename(output)
    return counts


def finalize(review_run: Path, output: Path, *, target: Path | None = None, language: str | None = None):
    review_run, output = review_run.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(review_run):
        raise FormatError("approved CSV output must be a new directory outside the review run")
    if language is not None and (target is None or language not in {"ja", "en"}):
        raise FormatError("language-specific CSV finalization requires --target and ja or en")
    info = json.loads((review_run / "translation.json").read_text(encoding="utf-8"))
    if not isinstance(info, dict) or info.get("format") != 1 or not isinstance(info.get("files"), dict):
        raise FormatError("invalid translation review manifest")
    candidate_root = review_run / "candidate"
    candidates = csv_paths(candidate_root)
    names = {path.relative_to(candidate_root).as_posix() for path in candidates.values()}
    if names != info["files"].keys():
        raise FormatError("candidate files differ from the review manifest")
    results = 0
    with ExitStack() as stack:
        work = stack.enter_context(TemporaryDirectory(dir=output.parent, prefix=".ffxiv-approved-"))
        pack = stack.enter_context(ExdPack(game_data(target)[0])) if target is not None else None
        stage = Path(work) / "rawexd"
        for table in select_tables(candidates):
            path = candidates[table]
            relative = path.relative_to(candidate_root)
            file_info = info["files"][relative.as_posix()]
            if file_hash(path) != file_info["sha256"]:
                raise FormatError(f"{table}: candidate CSV changed; edit the review decisions instead")
            sheet = read_sheet(path)
            original_offsets = set(sheet.string_columns)
            sheet.exclude_protected_columns(table)
            protected_offsets = original_offsets - sheet.string_columns.keys()
            changes = {}
            if file_info["review_count"]:
                review_file = (review_run / "review" / relative).with_suffix(".json")
                review = json.loads(review_file.read_text(encoding="utf-8"))
                if (
                    not isinstance(review, dict)
                    or review.get("table") != table
                    or not isinstance(review.get("cells"), list)
                    or any(not isinstance(cell, dict) for cell in review["cells"])
                    or len(review["cells"]) != file_info["review_count"]
                    or review_hash(review["cells"]) != file_info["review_sha256"]
                ):
                    raise FormatError(f"{review_file}: review entries differ from the manifest")
                for cell in review["cells"]:
                    row, offset = cell["row"], cell["offset"]
                    if offset in protected_offsets:
                        continue
                    decision = cell.get("decision")
                    if (row, offset) in changes or not has_cell(sheet, row, offset):
                        raise FormatError(f"{table}: unexpected review cell {row}/{offset}")
                    if decision == "candidate":
                        value = sheet.cell(row, offset)
                    elif decision == "keep" and cell["old_approved"] is not None:
                        value = cell["old_approved"]
                    elif isinstance(decision, dict) and isinstance(decision.get("text"), str):
                        value = decision["text"]
                    else:
                        raise FormatError(f"{table} row {row} offset {offset}: needs a review decision")
                    check_payloads(encode_cell(value))
                    changes[row, offset] = value
            results += len(changes)
            if pack is not None:
                omit_native_strings(pack, table, sheet, changes, language=language)
            write_string_csv(stage / relative, sheet, changes, unquoted_empty=True)
        if not stage.exists():
            raise FormatError("no string CSVs were selected for finalization")
        stage.rename(output)
    return results


def same_translation_column(table: str, offset: int, current: CsvSheet, previous: CsvSheet | None) -> bool:
    if previous is None or offset not in previous.string_columns:
        return False
    old_key, new_key = previous.column_key(offset), current.column_key(offset)
    # NpcYell's sole text field stayed at offset 0 when it moved from column 11 to 13.
    return old_key == new_key or (
        table == "npcyell" and offset == 0 and (old_key, new_key) == ("11", "13")
        and len(previous.string_columns) == len(current.string_columns) == 1
    )


def apply_reviewed_decision(decision, source: str, converter: Traditional, target: bytes | None) -> str | None:
    if decision.target_sha256 and (target is None or sha256(target).hexdigest() != decision.target_sha256):
        return None
    if decision.action == "replace":
        return converter.normalize_approved(decision.text)
    if decision.action == "keep_target":
        return ""
    text = converter.cell(source)
    if decision.action == "trim":
        text = text.strip(" \t\r\n")
    return text if source_digest(text) == decision.result_sha256 else None


def target_strings(client: Path, table: str, *, language: str = "ja", menu_only: bool = False) -> dict[tuple[int, int], bytes]:
    directory, _ = game_data(client)
    with ExdPack(directory) as pack:
        return pack_strings(pack, table, language, LANGUAGES[language], menu_only=menu_only)


def pack_strings(pack: ExdPack, table: str, language: str, language_id: int, *, menu_only: bool = False):
    try:
        header = Sheet.read(pack.read(f"exd/{table}.exh"))
    except MissingPackEntry:
        return {}
    if header.variant != 1 or language_id not in header.languages:
        return {}
    offsets = tuple(offset for index, offset in header.string_columns if not menu_only or index == 64)
    return {
        (row, offset): value
        for page in header.pages
        for row, payload in exd_rows(pack.read(f"exd/{table}_{page}_{language}.exd"))
        for offset, value in zip(offsets, header.strings(payload, offsets))
    }


def omit_native_strings(pack: ExdPack, table: str, sheet: CsvSheet, changes: dict, *, language: str | None = None):
    japanese = pack_strings(pack, table, "ja", 1)
    english = pack_strings(pack, table, "en", 2) if language != "ja" else {}
    selected = {"ja": japanese, "en": english}.get(language)
    menu = {
        offset for offset in sheet.string_columns if sheet.column_key(offset) == "64"
    } if table == "customtalk" and selected is not None else set()
    for row in sheet.rows:
        for offset in sheet.string_columns:
            key = row, offset
            value = changes.get(key, sheet.cell(row, offset))
            if not value:
                continue
            encoded = encode_cell(value)
            if (selected is not None and (encoded == selected.get(key) or offset in menu and not selected.get(key))
                    or encoded == japanese.get(key) and (encoded == english.get(key) or KANA.search(value))):
                changes[key] = ""
