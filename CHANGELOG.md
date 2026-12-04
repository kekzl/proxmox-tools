# Changelog

Releases are tagged `vYYYY.MM.N` and bundle the tools at the versions listed. Each tool keeps its own `VERSION` (`pvesnap --version`).

## v2026.12.1 (2026-12-04)

| Tool | Version | Change |
|---|---|---|
| `pvelint` | 0.1.0 | new: best practice check, 25 rules for guests, HA, backup jobs, access and cluster settings (#30) |
| others | - | unchanged since v2026.12.0 |
| assets | - | the 7 tools, `pvefix.cmd`, `build-iso.sh`, `SHA256SUMS` |

## v2026.12.0 (2026-12-04)

| Tool | Version | Change |
|---|---|---|
| `pvevm` | 0.1.1 | boot fix hint runs from any node, win11 TPM/UEFI only WARN for clients, agent-down console hint (#15) |
| `winre/pvefix.cmd` | v9 | package filter from the current year in any locale, dism output in English (#24) |
| `pvenode` | 0.2.0 | checks `packages` (version drift of 10 PVE packages), `repo` (enterprise repo without subscription, apt repo warnings), `replication` (failed jobs), `corosync` (single link) (#27) |
| `pvesnap` 0.4.1, `pvedisk` 0.1.1, `pvebackup` 0.1.0, `pverestore` 0.3.0 | - | unchanged |
| repo | - | README: install on every node, common flags, sample output (#25); ruff and shellcheck in CI (#26); tests for every pvenode, pvebackup and pvevm check, 140 -> 206 tests (#28) |
| assets | - | the 6 tools, `pvefix.cmd`, `build-iso.sh`, `SHA256SUMS` |

## History before the first release

| Date | Tool | Version | Change |
|---|---|---|---|
| 2026-11-04 | `pvesnap` | 0.1.0 | snapshot audit and chain deletion |
| 2026-11-04 | `pvesnap` | 0.2.0 | backends shared with pvedisk and pvebackup (#1) |
| 2026-11-04 | `pvedisk`, `pvebackup` | 0.1.0 | orphaned volume audit and delete, backup audit (#1) |
| 2026-11-04 | `pvenode` | 0.1.0 | node audit (#5) |
| 2026-11-05 | `pvesnap` | 0.3.0 | `repair`: stale locks, parent loops, stuck snapshots (#6) |
| 2026-11-05 | `pvesnap` | 0.3.1 | `repair`: no `--force` on volume chains, task warnings are not success (#7) |
| 2026-11-19 | `pvesnap` | 0.4.0 | `check --orphans` scans qcow2 snapshots on file storages (#8) |
| 2026-11-19 | `pverestore` | 0.1.0 | restore a VM from a filer snapshot or image directory (#9) |
| 2026-11-19 | `pvesnap` 0.4.1, `pvedisk` 0.1.1, `pverestore` 0.1.1 | - | pvesh never gets the terminal: worker tasks failed on a tty (#10) |
| 2026-11-19 | `pverestore` | 0.2.0 | `vm --replace` (#11) |
| 2026-11-19 | `pverestore` | 0.2.1 | volume id is the last line of `pvesh create` (#12) |
| 2026-11-24 | `pverestore` | 0.3.0 | `--replace` overwrites disks in place, drops PVE snapshots, matches renamed disks, `--map` (#13) |
| 2026-12-01 | `pvevm` | 0.1.0 | VM audit for failed boots and unplanned restarts (#14) |
| 2026-12-01 | `winre/pvefix.cmd` | v1-v8 | WinRE diagnosis and vioscsi driver fix (#16-#23) |
