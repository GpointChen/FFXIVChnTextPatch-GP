"""Read and encode standard Win32 SqPack files and font textures."""

from pathlib import Path
import struct
import zlib


class FormatError(ValueError):
    pass


class MissingPackEntry(FileNotFoundError):
    pass


def path_hash(name: str) -> int:
    return zlib.crc32(name.lower().encode("utf-8")) ^ 0xFFFFFFFF


class ExdPack:
    def __init__(self, directory: Path, archive: str = "0a0000", *, index2=False):
        self.directory = directory
        self.archive = archive
        self.index2 = index2
        index_path = directory / f"{archive}.win32.index{'2' if index2 else ''}"
        data = self.index = index_path.read_bytes()
        if len(data) < 24 or data[:6] != b"SqPack":
            raise FormatError(f"{index_path}: invalid SqPack header")
        header, _, kind = struct.unpack_from("<III", data, 12)
        if kind != 2 or header + 16 > len(data):
            raise FormatError(f"{index_path}: invalid index header")
        start, size = struct.unpack_from("<II", data, header + 8)
        stride = 8 if index2 else 16
        if size % stride or start + size > len(data):
            raise FormatError(f"{index_path}: invalid file table")
        self.entries: dict[tuple[int, int], tuple[int, int]] = {}
        self.ambiguous: set[tuple[int, int]] = set()
        for position in range(start, start + size, stride):
            file_hash = struct.unpack_from("<I", data, position)[0]
            folder_hash = 0 if index2 else struct.unpack_from("<I", data, position + 4)[0]
            location = position + (4 if index2 else 8)
            locator = struct.unpack_from("<I", data, location)[0]
            key = (folder_hash, file_hash)
            if key in self.entries or locator & 1:
                self.ambiguous.add(key)
            self.entries[key] = (locator, location)

    def __enter__(self):
        self.files = {}
        return self

    def __exit__(self, *_):
        for stream in self.files.values():
            stream.close()

    def entry(self, path: str) -> tuple[int, int]:
        if self.index2:
            key = (0, path_hash(path))
        else:
            folder, name = path.rsplit("/", 1)
            key = (path_hash(folder), path_hash(name))
        if key in self.ambiguous:
            raise FormatError(f"{path}: ambiguous SqPack hash")
        entry = self.entries.get(key)
        if entry is None:
            raise MissingPackEntry(f"{self.directory}: {path}")
        return entry

    def read(self, path: str) -> bytes:
        locator, _ = self.entry(path)
        dat_number = (locator >> 1) & 7
        if dat_number not in self.files:
            self.files[dat_number] = (
                self.directory / f"{self.archive}.win32.dat{dat_number}"
            ).open("rb")
        stream = self.files[dat_number]

        def read_at(offset, size):
            stream.seek(offset)
            data = stream.read(size)
            if len(data) != size:
                raise FormatError(f"{path}: truncated SqPack entry")
            return data

        offset = (locator & ~15) * 8
        header_size, kind, size, _, _, block_count = struct.unpack(
            "<6I", read_at(offset, 24)
        )
        def read_block(relative, expected=None):
            block_offset = offset + header_size + relative
            block_header, _, compressed, expanded = struct.unpack(
                "<4I", read_at(block_offset, 16)
            )
            if block_header < 16 or (expected is not None and expanded != expected):
                raise FormatError(f"{path}: invalid SqPack block header")
            if compressed == 32000:
                block = read_at(block_offset + block_header, expanded)
            else:
                try:
                    block = zlib.decompress(
                        read_at(block_offset + block_header, compressed), -15
                    )
                except zlib.error as error:
                    raise FormatError(f"{path}: invalid compressed block") from error
            if len(block) != expanded:
                raise FormatError(f"{path}: incorrect decompressed block length")
            return block

        if kind == 2 and header_size >= 24 + block_count * 8:
            table = read_at(offset + 24, block_count * 8)
            result = b"".join(
                read_block(relative, expected)
                for relative, _, expected in struct.iter_unpack("<IHH", table)
            )
        elif kind == 4 and block_count and header_size >= 24 + block_count * 20:
            result = read_texture(read_at, read_block, offset, header_size, size, block_count)
        elif kind == 3 and header_size >= 208:
            result = read_model(read_at, read_block, offset, header_size, size)
        else:
            raise FormatError(f"{path}: unsupported SqPack entry type {kind}")
        if len(result) != size:
            raise FormatError(f"{path}: incorrect decompressed file length")
        return result


def read_texture(read_at, read_block, offset, header_size, size, frames):
    mip_end = 24 + frames * 20
    mips = list(struct.iter_unpack("<5I", read_at(offset + 24, frames * 20)))
    first = mips[0][0]
    chunks = sum(mip[4] for mip in mips)
    if mip_end + 2 * chunks > header_size or not 28 + 4 * frames <= first <= size:
        raise FormatError("invalid texture block table")
    raw_header = read_at(offset + header_size, first)
    positions = struct.unpack_from(f"<{frames}I", raw_header, 28)
    block_sizes = iter(struct.iter_unpack("<H", read_at(offset + mip_end, chunks * 2)))
    output = bytearray(size)
    output[:first] = raw_header
    for (relative, _, _, _, count), cursor in zip(mips, positions):
        if not first <= cursor <= size:
            raise FormatError("invalid texture mip position")
        for _ in range(count):
            padded, = next(block_sizes)
            block = read_block(relative)
            end = cursor + len(block)
            if padded == 0 or end > size:
                raise FormatError("invalid texture block range")
            output[cursor:end] = block
            cursor = end
            relative += padded
    return bytes(output)


def read_model(read_at, read_block, offset, header_size, size):
    # Layout used by the Java type-3 reader, including its 68-byte output header.
    raw = read_at(offset + 24, 184)
    relative = struct.unpack_from("<I", raw, 88)[0]
    counts = struct.unpack_from("<11H", raw, 154)
    meshes, materials = struct.unpack_from("<HH", raw, 176)
    block_count = sum(counts)
    if 208 + block_count * 2 > header_size or size < 68:
        raise FormatError("invalid model block table")
    result = bytearray(size)
    struct.pack_into("<HH", result, 0, meshes, materials)
    cursor = 68
    for padded, in struct.iter_unpack("<H", read_at(offset + 208, block_count * 2)):
        block = read_block(relative)
        end = cursor + len(block)
        if padded == 0 or end > size:
            raise FormatError("invalid model block range")
        result[cursor:end] = block
        cursor = end
        relative += padded
    return bytes(result)


def compressed_blocks(data: bytes):
    for offset in range(0, len(data), 16000):
        chunk = data[offset : offset + 16000]
        compressor = zlib.compressobj(wbits=-15)
        compressed = compressor.compress(chunk) + compressor.flush()
        size = 16 + len(compressed)
        padded_size = size + (128 - size % 128)
        header = struct.pack("<4I", 16, 0, len(compressed), len(chunk))
        yield b"".join((header, compressed, bytes(padded_size - size))), len(chunk)


def standard_entry(data: bytes) -> bytes:
    table = bytearray()
    blocks = bytearray()
    for block, expanded in compressed_blocks(data):
        table.extend(struct.pack("<IHH", len(blocks), len(block), expanded))
        blocks.extend(block)
    header_size = 24 + len(table)
    aligned = header_size + (128 - header_size % 128)
    sectors = len(blocks) // 128
    header = struct.pack("<6I", aligned, 2, len(data), sectors, sectors, len(table) // 8)
    return b"".join((header, table, bytes(aligned - header_size), blocks))


def texture_entry(data: bytes) -> bytes:
    if len(data) < 32:
        raise FormatError("font texture header is truncated")
    mip_count = struct.unpack_from("<H", data, 14)[0]
    first = struct.unpack_from("<I", data, 28)[0]
    if mip_count != 1 or not 32 <= first < len(data):
        raise FormatError("expected a single-mip font texture")
    sizes = bytearray()
    blocks = bytearray()
    for block, _ in compressed_blocks(data[first:]):
        sizes.extend(struct.pack("<H", len(block)))
        blocks.extend(block)
    header_size = 44 + len(sizes)
    aligned = header_size + (128 - header_size % 128)
    sectors = len(blocks) // 128
    header = struct.pack("<6I", aligned, 4, len(data), sectors, sectors, 1)
    mip = struct.pack("<5I", first, first + len(blocks), len(data) - first, 0, len(sizes) // 2)
    tail = 128 - (first + len(blocks)) % 128
    return b"".join((header, mip, sizes, bytes(aligned - header_size), data[:first], blocks, bytes(tail)))
