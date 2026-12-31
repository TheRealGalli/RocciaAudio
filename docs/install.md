# Installing Roccia Audio

The short version for AIs is [AGENTS.md](../AGENTS.md). This page has the details for every client and OS.

Roccia Audio powers music production in [Roccia MCP](https://rocciamcp.com/). It works independently
of [Roccia Vision](https://rocciamcp.com/modules.html#vision), a separate module for 3D design and animation.
The browser demo works without installation. A full Audio installation uses about 8 GB.

| part | size | how it arrives |
|---|---|---|
| code and libraries (PyTorch, CLAP "artificial ear", Demucs stem separation, Signalsmith stretch and ffmpeg included) | ~1.2 GB | `pip install -e .` |
| the five free plugins for this computer, with Surge XT's patches and Dexed's cartridges | ~0.35 GB (0.6 GB unpacked) | `python -m roccia_music install --apply` (or the `sounds_install` tool) |
| the whole free sound library (core + every section) | ~5.6 GB | same command |
| listening models (CLAP ear 0.6 GB, Demucs 0.1 GB, speech for voice ideas 0.5 GB) | ~1.2 GB | same command |

Requirements: Python 3.10-3.13 (64-bit). For Studio constellations install Node.js 22.12 or later. Nothing has to be installed by hand: no plugin installers, no clicks, no
admin password. The plugins exist for macOS (Apple Silicon and Intel), Windows x64 and Linux x64; on other
processors (Windows or Linux on ARM) everything else works and the synth recipes and plugin colours are skipped.

## 1. Get the code and install it

### Fresh Roccia MCP installation

Use one of these paths. The **Audio folder** is always the folder immediately above `motore/`.

| Starting point | Audio folder | What to do |
|---|---|---|
| [Roccia MCP website](https://rocciamcp.com/) | `Roccia MCP/Roccia Audio/` | Choose **Download MCP** in a desktop browser or extract [Roccia MCP.zip](https://rocciamcp.com/Roccia%20MCP.zip) once in an empty location. |
| Standalone [RocciaAudio.zip](https://github.com/TheRealGalli/RocciaAudio/releases/download/v0.15.3/RocciaAudio.zip) from [Audio releases](https://github.com/TheRealGalli/RocciaAudio/releases) | `Roccia Audio/` | Extract once in an empty location. To add Audio to a fresh portal, extract inside `Roccia MCP/` only if no audio installation is present. |
| Existing installation | The folder already containing `motore/`, often `Roccia MCP/` | Leave all files in place. See [updates](#updates-and-existing-installations). |
| Source only | For a new workspace use `Roccia MCP/Roccia Audio/` | Follow the source steps below. |

The two starter ZIPs include the browser interface, indexed starter library and AI instructions.
Open `Roccia MCP.html` **inside Audio** or [the website](https://rocciamcp.com/) in Chrome or Edge.
Choose **Open folder** and select the Audio folder or its shared Roccia MCP parent. A shared workspace also has a file called
`Roccia MCP.html` at the top level, which opens the portal. Give your chat access to the main folder
to coordinate modules, or just Audio to work on music. In either case, verify the Audio path in Studio.

For assisted setup, paste the instructions from **How it works** into Claude or another MCP client
with access to local files and a terminal. The browser does not configure the AI client by itself.
For manual setup, skip the source steps if you already have a starter package.

### From source only

The [Audio source repository](https://github.com/TheRealGalli/RocciaAudio) contains the contents
of `motore/`. The [portal repository](https://github.com/TheRealGalli/roccia-mcp) manages the shared
workspace. For a fresh install with no existing folder, run this in a macOS or Linux shell.
Adapt the Desktop location if needed. If using the GitHub source ZIP, place its extracted contents
directly in `motore/` in place of the clone step.

```bash
(
  set -e
  base="$HOME/Desktop/Roccia MCP"
  studio="$base/Roccia Audio"
  if [ -e "$base/motore" ] || [ -e "$base/progetti" ] || [ -e "$base/suoni-miei" ] || [ -e "$base/.studio" ] || [ -e "$studio" ]; then
    echo "Existing Audio folder. Check the installation before continuing."
    exit 1
  fi
  mkdir -p "$studio/progetti" "$studio/suoni-miei" "$studio/.studio"
  touch "$studio/.studio/locale"
  git clone https://github.com/TheRealGalli/RocciaAudio "$studio/motore"
)
```

On Windows, create the same folders. In PowerShell, create the empty marker with
`New-Item -ItemType File -Path ".studio/locale"` from the Audio folder and run
`git clone https://github.com/TheRealGalli/RocciaAudio motore` there.

### Finish setup

For a fresh installation, open a terminal **inside the Audio folder**. Check that
`motore/pyproject.toml` exists before continuing. Use Python 3.10–3.13. On Windows,
use `py -3.12 -m venv .venv` and replace `.venv/bin/python` with `.venv\Scripts\python.exe`.
Review the download list from `install` before running `install --apply`.

```bash
cd motore
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m roccia_music install
.venv/bin/python -m roccia_music install --apply
.venv/bin/python -m roccia_music doctor
.venv/bin/python scripts/loops_html.py ..
```

The last command rebuilds the Audio interface and index in the parent of `motore/`.
For a new source checkout only, copy `docs/workspace.md` to `../AGENTS.md` and `../CLAUDE.md`
and `docs/primi-passi.md` to `../LEGGIMI.md` if these files are missing. Preserve existing instructions.
Continue with [client registration](#2-register-the-server-with-your-ai-client). Check
`guide(topic="studio")` for the same Audio folder and `studio_rows` for track references.
Use `progetti/` for songs, `suoni-miei/` for personal sounds and `.studio/` for browser state.

### Updates and existing installations

1. Locate the existing Audio folder and its environment, including `venv/` on older machines.
   If both `motore/` and `Roccia Audio/motore/` exist, choose which installation to use first.
   Check the configured client, browser selection and project list. Keep custom paths.
2. Back up your work. In a Git checkout, check `git remote -v`, `git status` and `git branch --show-current`.
   Only a clean `TheRealGalli/RocciaAudio` clone on main should pull Audio updates from that main branch.
   Earlier clones may still point to the portal. Pulling portal changes into `motore/` can replace the engine.
   Compare a separate Audio release with your installation following [AGENTS.md](../AGENTS.md#update-an-existing-installation).
3. Preserve projects, takes, personal samples, packs, customisations and client settings.
   Never extract a new starter over an existing workspace. For incomplete setups, inspect the existing
   files and resume missing dependencies with the existing Python. Recheck `doctor`, rebuild the index
   and reload the client after updating the engine.

### Separate CLI use with uv / uvx (no clone)

```bash
uvx --from git+https://github.com/TheRealGalli/RocciaAudio roccia-mcp      # starts the server over stdio
uvx --from git+https://github.com/TheRealGalli/RocciaAudio roccia-mcp doctor
```

For a local checkout use `uvx --from . roccia-mcp`. The `setup` command below accepts `--uvx`.
A standalone CLI process may use a different data directory. For an existing folder installation,
use its own Python and check the paths reported by `doctor` before downloading anything.

## 2. Register the server with your AI client

The Python distribution, CLI and audio server ID remain `roccia-mcp`. The server command is
`<absolute path to the venv python> -m roccia_music` (or the uvx command above). Check existing
registrations before adding one. Keep other servers and any custom settings. From `motore/`,
preview the change first. Run the second command only after reviewing the preview.

```bash
.venv/bin/python -m roccia_music setup claude-code            # preview
.venv/bin/python -m roccia_music setup claude-code --apply    # do it
```

| client | what `setup` does | config file (user scope) |
|---|---|---|
| `claude-code` | runs `claude mcp add --scope user roccia-mcp -- <cmd>` and copies the skill to `~/.claude/skills/roccia-music` | managed by the `claude` CLI |
| `claude-desktop` | adds `mcpServers.roccia-mcp` | macOS `~/Library/Application Support/Claude/claude_desktop_config.json`, Windows `%APPDATA%\Claude\claude_desktop_config.json` |
| `cursor` | adds `mcpServers.roccia-mcp` | `~/.cursor/mcp.json` (`--scope project`: `.cursor/mcp.json`) |
| `vscode` | adds `servers.roccia-mcp` (`"type": "stdio"`) | user `Code/User/mcp.json` (`--scope project`: `.vscode/mcp.json`) |
| `windsurf` | adds `mcpServers.roccia-mcp` | `~/.codeium/windsurf/mcp_config.json` |
| `codex` | adds `[mcp_servers.roccia-mcp]` | `~/.codex/config.toml` |

Any other MCP client: add a stdio server named `roccia-mcp` with the command above. Restart the client afterwards.
Once the server runs, the `client_register` tool does the same from inside a conversation (preview, then `apply=true`).

The skill (`skill/roccia-music/`) is also served by the server itself: the `guide` tool, the `roccia://skill` and
`roccia://method/...` resources and the prompts, so clients without skill support get the same method.

## 3. First run

- `doctor` reports Python, ffmpeg, libraries, plugins, sound packs, the heavy-job lock, RAM and disk, with next steps.
- Sounds and models: if `doctor` says the installation is not complete, `sounds_install()` (no arguments) downloads
  everything that is missing: every part of the sound library from the GitHub Release (one file at a time, resumable,
  SHA-256 verified, each part needs ~2.2x its size free while it unpacks) into the user data folder
  (`ROCCIA_MUSIC_HOME` overrides it), then the CLAP and Demucs models into their usual caches
  (`~/.cache/huggingface`). The small starter set inside the code only keeps things working meanwhile.
- Plugins: the same step installs the five free plugins. The release manifest lists one file per OS
  (`roccia-plugins-mac|win|linux-v1.zip` on the release `plugins-v1`); the one for this computer is downloaded
  (resumable, SHA-256 verified) and unpacked into `<data folder>/plugins` (`ROCCIA_MUSIC_PLUGINS` overrides it). They
  are found there before any copy installed by hand, so every computer plays the same versions. `plugins_install()`
  repairs or updates them alone. What is inside, and where it comes from:

  | plugin | version | licence | official source |
  |---|---|---|---|
  | Surge XT (+ its patches and wavetables) | 1.3.4 | GPL-3.0 | surge-synthesizer.github.io |
  | Dexed (+ its built-in cartridges) | 1.1.1 | GPL-3.0 | asb2m10.github.io/dexed |
  | Odin2 | 2.4.2 | GPL-3.0 | thewavewarden.com/odin2 |
  | CHOW Tape Model | 2.11.4 | GPL-3.0 | chowdsp.com |
  | Airwindows Consolidated | 2026-12-13 build | MIT | airwindows.com/consolidated |

  Each file is built from the authors' official release files (sha256-pinned in `scripts/build_plugins.py`), with
  the bundles unchanged (macOS code signatures intact), `LICENSES/` and `SOURCES.md`; the complete source code of every
  plugin is attached to the same release. The `Plugins` workflow builds the three files, installs each one the way
  users get it and plays every recipe on macOS, Windows and Linux before publishing.
  On Linux the plugins need the usual desktop libraries (freetype, fontconfig, X11, ALSA), present on any desktop.
- OTT (Xfer) and TDR Nova (Tokyo Dawn) are free but closed source, so they cannot be redistributed and are not part of
  the package. Nothing needs them: the bus key `"ott"` and recipes that name OTT use Roccia's own multiband
  (`fx/multiband.py`) when Xfer OTT is not installed, and the real one when it is. If a user asks for them,
  `plugins_install(["OTT"])` shows the maker's installer and, after a yes, opens it for them.

- ffmpeg (MP3/M4A delivery) comes with the package (the `imageio-ffmpeg` dependency ships the program for every OS).
  If a system ffmpeg is on PATH it is used instead; `doctor` shows which one (`ffmpeg_source`).

## 4. Long renders and timeouts

Tools run off the server's event loop, so the server stays responsive. If your client gives up on long tool calls,
use `job_start(tool="render", arguments={...})` and poll `job_status(job_id, wait_s=30)`.

## 5. Environment variables

For an editable installation under `motore/`, the empty marker `.studio/locale` in the Audio
folder lets the engine find its workspace, library and caches when launched from another directory.
Keep explicit client paths. When needed, set per-process absolute paths in the MCP client.

| Variable | Target |
|---|---|
| `ROCCIA_STUDIO_DIR` | The Audio folder that contains `motore/` and `progetti/` |
| `ROCCIA_MUSIC_DIR` | The same Audio folder for the local AV exchange |
| `ROCCIA_VISION_DIR` | An existing, authorised Vision module, typically `Roccia MCP/Roccia Vision/` |
| `VISIONS_HOME` | The existing Vision projects directory, usually `Roccia Vision/projects/` |

Only set Vision paths if using Vision. Keep songs and scenes in separate project folders.
For timing previews, read [Timing and motion](../skill/roccia-music/references/av-controls.md).

To select particular executables, set `ROCCIA_NODE` and/or `ROCCIA_FFMPEG` in the environment of the
MCP server. Use absolute paths to the actual programs, including the `.exe` extension on Windows.
A path can contain spaces. Leave out command flags and surrounding quotes in the variable value.
Restart the client and run `doctor`. The source for each valid override is `environment`.
If the program cannot run or Node.js is older than 22.12, fix the path or unset the variable.
An invalid override prevents automatic fallback for that program. Unset variables keep the usual search order.

`ROCCIA_MUSIC_HOME` (data root), `ROCCIA_MUSIC_PACKS` (pack folder), `ROCCIA_MUSIC_LOCK` (heavy-job lock file),
`ROCCIA_MUSIC_NO_LOCK=1` (disable the lock on big machines/CI), `ROCCIA_MUSIC_PLUGINS` (where the package's plugins
are unpacked), `ROCCIA_MUSIC_VST3` (extra plugin folder, searched first), `ROCCIA_MUSIC_SURGE_DATA`,
`ROCCIA_MUSIC_DEXED_CARTRIDGES`, `ROCCIA_MUSIC_DOWNLOADS` (where the OTT / TDR Nova installers go, if asked for),
`ROCCIA_MUSIC_MANIFEST_URL` (alternative sound-pack manifest).

## 6. Uninstall

Remove the client entry (`claude mcp remove roccia-mcp`, or delete the `roccia-mcp` entry from the config file),
then back up your music. The engine lives in `motore/`. Keep the parent Audio folder,
`progetti/`, `suoni-miei/`, `.studio/`, the shared workspace and any other modules.
Check `doctor` for installed data and custom paths before removing any files.

## 7. Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -m "not heavy and not plugins and not pack and not network"   # light tests (CI)
.venv/bin/pytest -m heavy tests/e2e -s                                          # end-to-end beat through stdio
.venv/bin/ruff check src tests
```
