"""Package manifests and resumable file replacement for a local game installation."""

from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import struct
from shutil import copyfile
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .sqpack import FormatError


MANIFEST = "ffxiv-patch.json"
ARCHIVE_FILE = re.compile(r"(?:000000|0a0000)\.win32\.(?:index2?|dat[0-7])")


class PatchCancelled(Exception):
    """The user declined to apply a package to an already patched installation."""


def game_data(path: Path) -> tuple[Path, str | None]:
    path = path.resolve()
    if (path / "game").is_dir():
        game = path / "game"
        version = (game / "ffxivgame.ver").read_text(encoding="utf-8-sig").strip()
        if not version:
            raise FormatError(f"{game}: empty game version")
        return game / "sqpack" / "ffxiv", version
    return path, None


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def archive_hashes(source: Path, archives) -> dict[str, str]:
    return {
        path.name: file_hash(path)
        for path in sorted(source.iterdir())
        if ARCHIVE_FILE.fullmatch(path.name) and path.name.split(".", 1)[0] in archives
    }


def write_manifest(source: Path, stage: Path, version: str | None, baseline):
    files = {
        path.name: {"before": baseline[path.name], "after": file_hash(path)}
        for path in sorted(stage.iterdir())
        if path.name in baseline
    }
    if files.keys() != baseline.keys():
        raise FormatError("staged archive is missing baseline files")
    verify_files(source, files, "before")
    write_json(stage / MANIFEST, {"format": 1, "version": version, "files": files})


def write_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def read_manifest(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != 1:
        raise FormatError(f"{path}: unsupported manifest")
    files = data.get("files")
    if not isinstance(files, dict) or not files:
        raise FormatError(f"{path}: empty file list")
    for name, hashes in files.items():
        if (
            not ARCHIVE_FILE.fullmatch(name)
            or not isinstance(hashes, dict)
            or set(hashes) != {"before", "after"}
            or any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())
        ):
            raise FormatError(f"{path}: invalid file entry {name!r}")
    version = data.get("version")
    if version is not None and (not isinstance(version, str) or not version):
        raise FormatError(f"{path}: invalid version")
    return data


@contextmanager
def install_lock(directory: Path):
    with (directory / ".ffxiv-patch.lock").open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def verify_files(directory: Path, files, expected: str):
    for name, hashes in files.items():
        if file_hash(directory / name) != hashes[expected]:
            raise FormatError(f"{directory / name}: SHA-256 differs from the manifest")


def replace_files(target: Path, source: Path, files, direction: str, *, notify=lambda _: None):
    current = {name: file_hash(target / name) for name in files}
    for name, hashes in files.items():
        if current[name] not in hashes.values():
            raise FormatError(f"{target / name}: matches neither manifest version")
    changed = 0
    for name, hashes in files.items():
        if current[name] == hashes[direction]:
            continue
        notify(f"Replacing {name}")
        with NamedTemporaryFile(dir=target, prefix=".ffxiv-patch-", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            copyfile(source / name, temporary)
            if file_hash(temporary) != hashes[direction] or file_hash(target / name) != current[name]:
                raise FormatError(f"{name}: changed during replacement")
            os.replace(temporary, target / name)
        finally:
            temporary.unlink(missing_ok=True)
        changed += 1
    verify_files(target, files, direction)
    return changed


def check_version(manifest, version: str | None):
    if manifest["version"] is not None and manifest["version"] != version:
        raise FormatError(f"game version {version!r} differs from {manifest['version']!r}")


def apply_patch(installation: Path, package: Path, backup: Path, *, notify=lambda _: None, confirm_reapply=None):
    target, version = game_data(installation)
    package, backup = package.resolve(), backup.resolve()
    manifest = read_manifest(package / MANIFEST)
    files = manifest["files"]
    if backup.is_relative_to(target) or backup.is_relative_to(package):
        raise FormatError("backup must be outside the game archive and package directories")
    check_version(manifest, version)
    with install_lock(target):
        verify_files(package, files, "after")
        previous = manifest
        if backup.exists():
            previous = read_manifest(backup / MANIFEST)
            check_version(previous, version)
            if (backup / "target.txt").read_text(encoding="utf-8") != str(target):
                raise FormatError(f"{backup}: belongs to a different installation")
            if previous != manifest and (
                confirm_reapply is None
                or {name: hashes["before"] for name, hashes in previous["files"].items()}
                != {name: hashes["before"] for name, hashes in files.items()}
            ):
                raise FormatError(f"{backup}: belongs to a different patch or installation")
            verify_files(backup, previous["files"], "before")
        switching = previous != manifest
        patched = False
        for name, hashes in previous["files"].items():
            digest = file_hash(target / name)
            if digest not in hashes.values():
                raise FormatError(f"{name}: SHA-256 與這份補丁的原版及成品皆不符。若已套用其他補丁，請先還原原檔。")
            patched |= digest == hashes["after"] and digest != hashes["before"]
        if patched and confirm_reapply is not None and not confirm_reapply(switching):
            raise PatchCancelled()
        if switching:
            if patched:
                replace_files(target, backup, previous["files"], "before", notify=notify)
            # Stock files match both manifests. Each side of the atomic
            # metadata update can restore or resume its own version.
            with TemporaryDirectory(dir=backup, prefix=".ffxiv-manifest-") as directory:
                updated = Path(directory) / MANIFEST
                write_json(updated, manifest)
                updated.replace(backup / MANIFEST)
        elif not backup.exists():
            if patched:
                raise FormatError("偵測到已套用的檔案。請選擇當初的備份目錄，或先還原原檔。")
            with TemporaryDirectory(dir=backup.parent, prefix=".ffxiv-backup-") as work:
                stage = Path(work) / "backup"
                stage.mkdir()
                for name in files:
                    notify(f"Backing up {name}")
                    copyfile(target / name, stage / name)
                verify_files(stage, files, "before")
                write_json(stage / MANIFEST, manifest)
                (stage / "target.txt").write_text(str(target), encoding="utf-8")
                stage.rename(backup)
        return replace_files(target, package, files, "after", notify=notify)


def restore_patch(installation: Path, backup: Path, *, legacy=False, notify=lambda _: None):
    target, version = game_data(installation)
    if legacy and not (backup / MANIFEST).exists():
        with install_lock(target):
            files = legacy_backup_files(target, backup)
            return replace_files(target, backup, files, "before", notify=notify)
    manifest = read_manifest(backup / MANIFEST)
    if (backup / "target.txt").read_text(encoding="utf-8") != str(target):
        raise FormatError(f"{backup}: belongs to a different installation")
    check_version(manifest, version)
    with install_lock(target):
        verify_files(backup, manifest["files"], "before")
        return replace_files(target, backup, manifest["files"], "before", notify=notify)


def legacy_backup_files(target: Path, backup: Path):
    """Accept original files with the same append-only layout used by Java."""
    files = {}
    for archive in ("000000", "0a0000"):
        names = [f"{archive}.win32.{suffix}" for suffix in ("dat0", "index", "index2")]
        if not any((backup / name).exists() for name in names):
            continue
        if not all((backup / name).is_file() for name in names):
            raise FormatError(f"{backup}: incomplete Java backup for {archive}")
        recorded = {
            name: {"before": file_hash(backup / name), "after": file_hash(target / name)}
            for name in names
        }
        dat0, index, index2 = names
        if not same_file_prefix(backup / dat0, target / dat0):
            raise FormatError(f"{dat0}: original backup is not the prefix of the installed archive")
        if index_without_locators(backup / index) != index_without_locators(target / index):
            raise FormatError(f"{index}: backup and installed archive have different index layouts")
        if recorded[index2]["before"] != recorded[index2]["after"]:
            raise FormatError(f"{index2}: differs between Java backup and installation")
        files.update(recorded)
    if not files:
        raise FormatError(f"{backup}: no complete Java archive backup found")
    return files


def same_file_prefix(prefix: Path, file: Path):
    with prefix.open("rb") as original, file.open("rb") as current:
        for block in iter(lambda: original.read(1024 * 1024), b""):
            if block != current.read(len(block)):
                return False
    return True


def index_without_locators(path: Path):
    data = bytearray(path.read_bytes())
    if len(data) < 24 or data[:6] != b"SqPack":
        raise FormatError(f"{path}: invalid SqPack index")
    header, _, kind = struct.unpack_from("<III", data, 12)
    if kind != 2 or header + 16 > len(data):
        raise FormatError(f"{path}: invalid index header")
    offset, size = struct.unpack_from("<II", data, header + 8)
    if size % 16 or not header + 16 <= offset <= offset + size <= len(data):
        raise FormatError(f"{path}: invalid index table")
    for locator in range(offset + 8, offset + size, 16):
        data[locator : locator + 4] = b"\0" * 4
    return data
