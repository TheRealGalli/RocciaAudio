"""Portable Audio, the legacy Studio layout, and handoff to a private Vision installation."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from roccia_music.core.errors import RocciaError
from roccia_music.install import clients
from roccia_music.sounds import pack
from roccia_music.studio import config, folder
from roccia_music.studio.api import ApiError, Studio
from roccia_music.studio.av_score import studio_av_score


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("ROCCIA_STUDIO_CONFIG_DIR", str(tmp_path / "config"))
    for key in ("ROCCIA_STUDIO_DIR", "ROCCIA_MUSIC_DIR", "ROCCIA_VISION_DIR", "VISIONS_HOME"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path / "Desktop" / "Roccia MCP"


def audio(folder):
    marker = folder / "motore/src/roccia_music/server.py"
    marker.parent.mkdir(parents=True)
    marker.touch()
    (folder / "motore/pyproject.toml").touch()
    (folder / ".studio").mkdir()
    (folder / ".studio/locale").touch()
    return folder


def test_new_legacy_and_custom(base, monkeypatch):
    assert config.folder() == (base / "Roccia Audio", False)
    assert not base.exists()
    audio(base)
    assert config.folder() == (base, False)
    adopted = base.parent / "My Studio"
    config.save_folder(adopted)
    assert config.folder() == (adopted, True)
    monkeypatch.setenv("ROCCIA_STUDIO_DIR", str(base))
    assert config.folder() == (base, True)


def test_parent_and_relocated_module(base, monkeypatch):
    module = audio(base / "Roccia Audio")
    assert config.folder() == (module, False)
    moved = base.rename(base.with_name("My studio"))
    config.save_folder(moved)
    assert config.folder() == (moved / "Roccia Audio", True)
    monkeypatch.setenv("ROCCIA_STUDIO_DIR", str(moved))
    assert config.folder() == (moved / "Roccia Audio", True)
    studio = Studio(moved, True)
    assert studio.root == moved / "Roccia Audio"
    studio.r_cartella({}, {"azione": "usa", "path": str(moved)})
    assert (studio.root / "progetti").is_dir()
    assert not (moved / "progetti").exists()


def test_refuse_missing_incomplete_or_duplicate_modules_before_any_write(base):
    (base / "Roccia Vision").mkdir(parents=True)
    studio = Studio(base.parent / "other", True)
    with pytest.raises(ApiError, match="no Roccia Audio"):
        studio.r_cartella({}, {"azione": "usa", "path": str(base)})
    module = base / "Roccia Audio"
    module.mkdir()
    with pytest.raises(RocciaError, match="Incomplete"):
        config.folder()
    audio(module)
    audio(base)
    with pytest.raises(ApiError, match="Both"):
        studio.r_cartella({}, {"azione": "usa", "path": str(base)})
    assert studio.root == base.parent / "other"
    assert not (base / "progetti").exists() and not (module / "progetti").exists()
    assert not config.config_path().exists()
    assert config.audio_folder(module) == module


def test_explicit_legacy_layout_keeps_songs_separate(base, monkeypatch):
    audio(base)
    other = audio(base / "Roccia Audio")
    for root in (base, other, base / "Roccia Vision"):
        (root / "progetti/song").mkdir(parents=True)
        (root / "progetti/song/project.json").write_text("{}")
    monkeypatch.setenv("ROCCIA_STUDIO_DIR", str(base))
    with pytest.raises(RocciaError, match="Both"):
        config.folder()
    monkeypatch.setenv("ROCCIA_MUSIC_DIR", str(base))
    assert config.folder() == (base, True)
    assert folder.scan_projects(base) == [base / "progetti/song"]
    with pytest.raises(folder.PathError):
        folder.project_dir(base, "Roccia Audio/progetti/song")


def test_av_handoff_uses_same_workspace_and_rejects_ambiguity(base, monkeypatch):
    module = audio(base / "Roccia Audio")
    song = module / "progetti/song"
    (song / "arrangements").mkdir(parents=True)
    (song / "project.json").write_text("{}")
    arr = {"schema": "roccia.arrangement/1", "title": "Test", "bpm": 120, "tracks": [], "bars": 1}
    (song / "arrangements/v1.json").write_text(json.dumps(arr))

    def export():
        return studio_av_score(str(song), "v1", "mask", action="export", controls="score")

    vision = base / "Roccia Vision"
    (vision / "mcp").mkdir(parents=True)
    (vision / "mcp/server.js").touch()
    scene = vision / "projects/mask"
    for subdir in ("assets", "versions", "out"):
        (scene / subdir).mkdir(parents=True)
    timing = export()["timing"]
    assert (scene / timing).is_file()
    monkeypatch.setenv("ROCCIA_STUDIO_DIR", str(base))
    assert export()["timing"] == timing
    monkeypatch.setenv("ROCCIA_MUSIC_DIR", str(audio(base.parent / "other")))
    with pytest.raises(RocciaError, match="conflict"):
        export()
    monkeypatch.setenv("ROCCIA_MUSIC_DIR", str(module))
    (base / "MCP Vision/mcp").mkdir(parents=True)
    (base / "MCP Vision/mcp/server.js").touch()
    with pytest.raises(RocciaError, match="Multiple Vision"):
        export()
    monkeypatch.setenv("ROCCIA_VISION_DIR", str(vision))
    assert export()["timing"] == timing


def test_repository_and_catalog(monkeypatch):
    assert clients.command_line("uvx") == ["uvx", "--from", "git+https://github.com/TheRealGalli/RocciaAudio", "roccia-mcp"]
    monkeypatch.delenv("ROCCIA_MUSIC_MANIFEST_URL", raising=False)
    assert pack.manifest_url().endswith("/roccia-mcp/releases/download/sounds-v2/roccia-sounds.json")
    monkeypatch.setenv("ROCCIA_MUSIC_MANIFEST_URL", "file:///local/catalog.json")
    assert pack.manifest_url() == "file:///local/catalog.json"


def test_client_settings_are_preserved(base):
    config_file = clients.config_path("cursor")
    config_file.parent.mkdir(parents=True)
    existing = {"command": "python", "env": {"ROCCIA_STUDIO_DIR": "custom"}, "disabled": True}
    config_file.write_text(json.dumps({"mcpServers": {"roccia-mcp": existing}}))
    clients.register("cursor", dry_run=False)
    entry = json.loads(config_file.read_text())["mcpServers"]["roccia-mcp"]
    assert entry["env"] == existing["env"] and entry["disabled"]
    clients.register("codex", dry_run=False)
    config_file = clients.config_path("codex")
    extra = 'enabled = false\n[mcp_servers.roccia-mcp.env]\nROCCIA_STUDIO_DIR = "custom"\n'
    config_file.write_text(config_file.read_text() + extra)
    clients.register("codex", dry_run=False, mode="uvx")
    assert config_file.read_text().endswith(extra) and "RocciaAudio" in config_file.read_text()
    config_file.write_text("[mcp_servers.roccia-mcp]\nargs = [\n]\n")
    with pytest.raises(RocciaError, match="custom"):
        clients.register("codex", dry_run=False)


def test_claude_failure_never_removes_previous_registration(base):
    with patch.object(clients.shutil, "which", return_value="claude"), patch.object(clients.subprocess, "run") as call:
        call.return_value.returncode = 1
        with pytest.raises(RocciaError, match="add failed"):
            clients.register("claude-code", dry_run=False)
    assert call.call_count == 1 and call.call_args.args[0][:3] == ["claude", "mcp", "add"]
