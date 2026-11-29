"""Import reviewed text only when its source bytes and column identity agree."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .excel import check_payloads, encode_cell
from .selection import table_name
from .sqpack import FormatError


@dataclass(frozen=True)
class ReviewedDecision:
    column: str
    source_sha256: str
    action: str
    text: str | None
    result_sha256: str | None
    target_sha256: str | None
    source_offset: int | None
    alternate_source_sha256: str | None


def source_digest(text: str) -> str:
    return sha256(encode_cell(text)).hexdigest()


def read_overrides(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict) or document.get("format") != 1 or not isinstance(document.get("cells"), list):
        raise FormatError(f"{path}: invalid reviewed override file")
    by_table = {}
    for entry in document["cells"]:
        if not isinstance(entry, dict):
            raise FormatError(f"{path}: invalid reviewed override record")
        table, row, offset, column, digest, text = (
            entry.get(key) for key in ("table", "row", "offset", "column", "source_sha256", "text")
        )
        action = entry.get("action", "replace")
        result = entry.get("result_sha256")
        target = entry.get("target_sha256")
        source_offset = entry.get("source_offset")
        alternate_source = entry.get("alternate_source_sha256")
        if not (
            isinstance(table, str) and table_name(table)
            and type(row) is int and row >= 0 and type(offset) is int and offset >= 0
            and isinstance(column, str) and re.fullmatch(r"[0-9]+", column)
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
            and action in ("replace", "convert", "trim", "keep_target")
            and (isinstance(text, str) if action == "replace" else text is None)
            and (isinstance(result, str) and re.fullmatch(r"[0-9a-f]{64}", result)
                 if action in ("convert", "trim") else result is None)
            and (target is None or (action in ("keep_target", "replace", "convert") and isinstance(target, str)
                                   and re.fullmatch(r"[0-9a-f]{64}", target)))
            and ((source_offset is None and alternate_source is None) or (
                action == "convert" and type(source_offset) is int and source_offset >= 0
                and source_offset != offset and isinstance(alternate_source, str)
                and re.fullmatch(r"[0-9a-f]{64}", alternate_source)
            ))
        ):
            raise FormatError(f"{path}: invalid reviewed override record")
        table = table_name(table)
        rows = by_table.setdefault(table, {})
        key = row, offset
        if key in rows:
            raise FormatError(f"{path}: duplicate reviewed override for {table} row {row} offset {offset}")
        if text is not None:
            check_payloads(encode_cell(text))
        rows[key] = ReviewedDecision(column, digest, action, text, result, target, source_offset, alternate_source)
    return by_table
