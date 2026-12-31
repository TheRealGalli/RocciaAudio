# Packaging Roccia Audio for Roccia MCP

[The Audio repository](https://github.com/TheRealGalli/RocciaAudio) owns the Python engine, Studio,
starter sounds and standalone Audio ZIP. [The portal](https://github.com/TheRealGalli/roccia-mcp)
assembles the shared ZIP and hosts [rocciamcp.com](https://rocciamcp.com/) on its `gh-pages` branch.
Build the two packages from identified revisions. Keep the existing download URL for the shared ZIP.

## 1. Build the Audio module

Start from a clean Audio checkout with the Python dependencies installed. For changes to the showcase,
use Node.js 22.12+ in `scripts/showcase` and run `npm ci` followed by `npm run build`. Commit both
generated browser modules with their sources before building the starter. The ZIP builder takes
its input from Git HEAD and generates the starter index in an isolated folder.

```sh
git status --short
git rev-parse HEAD
mkdir -p build
python3 scripts/build_download.py "build/RocciaAudio.zip"
python3 scripts/loops_html.py build --html-only --site
python3 scripts/check_release.py "build/RocciaAudio.zip" build/rocciamcp.com.zip
```

`RocciaAudio.zip` contains one top-level folder named `Roccia Audio/`. Check the starter library,
`Roccia MCP.html` and AI instructions after extraction. Keep the exact validated ZIP for the
Audio release and portal assembly. Record its version, source revision, size and SHA-256 digest.
`rocciamcp.com.zip` contains the browser assets for the site. The separate `scripts/build_pages.py`
utility makes a single HTML file for offline checks.

## 2. Assemble and check the portal

Follow the [portal build instructions](https://github.com/TheRealGalli/roccia-mcp#readme) to assemble
`Roccia MCP.zip` from the reviewed Audio archive. The shared ZIP includes the common entry files and
`Roccia MCP/Roccia Audio/`. Keep Vision in its own distribution. Never include a user installation, personal
recordings, projects, timing maps, local indexes or private modules in the public build.

Point `SHOWCASE_ROOT` at a **staged portal site** containing the browser assets and shared ZIP.
Preserve `CNAME`, `.nojekyll`, licences and notices. From the same Audio checkout, check the
composed package and run the browser tests with Playwright and Chrome or a local Chromium executable
in `CHROME_PATH`.

```sh
export SHOWCASE_ROOT="$(cd ../roccia-mcp-pages && pwd)"
python3 scripts/check_release.py "$SHOWCASE_ROOT/Roccia MCP.zip"
node tests/studio/browser/download.cjs
node tests/studio/browser/demo-tour.cjs
node tests/studio/browser/showcase.cjs
git -C "$SHOWCASE_ROOT" status --short
```

Review all changed files before publishing. Release the Audio package and update the portal catalogue
with its verified details. Deploy browser assets and the shared ZIP together on the portal branch.
After deployment, unset `SHOWCASE_ROOT` for a live download check.

The desktop site can request a destination and unpack the ZIP there. An existing installation
must stay intact. Other browsers can download the ZIP for manual extraction into an empty location.
A working browser and starter index do not establish that the full library and client are connected.
Verify those separately with `doctor` and `guide(topic="studio")` in the client.
