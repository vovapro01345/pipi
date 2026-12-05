# PIPI — terminal music player

**PIPI 10.0.0 — modular source release**

PIPI is a terminal music player built with Python and Textual. Version 10.0.0 introduces a modular codebase, plugin API, safer configuration handling, a library scanner, SQLite improvements, and automated tests.

## Download the complete source

The full PIPI 10.0.0 source bundle contains the application, Python modules, example plugin, tests, build files, and documentation:

[Download PIPI 10.0.0 source bundle (TAR.XZ)](https://github.com/vovapro01345/pipi/raw/refs/heads/main/PIPI-10.0.0-source.tar.xz)

SHA-256: `02d60028ff451d0d47713b8bb12e1f11d3dd1680c6197f024e8f725715b93635`

Extract it into a new folder. Do not extract it over your existing music data or configuration.

## Install and run

Requires Python 3.10+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python PIPI.py
```

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python PIPI.py
```

FFmpeg is recommended for audio conversion and visualization. `yt-dlp` is used for supported downloads.

## Plugin system

Place plugins in the `plugins/` directory. A plugin subclasses `BasePlugin` from `pipi.plugin_api` and provides a unique `id`, `name`, and `version`. Plugins must be explicitly enabled in `config.json` under `plugins.enabled`.

Example plugin: `plugins/example_tools.py`.

List available plugins:

```bash
python PIPI.py --list-plugins
```

Enable or disable a plugin:

```bash
python PIPI.py --enable-plugin example_tools
python PIPI.py --disable-plugin example_tools
```

Plugins execute as normal Python code with the permissions of the current user. Only use plugins you trust.

## Diagnostics

```bash
python PIPI.py --scan-only
python -m pytest -q
```

## Source layout

- `pipi/` — application modules (configuration, database, player, downloader, scanner, UI, visualizer, covers, plugin API)
- `plugins/` — external plugins and example
- `tests/` — automated tests
- `PIPI.py` — application entry point

## License

MIT — see [LICENSE](LICENSE).