"""Translate display branches of SeString conditionals while keeping arguments intact."""

from .excel import encode_packed_uint, packed_uint, payload_spans
from .sqpack import FormatError


# IF, SWITCH and IFEQ have leading conditions followed by display branches.
CONDITIONAL_ARGS = {0x08: 1, 0x09: 1, 0x0C: 2}


def expression_end(data: bytes, start: int, depth: int = 0) -> int:
    if depth == 24 or start >= len(data):
        raise FormatError("unsupported SeString expression")
    marker = data[start]
    position = start + 1
    if 1 <= marker < 0xE0:
        return position
    if 0xE0 <= marker <= 0xE5:
        left = expression_end(data, position, depth + 1)
        return expression_end(data, left, depth + 1)
    if 0xE8 <= marker <= 0xEB:
        return expression_end(data, position, depth + 1)
    if marker == 0xFF:
        length, position = packed_uint(data, position)
        if position + length <= len(data):
            return position + length
    if 0xF0 <= marker < 0xFF:
        return packed_uint(data, start)[1]
    raise FormatError("unsupported or truncated SeString expression")


def translate_conditionals(data: bytes, translate, depth: int = 0) -> bytes:
    output = bytearray()
    position = 0
    for start, end in payload_spans(data):
        output.extend(translate(data[position:start].decode("utf-8")).encode("utf-8"))
        frame = data[start:end]
        if frame[1] in CONDITIONAL_ARGS and depth < 24:
            frame = translate_branches(frame, translate, depth)
        output.extend(frame)
        position = end
    output.extend(translate(data[position:].decode("utf-8")).encode("utf-8"))
    return bytes(output)


def translate_branches(frame: bytes, translate, depth: int) -> bytes:
    try:
        _, body_start = packed_uint(frame, 2)
        body = frame[body_start:-1]
        position = 0
        for _ in range(CONDITIONAL_ARGS[frame[1]]):
            position = expression_end(body, position)
        output = bytearray(body[:position])
        while position < len(body):
            end = expression_end(body, position)
            if body[position] == 0xFF:
                _, start = packed_uint(body, position + 1)
                literal = body[start:end]
                replacement = translate_conditionals(literal, translate, depth + 1)
                if replacement != literal:
                    output.extend(b"\xff" + encode_packed_uint(len(replacement)) + replacement)
                else:
                    output.extend(body[position:end])
            else:
                output.extend(body[position:end])
            position = end
        if output != body:
            return frame[:2] + encode_packed_uint(len(output)) + output + b"\x03"
    except (FormatError, UnicodeError):
        # Preserve the entire payload for expression forms that are not supported.
        pass
    return frame
