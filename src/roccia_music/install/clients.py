"""Register this MCP server with AI clients (Claude Code, Claude Desktop, Cursor, VS Code, Windsurf, Codex).

Always two steps: `register(client)` (dry_run=True, the default) returns the exact change (command to run, or the
config file with a unified diff of the JSON/TOML entry) for the AI to show the user; `register(client, dry_run=False)`
applies it after the user's yes. Existing config files are backed up (`<file>.bak`) before writing and other servers in
them are preserved. Also installs the skill folder for clients that support skills (Claude Code).

CLI (no MCP needed, for the AI doing the install):
    python -m roccia_music setup <client> [--apply] [--scope user|project] [--uvx]
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from ..core import paths
from ..core.errors import RocciaError

SERVER_NAME = "roccia-mcp"
REPO_URL = "https://github.com/TheRealGalli/RocciaAudio"
CLIENTS = ("claude-code", "claude-desktop", "cursor", "vscode", "windsurf", "codex")


def command_line(mode: str = "venv") -> list[str]:
    """The exact command a client should run to start this server.
    mode "venv": this interpreter (`<venv python> -m roccia_music`, absolute path: works without activating the venv);
    mode "uvx":  `uvx --from git+<repo> roccia-mcp` (no clone needed; uv caches the environment)."""
    if mode == "uvx":
        return ["uvx", "--from", f"git+{REPO_URL}", "roccia-mcp"]
    if mode != "venv":
        raise RocciaError(f"unknown mode {mode!r}", hint="use 'venv' or 'uvx'")
    return [str(Path(sys.executable).absolute()), "-m", "roccia_music"]


def _home() -> Path:
    return Path.home()


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or (_home() / "AppData" / "Roaming"))


def config_path(client: str, scope: str = "user", project_dir: str | None = None) -> Path | None:
    """Config file of a JSON/TOML-configured client (None for Claude Code, which has its own CLI)."""
    proj = Path(project_dir or os.getcwd())
    if client == "claude-desktop":
        if sys.platform == "darwin":
            return _home() / "Library/Application Support/Claude/claude_desktop_config.json"
        if sys.platform.startswith("win"):
            return _appdata() / "Claude/claude_desktop_config.json"
        return _home() / ".config/Claude/claude_desktop_config.json"
    if client == "cursor":
        return proj / ".cursor/mcp.json" if scope == "project" else _home() / ".cursor/mcp.json"
    if client == "vscode":
        if scope == "project":
            return proj / ".vscode/mcp.json"
        if sys.platform == "darwin":
            return _home() / "Library/Application Support/Code/User/mcp.json"
        if sys.platform.startswith("win"):
            return _appdata() / "Code/User/mcp.json"
        return _home() / ".config/Code/User/mcp.json"
    if client == "windsurf":
        return _home() / ".codeium/windsurf/mcp_config.json"
    if client == "codex":
        return _home() / ".codex/config.toml"
    if client == "claude-code":
        return None
    raise RocciaError(f"unknown client {client!r}", hint=f"clients: {', '.join(CLIENTS)}")


def _entry(client: str, cmd: list[str]) -> dict:
    e = {"command": cmd[0], "args": cmd[1:]}
    if client == "vscode":
        e = {"type": "stdio", **e}
    return e


def _json_change(path: Path, client: str, cmd: list[str]) -> tuple[str, str]:
    key = "servers" if client == "vscode" else "mcpServers"
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        data = json.loads(old) if old.strip() else {}
    except json.JSONDecodeError as e:
        raise RocciaError(f"{path} is not valid JSON ({e})", hint="fix or move that file, then try again") from None
    if not isinstance(data, dict):
        raise RocciaError(f"{path}: unexpected content (not a JSON object)")
    servers = data.setdefault(key, {})
    if not isinstance(servers, dict):
        raise RocciaError(f"{path}: expected an object for {key}")
    existing = servers.get(SERVER_NAME, {})
    if not isinstance(existing, dict) or "url" in existing or existing.get("type", "stdio") != "stdio":
        raise RocciaError(f"{path}: review the existing {SERVER_NAME} connection before switching to local stdio")
    # Keep explicit workspace paths, timeouts, disabled tools and other client settings.
    servers[SERVER_NAME] = {**existing, **_entry(client, cmd)}
    return old, json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _toml_change(path: Path, cmd: list[str]) -> tuple[str, str]:
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    header = f"[mcp_servers.{SERVER_NAME}]"
    block = f"{header}\ncommand = {json.dumps(cmd[0])}\nargs = {json.dumps(cmd[1:])}\n"
    # Edit only the two lines we generate. Never discard unknown settings or a
    # nested environment table. A custom/multiline command needs manual review.
    match = re.search(rf"^{re.escape(header)}\ncommand = [^\n]+\nargs = \[[^\n]*\](?:\n|$)", old, re.M)
    if match:
        return old, old[:match.start()] + block + old[match.end():]
    if re.search(rf"^\s*\[\s*mcp_servers\s*\.\s*['\"]?{re.escape(SERVER_NAME)}['\"]?\s*[\].]", old, re.M):
        raise RocciaError(f"{path}: custom {SERVER_NAME} settings found. Review the existing command and args.")
    return old, old + ("\n" if old and not old.endswith("\n") else "") + ("\n" if old.strip() else "") + block


def skill_target(scope: str = "user", project_dir: str | None = None) -> Path:
    """Where Claude Code looks for skills."""
    base = Path(project_dir or os.getcwd()) / ".claude" if scope == "project" else _home() / ".claude"
    return base / "skills" / "roccia-music"


def register(client: str, scope: str = "user", dry_run: bool = True, mode: str = "venv",
             project_dir: str | None = None, install_skill: bool = True) -> dict:
    """Register (or show how to register) the server with `client`. dry_run=True changes nothing."""
    if client not in CLIENTS:
        raise RocciaError(f"unknown client {client!r}", hint=f"clients: {', '.join(CLIENTS)}")
    if scope not in ("user", "project"):
        raise RocciaError("scope must be 'user' or 'project'")
    cmd = command_line(mode)
    out: dict = {"client": client, "scope": scope, "dry_run": dry_run, "server_command": cmd}

    if client == "claude-code":
        cc = shutil.which("claude")
        argv = ["claude", "mcp", "add", "--scope", scope, SERVER_NAME, "--", *cmd]
        out["command"] = argv
        out["skill"] = {"from": str(paths.skill_dir()), "to": str(skill_target(scope, project_dir))} if install_skill else None
        if dry_run:
            out["message"] = ("Show the user this command and the skill copy; after a yes, run register again with "
                              "dry_run=false (or run the command yourself). Restart Claude Code afterwards.")
            return out
        if not cc:
            raise RocciaError("the `claude` CLI is not on PATH", hint="run the command shown in 'command' from the Claude Code terminal")
        # Never remove a user's existing entry before a possibly failing add.
        r = subprocess.run([cc, *argv[1:]], capture_output=True, text=True, cwd=project_dir)
        if r.returncode != 0:
            raise RocciaError(f"claude mcp add failed: {r.stderr.strip() or r.stdout.strip()}")
        out["output"] = r.stdout.strip()
        if install_skill:
            target = skill_target(scope, project_dir)
            if target.exists() or target.is_symlink():
                out["skill"]["preserved"] = str(target)
            else:
                out["skill"]["installed"] = str(_copy_skill(target))
        out["message"] = "Registered. Restart Claude Code (or run /mcp) so it starts the server."
        return out

    path = config_path(client, scope, project_dir)
    old, new = _toml_change(path, cmd) if client == "codex" else _json_change(path, client, cmd)
    diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=str(path) + " (now)",
                                        tofile=str(path) + " (after)"))
    out.update({"config_file": str(path), "exists": path.exists(), "diff": diff or "(no change: already registered)"})
    if dry_run:
        out["message"] = "Show the user this diff; after a yes, call again with dry_run=false. Then restart the client."
        return out
    if old != new:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
            out["backup"] = str(path.with_name(path.name + ".bak"))
        path.write_text(new, encoding="utf-8")
    out["message"] = f"Written. Restart {client} so it starts the server."
    return out


def _copy_skill(dest: Path) -> Path:
    src = paths.skill_dir()
    if not (src / "SKILL.md").exists():
        raise RocciaError(f"skill folder not found at {src}")
    shutil.copytree(src, dest)
    return dest
