"""Create Windows release archives from approved CSVs and a clean client."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import re
from shutil import copyfile, copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ffxiv_patch.build import build
from ffxiv_patch.install import MANIFEST, archive_hashes, check_version, game_data, read_manifest, verify_files
from ffxiv_patch.selection import LANGUAGES, csv_paths, select_tables
from ffxiv_patch.sqpack import FormatError


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "FFXIVPatchTool.pyw"
JAVA_LAUNCHER = "FFXIVChnTextPatchGP.exe"
JAVA_REVISION = "d8b80eb9823fe4f8e92b5ce05a83698d82b6aa00"
JAVA_FILES = (
    JAVA_LAUNCHER,
    "LICENSE",
    "conf/transtable.properties",
    "resource/nlpcn/trad.txt",
    "resource/nlpcn/traditional.txt",
)
ARCHIVES = ("000000", "0a0000")
GAME_FILES = tuple(f"{archive}.win32.{suffix}" for archive in ARCHIVES for suffix in ("dat0", "index", "index2"))
GAME_PATH = r"game\sqpack\ffxiv"


def copy_app_assets(destination, csv_directory):
    for name in ("LICENSE", "README.md"):
        copyfile(ROOT / name, destination / name)
    docs = destination / "docs"
    docs.mkdir()
    for name in ("PYTHON.md", "patch-tool-example-config.jpg"):
        copyfile(ROOT / "docs" / name, docs / name)
    resource = destination / "resource"
    resource.mkdir()
    for name in ("font", "nlpcn", "opencc"):
        copytree(ROOT / "resource" / name, resource / name)
    for name in ("addon-title-pairs.json", "target-text-fallbacks.json"):
        copyfile(ROOT / "resource" / name, resource / name)
    csv_root = csv_directory.resolve()
    for file in csv_paths(csv_root).values():
        target = resource / "rawexd" / file.relative_to(csv_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(file, target)


def stage_java(destination, shared_resources):
    template = subprocess.run(
        ["git", "archive", "--format=zip", JAVA_REVISION, "--", *JAVA_FILES],
        cwd=ROOT, capture_output=True,
    )
    if template.returncode:
        detail = template.stderr.decode("utf-8", errors="replace").strip()
        raise FormatError(f"cannot read Java template {JAVA_REVISION}; run git fetch origin java ({detail})")
    destination.mkdir()
    with ZipFile(BytesIO(template.stdout)) as archive:
        for name in JAVA_FILES:
            archive.extract(name, destination)
    for name in ("font", "rawexd"):
        copytree(shared_resources / name, destination / "resource" / name)
    (destination / "conf/global.properties").write_text(
        "GamePath=\nDLanguage=CHS\nSLanguage=EN\nReplaText=1\nFLanguage=CSV\n"
        "ReplaFont=1\nSkipFiles=\nTransMode=0\n",
        encoding="ascii",
    )
    (destination / "README.md").write_text(
        "# FFXIV PatchTool（Java 版）\n\n"
        "1. 安裝 Java 16.0.1 或更新版本，並將 ZIP 整包解壓。\n"
        f"2. 在 Windows 開啟 `{JAVA_LAUNCHER}`，在「設置」選擇遊戲安裝根目錄。\n"
        "3. 「檔案語言」選 CSV。「原始語言」選平常玩的日文或英文。\n"
        "4. 關閉遊戲和啟動器，按「確定」再按「漢化」。重打補丁前先還原乾淨備份。\n\n"
        "[使用說明](https://github.com/GpointChen/FFXIVChnTextPatch-GP/wiki/2.-%E4%BD%BF%E7%94%A8)"
        f" · [Java 原始碼](https://github.com/GpointChen/FFXIVChnTextPatch-GP/tree/{JAVA_REVISION})\n",
        encoding="utf-8",
    )


def write_zip(destination, directory, names, comment):
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
        archive.comment = comment.encode("utf-8")
        for name in names:
            archive.write(directory / name, arcname=Path(name).as_posix())


def zip_tree(destination, directory, comment):
    write_zip(destination, directory, (p.relative_to(directory) for p in sorted(directory.rglob("*")) if p.is_file()), comment)


def create_release(installation, csv_directory, output, release_version, *, baseline_manifest=None, skip_restore=False):
    if sys.platform != "win32" or find_spec("PyInstaller") is None:
        raise FormatError("run on Windows with PyInstaller installed in the build environment")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", release_version):
        raise FormatError("release version must be a short filename-safe label")
    source, version = game_data(installation)
    if version is None or not re.fullmatch(r"\d{4}(?:\.\d{2}){2}(?:\.\d{4}){2}", version):
        raise FormatError("select the clean client installation root with its game version")
    if not all((source / name).is_file() for name in GAME_FILES):
        raise FormatError("the source client does not contain all six original SqPack files")
    if set(archive_hashes(source, ARCHIVES)) != set(GAME_FILES):
        raise FormatError("this client's archives do not use the supported six-file layout")
    if baseline_manifest is not None:
        baseline = read_manifest(baseline_manifest)
        check_version(baseline, version)
        if set(baseline["files"]) != set(GAME_FILES):
            raise FormatError("the reference manifest must describe all six original SqPack files")
        verify_files(source, baseline["files"], "before")

    output = output.resolve()
    if output.exists() or output.is_relative_to(source) or output.is_relative_to(csv_directory.resolve()):
        raise FormatError("release output must be a new directory outside its inputs")
    if not output.parent.is_dir():
        raise FormatError("release output parent must already exist")

    prefix = f"FFXIVChnTextPatch-GP-{release_version}"
    comment = f"FFXIV game version {version}. Extract before use."
    with TemporaryDirectory(dir=output.parent, prefix=".ffxiv-release-") as temporary:
        work = Path(temporary)
        delivery = work / "release"
        delivery.mkdir()
        pyw = work / "pyw"
        pyw.mkdir()
        copy_app_assets(pyw, csv_directory)
        copyfile(ROOT / LAUNCHER, pyw / LAUNCHER)
        package_source = pyw / "ffxiv_patch"
        package_source.mkdir()
        for module in (ROOT / "ffxiv_patch").glob("*.py"):
            copyfile(module, package_source / module.name)
        zip_tree(delivery / f"{prefix}-pyw.zip", pyw, comment)

        java = work / "java"
        stage_java(java, pyw / "resource")
        zip_tree(delivery / f"{prefix}-java.zip", java, f"{comment} Java runtime required.")

        dist = work / "dist"
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
            "--name", "FFXIVPatch", "--distpath", str(dist), "--workpath", str(work / "build"),
            "--specpath", str(work), str(pyw / LAUNCHER),
        ], check=True, cwd=ROOT)
        portable = dist / "FFXIVPatch"
        for name in ("README.md", "LICENSE"):
            copyfile(pyw / name, portable / name)
        for name in ("docs", "resource"):
            copytree(pyw / name, portable / name)
        zip_tree(delivery / f"{prefix}-portable-exe.zip", portable, comment)

        if not skip_restore:
            write_zip(delivery / f"{prefix}-{version}-restore-originals.zip", source, GAME_FILES,
                      f"Original files for {version} only. Restore to {GAME_PATH}.")

        paths = csv_paths(pyw / "resource/rawexd")
        selected = select_tables(paths)

        def create_slot(language):
            package = work / language
            pages, cells, fonts = build(
                source, package, ((table, paths[table]) for table in selected),
                language, LANGUAGES[language], False, target_version=version,
                font_dir=pyw / "resource" / "font",
                notify=lambda message: print(f"{language}: {message}", flush=True)
                if not message.startswith(("Text ", "Font ")) else None,
            )
            if set(read_manifest(package / MANIFEST)["files"]) != set(GAME_FILES):
                raise FormatError(f"{language}: expected six game files")
            archive_comment = (
                f"{comment} CSV text and fonts for the {language} game language slot. "
                f"Copy the six game files to {GAME_PATH}."
            )
            write_zip(delivery / f"{prefix}-{version}-replace-{language}.zip", package,
                      (*GAME_FILES, MANIFEST), archive_comment)
            print(f"{language}: {pages:,} EXD pages, {cells:,} text replacements, {fonts} fonts.", flush=True)

        with ThreadPoolExecutor(max_workers=2) as workers:
            for job in [workers.submit(create_slot, language) for language in ("ja", "en")]:
                job.result()

        delivery.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="clean international client installation root")
    parser.add_argument("--csv-dir", type=Path, default=ROOT / "resource/rawexd")
    parser.add_argument("--output", type=Path, required=True, help="new directory for the release ZIPs")
    parser.add_argument("--version", required=True, help="patch label, such as p0.0.1")
    parser.add_argument("--baseline-manifest", type=Path, help="verify the clean client against earlier recorded SHA-256 hashes")
    parser.add_argument("--skip-restore", action="store_true", help="reuse an existing originals ZIP instead of creating one")
    args = parser.parse_args()
    try:
        create_release(
            args.source, args.csv_dir, args.output, args.version,
            baseline_manifest=args.baseline_manifest, skip_restore=args.skip_restore,
        )
    except (FormatError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Release ready: {args.output.resolve()}")


if __name__ == "__main__":
    main()
