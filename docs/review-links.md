# Review linked Audio versions in Vision

Open the shared Roccia MCP directory on desktop. For each Vision project the reader looks for the explicit handoff produced by `studio_av_score`. It never uses similar song titles, the newest track, a path from another machine or a file outside the selected workspace.

- **AV revision** identifies a named score under `av/<name>/`. The current revision is the highest contiguous eight-digit number starting at 00000001. Up to seven earlier revisions per score are marked as historical. The reader checks the parent hashes of the displayed revisions, the canonical timing reference, the hash of each timing map and its exact song version.
- **Timing map** identifies a standalone `assets/*.timing.json` exchange with the generated export name, source project, saved version and arrangement hash. A map records an export. It does not show which shot used it. Maps already represented by a score are omitted.
- **Audio verification** compares the bytes of `progetti/<project>/arrangements/vN.json` against the saved SHA-256, then checks the arrangement format. Missing, changed or inaccessible versions stay distinct. Never redirect a failed check to another version. A verified arrangement does not validate the current mix, audio hardware or rendered video.

Keep AV maps and scores private. The reader ignores legacy path-only maps and incomplete exchanges. To reconnect, export an explicit handoff for the intended saved version into the authorized Vision project. Preserve existing revisions. The scan limits map size to 32 MiB, score size to 4 MiB, and total fresh reads per scan to 64 MiB and 512 lookups. Results beyond those budgets can be absent. Timing curves are discarded after inspection.
