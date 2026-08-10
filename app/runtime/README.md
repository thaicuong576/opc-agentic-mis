# Runtime Artifacts

Generated local state is separated from source code:

- `db/`: SQLite databases and journal files.
- `documents/`: uploaded raw case documents.
- `exports/`: generated runtime-log exports.

These directories are Git-ignored. Existing `runtime_data/` paths remain supported as a compatibility fallback.
