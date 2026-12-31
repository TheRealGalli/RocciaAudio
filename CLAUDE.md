# Claude and Roccia Audio

Roccia Audio is the audio module of Roccia MCP. For installation, updates or music production, follow
[AGENTS.md](AGENTS.md) first, then [the production skill](skill/roccia-music/SKILL.md) or the `guide` tool.
Speak the user’s language. Reuse the Audio folder that contains `motore/`. In a new shared workspace this
is `Roccia MCP/Roccia Audio/`. Earlier installations may use `Roccia MCP/` directly. Keep the existing
`roccia-mcp` server ID and confirm that Studio and Claude point to the same Audio folder.

The Python package lives in `src/roccia_music/`. Run light tests with
`pytest -m "not heavy and not plugins and not pack and not network"`. Use
`roccia_music.lock.heavy_job` for heavy renders. Reserve stdout for the MCP protocol.
