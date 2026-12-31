"""Use small in-memory archives to check the public distribution boundaries."""
import io
import json
import stat
from zipfile import ZipFile, ZipInfo

import pytest

from scripts import build_download
from scripts import check_release as release


def verify(entries, tracked=(), label="site.zip"):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    with ZipFile(data) as archive:
        release.check_archive(archive, label, set(tracked))


def starter(root="Roccia MCP/"):
    return {root + name: b"" for name in (
        ".studio/", ".studio/locale", "progetti/", "suoni-miei/", "motore/", "AGENTS.md", "CLAUDE.md", "LEGGIMI.md",
        "Roccia MCP.html", "motore/libreria.json",
    )}


def workspace():
    portal = {f"Roccia MCP/{name}": b"" for name in ("AGENTS.md", "CLAUDE.md", "LEGGIMI.md", "Roccia MCP.html", "roccia.json")}
    return {**portal, **starter("Roccia MCP/Roccia Audio/")}


def test_standalone_build_from_small_git_snapshot(tmp_path, monkeypatch):
    sample = "src/roccia_music/sounds/starter/files/test.flac"
    index = {"suoni": [{"file": "motore/" + sample, "ref": "starter:test"}]}
    snapshot = io.BytesIO()
    files = {sample: b"fixture", "docs/workspace.md": b"agents", "docs/primi-passi.md": b"start", "scripts/loops_html.py": b""}
    with ZipFile(snapshot, "w") as archive:
        for path, body in files.items():
            archive.writestr(path, body)

    def generate(_command, *, cwd, env, check):
        assert "ROCCIA_STUDIO_DIR" not in env
        (cwd / "libreria.json").write_text(json.dumps(index))
        (cwd.parent / "Roccia MCP.html").write_text("studio")

    monkeypatch.setenv("ROCCIA_STUDIO_DIR", "private")
    monkeypatch.setattr(build_download.subprocess, "check_output", lambda *args, **kwargs: snapshot.getvalue())
    monkeypatch.setattr(build_download.subprocess, "run", generate)
    dest = tmp_path / "Roccia Audio.zip"
    build_download.build(dest)
    with ZipFile(dest) as archive:
        assert set(archive.namelist()) == set(starter("Roccia Audio/")) | {"Roccia Audio/motore/" + path for path in files}
        for entry in archive.infolist():
            if entry.is_dir():
                assert entry.create_system == 3
                assert entry.external_attr >> 16 == stat.S_IFDIR | 0o755
                assert entry.external_attr & 0x10
        assert archive.read("Roccia Audio/Roccia MCP.html") == b"studio"
        assert json.loads(archive.read("Roccia Audio/motore/libreria.json")) == index


@pytest.mark.parametrize("entries", [starter("Roccia Audio/"), workspace()])
def test_module_layout_must_be_complete_and_unmixed(entries):
    verify(entries)
    for path in entries:
        with pytest.raises(SystemExit):
            verify({name: body for name, body in entries.items() if name != path})
    for path in ("Roccia MCP/Roccia Vision/engine/a.js", "Roccia MCP/motore/", "Roccia MCP/extra.txt",
                 "Roccia Audio/", "Roccia MCP/Roccia Audio/", "outside.txt"):
        with pytest.raises(SystemExit):
            verify({**entries, path: b""})


@pytest.mark.parametrize(("root", "entries"), [("Roccia Audio/", starter("Roccia Audio/")), ("Roccia MCP/Roccia Audio/", workspace())])
def test_preserve_module_boundaries_and_require_all_published_sources(root, entries):
    path = "src/roccia_music/server.py"
    with pytest.raises(SystemExit, match="Incomplete starter"):
        verify(entries, [path])
    verify({**entries, root + "motore/" + path: b"source"}, [path, "tests/test_file.py"])
    for name in (".studio/locale", "suoni-miei/notes.md", "progetti/demo.json", "motore/tests/test_file.py", "motore/secrets.md"):
        with pytest.raises(SystemExit):
            verify({**entries, root + name: b"private"}, ["tests/test_file.py"])


def test_starter_requires_empty_workspace_and_recognized_inputs():
    verify(starter())
    for path in (".studio/locale", ".studio/stato.json", "progetti/titolo.json", "suoni-miei/", "motore/notes.txt", "notes.txt"):
        with pytest.raises(SystemExit):
            verify({**starter(), f"Roccia MCP/{path}": b"private"})
    with pytest.raises(SystemExit):
        verify({"Roccia MCP/progetti/": b""})
    with pytest.raises(SystemExit):
        verify({**starter(), "other.txt": b""})


def test_demo_matches_git_media_in_every_package(monkeypatch, tmp_path):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    demo = "demo/supercastle-1.mp3"
    module = f"roccia_music/studio/web/{demo}"
    path = f"src/{module}"
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_bytes(b"fixture")
    for name, label, other in (
        (demo, "site.zip", {}), (module, "pkg.whl", {}), (f"Roccia MCP/motore/{path}", "bundle.zip", starter()),
        (f"Roccia Audio/motore/{path}", "module.zip", starter("Roccia Audio/")),
        (f"Roccia MCP/Roccia Audio/motore/{path}", "bundle.zip", workspace()),
    ):
        verify({**other, name: b"fixture"}, [path], label)
        with pytest.raises(SystemExit):
            verify({**other, name: b"fixture"}, [], label)
        with pytest.raises(SystemExit):
            verify({**other, name: b"other"}, [path], label)


@pytest.mark.parametrize("name", [
    "../other", "path/../../other", "/absolute", "C:/file", r"..\other", "a//b", "x/./y", "x/.. /y", "x:stream",
    "progetti/name", ".studio/locale", "new.mp3", "demo/supercastle-5.mp3", "name.performance.json", "a/.env",
])
def test_reject_unsafe_paths_and_private_files(name):
    with pytest.raises(SystemExit):
        verify({name: b""})


def test_reject_symlink_and_case_collisions():
    link = ZipInfo("index.html")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(SystemExit):
        verify({link: b"file"})
    with pytest.raises(SystemExit):
        verify({"a.js": b"1", "A.js": b"2"})


@pytest.mark.parametrize("entries", [starter("Roccia Audio/"), workspace()])
def test_reject_inaccessible_module_directories(entries):
    name = next(key for key in entries if key.endswith("motore/"))
    bad = ZipInfo(name)
    bad.create_system = 3
    bad.external_attr = 0o600 << 16
    entries[bad] = entries.pop(name)
    with pytest.raises(SystemExit, match="Inaccessible"):
        verify(entries)
