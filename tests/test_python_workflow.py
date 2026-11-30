import json
from pathlib import Path
from shutil import copyfile
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ffxiv_patch.addon_titles import AddonTitle
from ffxiv_patch.embedded_text import translate_conditionals
from ffxiv_patch.excel import (
    CsvSheet, Sheet, build_exd, encode_cell, encode_packed_uint, exd_rows, export_cell,
    packed_uint, translated_page,
)
from ffxiv_patch.install import MANIFEST, PatchCancelled, apply_patch, file_hash, restore_patch
from ffxiv_patch.review_overrides import ReviewedDecision, source_digest
from ffxiv_patch.selection import select_tables
from ffxiv_patch.settings import load_settings, save_settings
from ffxiv_patch.simplified import Simplified
from ffxiv_patch.sqpack import ExdPack, FormatError, compressed_blocks, path_hash, read_texture
from ffxiv_patch.translation import Traditional, apply_reviewed_decision, finalize, omit_native_strings, prepare


class CsvTests(unittest.TestCase):
    def test_simplify_keeps_character_count_and_se_string_arguments(self):
        with TemporaryDirectory() as directory:
            dictionary = Path(directory) / "TSCharacters.txt"
            dictionary.write_text("設定\t设置中\n設\t设\n臺\t台\n灣\t台湾\n", encoding="utf-8")
            convert = Simplified(dictionary)
            opaque_argument = b"\xff\x04" + "臺".encode()
            branch = b"\xff\x04" + "臺".encode()
            frame = b"\x02\x08\x0b" + opaque_argument + branch + b"\x03"
            result = convert("設定臺灣".encode() + frame)
            expected_branch = b"\xff\x04" + "台".encode()
            self.assertEqual(result, "设定台灣".encode() + b"\x02\x08\x0b" + opaque_argument + expected_branch + b"\x03")
            self.assertEqual(len(convert.text("設定臺灣")), 4)

    def test_export_round_trip_preserves_payload_and_literal_hex_prefix(self):
        original = b" <hex:02100103> \r\n\x02\x10\x01\x03 "
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Sample.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                stream.write('key,0\r\n#,Name\r\noffset,0\r\nint32,str\r\n')
                stream.write(f'1,"{export_cell(original)}"\r\n')
            self.assertEqual(encode_cell(CsvSheet.read(path).cell(1, 0)), original)

    def test_exclusion_matches_a_path_component(self):
        tables = ["quest/a", "quest/001/b", "quest-extra", "addon"]
        self.assertEqual(select_tables(tables, excluded=["EXD/Quest", "Addon.csv"]), ["quest-extra"])

    def test_preserves_target_name_pool_and_staff_credits(self):
        tables = ["addon", "charamakename", "creditlisttext"]
        self.assertEqual(select_tables(tables), ["addon"])
        self.assertEqual(select_tables(tables, included=["CharamakeName", "CreditListText", "Addon"]), ["addon"])

    def test_quest_script_instruction_keeps_the_target_bytes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Quest.csv"
            path.write_text(
                "key,0,50,1\n#,Name,Instruction,Id\noffset,0,4,8\nint32,str,str,str\n"
                "1,translated,unwanted,quest_id\n", encoding="utf-8",
            )
            csv_sheet = CsvSheet.read(path)
            target = Sheet(12, 1, ((0, 0), (50, 4), (1, 8)), (0, 4, 8), (), ())
            source = build_exd({1: struct.pack(">3I", 0, 5, 12) + b"orig\0ACTOR0\0quest_id\0"})
            csv_sheet.exclude_protected_columns("quest", target)
            after, replacements = translated_page(source, target, csv_sheet)
            row = dict(exd_rows(after))[1]
            self.assertEqual(tuple(target.strings(row, target.string_offsets)), (b"translated", b"ACTOR0", b"quest_id"))
            self.assertEqual(replacements, 1)

    def test_completion_excludes_reading_but_keeps_text_and_lookup(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Completion.csv"
            path.write_text(
                "key,2,3,4\n#,LookupTable,Text,GroupTitle\noffset,8,0,4\nint32,str,str,str\n"
                "100,other_lookup,translated,yuyan.\n", encoding="utf-8",
            )
            csv_sheet = CsvSheet.read(path)
            target = Sheet(12, 1, ((2, 8), (3, 0), (4, 4)), (8, 0, 4), (), ())
            source = build_exd({100: struct.pack(">3I", 0, 5, 13) + b"text\0reading\0lookup\0"})
            csv_sheet.exclude_protected_columns("completion", target)
            after, replacements = translated_page(source, target, csv_sheet)
            row = dict(exd_rows(after))[100]
            self.assertEqual(tuple(target.strings(row, target.string_offsets)), (b"lookup", b"translated", b"reading"))
            self.assertEqual(replacements, 1)

    def test_customtalk_applies_csv_to_empty_target_options(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "CustomTalk.csv"
            path.write_text(
                "key,64\n#,MainOption\noffset,0\nint32,str\n1,新增\n2,翻譯\n", encoding="utf-8",
            )
            target = Sheet(4, 1, ((64, 0),), (0,), (), ())
            original = build_exd({1: b"\x00" * 5, 2: b"\x00" * 4 + b"old\0"})
            patched, replacements = translated_page(
                original, target, CsvSheet.read(path),
            )
            rows = dict(exd_rows(patched))
            self.assertEqual(next(target.strings(rows[1], (0,))).decode(), "新增")
            self.assertEqual(next(target.strings(rows[2], (0,))).decode(), "翻譯")
            self.assertEqual(replacements, 2)

    def test_customtalk_keeps_candidates_when_target_options_are_empty(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            filename = "CustomTalk.csv"
            (source / filename).write_text(
                "key,64\n#,MainOption\noffset,0\nint32,str\n1,进行谈话\n2,进行谈话\n",
                encoding="utf-8",
            )
            run = root / "run"
            with patch("ffxiv_patch.translation.target_strings") as target_strings:
                prepare(source, run, Path("resource/nlpcn"), target=root / "game")
                target_strings.assert_not_called()
            sheet = CsvSheet.read(run / "candidate" / filename)
            self.assertEqual(sheet.cell(1, 0), "進行談話")
            self.assertEqual(sheet.cell(2, 0), "進行談話")

            report_file = run / "review" / "CustomTalk.json"
            report = json.loads(report_file.read_text(encoding="utf-8"))
            for cell in report["cells"]:
                cell["decision"] = "candidate"
            report_file.write_text(json.dumps(report), encoding="utf-8")
            for language in ("ja", "en"):
                with patch("ffxiv_patch.translation.game_data", return_value=(root, None)), \
                     patch("ffxiv_patch.translation.ExdPack"), \
                     patch("ffxiv_patch.translation.pack_strings", side_effect=lambda *args: (
                         {} if args[2] == "ja" else {(1, 0): b"Small Talk"}
                     )):
                    finalize(run, root / language, target=root / "game", language=language)
                output = root / language / filename
                sheet = CsvSheet.read(output)
                self.assertEqual(sheet.cell(1, 0), "進行談話")
                self.assertEqual(sheet.cell(2, 0), "進行談話")

    def test_ktg_translation_excludes_reading_from_review_and_exd(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            filename = "KtgTypeWordTextData.csv"
            (source / filename).write_text(
                "key,0,1\n#,Word,Reading\noffset,0,4\nint32,str,str\n"
                "1,蒂法,DiFa\n", encoding="utf-8",
            )
            review_run = root / "review-run"
            prepare(source, review_run, Path("resource/nlpcn"))
            review_file = review_run / "review" / "KtgTypeWordTextData.json"
            review = json.loads(review_file.read_text(encoding="utf-8"))
            self.assertEqual([cell["offset"] for cell in review["cells"]], [0])
            review["cells"][0]["decision"] = "candidate"
            review_file.write_text(json.dumps(review), encoding="utf-8")
            approved = root / "approved"
            finalize(review_run, approved)
            self.assertEqual(tuple(CsvSheet.read(approved / filename).string_columns), (0,))

            target = Sheet(8, 1, ((0, 0), (1, 4)), (0, 4), (), ())
            original = build_exd({1: struct.pack(">2I", 0, 4) + b"old\0reading\0"})
            stale_csv = CsvSheet.read(source / filename)
            stale_csv.exclude_protected_columns("ktgtypewordtextdata", target)
            patched, replacements = translated_page(original, target, stale_csv)
            row = dict(exd_rows(patched))[1]
            self.assertEqual(tuple(target.strings(row, target.string_offsets)), ("蒂法".encode(), b"reading"))
            self.assertEqual(replacements, 1)

    def test_portable_csv_blanks_native_text_and_keeps_shared_han_translation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Addon.csv"
            path.write_text(
                "key,0\n#,Text\noffset,0\nint32,str\n1,コンフィグ\n2,神羅\n3,42\n4,設定分享\n",
                encoding="utf-8",
            )
            japanese = {(1, 0): "コンフィグ".encode(), (2, 0): "神羅".encode(), (3, 0): b"42"}
            english = {(1, 0): b"Configuration", (2, 0): b"Shinra", (3, 0): b"42"}
            changes = {}
            with patch("ffxiv_patch.translation.pack_strings", side_effect=[japanese, english]):
                omit_native_strings(object(), "addon", CsvSheet.read(path), changes)
            self.assertEqual(changes, {(1, 0): "", (3, 0): ""})

    def test_java_settings_import_and_save(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "global.properties"
            legacy.write_text(
                r"GamePath=G\:\\SquareEnix" + "\nSLanguage=EN\nReplaText=0\n"
                "ReplaFont=1\nSkipFiles=exd/quest|exd/Addon\n",
                encoding="ascii",
            )
            native = root / "settings.json"
            settings = load_settings(native, legacy)
            self.assertEqual(settings.game, "G:\\SquareEnix")
            self.assertEqual(settings.exclusions, ("quest", "addon"))
            self.assertFalse(settings.text)
            self.assertTrue(settings.font)
            self.assertIn("charamakename", settings.patch_protection().tables)
            self.assertTrue(settings.patch_protection().blocks_column("completion", 4))
            save_settings(native, settings)
            self.assertEqual(load_settings(native, legacy).language, "en")

    def test_patch_protection_settings_override_the_scope_and_keep_manual_exclusions(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "settings.json"
            config = {
                "protected_tables": ["EXD/Addon"],
                "protected_columns": {"EXD/Completion.csv": [4]},
                "exclusions": ["weburl"],
            }
            path.write_text(json.dumps(config), encoding="utf-8")
            settings = load_settings(path, root / "global.properties")
            protection = settings.patch_protection()
            tables = ["addon", "charamakename", "weburl"]
            self.assertEqual(select_tables(tables, excluded=settings.exclusions, protection=protection), ["charamakename"])
            self.assertTrue(protection.blocks_column("completion", 4))
            self.assertFalse(protection.blocks_column("completion", 2))
            config["protection_enabled"] = False
            path.write_text(json.dumps(config), encoding="utf-8")
            settings = load_settings(path, root / "global.properties")
            protection = settings.patch_protection()
            self.assertEqual(select_tables(tables, excluded=settings.exclusions, protection=protection), ["addon", "charamakename"])
            self.assertFalse(protection.blocks_column("completion", 4))
            save_settings(path, settings)
            self.assertEqual(load_settings(path, root / "global.properties").protected_columns, config["protected_columns"])


class ArchiveTests(unittest.TestCase):
    def test_index2_can_read_model_blocks_with_java_layout(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = "chara/model.mdl"
            index = bytearray(56)
            index[:6] = b"SqPack"
            struct.pack_into("<III", index, 12, 24, 0, 2)
            struct.pack_into("<II", index, 32, 48, 8)
            struct.pack_into("<II", index, 48, path_hash(path), 0)
            (root / "0a0000.win32.index2").write_bytes(index)
            data = b"model fixture"
            block, _ = next(compressed_blocks(data))
            header = bytearray(256)
            struct.pack_into("<6I", header, 0, len(header), 3, 68 + len(data), 0, 0, 0)
            struct.pack_into("<H", header, 24 + 154, 1)
            struct.pack_into("<HH", header, 24 + 176, 2, 3)
            struct.pack_into("<H", header, 208, len(block))
            (root / "0a0000.win32.dat0").write_bytes(header + block)
            with ExdPack(root, index2=True) as pack:
                self.assertEqual(pack.read(path), struct.pack("<HH64x", 2, 3) + data)

    def test_texture_mips_are_placed_at_the_decoded_offsets(self):
        header = bytearray(128)
        tex = bytearray(80)
        struct.pack_into("<2I", tex, 28, 80, 84)
        struct.pack_into("<5I", header, 24, 80, 128, 4, 0, 1)
        struct.pack_into("<5I", header, 44, 208, 128, 2, 1, 1)
        struct.pack_into("<2H", header, 64, 128, 128)
        archive = header + tex
        result = read_texture(
            lambda offset, length: archive[offset : offset + length],
            {80: b"abcd", 208: b"ef"}.__getitem__,
            0, 128, 86, 2,
        )
        self.assertEqual(result, tex + b"abcdef")


class TranslationTests(unittest.TestCase):
    def test_review_actions_use_verified_conversion_and_target(self):
        converter = Traditional(Path("resource/nlpcn"))
        source, result = "银狼革地图", "銀狼革地圖（G16）"
        target = "銀狼革の地図".encode()
        decision = ReviewedDecision(
            "0", source_digest(source), "convert", None, source_digest(result),
            source_digest(target.decode()), None, None,
        )
        self.assertEqual(apply_reviewed_decision(decision, source, converter, target), result)
        self.assertIsNone(apply_reviewed_decision(decision, source, converter, b"different target"))
        self.assertIsNone(apply_reviewed_decision(decision, "狞豹革地图", converter, target))

    def test_term_rules_keep_the_red_mage_skill_series_consistent(self):
        converter = Traditional(Path("resource/nlpcn"))
        self.assertEqual(
            converter.cell("魔划圆斩·一段、魔划圆斩·二段、魔划圆斩·三段"),
            "魔劃圓斬·一段、魔劃圓斬·二段、魔劃圓斬·三段",
        )
        self.assertEqual(
            converter.normalize_approved("魔劃圓斬·參段<hex:02100103>別技·參段 借りる"),
            "魔劃圓斬·三段<hex:02100103>別技·參段 借りる",
        )
        self.assertEqual(converter.text("別技·三段"), "別技·參段")
        self.assertEqual(converter.text("寄叶五三式、寄叶五参式"), "寄葉五三式、寄葉五三式")
        self.assertEqual(
            converter.text("成功解读银狼革地图。狞豹革地图"),
            "成功解讀銀狼革地圖（G16）。獰豹革地圖（G17）",
        )
        self.assertEqual(converter.normalize_approved("銀狼革地圖（G16）"), "銀狼革地圖（G16）")

    def test_reviewed_override_is_bound_to_source_and_column(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "Achievement.csv").write_text(
                "key,0\n#,Name\noffset,0\nint32,str\n1,地图\n2,新地图\n", encoding="utf-8",
            )
            overrides = root / "reviewed.json"
            overrides.write_text(json.dumps({"format": 1, "cells": [
                {"table": "Achievement", "row": row, "offset": 0, "column": "0",
                 "source_sha256": source_digest("地图"), "text": "地圖（G16）"}
                for row in (1, 2)
            ]}), encoding="utf-8")
            run = root / "review"
            counts = prepare(source, run, Path("resource/nlpcn"), reviewed_overrides=overrides)
            self.assertEqual(counts["reviewed_overrides"], 1)
            self.assertEqual(counts["stale_reviewed_overrides"], 1)
            sheet = CsvSheet.read(run / "candidate" / "Achievement.csv")
            self.assertEqual([sheet.cell(row, 0) for row in (1, 2)], ["地圖（G16）", "新地圖"])
            review = json.loads((run / "review" / "Achievement.json").read_text(encoding="utf-8"))
            self.assertEqual(review["cells"][0]["reason"], "stale_reviewed_override")

    def test_embedded_conditional_translates_only_display_literals(self):
        def frame(kind, body):
            return bytes([2, kind]) + encode_packed_uint(len(body)) + body + b"\x03"

        def literal(text):
            return b"\xff" + encode_packed_uint(len(text)) + text

        selector = b"\xe8\x03"
        control = frame(0x29, literal("简".encode()))
        source = frame(0x09, selector + literal("状态".encode() + control) + literal(b""))
        replacement = "狀態已準備".encode() * 16
        output = translate_conditionals(source, lambda s: s.replace("状态", "狀態已準備" * 16))
        self.assertEqual(output, frame(0x09, selector + literal(replacement + control) + literal(b"")))
        self.assertEqual(packed_uint(encode_packed_uint(0x120080), 0), (0x120080, 3))
        unsupported = frame(0x09, b"\xec" + literal("状态".encode()))
        self.assertEqual(translate_conditionals(unsupported, lambda s: s.replace("状态", "狀態")), unsupported)

    def test_addon_title_preserves_english_and_moves_previous_translation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = {
                "old": "144,\n145,任务计时\n185,\n186,传送\n201,交易\n202,\n",
                "new": "144,\n145,任务计时\n185,\n186,传送设置\n201,交易\n202,\n",
                "approved": "144,\n145,任務計時表\n185,傳送\n186,TELEPORT\n201,TRADE\n202,交易\n",
            }
            for name, rows in data.items():
                folder = root / name
                folder.mkdir()
                (folder / "Addon.csv").write_text(
                    "key,0\n#,Text\noffset,0\nint32,str\n" + rows, encoding="utf-8",
                )
            titles = {
                145: AddonTitle(145, 144, "CONTENT TIMERS", "コンテンツタイマー"),
                186: AddonTitle(186, 185, "TELEPORT", "テレポ"),
            }
            run = root / "run"
            matches = {"matched_pairs": 2, "skipped_pairs": [{"main_row": 201, "subtitle_row": 202}]}
            with patch("ffxiv_patch.translation.match_titles", return_value=(titles, matches)):
                counts = prepare(
                    root / "new", run, Path("resource/nlpcn"),
                    previous=root / "old", approved=root / "approved", target=root / "game",
                )
            sheet = CsvSheet.read(run / "candidate" / "Addon.csv")
            self.assertEqual(counts["addon_subtitles"], 2)
            self.assertEqual([sheet.cell(row, 0) for row in (144, 145, 185, 186)],
                             ["任務計時表", "", "傳送設定", ""])
            report = json.loads((run / "review" / "Addon.json").read_text(encoding="utf-8"))
            self.assertEqual([(c["row"], c.get("simplified_source_row"), c["reason"]) for c in report["cells"]],
                             [(185, 186, "changed"), (201, None, "addon_title_layout"), (202, None, "addon_title_layout")])
            self.assertEqual([sheet.cell(row, 0) for row in (201, 202)], ["", ""])
            raw = CsvSheet.read(run / "source" / "Addon.csv")
            self.assertEqual(raw.cell(186, 0), "传送设置")

    def test_npcyell_column_renumbering_keeps_only_unchanged_approvals(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = {
                "old": (11, "1,怒发冲天！\n2,什么？\n3,\n"),
                "new": (13, "1,怒发冲天！\n2,什么哥布？\n3,0\n"),
                "approved": (11, "1,怒髮沖天！\n2,什麼？\n3,\n"),
            }
            for name, (column, rows) in data.items():
                folder = root / name
                folder.mkdir()
                (folder / "NpcYell.csv").write_text(
                    f"key,{column}\n#,Text\noffset,0\nint32,str\n{rows}", encoding="utf-8",
                )
            run = root / "run"
            counts = prepare(root / "new", run, Path("resource/nlpcn"),
                             previous=root / "old", approved=root / "approved")
            report = json.loads((run / "review" / "NpcYell.json").read_text(encoding="utf-8"))
            sheet = CsvSheet.read(run / "candidate" / "NpcYell.csv")
            self.assertEqual(counts, {"retained_approved": 1, "changed": 2})
            self.assertEqual(sheet.cell(1, 0), "怒髮沖天！")
            self.assertEqual([(cell["row"], cell["candidate"]) for cell in report["cells"]],
                             [(2, "什麼哥布？"), (3, "0")])

    def test_follows_old_approval_and_requires_review_of_changes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = {
                "old": "1,将军\n2,结束\n4,将军\n5,_rsv_5_-1_4_0_0_SE2DC5B04_EE2DC5B04\n",
                "new": "1,将军\n2,开始<hex:02100103>结束\n3,结束\n5,_rsv_5_-1_4_0_0_SE2DC5B04_EE2DC5B04\n",
                "last": "1,人工定稿\n2,上一版\n4,已刪除\n5,舊翻譯\n",
            }
            for kind, cells in data.items():
                folder = root / kind
                folder.mkdir()
                (folder / "Achievement.csv").write_text(
                    "key,0\n#,Name\noffset,0\nint32,str\n" + cells, encoding="utf-8",
                )
            review = root / "review-run"
            approved = root / "approved"
            counts = prepare(root / "new", review, Path("resource/nlpcn"),
                             previous=root / "old", approved=root / "last")
            self.assertEqual(counts, {
                "retained_approved": 1, "changed": 1, "added": 1, "removed_from_selected_tables": 1,
                "runtime_placeholders": 1,
            })
            self.assertTrue(CsvSheet.read(review / "source" / "Achievement.csv").cell(5, 0).startswith("_rsv_"))
            with self.assertRaisesRegex(FormatError, "needs a review decision"):
                finalize(review, approved)
            self.assertFalse(approved.exists())
            report = review / "review" / "Achievement.json"
            payload = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(payload["removed"][0]["row"], 4)
            for cell in payload["cells"]:
                cell["decision"] = "candidate" if cell["row"] == 2 else {"text": "手動新詞"}
            report.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(finalize(review, approved), 2)
            sheet = CsvSheet.read(approved / "Achievement.csv")
            self.assertEqual(sheet.cell(1, 0), "人工定稿")
            self.assertEqual(sheet.cell(2, 0), "開始<hex:02100103>結束")
            self.assertEqual(sheet.cell(3, 0), "手動新詞")
            self.assertEqual(sheet.cell(5, 0), "")


class InstallTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.game = root / "client"
        self.archive = self.game / "game" / "sqpack" / "ffxiv"
        self.archive.mkdir(parents=True)
        self.version = self.game / "game" / "ffxivgame.ver"
        self.version.write_text("test-version", encoding="utf-8")
        self.package = root / "package"
        self.package.mkdir()
        self.backup = root / "backup"
        self.names = ["0a0000.win32.dat0", "0a0000.win32.index"]
        files = {}
        for name in self.names:
            (self.archive / name).write_bytes(b"stock")
            (self.package / name).write_bytes(b"patched")
            files[name] = {
                "before": file_hash(self.archive / name),
                "after": file_hash(self.package / name),
            }
        (self.package / MANIFEST).write_text(
            json.dumps({"format": 1, "version": "test-version", "files": files}),
            encoding="utf-8",
        )

    def test_resume_apply_and_restore_without_overwriting_the_backup(self):
        with patch("ffxiv_patch.install.replace_files", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                apply_patch(self.game, self.package, self.backup)
        copyfile(self.package / self.names[0], self.archive / self.names[0])
        with self.assertRaises(PatchCancelled):
            apply_patch(self.game, self.package, self.backup, confirm_reapply=lambda _switching: False)
        self.assertEqual((self.archive / self.names[1]).read_bytes(), b"stock")
        self.assertEqual((self.backup / self.names[0]).read_bytes(), b"stock")
        self.assertEqual(apply_patch(self.game, self.package, self.backup, confirm_reapply=lambda _switching: True), 1)
        self.assertEqual(apply_patch(self.game, self.package, self.backup), 0)
        self.assertEqual(restore_patch(self.game, self.backup), 2)
        self.assertEqual(restore_patch(self.game, self.backup), 0)
        for name in self.names:
            self.assertEqual((self.archive / name).read_bytes(), b"stock")
            self.assertEqual((self.backup / name).read_bytes(), b"stock")

    def test_apply_rejects_wrong_version_or_changed_installation(self):
        self.version.write_text("different-version", encoding="utf-8")
        with self.assertRaisesRegex(FormatError, "game version"):
            apply_patch(self.game, self.package, self.backup)
        self.version.write_text("test-version", encoding="utf-8")
        (self.archive / self.names[1]).write_bytes(b"unknown")
        with self.assertRaisesRegex(FormatError, "SHA-256"):
            apply_patch(self.game, self.package, self.backup)
        self.assertFalse(self.backup.exists())
        self.assertEqual((self.archive / self.names[0]).read_bytes(), b"stock")

    def test_confirmed_switch_reuses_stock_backup_and_remains_restorable(self):
        apply_patch(self.game, self.package, self.backup)
        next_package = self.package.with_name("next")
        next_package.mkdir()
        manifest = json.loads((self.package / MANIFEST).read_text(encoding="utf-8"))
        for name in self.names:
            (next_package / name).write_bytes(b"second patch")
            manifest["files"][name]["after"] = file_hash(next_package / name)
        (next_package / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        prompts = []

        def confirm(switching):
            prompts.append(switching)
            return len(prompts) > 1

        with self.assertRaises(PatchCancelled):
            apply_patch(self.game, next_package, self.backup, confirm_reapply=confirm)
        self.assertEqual((self.archive / self.names[0]).read_bytes(), b"patched")
        self.assertEqual(apply_patch(self.game, next_package, self.backup, confirm_reapply=confirm), 2)
        self.assertEqual(prompts, [True, True])
        self.assertEqual(restore_patch(self.game, self.backup), 2)
        for name in self.names:
            self.assertEqual((self.archive / name).read_bytes(), b"stock")
            self.assertEqual((self.backup / name).read_bytes(), b"stock")
