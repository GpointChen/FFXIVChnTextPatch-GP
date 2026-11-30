"""Command-line tools for FFXIVChnTextPatch-GP."""

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .build import build
from .excel import CsvSheet, Sheet, check_payloads, encode_cell, exd_rows
from .export import export_csv
from .install import apply_patch, game_data, restore_patch, write_json
from .selection import DEFAULT_PROTECTION, LANGUAGES, NO_PROTECTION, csv_paths, select_tables, table_name
from .settings import read_settings
from .simplified import Simplified
from .sqpack import ExdPack, FormatError, MissingPackEntry
from .translation import finalize, prepare


ERRORS = (OSError, ValueError, csv.Error)


class Report:
    def __init__(self, example_limit: int):
        self.counts = Counter()
        self.examples = defaultdict(list)
        self.example_limit = example_limit

    def record(self, category: str, detail: str):
        self.counts[category] += 1
        if len(self.examples[category]) < self.example_limit:
            self.examples[category].append(detail)


def validate_sheet(source, reference, csv_path, table, language, report, *, convert=None, protection=DEFAULT_PROTECTION):
    translations = CsvSheet.read(csv_path)
    for duplicate in translations.duplicate_keys:
        report.record("duplicate_csv_keys", f"{table}: {duplicate}")
    for line in translations.irregular_widths:
        report.record("irregular_csv_record_widths", f"{table}: record ending on line {line}")
    header_path = f"exd/{table}.exh"
    try:
        original_header = source.read(header_path)
    except MissingPackEntry:
        report.record("missing_target_sheets", table)
        return
    sheet = Sheet.read(original_header)
    if sheet.variant != 1 or translations.has_subrows:
        report.record("unsupported_variants", f"{table} (EXH variant {sheet.variant})")
        return
    if LANGUAGES[language] not in sheet.languages:
        report.record("unavailable_language", table)
        return

    translations.exclude_protected_columns(table, sheet, protection=protection)
    target_offsets = tuple(
        offset for index, offset in sheet.string_columns if not protection.blocks_column(table, index)
    )
    offsets = tuple(offset for offset in target_offsets if offset in translations.string_columns)
    csv_only = sorted(translations.string_columns.keys() - set(target_offsets))
    game_only = sorted(set(target_offsets) - translations.string_columns.keys())
    if csv_only or game_only:
        report.record("different_string_offsets", f"{table}: CSV only {csv_only}, game only {game_only}")
    if not offsets:
        report.record("no_matching_string_columns", table)
        return
    if reference and reference.read(header_path) != original_header:
        raise FormatError("reference EXH differs from the source EXH")

    unmatched = set(translations.rows)
    for page in sheet.pages:
        path = f"exd/{table}_{page}_{language}.exd"
        before = dict(exd_rows(source.read(path)))
        after = dict(exd_rows(reference.read(path))) if reference else None
        if after is not None and before.keys() != after.keys():
            report.record("different_reference_row_sets", path)
        for key, original_row in before.items():
            unmatched.discard(key)
            csv_row = translations.rows.get(key)
            if csv_row is None:
                report.counts["target_rows_without_csv"] += 1
            originals = sheet.strings(original_row, offsets)
            reference_row = after.get(key) if after is not None else None
            actuals = (
                iter(sheet.strings(reference_row, offsets))
                if reference_row is not None
                else iter(())
            )
            for offset, original in zip(offsets, originals):
                actual = next(actuals, None)
                location = f"{table} row {key} offset {offset}"
                value = translations.cell(key, offset)
                if value == "":
                    report.counts["original_cells_retained"] += 1
                    if actual is not None and actual != original:
                        report.record("reference_changes_without_csv", location)
                    continue
                try:
                    expected = encode_cell(value)
                except FormatError as error:
                    report.record("invalid_csv_cells", f"{location}: {error}")
                    continue
                try:
                    check_payloads(expected)
                    if convert is not None:
                        expected = convert(expected)
                        check_payloads(expected)
                except FormatError as error:
                    report.record("invalid_payload_framing", f"{location}: {error}")
                report.counts[
                    "csv_replacement_cells" if expected != original else "csv_cells_equal_to_original"
                ] += 1
                if actual is not None:
                    if actual == expected:
                        report.counts[
                            "matched_reference_replacements"
                            if expected != original
                            else "matched_reference_unchanged"
                        ] += 1
                    else:
                        report.record("different_reference_cells", location)
        report.counts["pages_read"] += 1
    if unmatched:
        report.counts["csv_rows_without_target"] += len(unmatched)
        report.record("sheets_with_unmatched_csv_rows", f"{table}: {len(unmatched)}")
        with_text = sum(any(translations.cell(key, offset) for offset in offsets) for key in unmatched)
        if with_text:
            report.counts["unmatched_csv_rows_with_text"] += with_text
            report.record("sheets_with_unmatched_csv_text", f"{table}: {with_text}")
        if blank := len(unmatched) - with_text:
            report.counts["unmatched_csv_rows_without_text"] += blank
    report.counts["sheets_validated"] += 1


def validate(args, tables, paths, *, report_path=None, protection=DEFAULT_PROTECTION):
    report = Report(args.examples)
    convert = Simplified() if getattr(args, "simplify", False) else None
    reference_exclusions = {table_name(table) for table in args.exclude_reference_table}
    with ExitStack() as stack:
        source = stack.enter_context(ExdPack(args.source))
        reference = stack.enter_context(ExdPack(args.reference)) if args.reference else None
        for table in tables:
            csv_path = paths.get(table)
            if csv_path is None:
                report.record("missing_csv_sheets", table)
                continue
            report.counts["csv_files_checked"] += 1
            sheet_reference = reference
            if reference and table in reference_exclusions:
                report.record("reference_exclusions", table)
                sheet_reference = None
            try:
                validate_sheet(source, sheet_reference, csv_path, table, args.language, report,
                               convert=convert, protection=protection)
            except UnicodeDecodeError as error:
                report.record("invalid_csv_encoding", f"{table}: {error}")
            except ERRORS as error:
                report.record("sheet_errors", f"{table}: {error}")

    result = {"counts": dict(sorted(report.counts.items())), "examples": dict(report.examples)}
    if report_path is not None:
        write_json(report_path, result)
    elif args.json:
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        for category, count in result["counts"].items():
            print(f"{category}: {count:,}")
            for example in result["examples"].get(category, ()):
                print(f"  {example}")
    failures = {
        "different_reference_cells",
        "different_reference_row_sets",
        "invalid_csv_cells",
        "invalid_payload_framing",
        "invalid_csv_encoding",
        "missing_csv_sheets",
        "reference_changes_without_csv",
        "sheet_errors",
    }
    if args.table:
        failures.update({
            "missing_target_sheets",
            "no_matching_string_columns",
            "unavailable_language",
            "unsupported_variants",
        })
    return int(bool(failures.intersection(report.counts)) or not report.counts["sheets_validated"])


def pipeline(args, source, version, notify):
    translation_source, translation_version = game_data(args.translation_source)
    output = args.output.resolve()
    if output.exists() or any(output.is_relative_to(path) for path in (source, translation_source)):
        raise FormatError("pipeline output must be a new directory outside both archives")
    with TemporaryDirectory(dir=output.parent, prefix=".ffxiv-pipeline-") as scratch:
        stage = Path(scratch) / "pipeline"
        stage.mkdir()
        raw = stage / "rawexd"
        exported, skipped = export_csv(
            translation_source, raw, args.translation_language,
            LANGUAGES[args.translation_language], args.table,
        )
        paths = csv_paths(raw)
        validation = argparse.Namespace(
            source=source, reference=None, examples=10, exclude_reference_table=[],
            language=args.language, table=args.table,
        )
        if validate(validation, sorted(paths), paths, report_path=stage / "validation.json"):
            raise FormatError("exported CSVs failed validation against the target archive")
        pages, replacements, fonts = build(
            source, stage / "patch", sorted(paths.items()), args.language,
            LANGUAGES[args.language], bool(args.table),
            font_dir=args.font_dir, target_version=version, notify=notify,
        )
        write_json(stage / "run.json", {
            "translation_version": translation_version, "target_version": version,
            "translation_language": args.translation_language, "target_language": args.language,
            "csv_sheets": exported, "unexported_sheets": skipped, "patched_pages": pages,
            "replaced_cells": replacements, "font_files": fonts,
        })
        stage.rename(output)
    print(f"{exported:,} CSVs, {pages:,} patched EXD pages and {fonts:,} font files in {output}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-file", type=Path, help="also record progress and errors to a UTF-8 log")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("validate", help="validate CSVs against game data without writing it")
    command.add_argument("--reference", type=Path, help="directory containing a known patched SqPack")
    command.add_argument(
        "--exclude-reference-table",
        action="append",
        default=[],
        metavar="TABLE",
        help="validate the sheet's CSV and game data without comparing it to the reference; repeat as needed",
    )
    command.add_argument("--examples", type=int, default=5, help="maximum examples per finding")
    command.add_argument("--json", action="store_true")
    command.add_argument("--simplify", action="store_true", help="validate the Simplified Chinese replacement text")
    builder = commands.add_parser("build", help="stage a text patch and optional fonts in a new directory")
    builder.add_argument("--output", required=True, type=Path)
    builder.add_argument("--font-only", action="store_true", help="stage fonts without requiring any CSVs")
    builder.add_argument("--simplify", action="store_true", help="convert replacement text to Simplified Chinese one character at a time")
    exporter = commands.add_parser("export", help="export UTF-8 text CSVs from game data")
    exporter.add_argument("--output", required=True, type=Path)
    automation = commands.add_parser("pipeline", help="export from one client and stage a patch for another")
    automation.add_argument("--translation-source", required=True, type=Path)
    automation.add_argument("--translation-language", required=True, choices=LANGUAGES)
    automation.add_argument("--output", required=True, type=Path)
    for subcommand in (builder, automation):
        subcommand.add_argument("--font-dir", type=Path, help="directory of optional .fdt and .tex font assets")
    for subcommand in (command, builder, exporter, automation):
        subcommand.add_argument("--source", required=True, type=Path, help="game installation or directory containing SqPack files")
        subcommand.add_argument("--language", required=subcommand is not builder, choices=LANGUAGES)
        subcommand.add_argument("--table", action="append", default=[], help="sheet name; repeat to select several")
    for subcommand in (command, builder):
        subcommand.add_argument("--csv-dir", type=Path, default=Path("resource/rawexd"))
        subcommand.add_argument("--exclude-table", action="append", default=[], help="skip a table or directory prefix; repeat as needed")
        subcommand.add_argument("--settings", type=Path, help="use the protection settings from this desktop settings file")
        subcommand.add_argument("--no-protection", action="store_true", help="apply CSVs without the protected table and column filters")
    installer = commands.add_parser("apply", help="verify and apply a package, preserving a backup")
    installer.add_argument("--package", type=Path, required=True)
    restorer = commands.add_parser("restore", help="restore a verified backup")
    restorer.add_argument("--legacy-backup", action="store_true", help="restore an append-only Java backup without a Python manifest")
    for subcommand in (installer, restorer):
        subcommand.add_argument("--game", type=Path, required=True)
        subcommand.add_argument("--backup", type=Path, required=True)
    desktop = commands.add_parser("gui", help="open the desktop CSV patch tool")
    desktop.add_argument("--settings", type=Path, default=Path("ffxiv-settings.json"))
    desktop.add_argument("--java-settings", type=Path, default=Path("conf/global.properties"))
    prepare_cmd = commands.add_parser("prepare-translation", help="convert and compare Simplified Chinese CSVs for review")
    inputs = prepare_cmd.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", type=Path, help="Simplified Chinese game installation")
    inputs.add_argument("--new-simplified", type=Path, help="new exported Simplified Chinese CSV directory")
    prepare_cmd.add_argument("--old-simplified", type=Path, help="previous source CSV directory")
    prepare_cmd.add_argument("--approved", type=Path, help="previous reviewed Traditional Chinese CSV directory")
    prepare_cmd.add_argument("--target", type=Path, help="unpatched Japanese-slot client for target-aware review rules")
    prepare_cmd.add_argument("--reviewed-overrides", type=Path, help="approved strings with exact source fingerprints")
    prepare_cmd.add_argument("--dictionaries", type=Path, default=Path("resource/nlpcn"))
    prepare_cmd.add_argument("--output", type=Path, required=True)
    prepare_cmd.add_argument("--table", action="append", default=[])
    finalize_cmd = commands.add_parser("finalize-translation", help="produce approved CSVs after manual review")
    finalize_cmd.add_argument("--review-run", type=Path, required=True)
    finalize_cmd.add_argument("--output", type=Path, required=True)
    finalize_cmd.add_argument("--target", type=Path, help="unpatched global client used to omit native Japanese and English text")
    finalize_cmd.add_argument("--language", choices=("ja", "en"), help="write a CSV set for only this target slot; requires --target")
    args = parser.parse_args()
    csv.field_size_limit(2**31 - 1)
    try:
        if args.log_file:
            logging.basicConfig(
                filename=args.log_file, encoding="utf-8", level=logging.INFO,
                format="%(asctime)s %(levelname)s %(message)s",
            )

        def notify(message):
            logging.info("%s", message)
            print(message, file=sys.stderr)

        if args.command == "gui":
            from .desktop import launch

            return launch(args.settings, args.java_settings)
        if args.command == "finalize-translation":
            count = finalize(args.review_run, args.output, target=args.target, language=args.language)
            print(f"Applied {count:,} review decisions.")
            return 0
        if args.command == "prepare-translation":
            options = {
                "previous": args.old_simplified, "approved": args.approved, "tables": args.table, "target": args.target,
                "reviewed_overrides": args.reviewed_overrides,
            }
            if args.source:
                source, version = game_data(args.source)
                if args.output.resolve().is_relative_to(source.resolve()):
                    raise FormatError("translation output must be outside the source archive")
                with TemporaryDirectory(dir=args.output.resolve().parent, prefix=".ffxiv-zh-source-") as work:
                    exported = Path(work) / "rawexd"
                    export_csv(source, exported, "chs", LANGUAGES["chs"], args.table)
                    counts = prepare(exported, args.output, args.dictionaries, source_version=version, **options)
            else:
                counts = prepare(args.new_simplified, args.output, args.dictionaries, **options)
            print(json.dumps(dict(counts), ensure_ascii=True, sort_keys=True))
            return 0
        if args.command == "apply":
            print(f"Applied {apply_patch(args.game, args.package, args.backup, notify=notify)} files.")
            return 0
        if args.command == "restore":
            print(f"Restored {restore_patch(args.game, args.backup, legacy=args.legacy_backup, notify=notify)} files.")
            return 0
        args.source, version = game_data(args.source)
        if args.command == "export":
            count, skipped = export_csv(
                args.source, args.output, args.language, LANGUAGES[args.language], args.table,
            )
            print(f"{count:,} CSVs exported; {len(skipped):,} sheets skipped.")
            return 0
        if args.command == "pipeline":
            return pipeline(args, args.source, version, notify)
        if args.command == "validate" and args.reference:
            args.reference, _ = game_data(args.reference)
        font_only = args.command == "build" and args.font_only
        if not font_only and args.language is None:
            parser.error("--language is required when building a text patch")
        paths = {} if font_only else csv_paths(args.csv_dir)
        protection = DEFAULT_PROTECTION
        if args.no_protection:
            protection = NO_PROTECTION
        elif args.settings is not None and not font_only:
            protection = read_settings(args.settings).patch_protection()
        tables = select_tables(paths, args.table, args.exclude_table, protection=protection)
        if args.command == "validate":
            if args.examples < 0:
                parser.error("--examples must be nonnegative")
            return validate(args, tables, paths, protection=protection)
        if not font_only and (missing := set(tables) - paths.keys()):
            raise FormatError(f"missing CSVs: {', '.join(sorted(missing))}")
        pages, replacements, fonts = build(
            args.source,
            args.output,
            [] if font_only else ((table, paths[table]) for table in tables),
            args.language,
            LANGUAGES.get(args.language, 0),
            bool(args.table),
            font_dir=args.font_dir,
            target_version=version,
            text=not font_only,
            simplify=args.simplify,
            notify=notify,
            protection=protection,
        )
        print(
            f"{pages:,} pages, {replacements:,} replacement cells and {fonts:,} font files "
            f"staged in {args.output.resolve()}"
        )
        return 0
    except ERRORS as error:
        if args.log_file:
            logging.exception("Command failed")
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
