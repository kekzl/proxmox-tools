# proxmox-tools

Cluster-wide CLI tools for Proxmox VE. Each tool is one file, Python stdlib only (>= 3.9, PVE 7/8/9).

| Tool | Purpose |
|---|---|
| [`pvesnap`](#pvesnap) | snapshot trees, snapshot audit, delete chains/branches/by age, repair stuck or looping snapshot state |
| [`pvedisk`](#pvedisk) | find and delete orphaned, stale and unused guest volumes on all storages |
| [`pvebackup`](#pvebackup) | backup audit: job coverage, age, PBS verification, failed jobs, storage usage |
| [`pvenode`](#pvenode) | node audit: quorum, version and package drift, pending reboot, updates, apt repositories, certificates, ZFS, thin pools, SMART, clock skew, Ceph, replication, corosync links |
| [`pverestore`](#pverestore) | restore a VM from a filer snapshot or image directory into a new VM, flat, with a dry run |
| [`pvevm`](#pvevm) | VM audit for failed boots and unplanned restarts: boot order, firmware, CPU/machine, disks, storage reachability, HA, failed starts, OOM kills, NFS timeouts |
| [`pvelint`](#pvelint) | best practice check: virtio controllers and disk options, CPU type, guest agent, HA on local storage, privileged containers, backup retention and location, TFA, API tokens, firewall, two-node quorum |

## Install

```sh
for n in pve1 pve2 pve3; do scp pvesnap pvedisk pvebackup pvenode pverestore pvevm pvelint root@$n:/usr/local/sbin/; done
```

| Where | Why |
|---|---|
| every node | `pvesnap repair`, `pverestore` and `pvevm --images` run on the guest's own node (config lock and local paths are node-local) |
| one node or a remote host | audits (`list`, `check`) and `delete` read the whole cluster |
| pinned version | files of a [release](https://github.com/kekzl/proxmox-tools/releases) instead of `main`: `curl -fLO "https://github.com/kekzl/proxmox-tools/releases/download/v2026.12.1/{pvesnap,SHA256SUMS}"`, then `sha256sum -c --ignore-missing SHA256SUMS` |

| Backend | When | Config |
|---|---|---|
| `pvesh` (default) | on any cluster node as root | none |
| API | remote host | `PVE_API_URL=https://pve1:8006`, `PVE_TOKEN='root@pam!tools=<secret>'`, optional `PVE_INSECURE=1` |

| Tool | API token privileges |
|---|---|
| `pvesnap` | `VM.Audit`; delete: `VM.Snapshot`; repair: root on the guest's node, no API token |
| `pvedisk` | `VM.Audit`, `Datastore.Audit`, `Sys.Audit`; delete: `Datastore.Allocate`, `VM.Config.Disk` |
| `pvebackup` | `VM.Audit`, `Datastore.Audit`, `Sys.Audit` |
| `pvenode` | `Sys.Audit`, `Datastore.Audit` (Ceph detection), `VM.Audit` (replication jobs, HA resources); an unreadable endpoint is a `fetch` WARN |
| `pverestore` | root on a node, no API token |
| `pvevm` | `VM.Audit`, `Datastore.Audit`, `Sys.Audit`; journal: `Sys.Syslog`; guest agent: `VM.Monitor` (PVE 9: `VM.GuestAgent.Audit`); `--images`: root on a node |
| `pvelint` | `VM.Audit`, `Datastore.Audit`, `Sys.Audit`; TFA and token rules need read access to `/access`, else `fetch` INFO; `two-node` needs `/etc/pve/corosync.conf` (on a node) |

Common: `GUESTS` = `100`, `100,101`, `200-210`, `all`. `check` exits 1 on WARN/ERROR (`--fail-on warn|error|never`), `-q` hides INFO, `--json` for monitoring. Delete commands: `-n` dry run, `-y` no prompt, refused without `-y` on non-tty stdin, Ctrl-C finishes the running operation then stops. Exit codes: 0 ok, 1 findings/failures, 2 usage or fatal error. Every tool: `--version`, `--no-color` (or env `NO_COLOR`), `-j N` parallel API reads (default 8). `pvesnap` and `pvebackup` also filter by `--node`, `--name REGEX`, `--type qemu|lxc`; the other filters per tool are in `--help`.

```console
$ pvesnap list 100,101
100 web01  (qemu, pve1, running)  5 snapshot(s), chain depth 3
  a             2026-10-05 14:39    60d
  └─ b          2026-10-25 14:39    40d
     ├─ x       2026-11-14 14:39    20d
     │  └─ y    2026-11-29 14:39     5d  branch tip
     └─ c       2026-11-24 14:39    10d  RAM
        └─ NOW

101 ct01  (lxc, pve2, running)  5 snapshot(s), chain depth 5
  manual              2026-10-15 14:39    50d
  └─ auto-1           2026-11-30 14:39     4d
     └─ auto-2        2026-12-01 14:39     3d
        └─ auto-3     2026-12-02 14:39     2d
           └─ auto-4  2026-12-03 14:39    24h
              └─ NOW

2 guest(s), 10 snapshot(s)

$ pvesnap check
SEV    VMID  NAME     CHECK      DETAIL
ERROR  103   broken   parent     snapshot 'z' references missing parent 'gone': pvesnap repair 103
ERROR  103   broken   snapstate  snapshot 'z' stuck in snapstate=delete: pvesnap repair 103
ERROR  104   offline  fetch      pvesh get /nodes/pve3/qemu/104/snapshot: hostname lookup failed
WARN   100   web01    age        snapshot 'a' is 60d old (> 30d)
WARN   100   web01    age        snapshot 'b' is 40d old (> 30d)
WARN   101   ct01     age        snapshot 'manual' is 50d old (> 30d)
WARN   102   locked   lock       locked 'snapshot-delete' without running task: pvesnap repair 102 on node pve1
INFO   100   web01    vmstate    snapshot 'c' includes RAM state

5 guest(s), 11 snapshot(s): 3 error, 4 warn, 1 info
```

## pvesnap

| Command | Purpose |
|---|---|
| `pvesnap list [GUESTS]` | snapshot trees with age, RAM state, chain depth; `--flat`, `--json`, `-e` |
| `pvesnap check [GUESTS]` | findings table |
| `pvesnap delete GUESTS [SNAP...]` | plan with `DEL` marks in the tree, confirm, delete oldest first, wait per task, verify |
| `pvesnap repair VMID` | fix stale snapshot lock, parent loops, missing parents, stuck snapshots; see [repair](#repair) |

| Check | Severity | Default |
|---|---|---|
| `fetch` snapshot list unreadable (node offline) | ERROR | on |
| `parent` missing parent reference | ERROR | on, fix: `repair VMID` |
| `cycle` parent loop | ERROR | on, fix: `repair VMID` |
| `snapstate` half-finished create/delete | ERROR | on, fix: `repair VMID` |
| `lock` guest lock without running task | WARN | on, fix: `repair VMID` for snapshot locks, else `qm/pct unlock` |
| `age` | WARN | `--max-age 30d` |
| `depth` snapshots between live state and root | WARN | `--max-depth 5` |
| `count` per guest | WARN | `--max-count 0` (off) |
| `vmstate` snapshot holds RAM | INFO | on |
| `orphan` snapshot or state volume on storage but not in config: zfs, lvm-thin, lvm chain, qcow2 internal, qcow2 `snap-*` chain file | WARN | `--orphans`, local node only, ignores `__replicate_*`, qcow2 needs `qemu-img` (one call per image, 30 s timeout) |

Delete selection: base set = named snapshots + `--subtree` + `--upto`, or all snapshots if none given. Then `--match`/`--exclude`/`--older-than` narrow it, `--keep-last N` protects the newest N (counted among `--match`/`--exclude`).

| Example | Deletes |
|---|---|
| `pvesnap delete 100 pre-upgrade` | one snapshot |
| `pvesnap delete 100 --upto weekly-3` | `weekly-3` and every older snapshot in its chain |
| `pvesnap delete 100 --subtree test` | `test` and all its descendants |
| `pvesnap delete 100 --all` | every snapshot of 100 |
| `pvesnap delete all --older-than 30d -n` | dry run, cluster-wide |
| `pvesnap delete all --match '^auto' --keep-last 7 -y` | rotation (cron) |

| Safety | Behaviour |
|---|---|
| no selector | refused |
| single guest + unknown snapshot name | refused |
| multiple guests + snapshot name on none of them | refused |
| guest locked at start | guest skipped |
| task fails or times out (`--timeout 3600`) | rest of that guest skipped, other guests continue |
| after run | snapshot list re-read, leftovers reported as failed |
| `--parallel N` | N guests at once (default 1) |

### repair

A failed delete leaves `lock` and `snapstate=delete`, every retry then dies on the lock, and a parent loop empties the GUI tree including NOW. The API cannot edit these fields, so `repair` edits the config file and hands stuck snapshots back to PVE.

| Example | Action |
|---|---|
| `pvesnap repair 100 -n` | show tree, fixes and resulting tree |
| `pvesnap repair 100` | confirm, then repair |
| `pvesnap repair 100 --drop` | same, a snapshot whose force delete fails is removed from the config |
| `pvesnap repair 100 --drop --chain-ok` | same on `snapshot-as-volume-chain` storage, after verifying the chain by hand |

| Problem | Fix |
|---|---|
| `lock: snapshot` / `snapshot-delete` | removed |
| parent loop | cut at the oldest member, which rejoins the newest older snapshot outside its subtree |
| snapshot with missing parent | rejoins the newest older snapshot outside its subtree, else root |
| live state with missing parent | set to the newest snapshot |
| `snapstate=prepare` / `delete` | `DELETE snapshot` via API, oldest first, with `--force` except on volume chains |

| Safety | Behaviour |
|---|---|
| backend | pvesh only, on the guest's node: PVE's config lock is node-local |
| running task on the guest, or tasks unreadable | refused |
| other lock (`backup`, `rollback`, `migrate`, ...) | refused |
| before writing | config copied to `--backup-dir` (default `/var/backups/pvesnap`, mode 0600) |
| writing | under PVE's config flock, tmp file + rename, refused if the file changed since it was read |
| untouched | every line except `lock` and `parent`, including `[PENDING]` and `[special:*]` |
| force delete fails | rest waits, exit 1; a re-run clears the lock it left |
| `--drop` | only after a failed force delete; storage snapshot and vmstate volume stay |
| storage snapshots missing in the config | listed, never deleted: may belong to zfs-auto-snapshot or sanoid |
| `snapshot-as-volume-chain` storage | no `--force`, `--drop` refused without `--chain-ok`: force hides a chain that only QEMU memory still holds; chain itself is not repaired, check with `qemu-img info -U --backing-chain` |
| task ends with warnings | not reported as repaired, exit 1 |
| storage config unreadable | refused |

## pvedisk

Lists every `images`/`rootdir` volume on every storage (node-local per node, shared once) and matches it against all guest configs: current, `[PENDING]`, every snapshot section, linked-clone bases, replication targets.

| Kind | Severity | Meaning | `delete --kind` |
|---|---|---|---|
| `missing` | ERROR | config references a volume that is not on the storage | - |
| `orphan` | WARN | no config references it (guest gone, or not in its config) | default |
| `stale` | WARN | copy on another node's local storage, no replication there | opt-in |
| `config` | WARN | guest config unreadable, its volumes are not classified | - |
| `scan` | WARN/INFO | storage not listable / not available | - |
| `unused` | INFO | detached `unusedN` disk | opt-in, via config `delete unusedN` |
| `snapshot-only` | INFO | only referenced by snapshots, freed when they are deleted | - |
| `busy` | INFO | unreferenced, but guest locked or task running | - |
| `alias` | INFO | same volume under another storage ID with the same backing (pool, VG, path, export) | - |

| Example | Action |
|---|---|
| `pvedisk check` | report |
| `pvedisk delete -n` | plan for all orphans |
| `pvedisk delete --storage local-zfs -y` | orphans on one storage |
| `pvedisk delete 100-199 --kind orphan --kind unused` | orphans and unused disks owned by 100-199 |

| Safety | Behaviour |
|---|---|
| guest config unreadable | its volumes never classified as orphan |
| running tasks unreadable | refused (exit 2) |
| storage config (`/storage`) unreadable | refused (exit 2), aliases cannot be detected |
| after confirmation | full re-scan, only unchanged findings are deleted |
| `unused` | config re-read, value must still match, `digest` guards concurrent edits |
| after run | storages re-listed, leftovers reported as failed |
| `stale` | opt-in, wrong if a storage is shared but not flagged `shared` |
| path-style volids (`dir`/NFS) via pvesh | `pvesm free` on the local node; remote node-local: refused with hint |

Config source: `--config-source auto` reads `/etc/pve/nodes/*/{qemu-server,lxc}/*.conf` on a node (fast), otherwise the API (config, pending, each snapshot config).

## pvebackup

| Command | Purpose |
|---|---|
| `pvebackup list [GUESTS]` | per guest: in a job, last backup, age, count, size, storages, verify state |
| `pvebackup check [GUESTS]` | findings table |

| Check | Severity | Default |
|---|---|---|
| `none` in a job but no backup found | ERROR | on |
| `verify` latest backup failed PBS verification | ERROR | on |
| `verify` older backups failed | WARN | on |
| `nojob` not in any backup job (`/cluster/backup-info/not-backed-up`) | WARN | on |
| `age` last backup too old | WARN | `--max-age 26h` |
| `count` too few backups | WARN | `--min-count 0` (off) |
| `failed` vzdump task with error status | WARN | `--failed-since 7d` |
| `failed` same, but a newer backup of the guest exists | INFO | same |
| `usage` backup storage fill level | WARN | `--max-usage 85` |
| `scan` backup storage not listable | WARN | on |
| `scan` backup storage not available (node offline), its backups not counted | INFO | on |
| `jobs` disabled job, coverage unknown | INFO | on |
| `deleted-guest` backups of guests that no longer exist | INFO | on, unfiltered runs only |

Templates are skipped unless `--templates`.

## pvenode

| Command | Purpose |
|---|---|
| `pvenode list` | per node: status, pve-manager version, running kernel, reboot pending, uptime, pending updates, time to first certificate expiry |
| `pvenode check` | findings table; `--node` (repeatable), `--skip CHECK` (repeatable) |

| Check | Severity | Default |
|---|---|---|
| `quorum` cluster not quorate | ERROR | on |
| `offline` node offline | WARN | on |
| `fetch` node endpoint unreadable | WARN | on |
| `version` pve-manager differs between online nodes | WARN | on |
| `packages` installed version of `proxmox-ve`, `qemu-server`, `pve-qemu-kvm`, `pve-container`, `lxc-pve`, `libpve-storage-perl`, `pve-ha-manager`, `pve-cluster`, `corosync` or `zfsutils-linux` differs between online nodes | WARN | on |
| `kernel` newer kernel installed than running: reboot pending | WARN | on |
| `updates` pending apt updates (from the daily apt cache) | INFO | on |
| `repo` enterprise repository (PVE or Ceph) enabled without an active subscription: `apt update` gets 401 | WARN | on |
| `repo` apt repository parse error, or a warning from the repository check (e.g. old suite) | WARN | on |
| `repo` no standard PVE repository enabled (mirror or none) | INFO | on |
| `cert` certificate expired | ERROR | on |
| `cert` certificate expires soon | WARN | `--cert-warn 30d` |
| `rootfs`, `zfs`, `thin` root fs, ZFS pool, lvm-thin data and metadata usage | WARN / ERROR >= 95% | `--max-usage 85` |
| `zfs` pool health not `ONLINE` | ERROR | on |
| `smart` disk SMART health not `PASSED`/`OK` | ERROR | on |
| `time` clock skew between nodes | WARN | `--max-skew 5` seconds |
| `ceph` `HEALTH_WARN` / `HEALTH_ERR` | WARN / ERROR | on, only with an rbd/cephfs storage without `monhost` |
| `replication` storage replication job with failures or an error, with the last sync time and error text; disabled jobs skipped | ERROR | on |
| `corosync` every node has a single corosync link | WARN with HA resources (fencing), else INFO | on, clusters only |
| `corosync` node with fewer links than the others | WARN | on |

## pverestore

Restores a VM from old disk images into a new VM: a filer snapshot (`.snapshot` on NetApp/NFS, `.zfs/snapshot`) or any directory with the images. Every disk is copied flat with `qemu-img convert`, so internal qcow2 snapshots and backing chains do not survive. The source is only read, the original VM is not touched unless `--replace` is given, which overwrites its disks. Root on a node, no API mode, QEMU only.

| Example | Action |
|---|---|
| `pverestore sources 100` | filer snapshots on all file storages that hold images of VM 100 |
| `pverestore vm 100 --from daily.0 --as 9100 -n` | plan: disks, sizes, snapshots in the source, dropped config keys |
| `pverestore vm 100 --from daily.0 --as 9100` | new VM 9100 from the config of 100 and the last state of each image |
| `pverestore vm 100 --from daily.0 --as 9100 --snapshot before-upgrade` | state of that PVE snapshot: internal qcow2 snapshot or `snap-<name>-*` chain file |
| `pverestore vm 100 --from /mnt/old/images/100 --as 9100 --storage nfs-prod` | images from a directory, all disks to one target storage |
| `pverestore vm 100 --from /mnt/old/images/100 --as 9100 --storage nfs-prod --no-config` | VM 100 is gone or the id was reused: minimal VM, every image as `scsiN` |
| `pverestore vm 100 --from daily.0 --replace -n` | plan for overwriting the disks of VM 100 itself in place |
| `pverestore vm 100 --from daily.0 --replace --shutdown` | copy while VM 100 runs, shut it down, overwrite the disks, leave it stopped |
| `pverestore vm 100 --from daily.0 --replace --map scsi0=vm-100-disk-0.qcow2` | source image for scsi0 chosen by hand: the config names a volume the snapshot does not hold |

| Topic | Behaviour |
|---|---|
| new VM | name `restore-<name>`, not started, `onboot` and `protection` not copied |
| network | same MAC, `link_down=1` on every NIC: no address conflict with the original |
| not copied | `hostpci*`, `usb*` with `host=`, passthrough disks, `unusedN`, `vmgenid`, `cipassword` (the API returns it masked) |
| cloud-init drive | new drive on the target storage, not the volume of the original |
| image format | from the file extension, never probed: a guest can write a qcow2 header into a raw disk |
| backing chain | every file must be inside the source, else refused: the result would mix two points in time |
| disk image renamed since the snapshot | config names `vm-100-disk-2`, source has `vm-100-disk-0` (e.g. after a swap by pverestore < 0.3): the one unclaimed source image with the drive's `size=` is taken and noted; ambiguous or no size match: refused with the candidates, `--map scsi0=vm-100-disk-0.qcow2` picks one |
| disk without source image | refused, `--skip-missing` restores without it |
| image not in the config | listed, not restored (`--no-config` restores all) |
| target | file storages only (`dir`, `nfs`, `cifs`, `cephfs`, `glusterfs`), default: storage of each disk; move later with `qm disk move` |
| failure | nothing is deleted, the leftover VM and volumes are listed with the `qm destroy` command |
| consistency | a filer snapshot of a running VM is crash-consistent: expect journal replay, databases run recovery |

`--replace` keeps VM id, config, NICs and backup jobs and overwrites the disks in place: same volume names, no `unusedN`, no second copy left behind.

| Step | Action |
|---|---|
| 1 | copy every disk into a staging file `vm-<vmid>-disk-N` next to it (N unused in config and on disk); the VM may keep running |
| 2 | VM must be stopped: refused if it runs, `--shutdown` shuts it down here (`--timeout`, default 300 s) |
| 3 | config lock taken (`qm start` waits), config re-read: refused if a lock appeared or a disk key changed during the copy |
| 4 | config backed up to `/var/backups/pverestore`, then written: PVE snapshot sections and `parent` removed, `size=` of each disk set, `vmgenid` renewed |
| 5 | each staging file renamed onto its old volume; then the `snap-<name>-*` chain files and RAM states of the removed snapshots are deleted |
| 6 | VM is left stopped: `qm start` after a look at the plan output |

| `--replace` topic | Behaviour |
|---|---|
| refused | VM on another node, template, locked, `--no-config`, `--storage`, running without `--shutdown`, volume neither qcow2 nor raw |
| way back | none from pverestore: the old content is gone, only a newer filer snapshot brings it back |
| PVE snapshots of the VM | removed, listed in the plan: they described the overwritten content |
| `unusedN` | not touched, the plan names them; `pvedisk delete <vmid> --kind unused` removes them |
| disk size | as in the source, a change is shown in the plan |
| `--skip-missing` | a disk without source keeps its current content and its chain files: mixed points in time, shown in the plan |
| failure before the config write | VM unchanged, staging files removed |
| failure during the renames | config is written, the `mv` commands for the disks not yet swapped are printed |

## pvevm

Audits QEMU VMs for causes of failed boots and unplanned restarts. Config checks use the config of the next start (`[PENDING]` applied). Read only.

| Command | Purpose |
|---|---|
| `pvevm list [GUESTS]` | per VM: status, lock, ostype, bios, machine, CPU, first boot device, agent, disk storages |
| `pvevm check [GUESTS]` | findings table; `--node`, `--name`, `--templates`, `--skip CHECK` (repeatable) |

| Check | Finding | Severity |
|---|---|---|
| `boot` | boot order lists no existing disk while a CD/NIC is listed (e.g. `boot: cdn` without `bootdisk`): `-boot strict=on` never tries the disk, SeaBIOS resets every second; hint: `pvesh set` command for the VM's node, effective at the next QEMU start | ERROR |
| `boot` | boot order names only missing devices / some missing devices / ISO boots before the disk | WARN / INFO / INFO |
| `firmware` | OVMF without `efidisk0` (boot entries lost each start); `efidisk0` with SeaBIOS (bios switched) | WARN |
| `firmware` | `win11` without OVMF or `tpmstate0`: agent reports a Windows 11 client / agent unknown (ostype win11 also covers Server 2022/2025) / Server | WARN / INFO / none |
| `cpu` | custom CPU model unknown on the node | ERROR |
| `cpu` | `win11` on `kvm64` and other CPUs without SSE4.2/POPCNT (24H2, Server 2025 do not boot); `host` with different host CPUs in the cluster (live migration crashes) | WARN |
| `machine` | pinned machine version not supported by the node's QEMU | ERROR |
| `disk` | `aio=native` with `cache=writeback/writethrough/unsafe` (QEMU refuses to start); `format=` contradicts the file extension | ERROR |
| `disk` | `cache=unsafe`; explicit `aio=io_uring` on cifs/lvm | WARN |
| `memory` | memory hotplug without `numa: 1` (start fails) | ERROR |
| `memory` | node: running VMs' RAM exceeds node RAM, or node RAM >= 95% used (OOM killer) | WARN |
| `volume`, `snippet` | disk, ISO, efidisk, tpmstate, hookscript or cicustom snippet not on its storage, or storage unknown | ERROR |
| `storage` | storage disabled, not enabled on the VM's node, or not active there (NFS not mounted) | ERROR |
| `storage` | NFS mounted `soft` (timeouts become guest I/O errors); usage > `--max-usage 85` | WARN, ERROR >= 95% |
| `shared` | same volume attached to two VMs | ERROR |
| `owner` | disk named for another VM: destroying that VM deletes it | WARN, INFO if that VM is gone |
| `duplicate` | MAC, SMBIOS UUID or vmgenid on two VMs | WARN |
| `state` | QEMU paused on I/O error, crashed (`internal-error`, `guest-panicked`) | ERROR |
| `state` | paused without lock or task | WARN |
| `lock` | lock without running task: stopped (start refused) / running | ERROR / WARN |
| `ostype` | guest agent reports Windows on a non-Windows ostype (no Hyper-V enlightenments, CLOCK_WATCHDOG_TIMEOUT) or Linux on a Windows ostype | WARN |
| `agent` | agent enabled but not responding (backup fs-freeze timeout) | WARN, `--no-agent` skips |
| `watchdog` | watchdog device resets or powers off the guest when its daemon stalls | INFO |
| `pending` | pending changes, boot relevant (`bios`, `machine`, `boot`, `cpu`, disks, ...) / other | WARN / INFO |
| `ha` | HA state `error` / `fence`, `recovery` | ERROR / WARN |
| `task` | failed `qmstart` (VM still stopped) / other start, reboot, shutdown, migrate, resume failures, with the last task log line | ERROR / WARN, `--tasks-since 7d` |
| `log` | node journal: OOM kill of a VM, HA watchdog fence, QEMU segfault | ERROR, `--log-since 24h` |
| `log` | node journal: `nfs: server not responding`, NFSv4 state/lease or lock reclaim failure, kvm hung-task | WARN |
| `image` | `--images`: qcow2 corrupt flag, broken backing chain, `qemu-img check` corruptions on stopped VMs | ERROR |
| `image` | `--images`: probed format differs from config / virtual size differs from `size=` / leaked clusters | WARN / INFO / INFO |
| `fetch` | config, status or node endpoint unreadable | ERROR / WARN |

| Example | Action |
|---|---|
| `pvevm check -q` | all VMs, no INFO |
| `pvevm check 100-199 --log-since 7d` | journal of the last week |
| `pvevm check --images --node pve1` | plus `qemu-img` on every file-storage disk mounted here (NFS: all nodes' VMs) |
| `pvevm list --name '^win'` | firmware/CPU/machine overview of Windows VMs |

| Topic | Behaviour |
|---|---|
| config source | `/etc/pve` files on a node (fast), else API; `--config-source` |
| cross-VM checks | all VM configs are read, findings only for selected VMs |
| volume lists | shared storages listed once, local storages per node; unreadable list: `fetch` WARN, its volumes unchecked |
| `--images` | pvesh backend only; `qemu-img info -U` (60 s timeout), `qemu-img check -U` on stopped VMs (600 s), never writes |
| not detectable | guest-side causes (driver, filesystem, BSOD): `ostype`, `agent`, `log` and `image` point at them |

## pvelint

Checks guest hardware, HA placement, backup jobs, access and cluster settings against best practices. Every finding carries the fix (`qm set ...`, GUI path). Read only, complements `pvevm` (boot failures) and `pvenode` (node health).

| Command | Purpose |
|---|---|
| `pvelint check [GUESTS]` | findings table; `--node`, `--name`, `--type`, `--templates`, `--skip RULE` (repeatable), `--config-source` |
| `pvelint rules` | every rule with severity and reason, also `--json` |

| Rule | Severity | Scope | Why |
|---|---|---|---|
| `scsihw` | WARN | VM | SCSI disks on an emulated controller (lsi, megasas, pvscsi): slow, no iothread, no multiqueue; use virtio-scsi-single |
| `bus` | WARN | VM | disk on IDE or SATA: fully emulated controller (IDE: one request at a time), no iothread or multiqueue; use SCSI on virtio-scsi-single (Windows: install vioscsi first) |
| `iothread` | INFO | VM | virtio disk without iothread=1: disk I/O shares the main QEMU thread with emulation |
| `iothread-pci` | INFO | VM | iothread=1 on virtio-scsi-pci: one controller for all disks, the option has no effect; use virtio-scsi-single |
| `discard` | INFO | VM | disk on thin storage without discard=on: space the guest frees is never returned |
| `agent` | INFO | VM | guest agent off: backups without fs-freeze (crash-consistent), no clean shutdown via agent, no IPs in the GUI |
| `nic` | INFO | VM | emulated NIC model (e1000, rtl8139, vmxnet3): more CPU per packet than virtio |
| `cpu` | WARN | VM | CPU type kvm64/qemu64 or older: no AES-NI, SSE4.2, AVX; use x86-64-v2-AES (or v3) for mixed clusters, host for one CPU model |
| `numa` | INFO | VM | more than one socket without numa: 1: guest memory placement ignores host NUMA nodes |
| `ostype` | INFO | VM | ostype unset or 'other': no OS specific defaults (Windows: Hyper-V enlightenments) |
| `iso` | WARN | VM | ISO attached from node-local storage: migration and HA recovery fail |
| `privileged` | WARN | CT | privileged container: root inside is root on the host |
| `ha-local` | WARN | guest | HA guest with a disk on node-local storage and no replication: HA cannot start it on another node |
| `ha-replica` | INFO | guest | HA guest on node-local storage with replication: recovery starts from the last replica, newer writes are lost |
| `no-backup` | INFO | guest | disk or mount point excluded from backups (backup=0; CT mount points default to excluded) |
| `backup-retention` | WARN | job | backup job without retention on a storage that keeps everything: the storage fills up |
| `backup-local` | INFO | job | backup job writes to node-local storage: backups are lost with the node |
| `backup-compress` | INFO | job | backup job without zstd: gzip/lzo are slower, none is larger |
| `backup-mode` | INFO | job | backup job in stop mode: every guest is shut down for the backup |
| `firewall` | WARN | cluster | guest NICs with firewall=1 while the datacenter firewall is off: their rules do nothing |
| `tfa-root` | WARN | cluster | root@pam without a second factor: a leaked password is full cluster access |
| `tfa` | INFO | cluster | enabled pam/pve users without a second factor |
| `token-privsep` | INFO | cluster | API token with privsep=0: it has every right of its user |
| `migration-net` | INFO | cluster | no dedicated migration network: live migration traffic shares the cluster network with corosync |
| `two-node` | WARN | cluster | two-node cluster without QDevice: one node down costs quorum, guests on the other node cannot start (needs /etc/pve/corosync.conf) |
| `fetch` | WARN/INFO | any | config or endpoint unreadable: rules that need it were not evaluated |

| Topic | Behaviour |
|---|---|
| config | next start (`[PENDING]` applied), from `/etc/pve` on a node, else API |
| templates | skipped unless `--templates` |
| PBS backup jobs | retention, compression and location left to the PBS datastore |
| unreadable `/access/*` (token without `User.Modify`/`Sys.Audit`) | `fetch` INFO, TFA rules not evaluated |
| `iso`, `migration-net` | clusters with more than one node only |

## winre/pvefix.cmd

WinRE helper for a Windows VM on virtio-scsi that lands in automatic repair: WinRE has no virtio driver and sees no disk. Turns automount off, loads `vioscsi` from the attached virtio-win ISO, brings disks online, gives letterless volumes P..V and the Windows volume W:, so CD letters never move. Uses only cmd builtins, diskpart, bcdedit, reg and dism (WinRE has no findstr, find or more); dism output is forced to English, so filters work in a localized WinRE.

| Step | Command |
|---|---|
| ISO on the VM's node | `genisoimage -quiet -J -r -V PVEFIX -o "$(pvesm path ISO-STORAGE:iso/pvefix.iso)" pvefix.cmd` |
| or ISO on Linux/WSL2, then GUI upload | `winre/build-iso.sh [OUT.iso]`: genisoimage, mkisofs or xorrisofs; default WSL: Windows `Downloads\pvefix.iso`, else `./pvefix.iso`; fetches `pvefix.cmd` from GitHub when run alone; forces CRLF |
| attach live (media change) | `qm set VMID --ide2 ISO-STORAGE:iso/pvefix.iso,media=cdrom`, virtio-win.iso on another CD drive |
| in WinRE `cmd` | `D:\pvefix` (letter of the PVEFIX CD), arguments below |

| Argument | Action |
|---|---|
| `diag` (default) | read only: boot entry, crash dumps, vioscsi in Windows, packages pending or installed this or last year (year from `%DATE%`, any locale; all packages if none found), last 25 boot log lines; report also in `<windows volume>\pvefix-report.txt` |
| `debug` | `recoveryenabled no`, `bootstatuspolicy ignoreallfailures`, `bootlog yes`, CrashControl `AutoReboot 0`, clears the `{badmemory}` list (0xc0000017: WinRE ramdisk fails): the next boot shows the real error |
| BCD store | the disk's own (`\EFI\Microsoft\Boot\BCD` on its EFI partition), so the script also works from the Windows install ISO (Repair, Shift+F10) |
| `undo` | reverts `debug` |
| `driver` | `dism /add-driver` vioscsi, copies `vioscsi.sys` to `System32\drivers` if still missing, sets the `vioscsi` service to boot start (Type 1, Start 0, Group `SCSI miniport`, `PnpInterface\5`), shows the result |

## Development

| Path | Purpose |
|---|---|
| `lib/shared.py` | backends, parsing, output; embedded in every tool between `# ==== shared:` markers |
| `scripts/sync-shared.sh` | re-embed `lib/shared.py` after editing it (a test fails on drift) |
| `scripts/test.sh` | tests in Docker, python 3.9 + 3.13, installs `qemu-utils` for the `pverestore` tests |
| `scripts/lint.sh` | ruff (correctness rules, `ruff.toml`) and shellcheck in Docker, also run by CI |
| `CHANGELOG.md`, `CONTRIBUTING.md` | releases with tool versions; issue first, relicensing agreement for code |
| `tests/fake_pvesh`, `tests/fake_pvesm` | API fakes backed by a JSON state file; volume allocation creates real images |

## License

Copyright (C) 2026 Raphael Friedmann. [GNU AGPL-3.0-only](LICENSE). Commercial licensing on request.
