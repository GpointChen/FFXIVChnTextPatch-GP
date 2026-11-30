"""Single-window desktop tool for CSV and prebuilt SqPack packages."""

import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
import re
from tempfile import TemporaryDirectory
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .build import build
from .install import (
    MANIFEST, PatchCancelled, apply_patch, check_version, game_data, legacy_backup_files,
    read_manifest, restore_patch, verify_files,
)
from .selection import LANGUAGES, csv_paths, select_tables
from .settings import load_settings, save_settings
from .sqpack import FormatError


APP_TITLE = "FFXIV PatchTool"

LANGUAGE_LABELS = {
    "ja": "日文 · JA", "en": "英文 · EN", "de": "德文 · DE", "fr": "法文 · FR",
    "chs": "簡體中文 · CHS", "cht": "繁體中文 · CHT", "ko": "韓文 · KO", "tc": "繁體中文 · TC",
}
LANGUAGE_CODES = {name: code for code, name in LANGUAGE_LABELS.items()}
BACKGROUND = "#eaf0f5"
INK = "#14273b"
MUTED = "#4d6074"
SURFACE = "#ffffff"
ACCENT = "#235ca5"


def run_operation(config, command, notify, output=None, *, confirm_reapply=None):
    if not config.game:
        raise FormatError("請選擇遊戲安裝目錄。")
    game = Path(config.game)
    if command != "build" and not config.backup:
        raise FormatError("請選擇備份目錄。")
    backup = Path(config.backup).resolve() if config.backup else None
    if command == "restore":
        changed = restore_patch(game, backup, legacy=True, notify=notify)
        return f"還原完成 · {changed} 個檔案"
    if command == "apply_package":
        if not config.package:
            raise FormatError("請選擇含 ffxiv-patch.json 的補丁資料夾。")
        changed = apply_patch(game, Path(config.package), backup, notify=notify, confirm_reapply=confirm_reapply)
        return f"套用完成 · {changed} 個檔案"
    if not (config.text or config.font):
        raise FormatError("請至少選擇文本或字體。")
    if (config.text and not config.csv_dir) or (config.font and not config.font_dir):
        raise FormatError("請選擇所需的 CSV 或字體資料夾。")

    source, version = game_data(game)
    if backup is not None and backup.exists() and (backup / MANIFEST).is_file():
        manifest = read_manifest(backup / MANIFEST)
        check_version(manifest, version)
        if (backup / "target.txt").read_text(encoding="utf-8") != str(source):
            raise FormatError("備份與目前選取的遊戲安裝目錄不符。")
        verify_files(backup, manifest["files"], "before")
        source = backup
    elif backup is not None and backup.exists():
        if command == "build_apply":
            raise FormatError("請使用「還原原檔」還原 Java 備份，再選擇新的備份目錄。")
        legacy_backup_files(source, backup)
        source = backup

    paths = csv_paths(Path(config.csv_dir)) if config.text else {}
    protection = config.patch_protection()
    tables = select_tables(paths, excluded=config.exclusions, protection=protection)
    if config.text and not tables:
        raise FormatError("目前沒有可產包的 CSV 表。")

    def assemble(destination):
        return build(source, destination, ((name, paths[name]) for name in tables),
                     config.language, LANGUAGES[config.language], False,
                     font_dir=Path(config.font_dir) if config.font else None,
                     target_version=version, text=config.text, notify=notify, simplify=config.simplify,
                     protection=protection)

    if command == "build":
        pages, cells, fonts = assemble(output)
        notify(str(output))
        return f"產包完成 · {pages:,} 個 EXD 頁面 · {cells:,} 格替換 · {fonts} 個字體資源"

    with TemporaryDirectory(dir=backup.parent, prefix=".ffxiv-desktop-") as temp:
        package = Path(temp) / "patch"
        assemble(package)
        changed = apply_patch(game, package, backup, notify=notify, confirm_reapply=confirm_reapply)
    return f"套用完成 · {changed} 個檔案"


def launch(settings_path, java_path):
    settings_path, java_path = Path(settings_path), Path(java_path)
    root = tk.Tk()
    root.title(APP_TITLE)
    root.configure(background=BACKGROUND)
    root.geometry("850x655")
    root.minsize(680, 600)
    try:
        settings = load_settings(settings_path, java_path)
        logger = logging.getLogger(__name__)
        handler = logging.FileHandler(settings_path.with_name("debug.log"), encoding="utf-8")
    except (OSError, ValueError) as error:
        messagebox.showerror(APP_TITLE, str(error), parent=root)
        root.destroy()
        return 1
    logger.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TLabel", background=SURFACE, foreground=INK)
    style.configure("TFrame", background=SURFACE)
    style.configure("Body.TFrame", background=BACKGROUND)
    style.configure("TButton", padding=(11, 6))
    style.configure("TEntry", padding=(5, 4), fieldbackground=SURFACE)
    style.configure("TRadiobutton", background=SURFACE, foreground=INK)
    style.configure("TCheckbutton", background=SURFACE, foreground=INK)
    style.configure("Title.TLabel", background=SURFACE, foreground=INK, font=("Microsoft JhengHei UI", 12, "bold"))
    style.configure("Hint.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("Primary.TButton", background=ACCENT, foreground="white", padding=(15, 8))
    style.map("Primary.TButton", background=[("disabled", "#dbe3ed"), ("active", "#194b8d")],
              foreground=[("disabled", MUTED)])
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=BACKGROUND, bordercolor=BACKGROUND)

    header = tk.Frame(root, background=INK, padx=23, pady=12)
    header.pack(fill="x")
    tk.Label(header, text=APP_TITLE, background=INK, foreground="white",
             font=("Microsoft JhengHei UI", 19, "bold")).pack(anchor="w")

    body = ttk.Frame(root, padding=(18, 12), style="Body.TFrame")
    body.pack(fill="both", expand=True)
    fields = {
        key: tk.StringVar(root, getattr(settings, key))
        for key in ("game", "backup", "csv_dir", "font_dir", "package")
    }
    mode = tk.StringVar(root, settings.input_mode)
    language = tk.StringVar(root, LANGUAGE_LABELS[settings.language])
    text = tk.BooleanVar(root, settings.text)
    font = tk.BooleanVar(root, settings.font)
    simplify = tk.BooleanVar(root, settings.simplify)
    protection_enabled = tk.BooleanVar(root, settings.protection_enabled)
    excludes = tk.StringVar(root, "|".join(settings.exclusions))
    status = tk.StringVar(root, "就緒")
    queue = Queue()
    controls = []
    active = False

    def snapshot():
        values = {key: variable.get().strip() for key, variable in fields.items()}
        return replace(settings, **values, language=LANGUAGE_CODES[language.get()], input_mode=mode.get(),
                        text=text.get(), font=font.get(), simplify=simplify.get(),
                        protection_enabled=protection_enabled.get(),
                        exclusions=tuple(item.strip() for item in excludes.get().split("|") if item.strip()))

    def save():
        try:
            save_settings(settings_path, snapshot())
            return True
        except (OSError, ValueError) as error:
            messagebox.showerror("儲存設定", str(error), parent=root)
            return False

    def choose(key):
        current = Path(fields[key].get()).expanduser()
        initial = current if current.is_dir() else current.parent
        selected = filedialog.askdirectory(parent=root, initialdir=str(initial.resolve()))
        if selected:
            if key == "backup" and not (Path(selected) / MANIFEST).is_file() and not any(
                (Path(selected) / name).is_file() for name in ("0a0000.win32.index", "000000.win32.index")
            ):
                selected = str(Path(selected) / f"ffxiv-backup-{datetime.now():%Y%m%d-%H%M%S}")
            fields[key].set(selected)

    def section(parent, title):
        card = ttk.Frame(parent, padding=(13, 9))
        card.pack(fill="x", pady=(0, 8))
        card.columnconfigure(1, weight=1)
        ttk.Label(card, text=title, style="Title.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
        return card

    def path_row(parent, row, title, key, button_label="瀏覽…"):
        ttk.Label(parent, text=title, width=13).grid(row=row, column=0, sticky="w", pady=2)
        entry = ttk.Entry(parent, textvariable=fields[key])
        entry.grid(row=row, column=1, sticky="ew", padx=(0, 7), pady=2)
        button = ttk.Button(parent, text=button_label, command=lambda: choose(key))
        button.grid(row=row, column=2, sticky="e", pady=2)
        controls.extend((entry, button))
        return entry, button

    target = section(body, "遊戲與備份")
    path_row(target, 1, "遊戲安裝目錄", "game")
    path_row(target, 2, "備份目錄", "backup")

    inputs = section(body, "補丁來源")
    modes = ttk.Frame(inputs)
    modes.grid(row=1, column=0, columnspan=3, sticky="w", pady=(1, 4))
    for value, title in (("csv", "CSV 與字體"), ("package", "已有 SqPack 補丁")):
        radio = ttk.Radiobutton(modes, text=title, variable=mode, value=value)
        radio.pack(side="left", padx=(0, 18))
        controls.append(radio)
    csv_panel = ttk.Frame(inputs)
    package_panel = ttk.Frame(inputs)
    for panel in (csv_panel, package_panel):
        panel.columnconfigure(1, weight=1)

    ttk.Label(csv_panel, text="目標語言槽", width=13).grid(row=0, column=0, sticky="w")
    options = ttk.Frame(csv_panel)
    options.grid(row=0, column=1, columnspan=2, sticky="w", pady=2)
    combo = ttk.Combobox(options, state="readonly", textvariable=language,
                         values=tuple(LANGUAGE_LABELS.values()), width=14)
    combo.pack(side="left")
    check_text = ttk.Checkbutton(options, text="替換文本", variable=text)
    check_font = ttk.Checkbutton(options, text="替換字體", variable=font)
    check_text.pack(side="left", padx=(12, 6))
    check_font.pack(side="left")
    check_simplify = ttk.Checkbutton(options, text="輸出簡體（逐字）", variable=simplify)
    check_simplify.pack(side="left", padx=(6, 0))
    controls.extend((combo, check_text, check_font, check_simplify))
    csv_controls = path_row(csv_panel, 1, "CSV 目錄", "csv_dir")
    font_controls = path_row(csv_panel, 2, "字體目錄", "font_dir")
    path_row(package_panel, 0, "補丁目錄", "package")
    ttk.Label(package_panel, text="請選擇含 ffxiv-patch.json 的補丁資料夾。",
              style="Hint.TLabel").grid(row=1, column=1, columnspan=2, sticky="w")

    def choose_exclusions():
        try:
            paths = csv_paths(Path(fields["csv_dir"].get()))
        except (OSError, ValueError) as error:
            messagebox.showerror("CSV 目錄", str(error), parent=root)
            return
        selections = set(filter(None, excludes.get().split("|")))
        choices = sorted(set(paths) | {name.split("/", 1)[0] for name in paths if "/" in name} | selections)
        dialog = tk.Toplevel(root)
        dialog.title("排除的表與目錄")
        dialog.geometry("500x400")
        dialog.transient(root)
        pane = ttk.Frame(dialog, padding=10)
        pane.pack(fill="both", expand=True)
        search = ttk.Entry(pane)
        search.pack(fill="x", pady=(0, 6))
        results = ttk.Frame(pane)
        results.pack(fill="both", expand=True)
        box = tk.Listbox(results, selectmode="multiple", exportselection=False)
        scroll = ttk.Scrollbar(results, command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        visible = []

        def remember():
            selections.difference_update(visible)
            selections.update(visible[index] for index in box.curselection())

        def filter_list(_event=None):
            remember()
            query = search.get().strip().casefold()
            visible[:] = [choice for choice in choices if query in choice.casefold()]
            box.delete(0, "end")
            for index, name in enumerate(visible):
                box.insert("end", name)
                if name in selections:
                    box.selection_set(index)

        def confirm():
            remember()
            excludes.set("|".join(sorted(selections)))
            dialog.destroy()

        search.bind("<KeyRelease>", filter_list)
        filter_list()
        ttk.Button(pane, text="確認排除", command=confirm).pack(anchor="e", pady=(8, 0))
        search.focus_set()
        dialog.grab_set()

    ttk.Label(csv_panel, text="排除表／目錄", width=13).grid(row=3, column=0, sticky="w")
    exclude_entry = ttk.Entry(csv_panel, textvariable=excludes)
    exclude_entry.grid(row=3, column=1, sticky="ew", padx=(0, 7), pady=2)
    exclude_button = ttk.Button(csv_panel, text="選擇…", command=choose_exclusions)
    exclude_button.grid(row=3, column=2, sticky="e")
    check_protection = ttk.Checkbutton(
        csv_panel, text="保護表與欄位", variable=protection_enabled,
    )
    check_protection.grid(row=4, column=1, sticky="w", pady=(3, 0))
    controls.extend((exclude_entry, exclude_button, check_protection))

    actions = ttk.Frame(body, style="Body.TFrame")
    actions.pack(fill="x", pady=(0, 9))
    log_card = ttk.Frame(body, padding=(13, 9))
    log_card.pack(fill="both", expand=True)
    ttk.Label(log_card, textvariable=status, style="Title.TLabel").pack(anchor="w")
    progress = ttk.Progressbar(log_card, mode="determinate", maximum=100)
    progress.pack(fill="x", pady=(5, 7))
    log_frame = ttk.Frame(log_card)
    log_frame.pack(fill="both", expand=True)
    log = tk.Text(log_frame, height=4, wrap="word", state="disabled", background="#f4f7fb",
                  foreground=INK, borderwidth=0, padx=9, pady=5, font=("Microsoft JhengHei UI", 9))
    scroll = ttk.Scrollbar(log_frame, command=log.yview)
    log.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    log.pack(fill="both", expand=True)

    def refresh(*_args):
        for control in controls:
            control.state(["disabled" if active else "!disabled"])
        for control in (*csv_controls, exclude_entry, exclude_button, combo, check_simplify, check_protection):
            if not text.get():
                control.state(["disabled"])
        for control in font_controls:
            if not font.get():
                control.state(["disabled"])
        if mode.get() == "csv":
            package_panel.grid_remove()
            csv_panel.grid(row=2, column=0, columnspan=3, sticky="ew")
            primary.configure(text="備份並套用")
            build_button.pack(side="left", padx=(0, 8), before=restore)
        else:
            csv_panel.grid_remove()
            package_panel.grid(row=2, column=0, columnspan=3, sticky="ew")
            primary.configure(text="套用已有補丁")
            build_button.pack_forget()

    def start(command):
        nonlocal active
        if active:
            return
        output = None
        config = snapshot()
        if command == "build":
            parent = filedialog.askdirectory(title="選擇補丁的輸出位置", parent=root, mustexist=True)
            if not parent:
                return
            output = Path(parent) / f"ffxiv-patch-{config.language}-{datetime.now():%Y%m%d-%H%M%S}"
        elif not messagebox.askokcancel("確認操作", "請先關閉遊戲與啟動器。", parent=root):
            return
        if not save():
            return
        active = True
        refresh()
        status.set("處理中…")
        progress.configure(mode="indeterminate", value=0)
        progress.start(12)

        def notify(message):
            logger.info("%s", message)
            queue.put(("progress", message))

        def confirm_reapply(switching):
            answer = Queue(maxsize=1)
            queue.put(("confirm", (answer, switching)))
            return answer.get()

        def worker():
            try:
                result = run_operation(config, command, notify, output, confirm_reapply=confirm_reapply)
                if output is not None:
                    queue.put(("package", str(output)))
                queue.put(("done", result))
            except PatchCancelled:
                queue.put(("cancelled", "已取消套用"))
            except Exception as error:
                logger.exception("Patch operation failed")
                queue.put(("error", str(error) or type(error).__name__))

        Thread(target=worker, daemon=True).start()

    def pump():
        nonlocal active
        log.configure(state="normal")
        try:
            for _ in range(200):
                kind, message = queue.get_nowait()
                if kind == "confirm":
                    answer, switching = message
                    question = (
                        "目前已套用另一份補丁。要用現有備份還原原檔，再套用選取的補丁嗎？"
                        if switching else "遊戲中已有這份補丁的檔案。要繼續確認備份並完成套用嗎？"
                    )
                    answer.put(messagebox.askyesno(
                        "偵測到已套用補丁",
                        question,
                        default="no", parent=root,
                    ))
                    continue
                if kind == "package":
                    fields["package"].set(message)
                    continue
                log.insert("end", message + "\n")
                if match := re.search(r" (\d+)/(\d+):", message):
                    progress.stop()
                    progress.configure(mode="determinate", maximum=int(match[2]), value=int(match[1]))
                    status.set(f"{'字體' if message.startswith('Font') else '文本'} · {match[1]} / {match[2]}")
                elif kind == "progress":
                    status.set(message)
                else:
                    active = False
                    refresh()
                    progress.stop()
                    progress.configure(mode="determinate", maximum=100, value=100 if kind == "done" else 0)
                    status.set("操作失敗" if kind == "error" else message)
                    if kind == "error":
                        messagebox.showerror(APP_TITLE, message, parent=root)
        except Empty:
            pass
        if float(log.index("end")) > 2000:
            log.delete("1.0", "1000.0")
        log.see("end")
        log.configure(state="disabled")
        root.after(70, pump)

    primary = ttk.Button(actions, style="Primary.TButton",
                         command=lambda: start("build_apply" if mode.get() == "csv" else "apply_package"))
    primary.pack(side="left", padx=(0, 8))
    build_button = ttk.Button(actions, text="只產生補丁…", command=lambda: start("build"))
    restore = ttk.Button(actions, text="還原原檔", command=lambda: start("restore"))
    restore.pack(side="left")
    controls.extend((primary, build_button, restore))
    mode.trace_add("write", refresh)
    text.trace_add("write", refresh)
    font.trace_add("write", refresh)
    refresh()

    def close():
        if not active and save():
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(70, pump)
    try:
        root.mainloop()
    finally:
        logger.removeHandler(handler)
        handler.close()
    return 0
