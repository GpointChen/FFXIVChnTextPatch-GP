"""Read EXH schemas, EXD rows, and the SaintCoinach CSV format."""

import csv
from dataclasses import dataclass
import io
from pathlib import Path
import re
import struct

from .sqpack import FormatError


@dataclass(frozen=True)
class Sheet:
    fixed_size: int
    variant: int
    string_columns: tuple[tuple[int, int], ...]
    string_offsets: tuple[int, ...]
    pages: tuple[int, ...]
    languages: tuple[int, ...]

    @classmethod
    def read(cls, data: bytes):
        if len(data) < 32 or data[:6] != b"EXHF\x00\x03":
            raise FormatError("invalid EXH header")
        fixed_size, column_count, page_count, language_count = struct.unpack_from(
            ">4H", data, 6
        )
        variant = struct.unpack_from(">H", data, 16)[0]
        page_start = 32 + column_count * 4
        language_start = page_start + page_count * 8
        if language_start + language_count * 2 > len(data):
            raise FormatError("truncated EXH table")
        columns = tuple(
            (index, offset)
            for index, (kind, offset) in enumerate(struct.iter_unpack(">HH", data[32:page_start]))
            if kind == 0
        )
        offsets = tuple(offset for _, offset in columns)
        if any(offset + 4 > fixed_size for offset in offsets):
            raise FormatError("EXH string pointer lies outside the fixed row")
        pages = tuple(
            page
            for page, _ in struct.iter_unpack(">II", data[page_start:language_start])
        )
        languages = tuple(data[language_start : language_start + language_count * 2 : 2])
        return cls(fixed_size, variant, columns, offsets, pages, languages)

    def strings(self, row: memoryview, offsets: tuple[int, ...]):
        if len(row) < self.fixed_size:
            raise FormatError("EXD row is shorter than the EXH fixed size")
        strings = bytes(row[self.fixed_size :])
        for offset in offsets:
            pointer = struct.unpack_from(">I", row, offset)[0]
            end = strings.find(b"\0", pointer)
            if end < 0:
                raise FormatError(f"unterminated EXD string at column offset {offset}")
            yield strings[pointer:end]


def exd_rows(data: bytes):
    if len(data) < 32 or data[:6] != b"EXDF\x00\x02":
        raise FormatError("invalid EXD header")
    table_size, data_size = struct.unpack_from(">II", data, 8)
    data_start = 32 + table_size
    data_end = data_start + data_size
    if table_size % 8 or data_end > len(data):
        raise FormatError("invalid EXD row table")
    view = memoryview(data)
    seen = set()
    for key, offset in struct.iter_unpack(">II", view[32:data_start]):
        if key in seen or offset < data_start or offset + 6 > data_end:
            raise FormatError(f"invalid EXD row entry for {key}")
        seen.add(key)
        size, count = struct.unpack_from(">IH", view, offset)
        payload = offset + 6
        if count != 1 or payload + size > data_end:
            raise FormatError(f"invalid EXD single row {key}")
        yield key, view[payload : payload + size]


def build_exd(rows: dict[int, bytes]) -> bytes:
    table = bytearray()
    body = bytearray()
    data_start = 32 + len(rows) * 8
    for key, row in sorted(rows.items()):
        table.extend(struct.pack(">II", key, data_start + len(body)))
        body.extend(struct.pack(">IH", len(row), 1))
        body.extend(row)
    header = struct.pack(">4sHHII16x", b"EXDF", 2, 0, len(table), len(body))
    return b"".join((header, table, body))


@dataclass
class CsvSheet:
    string_columns: dict[int, int]
    rows: dict[int, list[str]]
    has_subrows: bool
    duplicate_keys: list[str]
    irregular_widths: list[int]
    headers: tuple

    def cell(self, key: int, offset: int) -> str:
        row = self.rows.get(key)
        index = self.string_columns.get(offset)
        return row[index] if row is not None and index is not None else ""

    @classmethod
    def read(cls, path: Path):
        with io.StringIO(path.read_text(encoding="utf-8-sig")) as stream:
            reader = csv.reader(stream, skipinitialspace=True, strict=True)
            key, names, offsets, types = (next(reader, []) for _ in range(4))
            if (
                not key
                or key[0] != "key"
                or names[:1] != ["#"]
                or offsets[:1] != ["offset"]
                or types[:1] != ["int32"]
                or len(key) != len(offsets)
                or len(key) != len(types)
            ):
                raise FormatError("invalid SaintCoinach CSV headers")
            columns = {}
            for index, (offset, kind) in enumerate(zip(offsets[1:], types[1:]), 1):
                if not offset.isascii() or not offset.isdecimal():
                    raise FormatError(f"invalid CSV column offset at column {index + 1}")
                if kind in {"str", "string"}:
                    offset = int(offset)
                    if offset in columns:
                        raise FormatError(f"duplicate CSV string offset {offset}")
                    columns[offset] = index
            string_indices = set(columns.values())
            rows = {}
            has_subrows = False
            seen = set()
            duplicate_keys = []
            irregular_widths = []
            while True:
                start = stream.tell()
                row = next(reader, None)
                if row is None:
                    break
                if not row:
                    continue
                if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", row[0].strip(" \t")):
                    raise FormatError(f"invalid CSV record ending on line {reader.line_num}")
                if len(row) != len(key):
                    irregular_widths.append(reader.line_num)
                    row = (row + [""] * (len(key) - len(row)))[:len(key)]
                padded = {
                    index for index in string_indices if row[index] != row[index].strip(" \t")
                }
                if padded:
                    end = stream.tell()
                    stream.seek(start)
                    record = stream.read(end - start)
                    for index, field in enumerate(CSV_FIELD.finditer(record)):
                        if index in padded and field["quoted"] is None:
                            row[index] = row[index].strip(" \t")
                row_key = tuple(map(int, row[0].split(".")))
                if row_key in seen:
                    duplicate_keys.append(f"{row[0]} on line {reader.line_num}")
                seen.add(row_key)
                if len(row_key) == 1:
                    rows[row_key[0]] = row
                else:
                    has_subrows = True
        return cls(columns, rows, has_subrows, duplicate_keys, irregular_widths, (key, names, offsets, types))

    def column_key(self, offset: int) -> str:
        return self.headers[0][self.string_columns[offset]]

    def exclude_protected_columns(self, table: str, target: Sheet | None = None):
        if table.lower() not in PROTECTED_COLUMNS:
            return
        blocked_offsets = {
            offset for index, offset in target.string_columns if is_protected_column(table, index)
        } if target else set()
        self.string_columns = {
            offset: position for offset, position in self.string_columns.items()
            if offset not in blocked_offsets and not is_protected_column(table, self.column_key(offset))
        }


def write_string_csv(path: Path, sheet: CsvSheet, overrides=None, *, unquoted_empty=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    indices = tuple(sheet.string_columns.values())
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        for header in sheet.headers:
            writer.writerow([header[0], *(header[i] if i < len(header) else "" for i in indices)])
        writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
        for key, row in sheet.rows.items():
            cells = (
                overrides.get((key, offset), row[index]) if overrides is not None else row[index]
                for offset, index in sheet.string_columns.items()
            )
            if unquoted_empty:
                # Univocity's CSV reader treats an unquoted empty field as null.
                fields = ['"' + value.replace('"', '""') + '"' if value else "" for value in cells]
                stream.write(",".join([str(key), *fields]) + "\r\n")
            else:
                writer.writerow([key, *cells])


# Python's CSV reader removes the quotes. Inspect the original record when a
# string has boundary whitespace because Univocity trims unquoted fields.
CSV_FIELD = re.compile(r'(?:^|,)(?: *(?P<quoted>"(?:[^"]|"")*")|[^,\n]*)')
HEX_TAG = re.compile(r"<hex:((?:[0-9a-fA-F]{2})+)>")


def encode_cell(text: str) -> bytes:
    output = bytearray()
    position = 0
    while (opening := text.find("<hex:", position)) >= 0:
        output.extend(text[position:opening].encode("utf-8"))
        match = HEX_TAG.match(text, opening)
        if match is None:
            raise FormatError(f"invalid hex tag at character {opening + 1}")
        output.extend(bytes.fromhex(match[1]))
        position = match.end()
    output.extend(text[position:].encode("utf-8"))
    data = bytes(output)
    if b"\0" in data:
        raise FormatError("embedded null byte in string")
    return data


def packed_uint(data: bytes, position: int) -> tuple[int, int]:
    if position >= len(data):
        raise FormatError("missing packed integer")
    marker = data[position]
    position += 1
    if 1 <= marker < 0xD0:
        return marker - 1, position
    if not 0xF0 <= marker < 0xFF:
        raise FormatError(f"invalid packed integer marker at byte {position - 1}")
    mask = (marker + 1) & 15
    value = 0
    for shift in (24, 16, 8, 0):
        if mask & (1 << (shift // 8)):
            if position >= len(data):
                raise FormatError("truncated packed integer")
            value |= data[position] << shift
            position += 1
    return value, position


def encode_packed_uint(value: int) -> bytes:
    if value < 0xCF:
        return bytes([value + 1])
    mask = 0
    parts = bytearray()
    for shift in (24, 16, 8, 0):
        if part := (value >> shift) & 255:
            mask |= 1 << (shift // 8)
            parts.append(part)
    return bytes([0xEF + mask]) + parts


def payload_spans(data: bytes):
    position = 0
    while (start := data.find(b"\x02", position)) >= 0:
        length_at = start + 2
        length, body_at = packed_uint(data, length_at)
        end = body_at + length
        if end >= len(data) or data[end] != 3:
            raise FormatError(f"payload length or terminator mismatch at byte {start}")
        position = end + 1
        yield start, position


def check_payloads(data: bytes):
    for _ in payload_spans(data):
        pass


def export_cell(data: bytes) -> str:
    def decode_plain(value):
        return value.decode("utf-8").replace("<hex:", "<hex:3C>hex:").replace("\r", "<hex:0D>")

    chunks = []
    position = 0
    for start, end in payload_spans(data):
        chunks.append(decode_plain(data[position:start]))
        chunks.append(f"<hex:{data[start:end].hex().upper()}>")
        position = end
    chunks.append(decode_plain(data[position:]))
    return "".join(chunks)


def translated_page(data: bytes, sheet: Sheet, csv_sheet: CsvSheet, preserve_empty=(), *, convert=None) -> tuple[bytes, int]:
    rows = {}
    replacements = 0
    for key, row in exd_rows(data):
        fixed = bytearray(row[:sheet.fixed_size])
        pool = bytearray()
        for offset, original in zip(sheet.string_offsets, sheet.strings(row, sheet.string_offsets)):
            location = csv_sheet.cell(key, offset)
            translation = original
            if location and (original or offset not in preserve_empty):
                try:
                    translation = encode_cell(location)
                    check_payloads(translation)
                    if convert is not None:
                        translation = convert(translation)
                        check_payloads(translation)
                except FormatError as error:
                    raise FormatError(f"row {key} offset {offset}: {error}") from error
                replacements += translation != original
            struct.pack_into(">I", fixed, offset, len(pool))
            pool.extend(translation)
            pool.append(0)
        row_size = len(fixed) + len(pool)
        rows[key] = b"".join((fixed, pool, bytes(4 - row_size % 4)))
    return build_exd(rows), replacements


# Preserve script instruction names and language-specific reading fields.
# Use EXH column ordinals to identify these fields across byte-offset changes.
PROTECTED_COLUMNS = {
    "quest": frozenset(map(str, range(50, 100))),
    "customtalk": frozenset(map(str, range(3, 33))),
    "completion": frozenset({"2", "4"}),
    "ktgtypewordtextdata": frozenset({"1"}),
    "aetheryte": frozenset({"17"}),
    "classjob": frozenset({"30"}),
}


def is_protected_column(table: str, index: int | str) -> bool:
    return str(index).strip() in PROTECTED_COLUMNS.get(table.lower(), ())


def preserve_empty_offsets(table: str, sheet: Sheet) -> tuple[int, ...]:
    if table.lower() == "customtalk":
        return tuple(offset for index, offset in sheet.string_columns if index == 64)
    return ()
