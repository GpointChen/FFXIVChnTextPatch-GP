"""Length-preserving Chinese character conversion for translated game text."""

from pathlib import Path
import sys

from .embedded_text import translate_conditionals


class Simplified:
    def __init__(self, dictionary: Path | None = None):
        if dictionary is None:
            root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
            dictionary = root / "resource" / "opencc" / "TSCharacters.txt"
        characters = {}
        for line in dictionary.read_text(encoding="utf-8-sig").splitlines():
            if not line or line.startswith("#"):
                continue
            source, _, alternatives = line.partition("\t")
            if len(source) != 1:
                continue
            target = next((item for item in alternatives.split() if len(item) == 1), None)
            if target is not None:
                characters[source] = target
        self.characters = str.maketrans(characters)

    def text(self, value: str) -> str:
        return value.translate(self.characters)

    def __call__(self, value: bytes) -> bytes:
        return translate_conditionals(value, self.text)
