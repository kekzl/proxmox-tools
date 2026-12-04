# Contributing

| Topic | Rule |
|---|---|
| bugs, ideas | open an issue with PVE version, tool version (`--version`), command and output (`--json` if possible) |
| pull requests | open an issue first. The project is AGPL-3.0-only and also licensed commercially, so a code contribution is merged only after the contributor agrees in writing that it may be relicensed under those terms |
| code | one file per tool, Python stdlib only, >= 3.9; shared code in `lib/shared.py`, then `scripts/sync-shared.sh` |
| checks | `scripts/test.sh` and `scripts/lint.sh` (Docker) must pass |
| test data | fictional only: node names like `pve1`/`hv1`, `10.0.0.x`, MACs `BC:24:11:...` |
