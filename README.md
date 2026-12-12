# Sandbox MCP

A Windows desktop app for managing isolated application accounts. It uses
Sandboxie-Plus for OS-level isolation when available; the app can also run
without Sandboxie-Plus using its virtual-profile mode.

## Requirements

- Windows
- Python 3 with Tkinter
- Sandboxie-Plus for OS-level sandboxing (optional)

The `Sandbox exe` folder contains the official Sandboxie-Plus v1.19.1 x64
installer. For ARM64, download the matching installer from the
[official release page](https://github.com/sandboxie-plus/Sandboxie/releases/tag/v1.19.1).

## Setup and run

1. Run `setup.bat` to create the local Python environment and install `psutil`.
2. To use Sandboxie-Plus, run `Sandbox exe\Sandboxie-Plus-x64-v1.19.1.exe`
   and follow its installer prompts. It may request administrator permission
   to install its driver.
3. Run `run.bat` to start the app. It searches standard Program Files
   locations for Sandboxie-Plus; if it is installed elsewhere, select its
   `Start.exe` in the app.

Without Sandboxie-Plus, the app offers virtual-profile isolation, but this
does not provide the same OS-level isolation.

## Local data

The app creates `Sandboxes/` beside the program. It can contain copied
applications, account profiles, and registry data. Keep it local; it is
excluded from this repository.

Run the unit tests with:

```bat
.venv\Scripts\python.exe -m unittest -v
```

## Third-party software

The bundled Sandboxie-Plus installer is an unmodified official release.
Its license permits free redistribution of original, unmodified binaries;
see [`Sandbox exe/LICENSE.Plus.txt`](<Sandbox exe/LICENSE.Plus.txt>).

Official release: https://github.com/sandboxie-plus/Sandboxie/releases/tag/v1.19.1

SHA-256: `443b528766f4e6448632fd94afa7df5d9e1c52e13940db79139d4070da3aa384`
