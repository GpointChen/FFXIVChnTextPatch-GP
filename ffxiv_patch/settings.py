"""Persistent desktop settings and import of the Java CSV configuration."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .selection import LANGUAGES, table_name
from .sqpack import FormatError


@dataclass(frozen=True)
class Settings:
    game: str = ""
    language: str = "ja"
    csv_dir: str = "resource/rawexd"
    font_dir: str = "resource/font"
    backup: str = "backup"
    text: bool = True
    font: bool = True
    exclusions: tuple[str, ...] = ()
    package: str = ""
    input_mode: str = "csv"
    simplify: bool = False


def java_settings(path: Path) -> Settings:
    if not path.is_file():
        return Settings()
    raw = path.read_bytes().decode("latin-1")

    def unescape(value):
        return re.sub(
            r"\\(?:u([0-9a-fA-F]{4})|(.))",
            lambda m: chr(int(m[1], 16)) if m[1] else {
                "t": "\t", "r": "\r", "n": "\n", "f": "\f",
            }.get(m[2], m[2]),
            value,
        )

    values = {}
    for line in raw.splitlines():
        if line.lstrip().startswith(("#", "!")):
            continue
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = unescape(value.lstrip())
    language = values.get("SLanguage", "JA").lower()
    mode = values.get("FLanguage", "CSV").upper()
    return Settings(
        game=values.get("GamePath", ""),
        language=language if language in LANGUAGES else "ja",
        text=values.get("ReplaText", "1") == "1" and mode == "CSV",
        font=values.get("ReplaFont", "1") == "1",
        exclusions=tuple(filter(None, (table_name(x) for x in values.get("SkipFiles", "").split("|")))),
    )


def load_settings(path: Path, java_path: Path):
    if not path.exists():
        return java_settings(java_path)
    value = json.loads(path.read_text(encoding="utf-8"))
    try:
        data = Settings(**value)
        if (
            data.language not in LANGUAGES
            or any(not isinstance(item, str) for item in (data.game, data.csv_dir, data.font_dir, data.backup, data.package))
            or data.input_mode not in ("csv", "package")
            or not isinstance(data.text, bool)
            or not isinstance(data.font, bool)
            or not isinstance(data.simplify, bool)
            or not isinstance(data.exclusions, (list, tuple))
            or any(not isinstance(item, str) for item in data.exclusions)
        ):
            raise TypeError
        return data
    except TypeError as error:
        raise FormatError(f"{path}: invalid desktop settings") from error


def save_settings(path: Path, settings: Settings):
    with NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as file:
        temp = Path(file.name)
        json.dump(asdict(settings), file, ensure_ascii=False, indent=2)
        file.write("\n")
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
