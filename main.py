import os
import sys
import json
import hashlib
import queue
import shlex
import shutil
import struct
import subprocess
import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import psutil
except ImportError:
    print("[Setup] Installing psutil...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "psutil"])
    import psutil


BASE_SANDBOX_ROOT = Path.cwd() / "Sandboxes"
CONFIG_FILE = BASE_SANDBOX_ROOT / "sandboxes_registry.json"
SANDBOX_BORDER_RGB = "#00AEEF"


def resolve_windows_folder(name: str, fallback: str) -> Path:
    return Path(os.environ.get(name, fallback)).resolve()


PROTECTED_DIRS = {
    Path("C:\\").resolve(),
    resolve_windows_folder("SystemRoot", "C:\\Windows"),
    resolve_windows_folder("SystemRoot", "C:\\Windows") / "System32",
    resolve_windows_folder("ProgramFiles", "C:\\Program Files"),
    resolve_windows_folder("ProgramFiles(x86)", "C:\\Program Files (x86)"),
    Path.home().resolve(),
    (Path.home() / "Desktop").resolve(),
    (Path.home() / "Downloads").resolve(),
}


def find_sandboxie_start() -> Optional[Path]:
    candidates = []
    for variable, fallback in (
        ("ProgramFiles", "C:\\Program Files"),
        ("ProgramFiles(x86)", "C:\\Program Files (x86)"),
    ):
        base = Path(os.environ.get(variable, fallback))
        candidates.extend((
            base / "Sandboxie-Plus" / "Start.exe",
            base / "Sandboxie" / "Start.exe",
        ))
    return next((path for path in candidates if path.is_file()), None)


def sandboxie_box_name(exe_path: Path, account_number: int) -> str:
    digest = hashlib.sha256(str(exe_path.resolve()).casefold().encode("utf-8")).hexdigest()[:12]
    return f"MAB{digest}A{account_number}"


def sandboxie_border_setting(rgb_color: str) -> str:
    if (
        len(rgb_color) != 7
        or rgb_color[0] != "#"
        or any(character not in "0123456789abcdefABCDEF" for character in rgb_color[1:])
    ):
        raise ValueError("Border color must be a six-digit HEX value.")
    bgr_color = f"#{rgb_color[5:7]}{rgb_color[3:5]}{rgb_color[1:3]}"
    return f"{bgr_color},all,6,192,in,6"


def split_launch_arguments(value: str) -> list:
    if not value.strip():
        return []
    if os.name == "nt":
        import ctypes

        argc = ctypes.c_int()
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        command_line_to_argv = shell32.CommandLineToArgvW
        command_line_to_argv.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
        command_line_to_argv.restype = ctypes.POINTER(ctypes.c_wchar_p)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        argv = command_line_to_argv(value, ctypes.byref(argc))
        if not argv:
            raise OSError(ctypes.get_last_error(), "Could not parse launch arguments.")
        try:
            return [argv[index] for index in range(argc.value)]
        finally:
            kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))
    return shlex.split(value)


def build_sandboxie_command(
    start_exe: Path, box_name: str, executable: Path, arguments: list
) -> list:
    return [str(start_exe), f"/box:{box_name}", "/wait", str(executable), *arguments]


def write_sandboxie_launcher(
    sandbox_dir: Path,
    box_name: str,
    account_name: str,
    exe_name: str,
    chromium_mode: bool,
    border_color: str = SANDBOX_BORDER_RGB,
) -> Path:
    exe_name = exe_name.replace("%", "%%")
    account_name = account_name.replace("%", "%%")
    border_setting = sandboxie_border_setting(border_color)
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        'set "START=%ProgramFiles%\\Sandboxie-Plus\\Start.exe"',
        'if not exist "%START%" set "START=%ProgramFiles%\\Sandboxie\\Start.exe"',
        'if not exist "%START%" set "START=%ProgramFiles(x86)%\\Sandboxie-Plus\\Start.exe"',
        'if not exist "%START%" set "START=%ProgramFiles(x86)%\\Sandboxie\\Start.exe"',
        'if not exist "%START%" goto missing',
        'for %%I in ("%START%") do set "SBIEDIR=%%~dpI"',
        'set "SBIEINI=%SBIEDIR%SbieIni.exe"',
        'if not exist "%SBIEINI%" goto missing',
        f'"%SBIEINI%" set {box_name} ConfigLevel 9',
        "if errorlevel 1 goto failed",
        f'"%SBIEINI%" set {box_name} Enabled y',
        "if errorlevel 1 goto failed",
        f'"%SBIEINI%" set {box_name} FileRootPath "%~dp0SandboxieData"',
        "if errorlevel 1 goto failed",
        f'"%SBIEINI%" set {box_name} BoxAlias "{account_name}"',
        "if errorlevel 1 goto failed",
        f'"%SBIEINI%" set {box_name} BoxNameTitle y',
        "if errorlevel 1 goto failed",
        f'"%SBIEINI%" set {box_name} BorderColor {border_setting}',
        "if errorlevel 1 goto failed",
        '"%START%" /reload',
        "if errorlevel 1 goto failed",
    ]
    command = f'"%START%" /box:{box_name} /wait "%~dp0App\\{exe_name}"'
    if chromium_mode:
        command += (
            ' --user-data-dir="%~dp0VirtualFS\\ChromiumData"'
            ' --disk-cache-dir="%~dp0VirtualFS\\Temp\\Cache"'
        )
    lines.extend((
        command,
        "if errorlevel 1 goto failed",
        "exit /b 0",
        ":missing",
        "echo Sandboxie-Plus Start.exe or SbieIni.exe was not found.",
        "goto failed",
        ":failed",
        "echo Sandboxie launch failed. Check Sandboxie-Plus and this account's box.",
        "pause",
        "exit /b 1",
    ))
    launcher = sandbox_dir / "Launch via Sandboxie.cmd"
    launcher.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return launcher


def ensure_sandboxie_box(
    start_exe: Path,
    box_name: str,
    box_root: Path,
    box_alias: str,
    border_color: str = SANDBOX_BORDER_RGB,
):
    sbie_ini = start_exe.with_name("SbieIni.exe")
    if not sbie_ini.is_file():
        raise FileNotFoundError(f"Could not find SbieIni.exe beside:\n{start_exe}")

    query = subprocess.run(
        [str(sbie_ini), "query", "/boxes", "*"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if query.returncode != 0:
        raise RuntimeError(
            "Sandboxie could not list its boxes. Open Sandboxie-Plus and reload its configuration."
        )

    created = box_name.casefold() not in query.stdout.casefold()
    if created:
        box_root.mkdir(parents=True, exist_ok=True)
        for setting, value in (
            ("ConfigLevel", "9"),
            ("Enabled", "y"),
            ("FileRootPath", str(box_root)),
        ):
            _set_sandboxie_setting(sbie_ini, box_name, setting, value)

    _set_sandboxie_setting(sbie_ini, box_name, "BoxAlias", box_alias)
    _set_sandboxie_setting(sbie_ini, box_name, "BoxNameTitle", "y")
    _set_sandboxie_setting(
        sbie_ini, box_name, "BorderColor", sandboxie_border_setting(border_color)
    )

    reload_result = subprocess.run(
        [str(start_exe), "/reload"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if reload_result.returncode != 0:
        details = (reload_result.stderr or reload_result.stdout).strip()
        raise RuntimeError(
            "Sandboxie could not reload its configuration."
            + (f"\n{details}" if details else "")
        )


def _set_sandboxie_setting(sbie_ini: Path, box_name: str, setting: str, value: str):
    result = subprocess.run(
        [str(sbie_ini), "set", box_name, setting, value],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            f"Sandboxie could not configure box '{box_name}'"
            + (f": {details}" if details else ".")
        )


class CopyCancelled(Exception):
    pass


def detect_pe_architecture(exe_path: Path) -> str:
    try:
        with exe_path.open("rb") as executable:
            if executable.read(2) != b"MZ":
                return "Unknown"
            executable.seek(0x3C)
            pe_offset = struct.unpack("<I", executable.read(4))[0]
            executable.seek(pe_offset)
            if executable.read(4) != b"PE\0\0":
                return "Unknown"
            machine = struct.unpack("<H", executable.read(2))[0]
            return {0x8664: "x64", 0x014C: "x86", 0xAA64: "ARM64"}.get(machine, "Unknown")
    except (OSError, struct.error):
        return "Unknown"


def detect_app_type(app_folder: Path) -> str:
    names = {p.name.lower() for p in app_folder.rglob("*") if p.is_file()}
    if any(marker in names for marker in (
        "chrome_elf.dll", "libcef.dll", "resources.pak",
        "icudtl.dat", "electron.exe",
    )) or (app_folder / "resources").is_dir():
        return "Electron/Chromium"
    if any(p.suffix.lower() == ".dll" for p in app_folder.iterdir()):
        return "Native Win32"
    return "Windows Application"


def is_reparse_point(path: Path) -> bool:
    try:
        return bool(path.stat(follow_symlinks=False).st_mode & 0x400)
    except (OSError, AttributeError):
        return path.is_symlink()


def dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs[:] = [name for name in dirs if not Path(root, name).is_symlink()]
        for name in files:
            file_path = Path(root, name)
            try:
                total += file_path.lstat().st_size
            except OSError:
                pass
    return total


def format_bytes(value: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024:
            return f"{value:.1f} {unit}" if unit != "B" else f"{value} B"
        value /= 1024
    return f"{value:.1f} PB"


def copy_full_directory(
    src: Path,
    dst: Path,
    status_callback: Optional[Callable[[str, int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
):
    errors = []
    files = []

    for root, dirs, names in os.walk(src, topdown=True, followlinks=False):
        root_path = Path(root)
        dirs[:] = [
            name for name in dirs
            if not (root_path / name).is_symlink()
        ]
        for name in names:
            file_path = root_path / name
            if not file_path.is_symlink():
                try:
                    files.append(file_path)
                except OSError as exc:
                    errors.append(f"{file_path}: {exc}")

    total = 0
    for path in files:
        try:
            total += max(0, path.stat().st_size)
        except OSError as exc:
            errors.append(f"{path.relative_to(src)}: could not read file size: {exc}")
    copied = 0

    for file_path in files:
        if cancel_event and cancel_event.is_set():
            raise CopyCancelled("Copy cancelled.")
        rel = file_path.relative_to(src)
        dst_file = dst / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(file_path, dst_file, follow_symlinks=False)
        except (OSError, shutil.Error) as exc:
            errors.append(f"{rel}: {exc}")
        else:
            try:
                copied += file_path.stat().st_size
            except OSError:
                pass
        if status_callback:
            status_callback(str(rel), copied, total)

    return errors


def build_virtual_profile(profile_root: Path) -> dict:
    roaming = profile_root / "AppData" / "Roaming"
    local = profile_root / "AppData" / "Local"
    local_low = profile_root / "AppData" / "LocalLow"
    temp = profile_root / "Temp"
    documents = profile_root / "Documents"
    chromium = profile_root / "ChromiumData"

    for folder in (roaming, local, local_low, temp, documents, chromium):
        folder.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    drive, path_without_drive = os.path.splitdrive(str(profile_root))
    env.update({
        "__SBX_ROOT": str(profile_root),
        "__SBX_ID": profile_root.parent.name,
        "USERPROFILE": str(profile_root),
        "HOME": str(profile_root),
        "HOMEDRIVE": drive or "C:",
        "HOMEPATH": path_without_drive,
        "APPDATA": str(roaming),
        "LOCALAPPDATA": str(local),
        "LOCALAPPDATA_LOW": str(local_low),
        "TEMP": str(temp),
        "TMP": str(temp),
        "XDG_CONFIG_HOME": str(roaming),
        "XDG_DATA_HOME": str(local),
        "XDG_CACHE_HOME": str(temp),
    })
    return env


class MultiAccountSandboxerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Windows Multi-Account Sandbox Launcher")
        self.geometry("1120x700")
        self.minsize(980, 600)

        BASE_SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
        self.metadata = self.load_metadata()
        self.running_procs = {}
        self.sandboxie_running = set()
        self.copy_cancel = None
        self.worker_events = queue.Queue()
        self.account_creation_in_progress = False

        self.selected_exe = tk.StringVar()
        self.architecture = tk.StringVar(value="Architecture: -")
        self.app_type = tk.StringVar(value="Type: -")
        self.chromium_mode = tk.BooleanVar(value=True)
        self.extra_args = tk.StringVar()
        detected_start = find_sandboxie_start()
        self.sandboxie_start = tk.StringVar(
            value=str(detected_start) if detected_start else ""
        )
        self.sandboxie_enabled = tk.BooleanVar(value=True)
        self.status_text = tk.StringVar(value="Ready. Select a Windows program.")
        self.copy_progress = tk.IntVar(value=0)

        self._build_ui()
        self.refresh_sandbox_list()
        self.after(100, self._process_worker_events)
        self.after(1500, self.poll_processes)

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        top = ttk.LabelFrame(self, text="1. Select Original Program")
        top.pack(fill="x", **pad)
        row = ttk.Frame(top)
        row.pack(fill="x", padx=8, pady=6)
        ttk.Entry(row, textvariable=self.selected_exe, state="readonly").pack(
            side="left", fill="x", expand=True, padx=(0, 8)
        )
        ttk.Button(row, text="Browse .exe...", command=self.browse_exe).pack(side="right")

        details = ttk.Frame(top)
        details.pack(fill="x", padx=8)
        ttk.Label(details, textvariable=self.architecture).pack(side="left", padx=(0, 16))
        ttk.Label(details, textvariable=self.app_type).pack(side="left")

        options = ttk.Frame(top)
        options.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Checkbutton(
            options,
            text="Add Chromium/Electron isolation flags",
            variable=self.chromium_mode,
        ).pack(side="left")

        args_row = ttk.Frame(top)
        args_row.pack(fill="x", padx=8, pady=(2, 6))
        ttk.Label(args_row, text="Optional launch flags:").pack(side="left", padx=(0, 6))
        ttk.Entry(args_row, textvariable=self.extra_args).pack(side="left", fill="x", expand=True)

        sandboxie_row = ttk.Frame(top)
        sandboxie_row.pack(fill="x", padx=8, pady=(2, 6))
        ttk.Checkbutton(
            sandboxie_row,
            text="Use Sandboxie-Plus (true OS isolation; launch from this manager)",
            variable=self.sandboxie_enabled,
        ).pack(side="left", padx=(0, 8))
        ttk.Entry(sandboxie_row, textvariable=self.sandboxie_start).pack(
            side="left", fill="x", expand=True, padx=(0, 8)
        )
        ttk.Button(
            sandboxie_row,
            text="Browse Start.exe...",
            command=self.browse_sandboxie,
        ).pack(side="right")
        ttk.Label(
            top,
            text=(
                "For Explorer, use 'Launch via Sandboxie.cmd' in the account folder. "
                "Opening App\\*.exe directly bypasses isolation."
            ),
        ).pack(anchor="w", padx=10, pady=(0, 4))

        self.create_button = ttk.Button(
            top,
            text="+ Create Sandbox Account",
            command=self.create_sandbox_account,
        )
        self.create_button.pack(anchor="e", padx=8, pady=(0, 8))

        progress = ttk.Frame(top)
        progress.pack(fill="x", padx=8, pady=(0, 8))
        self.progress_bar = ttk.Progressbar(progress, variable=self.copy_progress, maximum=100)
        self.progress_bar.pack(side="left", fill="x", expand=True)
        self.cancel_button = ttk.Button(progress, text="Cancel", command=self.cancel_copy)
        self.cancel_button.pack(side="right", padx=(8, 0))
        self.cancel_button.configure(state="disabled")

        mid = ttk.LabelFrame(self, text="2. Isolated Sandbox Accounts")
        mid.pack(fill="both", expand=True, **pad)

        cols = ("account", "program", "box", "architecture", "status", "ram", "disk", "path")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="browse")
        headings = {
            "account": "Sandbox Name", "program": "Executable",
            "box": "Sandboxie Box",
            "architecture": "Architecture", "status": "Status",
            "ram": "RAM", "disk": "Disk", "path": "Folder Path",
        }
        for column, heading in headings.items():
            self.tree.heading(column, text=heading)
        widths = {
            "account": 160, "program": 120, "box": 150, "architecture": 90,
            "status": 130, "ram": 90, "disk": 90, "path": 280,
        }
        for column, width in widths.items():
            self.tree.column(column, width=width)

        scrollbar = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scrollbar.pack(side="right", fill="y", padx=(0, 8), pady=8)

        actions = ttk.Frame(self)
        actions.pack(fill="x", **pad)
        ttk.Button(actions, text="Launch", command=self.launch_selected).pack(side="left", padx=(0, 5))
        ttk.Button(actions, text="Launch All", command=self.launch_all).pack(side="left", padx=5)
        ttk.Button(actions, text="Stop", command=self.stop_selected).pack(side="left", padx=5)
        ttk.Button(actions, text="Stop All", command=self.stop_all).pack(side="left", padx=5)
        ttk.Button(actions, text="Open Folder", command=self.open_folder).pack(side="left", padx=5)
        ttk.Button(actions, text="Reset Session", command=self.reset_selected).pack(side="left", padx=5)
        ttk.Button(actions, text="Delete", command=self.delete_selected).pack(side="right")

        ttk.Label(self, textvariable=self.status_text, relief="sunken", anchor="w").pack(
            fill="x", side="bottom", padx=10, pady=(0, 8)
        )

    def load_metadata(self) -> dict:
        if not CONFIG_FILE.exists():
            return {}
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            messagebox.showerror("Metadata Error", "The sandbox registry could not be read.")
            return {}

    def save_metadata(self):
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = CONFIG_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.metadata, indent=2), encoding="utf-8")
        temporary.replace(CONFIG_FILE)

    def browse_exe(self):
        path = filedialog.askopenfilename(
            title="Select Windows Application Executable",
            filetypes=[("Windows Executables", "*.exe"), ("All Files", "*.*")],
        )
        if not path:
            return
        exe = Path(path).resolve()
        if not exe.is_file():
            messagebox.showwarning("Invalid Program", "The selected path is not a file.")
            return
        self.selected_exe.set(str(exe))
        pe = detect_pe_architecture(exe)
        app_type = detect_app_type(exe.parent)
        self.architecture.set(f"Architecture: {pe}")
        self.app_type.set(f"Type: {app_type}")
        self.status_text.set(f"Selected: {exe}")

    def browse_sandboxie(self):
        path = filedialog.askopenfilename(
            title="Select Sandboxie-Plus Start.exe",
            filetypes=[("Sandboxie Start", "Start.exe"), ("Executables", "*.exe")],
        )
        if path:
            selected = Path(path).resolve()
            if selected.name.casefold() != "start.exe":
                messagebox.showwarning("Invalid Selection", "Select Sandboxie-Plus Start.exe.")
                return
            self.sandboxie_start.set(str(selected))

    def cancel_copy(self):
        if self.copy_cancel:
            self.copy_cancel.set()

    def create_sandbox_account(self):
        exe_str = self.selected_exe.get().strip()
        if not exe_str:
            messagebox.showwarning("No Program Selected", "Select a valid .exe first.")
            return
        exe_path = Path(exe_str).resolve()
        if not exe_path.is_file():
            messagebox.showwarning("No Program Selected", "Select a valid .exe first.")
            return

        if self.account_creation_in_progress:
            return

        app_folder = exe_path.parent

        if app_folder.resolve() in PROTECTED_DIRS:
            messagebox.showerror(
                "Unsafe Folder",
                f"Cannot clone directly from a protected folder:\n{app_folder}",
            )
            return

        app_name = exe_path.stem
        group = BASE_SANDBOX_ROOT / app_name
        next_num = 1
        while (group / f"Sandbox Account {next_num}").exists():
            next_num += 1

        account_name = f"Sandbox Account {next_num}"
        sandbox_dir = group / account_name
        app_copy = sandbox_dir / "App"
        profile_dir = sandbox_dir / "VirtualFS"
        sandbox_id = f"{app_name}::{account_name}"
        box_name = sandboxie_box_name(exe_path, next_num)
        chromium_mode = self.chromium_mode.get()
        extra_args = self.extra_args.get().strip()
        use_sandboxie = self.sandboxie_enabled.get()
        sandboxie_start = self.sandboxie_start.get().strip()
        architecture = self.architecture.get().partition(":")[2].strip()
        app_type = self.app_type.get().partition(":")[2].strip()

        self.copy_cancel = threading.Event()
        cancel_event = self.copy_cancel
        self.account_creation_in_progress = True
        self.create_button.configure(state="disabled")
        self.copy_progress.set(0)
        self.cancel_button.configure(state="normal")

        def progress(relative: str, copied: int, total: int):
            percent = int((copied / total) * 100) if total else 100
            self.worker_events.put((
                "progress", percent,
                f"Copying {relative} ({format_bytes(copied)} / {format_bytes(total)})",
            ))

        def worker():
            try:
                errors = copy_full_directory(
                    app_folder,
                    app_copy,
                    status_callback=progress,
                    cancel_event=cancel_event,
                )
                profile_dir.mkdir(parents=True, exist_ok=True)
                for folder in (
                    "AppData/Roaming", "AppData/Local", "AppData/LocalLow",
                    "Documents", "Temp", "ChromiumData",
                ):
                    (profile_dir / folder).mkdir(parents=True, exist_ok=True)
                launcher = write_sandboxie_launcher(
                    sandbox_dir,
                    box_name,
                    account_name,
                    exe_path.name,
                    chromium_mode and app_type == "Electron/Chromium",
                )

                config = {
                    "account_name": account_name,
                    "app_name": app_name,
                    "exe_name": exe_path.name,
                    "sandbox_dir": str(sandbox_dir),
                    "copied_exe": str(app_copy / exe_path.name),
                    "profile_dir": str(profile_dir),
                    "chromium_mode": chromium_mode,
                    "extra_args": extra_args,
                    "use_sandboxie": use_sandboxie,
                    "sandboxie_box": box_name,
                    "sandboxie_start": sandboxie_start,
                    "sandboxie_launcher": str(launcher),
                    "architecture": architecture,
                    "app_type": app_type,
                }
                self.worker_events.put(("complete", sandbox_id, config, errors))
            except CopyCancelled:
                if sandbox_dir.exists():
                    shutil.rmtree(sandbox_dir, ignore_errors=True)
                self.worker_events.put(("cancelled",))
            except Exception as exc:
                if sandbox_dir.exists():
                    shutil.rmtree(sandbox_dir, ignore_errors=True)
                self.worker_events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _process_worker_events(self):
        while True:
            try:
                event = self.worker_events.get_nowait()
            except queue.Empty:
                break

            if event[0] == "progress":
                self.copy_progress.set(event[1])
                self.status_text.set(event[2])
            elif event[0] == "complete":
                _, sandbox_id, config, errors = event
                self.metadata[sandbox_id] = config
                try:
                    self.save_metadata()
                except OSError as exc:
                    del self.metadata[sandbox_id]
                    shutil.rmtree(config["sandbox_dir"], ignore_errors=True)
                    messagebox.showerror("Registry Error", f"Could not save sandbox account:\n{exc}")
                    self.status_text.set("Sandbox creation failed.")
                else:
                    self.copy_progress.set(100)
                    message = f"Created {config['account_name']} for {config['app_name']}"
                    if errors:
                        message += f" ({len(errors)} locked or unreadable files skipped)"
                    self.status_text.set(message)
                    self.refresh_sandbox_list()
            elif event[0] == "cancelled":
                self.status_text.set("Sandbox creation cancelled.")
                self.copy_progress.set(0)
            elif event[0] == "error":
                messagebox.showerror("Copy Failed", event[1])
                self.status_text.set("Sandbox creation failed.")

            if event[0] in ("complete", "cancelled", "error"):
                self.account_creation_in_progress = False
                self.create_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")

        self.after(100, self._process_worker_events)

    def refresh_sandbox_list(self):
        selection = self.tree.selection()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for sid, info in sorted(self.metadata.items()):
            process = self.running_procs.get(sid)
            running = process is not None
            try:
                running = running and process.is_running() and process.status() != psutil.STATUS_ZOMBIE
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                running = False
            try:
                ram = format_bytes(process.memory_info().rss) if running else "-"
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                ram = "-"
            disk = format_bytes(dir_size(Path(info["sandbox_dir"])))
            if running and sid in self.sandboxie_running:
                status = f"Sandboxie (PID {process.pid})"
            else:
                status = f"Running (PID {process.pid})" if running else "Stopped"
            self.tree.insert(
                "", "end", iid=sid,
                values=(
                    info["account_name"], info["exe_name"],
                    info.get("sandboxie_box", "-"),
                    info.get("architecture", "-"), status, ram, disk,
                    info["sandbox_dir"],
                ),
            )
        if selection and selection[0] in self.metadata:
            self.tree.selection_set(selection[0])

    def launch_by_id(self, sid: str):
        info = self.metadata[sid]
        copied_exe = Path(info["copied_exe"])
        if not copied_exe.is_file():
            messagebox.showerror("Missing Executable", f"Could not find:\n{copied_exe}")
            return
        profile_dir = Path(info["profile_dir"])
        arguments = []

        if info.get("chromium_mode") and info.get("app_type") == "Electron/Chromium":
            chromium = profile_dir / "ChromiumData"
            chromium.mkdir(parents=True, exist_ok=True)
            temp = profile_dir / "Temp"
            temp.mkdir(parents=True, exist_ok=True)
            arguments.extend([
                f"--user-data-dir={chromium}",
                f"--disk-cache-dir={temp / 'Cache'}",
            ])

        try:
            arguments.extend(split_launch_arguments(info.get("extra_args", "")))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Invalid Launch Arguments", str(exc))
            return

        if self.sandboxie_enabled.get():
            start_exe = Path(
                self.sandboxie_start.get().strip()
                or info.get("sandboxie_start", "")
            )
            if not start_exe.is_file():
                messagebox.showerror(
                    "Sandboxie-Plus Required",
                    "True isolation is not available on this PC yet.\n\n"
                    "Install Sandboxie-Plus, then select its Start.exe here. "
                    "Do not launch the copied .exe directly; use this manager.",
                )
                return

            box_name = info.get("sandboxie_box") or sandboxie_box_name(
                Path(info["copied_exe"]), 1
            )
            box_root = Path(info["sandbox_dir"]) / "SandboxieData"
            try:
                launcher = write_sandboxie_launcher(
                    Path(info["sandbox_dir"]),
                    box_name,
                    info["account_name"],
                    info["exe_name"],
                    bool(
                        info.get("chromium_mode")
                        and info.get("app_type") == "Electron/Chromium"
                    ),
                )
                ensure_sandboxie_box(
                    start_exe,
                    box_name,
                    box_root,
                    info["account_name"],
                )
                command = build_sandboxie_command(
                    start_exe, box_name, copied_exe, arguments
                )
                info["sandboxie_start"] = str(start_exe)
                info["sandboxie_box"] = box_name
                info["sandboxie_launcher"] = str(launcher)
                self.save_metadata()
                process = subprocess.Popen(
                    command,
                    cwd=str(copied_exe.parent),
                )
                try:
                    exit_code = process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    exit_code = None
                if exit_code not in (None, 0):
                    raise RuntimeError(
                        f"Sandboxie Start.exe exited with code {exit_code}. "
                        "Check that the box is enabled in Sandboxie-Plus."
                    )
                self.running_procs[sid] = psutil.Process(process.pid)
                self.sandboxie_running.add(sid)
                self.status_text.set(
                    f"Running {info['account_name']} in isolated box {box_name}."
                )
                self.refresh_sandbox_list()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                messagebox.showerror(
                    "Sandboxie Launch Failed",
                    f"Could not start {info['account_name']} in box '{box_name}':\n{exc}",
                )
            return

        if not messagebox.askyesno(
            "Not OS-isolated",
            "This launch only changes environment-variable hints. It does NOT isolate "
            "Windows registry, credentials, files, or single-instance locks.\n\n"
            "Continue without Sandboxie-Plus?",
        ):
            return

        try:
            env = build_virtual_profile(profile_dir)
            cmd = [str(copied_exe), *arguments]
            process = subprocess.Popen(
                cmd,
                cwd=str(copied_exe.parent),
                env=env,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
            self.running_procs[sid] = psutil.Process(process.pid)
            self.status_text.set(f"Launched {info['account_name']} (PID {process.pid}).")
            self.refresh_sandbox_list()
        except (OSError, subprocess.SubprocessError) as exc:
            messagebox.showerror("Launch Error", f"Failed to launch {info['account_name']}:\n{exc}")

    def selected_ids(self):
        return list(self.tree.selection())

    def launch_selected(self):
        ids = self.selected_ids()
        if not ids:
            messagebox.showinfo("Select Sandbox", "Select a sandbox account first.")
            return
        for sid in ids:
            process = self.running_procs.get(sid)
            if not process or not process.is_running():
                self.launch_by_id(sid)

    def launch_all(self):
        if not self.metadata:
            messagebox.showinfo("No Sandboxes", "Create at least one sandbox account first.")
            return
        for sid in self.metadata:
            process = self.running_procs.get(sid)
            if not process or not process.is_running():
                self.launch_by_id(sid)

    def stop_selected(self):
        ids = self.selected_ids()
        if not ids:
            return
        for sid in ids:
            self.stop_by_id(sid)
        self.refresh_sandbox_list()

    def stop_by_id(self, sid: str):
        process = self.running_procs.pop(sid, None)
        info = self.metadata.get(sid, {})
        is_sandboxie = sid in self.sandboxie_running
        self.sandboxie_running.discard(sid)
        if info.get("sandboxie_box"):
            start_exe = Path(
                self.sandboxie_start.get().strip()
                or info.get("sandboxie_start", "")
            )
            if start_exe.is_file():
                try:
                    result = subprocess.run(
                        [str(start_exe), f"/box:{info['sandboxie_box']}", "/terminate"],
                        timeout=30,
                        check=False,
                    )
                    if result.returncode != 0:
                        messagebox.showerror(
                            "Sandboxie Stop Failed",
                            f"Sandboxie could not stop box '{info['sandboxie_box']}'.",
                        )
                except (OSError, subprocess.SubprocessError) as exc:
                    messagebox.showerror("Sandboxie Stop Failed", str(exc))
            if is_sandboxie or not process:
                return
        if not process:
            return
        try:
            for child in process.children(recursive=True):
                child.terminate()
            process.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    def stop_all(self):
        for sid in list(self.running_procs):
            self.stop_by_id(sid)
        self.status_text.set("Stopped all sandbox processes.")
        self.refresh_sandbox_list()

    def open_folder(self):
        ids = self.selected_ids()
        if not ids:
            return
        folder = Path(self.metadata[ids[0]]["sandbox_dir"])
        if folder.exists():
            os.startfile(folder)

    def reset_selected(self):
        ids = self.selected_ids()
        if not ids:
            return
        sid = ids[0]
        info = self.metadata[sid]
        if not messagebox.askyesno(
            "Reset Session",
            f"Remove session data for '{info['account_name']}'?\nThe copied application will be kept.",
        ):
            return
        self.stop_by_id(sid)
        profile = Path(info["profile_dir"])
        if profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
        sandboxie_data = Path(info["sandbox_dir"]) / "SandboxieData"
        if sandboxie_data.exists():
            shutil.rmtree(sandboxie_data, ignore_errors=True)
        for folder in (
            "AppData/Roaming", "AppData/Local", "AppData/LocalLow",
            "Documents", "Temp", "ChromiumData",
        ):
            (profile / folder).mkdir(parents=True, exist_ok=True)
        self.status_text.set(f"Reset session data for {info['account_name']}.")
        self.refresh_sandbox_list()

    def delete_selected(self):
        ids = self.selected_ids()
        if not ids:
            return
        sid = ids[0]
        info = self.metadata[sid]
        if not messagebox.askyesno(
            "Delete Sandbox",
            f"Permanently delete '{info['account_name']}' and all its copied files?\n"
            "The original program will not be affected.",
        ):
            return
        self.stop_by_id(sid)
        try:
            shutil.rmtree(info["sandbox_dir"], ignore_errors=False)
            del self.metadata[sid]
            self.save_metadata()
            self.status_text.set(f"Deleted {info['account_name']}.")
            self.refresh_sandbox_list()
        except OSError as exc:
            messagebox.showerror("Delete Failed", f"Close files inside the sandbox first.\n\n{exc}")

    def poll_processes(self):
        changed = False
        for sid, process in list(self.running_procs.items()):
            try:
                if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                    del self.running_procs[sid]
                    self.sandboxie_running.discard(sid)
                    changed = True
            except psutil.NoSuchProcess:
                del self.running_procs[sid]
                self.sandboxie_running.discard(sid)
                changed = True
        if changed:
            self.refresh_sandbox_list()
        self.after(1500, self.poll_processes)


if __name__ == "__main__":
    if sys.platform != "win32":
        messagebox = None
        print("Warning: This application is designed for Windows.")
    try:
        app = MultiAccountSandboxerApp()
        app.mainloop()
    except Exception:
        print("[CRITICAL ERROR]")
        traceback.print_exc()
