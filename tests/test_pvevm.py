# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann

import json
import os
import shutil
import subprocess
import time
import unittest

from helpers import FAKE_PVESM, StateCase, load_tool

V = load_tool("pvevm")
NOW = int(time.time())
GiB = 1024 ** 3
OK_DISK = "nfs:740/vm-740-disk-0.qcow2,cache=none,size=32G"

CONFS = {
    ("hv1", 740): {"name": "web-01", "ostype": "win11", "bios": "ovmf", "machine": "pc-q35-8.1+pve0",
                    "cpu": "x86-64-v2-AES", "efidisk0": "nfs:740/vm-740-disk-1.qcow2,efitype=4m,size=528K",
                    "tpmstate0": "nfs:740/vm-740-disk-2.raw,size=4M,version=v2.0", "scsi0": OK_DISK,
                    "ide2": "none,media=cdrom", "boot": "order=scsi0;ide2;net0", "agent": "1",
                    "net0": "virtio=BC:24:11:00:00:01,bridge=vmbr0", "smbios1": "uuid=aaaa", "vmgenid": "g1"},
    ("hv1", 741): {"name": "erp-02", "ostype": "win11", "efidisk0": "nfs:741/vm-741-disk-1.qcow2,size=528K",
                    "machine": "pc-q35-99.0", "virtio0": "nfs:741/vm-741-disk-0.qcow2,size=1G",
                    "ide2": "nfs:iso/win11.iso,media=cdrom", "boot": "order=scsi0;ide2",
                    "net0": "virtio=BC:24:11:00:00:02,bridge=vmbr0"},
    ("hv2", 742): {"name": "db-03", "ostype": "win10", "bios": "ovmf", "agent": "enabled=1",
                    "scsi0": "nfs:742/vm-742-disk-0.qcow2,cache=writeback,aio=native,size=8G",
                    "watchdog": "model=i6300esb,action=reset", "hotplug": "disk,network,memory",
                    "boot": "order=scsi0"},
    ("hv2", 743): {"name": "git-04", "ostype": "l26", "scsi0": "nfs:743/vm-743-disk-0.qcow2,size=8G",
                    "scsi1": "local-lvm:vm-743-disk-1,size=8G", "hookscript": "local:snippets/missing.pl",
                    "lock": "backup", "boot": "order=scsi0",
                    "PENDING": {"bios": "ovmf", "delete": "hookscript"}},
    ("hv1", 744): {"name": "build-05", "ostype": "l26", "scsi0": "nfs:745/vm-745-disk-0.qcow2,size=8G",
                    "net0": "virtio=BC:24:11:00:00:05,bridge=vmbr0", "boot": "order=scsi0"},
    ("hv2", 745): {"name": "cache-06", "ostype": "l26", "cpu": "host", "agent": "1",
                    "scsi0": "nfs:745/vm-745-disk-0.qcow2,size=8G",
                    "net0": "virtio=bc:24:11:00:00:05,bridge=vmbr0", "boot": "order=scsi0"},
    ("hv2", 746): {"name": "mail-07", "ostype": "l26", "scsi0": "nfs:746/vm-746-disk-0.qcow2,size=8G",
                    "boot": "order=scsi0"},
    ("hv1", 747): {"name": "tpl-base", "template": "1", "ostype": "win11",
                    "scsi0": "nfs:747/base-747-disk-0.qcow2,size=8G"},
    ("hv3", 748): {"name": "lab-09", "ostype": "l26", "scsi0": "nfs:748/vm-748-disk-0.qcow2,size=8G",
                    "boot": "order=scsi0"},
}
RUNNING = {740: 4, 742: 8, 745: 8, 746: 4}


def write_confs(root, confs):
    for (node, vmid), kv in confs.items():
        d = os.path.join(root, "nodes", node, "qemu-server")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{vmid}.conf"), "w") as f:
            for k, v in kv.items():
                if k != "PENDING":
                    f.write(f"{k}: {v}\n")
            if "PENDING" in kv:
                f.write("\n[PENDING]\n" + "".join(f"{k}: {v}\n" for k, v in kv["PENDING"].items()))


def vols(*names):
    return [{"volid": f"nfs:{n}", "content": "iso" if n.startswith("iso/") else "images"} for n in names]


def fixture():
    res = [{"type": "node", "node": "hv1", "status": "online", "maxmem": 64 * GiB, "mem": 10 * GiB},
           {"type": "node", "node": "hv2", "status": "online", "maxmem": 16 * GiB, "mem": 8 * GiB},
           {"type": "node", "node": "hv3", "status": "offline"}]
    for (node, vmid), kv in CONFS.items():
        res.append({"type": "qemu", "vmid": vmid, "node": node, "name": kv["name"],
                    "status": "running" if vmid in RUNNING else "stopped", "maxmem": RUNNING.get(vmid, 2) * GiB,
                    "template": 1 if kv.get("template") else 0})
    for node in ("hv1", "hv2"):
        res.append({"type": "storage", "storage": "nfs", "node": node, "status": "available", "shared": 1,
                    "disk": 90, "maxdisk": 100})
        res.append({"type": "storage", "storage": "local", "node": node, "status": "available", "shared": 0})
    res.append({"type": "storage", "storage": "local-lvm", "node": "hv1", "status": "available", "shared": 0})
    caps = {"capabilities/qemu/machines": [{"id": "pc-q35-8.1+pve0"}, {"id": "pc-q35-8.0"},
                                           {"id": "pc-i440fx-8.1"}],
            "capabilities/qemu/cpu": [{"name": "host"}, {"name": "kvm64"}, {"name": "x86-64-v2-AES"}]}
    upid = "UPID:hv1:00001:00000000:00000000:qmstart:741:root@pam:"
    return {
        "resources": res,
        "cluster_status": [{"type": "node", "name": "hv1", "local": 1}],
        "storage_cfg": [{"storage": "nfs", "type": "nfs", "content": "images,iso", "options": "vers=4.1,soft",
                         "server": "10.0.0.5", "export": "/vms", "path": "/mnt/pve/nfs"},
                        {"storage": "local", "type": "dir", "path": "/var/lib/vz", "content": "snippets,iso"},
                        {"storage": "local-lvm", "type": "lvmthin", "vgname": "pve", "thinpool": "data",
                         "nodes": "hv1"}],
        "content": {"*/nfs": vols("740/vm-740-disk-0.qcow2", "740/vm-740-disk-1.qcow2", "740/vm-740-disk-2.raw",
                                  "741/vm-741-disk-0.qcow2", "741/vm-741-disk-1.qcow2", "742/vm-742-disk-0.qcow2",
                                  "745/vm-745-disk-0.qcow2", "746/vm-746-disk-0.qcow2", "748/vm-748-disk-0.qcow2",
                                  "iso/win11.iso"),
                    "hv1/local": [{"volid": "local:snippets/hook.pl", "content": "snippets"}],
                    "hv2/local": []},
        "tasks": [{"upid": upid, "type": "qmstart", "id": "741", "node": "hv1", "starttime": NOW - 3600,
                   "endtime": NOW - 3590, "status": "start failed: QEMU exited with code 1"},
                  {"upid": "UPID:hv2:2", "type": "qmstart", "id": "746", "node": "hv2", "starttime": NOW - 60,
                   "endtime": NOW - 50, "status": "OK"},
                  {"upid": "UPID:hv1:3", "type": "qmstart", "id": "740", "node": "hv1",
                   "starttime": NOW - 30 * 86400, "endtime": NOW - 30 * 86400, "status": "old failure"}],
        "task_status": {upid: "start failed: QEMU exited with code 1"},
        "ha_status": [{"sid": "vm:746", "type": "service", "state": "error", "node": "hv2"},
                      {"id": "master", "type": "master"}],
        "qmp_status": {"740": "running", "742": "io-error", "745": "running", "746": "running"},
        "node_api": {
            "hv1": dict(caps, **{
                "status": {"cpuinfo": {"model": "Intel(R) Xeon(R) Gold 6338"}},
                "journal": ["Dec 01 10:00:00 hv1 kernel: nfs: server 10.0.0.5 not responding, still trying",
                            "Dec 01 10:00:30 hv1 kernel: nfs: server 10.0.0.5 not responding, still trying",
                            "Dec 01 10:05:00 hv1 kernel: nfs: server 10.0.0.5 OK"],
                "qemu/740/agent/get-osinfo": {"result": {"id": "mswindows", "pretty-name": "Windows 11 Pro"}},
            }),
            "hv2": dict(caps, **{
                "status": {"cpuinfo": {"model": "AMD EPYC 7543 32-Core Processor"}},
                "journal": ["Dec 01 09:00:00 hv2 kernel: oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),"
                            "cpuset=qemu.slice,mems_allowed=0,global_oom,task_memcg=/qemu.slice/746.scope,"
                            "task=kvm,pid=999,uid=0",
                            "Dec 01 09:00:00 hv2 kernel: Out of memory: Killed process 999 (kvm)"],
                "qemu/742/agent/get-osinfo": {"result": {"id": "debian", "pretty-name": "Debian GNU/Linux 12"}},
            }),
        },
    }


class ParseTests(unittest.TestCase):
    def test_prop(self):
        self.assertEqual(V.prop("nfs:740/a.qcow2,cache=none,size=32G", "file"),
                         {"file": "nfs:740/a.qcow2", "cache": "none", "size": "32G"})
        self.assertEqual(V.prop("virtio=BC:24:11:00:00:01,bridge=vmbr0", "model")["virtio"], "BC:24:11:00:00:01")
        self.assertEqual(V.prop("type=q35,viommu=virtio", "type")["type"], "q35")

    def test_boot_order(self):
        self.assertEqual(V.boot_order({"boot": "order=scsi0;ide2;net0"}), ["scsi0", "ide2", "net0"])
        legacy = {"boot": "cdn", "bootdisk": "scsi0", "scsi0": "x", "ide2": "none,media=cdrom", "net1": "v",
                  "net0": "v"}
        self.assertEqual(V.boot_order(legacy), ["scsi0", "ide2", "net0", "net1"])
        self.assertEqual(V.boot_order({"boot": "dc", "bootdisk": "virtio0", "ide2": "none,media=cdrom"}), ["ide2"])
        self.assertIsNone(V.boot_order({"scsi0": "x"}))
        self.assertEqual(V.boot_order({"bootdisk": "scsi0", "scsi0": "x"}), ["scsi0"])

    def test_boot_findings(self):
        class Args:
            tasks_since = 0

        def boot(conf, status=""):
            vm = V.Vm(1, "n", status=status, conf=conf)
            ctx = V.Ctx(nodes={"n": {"status": "online"}})
            return [(f.severity, f.detail.split(":")[0]) for f in V.check_vm(ctx, vm, Args) if f.check == "boot"]

        cd = "none,media=cdrom"
        self.assertEqual(boot({"scsi1": "x", "hostpci0": "0000:01:00", "ide2": cd, "boot": "order=hostpci0;ide2"}),
                         [])
        self.assertEqual(boot({"virtio0": "x", "ide2": cd, "boot": "order=scsi0;ide2"}),
                         [("ERROR", "boot order 'scsi0;ide2' lists no disk (virtio0)")])
        self.assertEqual(boot({"virtio0": "x", "boot": "order=scsi0"}),
                         [("WARN", "boot order 'scsi0' names no existing device")])
        self.assertEqual(boot({"virtio0": "x", "ide2": cd, "boot": "cdn", "bootdisk": "scsi0"}),
                         [("ERROR", "legacy boot 'cdn', bootdisk 'scsi0' lists no disk (virtio0)")])
        vm = V.Vm(755, "hv3", status="running", conf={"scsi0": "x", "net0": "virtio=AA:BB:CC:DD:EE:FF",
                                                         "boot": "cdn"})
        detail = V.check_vm(V.Ctx(nodes={"hv3": {"status": "online"}}), vm, Args)[0].detail
        self.assertIn("running: QEMU started with this order, check the console", detail)
        self.assertIn("pvesh set /nodes/hv3/qemu/755/config --boot 'order=scsi0;net0'", detail)
        self.assertEqual([s for s, _ in boot({"scsi0": "x", "ide2": "nfs:iso/a.iso,media=cdrom",
                                              "boot": "order=ide2;scsi0;net0"})], ["INFO", "INFO"])

    def test_apply_pending(self):
        conf, keys = V.apply_pending({"a": "1", "b": "2"}, {"a": "3", "delete": "b,!c"})
        self.assertEqual(conf, {"a": "3"})
        self.assertEqual(keys, ["a", "b", "c"])

    def test_misc(self):
        self.assertEqual(V.machine_version("pc-q35-8.1+pve0"), ("q35", (8, 1)))
        self.assertIsNone(V.machine_version("q35"))
        self.assertEqual(V.parse_size("528K"), 528 * 1024)
        self.assertEqual(V.parse_size("32G"), 32 * GiB)
        self.assertEqual(V.norm_vol("740/base-740-disk-0.qcow2/741/vm-741-disk-0.qcow2"), "741/vm-741-disk-0.qcow2")
        self.assertIsNone(V.split_volid("/dev/disk/by-id/x"))
        self.assertFalse(V.agent_enabled({"agent": "enabled=0,fstrim_cloned_disks=1"}))
        self.assertEqual(V.cpu_type({}), "kvm64")


class VmCase(StateCase):
    tool = "pvevm"

    def fixture(self):
        return fixture()

    def setUp(self):
        super().setUp()
        self.pve = os.path.join(self.tmp.name, "pve")
        write_confs(self.pve, CONFS)

    def findings(self, *argv):
        rc, out, err = self.run_cli("check", "--json", "--pve-dir", self.pve, *argv)
        self.assertIn(rc, (0, 1), err)
        data = json.loads(out)
        return rc, data, sorted((f["severity"], f["vmid"] or 0, f["check"]) for f in data["findings"])

    def detail(self, data, vmid, check):
        return " | ".join(f["detail"] for f in data["findings"] if (f["vmid"] or 0) == vmid and f["check"] == check)


class EndToEnd(VmCase):
    def test_check(self):
        rc, data, got = self.findings()
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["config_source"], "files")
        self.assertEqual(data["summary"]["vms"], 8)
        self.assertEqual(got, sorted([
            ("ERROR", 741, "boot"), ("WARN", 741, "firmware"), ("INFO", 741, "firmware"), ("INFO", 741, "firmware"),
            ("WARN", 741, "cpu"), ("ERROR", 741, "machine"), ("ERROR", 741, "task"),
            ("ERROR", 742, "state"), ("WARN", 742, "firmware"), ("ERROR", 742, "disk"), ("ERROR", 742, "memory"),
            ("WARN", 742, "ostype"), ("INFO", 742, "watchdog"),
            ("ERROR", 743, "lock"), ("ERROR", 743, "volume"), ("ERROR", 743, "storage"), ("WARN", 743, "pending"),
            ("WARN", 743, "firmware"),
            ("ERROR", 744, "shared"), ("WARN", 744, "owner"), ("WARN", 744, "duplicate"),
            ("ERROR", 745, "shared"), ("WARN", 745, "duplicate"), ("WARN", 745, "cpu"), ("WARN", 745, "agent"),
            ("ERROR", 746, "ha"), ("ERROR", 746, "log"),
            ("INFO", 748, "state"),
            ("WARN", 0, "storage"), ("WARN", 0, "storage"), ("WARN", 0, "memory"), ("WARN", 0, "log"),
        ]))
        self.assertIn("boot order 'scsi0;ide2' lists no disk (virtio0)", self.detail(data, 741, "boot"))
        self.assertIn("pvesh set /nodes/hv1/qemu/741/config --boot 'order=virtio0;ide2'", self.detail(data, 741, "boot"))
        self.assertNotIn("running:", self.detail(data, 741, "boot"))
        self.assertIn("newer than QEMU on hv1 supports (max q35 8.1)", self.detail(data, 741, "machine"))
        self.assertIn("qmstart failed 1x in 7d", self.detail(data, 741, "task"))
        self.assertIn("| fake task log", self.detail(data, 741, "task"))
        self.assertIn("aio=native needs cache=none", self.detail(data, 742, "disk"))
        self.assertIn("guest runs Debian GNU/Linux 12 but ostype is win10", self.detail(data, 742, "ostype"))
        self.assertIn("pending changes apply at next start: bios, hookscript", self.detail(data, 743, "pending"))
        self.assertIn("nfs:743/vm-743-disk-0.qcow2 not found", self.detail(data, 743, "volume"))
        self.assertIn("storage 'local-lvm' is not enabled on hv2", self.detail(data, 743, "storage"))
        self.assertIn("also attached to VM 745", self.detail(data, 744, "shared"))
        self.assertIn("named for VM 745", self.detail(data, 744, "owner"))
        self.assertIn("MAC BC:24:11:00:00:05 also on VM 745", self.detail(data, 744, "duplicate"))
        self.assertIn("QEMU killed by the OOM killer", self.detail(data, 746, "log"))
        self.assertIn("the OS may not have booted: check the console", self.detail(data, 745, "agent"))
        node_level = self.detail(data, 0, "storage") + self.detail(data, 0, "log") + self.detail(data, 0, "memory")
        self.assertIn("mounted 'soft'", node_level)
        self.assertIn("storage 'nfs' 90% used", node_level)
        self.assertIn("NFS server 10.0.0.5 not responding", node_level)
        self.assertIn("2x since", node_level)
        self.assertIn("may use 20.0 GiB RAM, node has 16.0 GiB", node_level)

    def test_filters_skip_and_quiet(self):
        _, data, got = self.findings("741", "--skip", "firmware", "--skip", "task", "-q", "--log-since", "0")
        self.assertEqual(got, [("ERROR", 741, "boot"), ("ERROR", 741, "machine"), ("WARN", 0, "storage"),
                               ("WARN", 0, "storage"), ("WARN", 741, "cpu")])
        self.assertFalse([c for c in self.calls("get") if c[1].endswith("/journal")])
        _, data, got = self.findings("--node", "hv1", "--templates", "--skip", "log", "--skip", "storage")
        self.assertEqual({v for _, v, _ in got}, {741, 744, 747})
        self.assertIn(("INFO", 747, "firmware"), got)
        self.assertFalse([c for c in self.calls("get") if "/agent/" in c[1] and "/742/" in c[1]])

    def test_clean_vm_and_offline_node(self):
        rc, data, got = self.findings("740", "--skip", "storage", "--log-since", "0")
        self.assertEqual((rc, got), (0, []))
        rc, data, got = self.findings("748", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [("INFO", 748, "state")])
        self.assertFalse([c for c in self.calls("get") if "/748/" in c[1]])

    def test_win11_client_vs_server(self):
        confs = dict(CONFS)
        confs[("hv1", 740)] = {k: v for k, v in CONFS[("hv1", 740)].items() if k != "tpmstate0"}
        write_confs(self.pve, confs)
        _, data, got = self.findings("740", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [("WARN", 740, "firmware")])
        self.assertIn("Windows 11 Pro without tpmstate0", self.detail(data, 740, "firmware"))
        st = fixture()
        st["node_api"]["hv1"]["qemu/740/agent/get-osinfo"]["result"]["pretty-name"] = "Windows Server 2022 Standard"
        self.write(st)
        _, _, got = self.findings("740", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [])

    def test_api_config_source(self):
        st = fixture()
        st["configs"] = {str(vmid): {"config": {k: v for k, v in kv.items() if k != "PENDING"}}
                         for (_, vmid), kv in CONFS.items()}
        st["configs"]["743"]["pending"] = [{"key": "bios", "pending": "ovmf"}, {"key": "ostype", "value": "l26"}]
        self.write(st)
        rc, data, got = self.findings("743", "--config-source", "api", "--log-since", "0", "--skip", "storage")
        self.assertEqual(data["summary"]["config_source"], "api")
        self.assertIn("pending changes apply at next start: bios", self.detail(data, 743, "pending"))
        self.assertIn(("ERROR", 743, "volume"), got)
        self.assertFalse([c for c in self.calls("get") if c[1].endswith("/pending") and "/744/" in c[1]])

    def test_fetch_errors(self):
        st = fixture()
        st["errors"] = {"/cluster/tasks": "permission denied", "/nodes/hv1/journal": "no Sys.Syslog"}
        self.write(st)
        _, data, got = self.findings("741", "--skip", "storage")
        self.assertIn(("WARN", 0, "fetch"), got)
        self.assertNotIn(("ERROR", 741, "task"), got)
        rc, _, err = self.run_cli("check", "--pve-dir", "/nonexistent", "--config-source", "files")
        self.assertEqual(rc, 2)
        self.assertIn("/nonexistent/nodes not found", err)

    def test_list(self):
        rc, out, err = self.run_cli("list", "--pve-dir", self.pve)
        self.assertEqual(rc, 0, err)
        rows = {l.split()[0]: l.split() for l in out.splitlines() if l[:3].isdigit()}
        self.assertEqual(rows["740"][4:10], ["win11", "ovmf", "pc-q35-8.1+pve0", "x86-64-v2-AES", "scsi0", "yes"])
        self.assertEqual(rows["741"][7:9], ["kvm64", "ide2"])
        self.assertNotIn("747", rows)
        rc, out, _ = self.run_cli("list", "--json", "--pve-dir", self.pve, "743")
        self.assertEqual(json.loads(out)[0]["storages"], ["local-lvm", "nfs"])
        self.assertEqual(json.loads(out)[0]["lock"], "backup")


NODE_OF = {vmid: node for node, vmid in CONFS}


class Checks(VmCase):
    """README check rows not covered by EndToEnd: finding (severity, vmid, check) and threshold flags."""

    def conf(self, vmid, **kv):
        """Rewrites one VM's conf file: CONFS entry with kv applied, None deletes a key."""
        node = NODE_OF[vmid]
        kv = {k: v for k, v in dict(CONFS[(node, vmid)], **kv).items() if v is not None}
        write_confs(self.pve, {(node, vmid): kv})

    def edit(self, fn):
        st = fixture()
        fn(st)
        self.write(st)

    def vm(self, vmid, *argv, skip_storage=True):
        """Findings of one VM (plus node-level ones), journal off."""
        argv = (str(vmid), "--log-since", "0") + (("--skip", "storage") if skip_storage else ()) + argv
        _, data, got = self.findings(*argv)
        return got, " | ".join(f["detail"] for f in data["findings"])

    def own(self, got, vmid=740):
        return [g for g in got if g[1] == vmid]

    def test_cpu_custom_unknown(self):
        self.conf(740, cpu="custom-fast")
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "cpu")])
        self.assertIn("custom CPU model custom-fast not defined on hv1: start fails", detail)
        self.edit(lambda st: st["node_api"]["hv1"]["capabilities/qemu/cpu"].append({"name": "custom-fast"}))
        self.assertEqual(self.vm(740)[0], [])

    def test_machine_no_longer_supported(self):
        self.conf(740, machine="pc-q35-7.2")
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "machine")])
        self.assertIn("machine pc-q35-7.2 is no longer supported by QEMU on hv1", detail)
        self.conf(740, machine="pc-q35-8.0")
        self.assertEqual(self.vm(740)[0], [])

    def test_disk_format_mismatch(self):
        self.conf(740, scsi0=OK_DISK + ",format=raw")
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "disk")])
        self.assertIn("scsi0: format=raw but the volume is .qcow2", detail)
        self.conf(740, scsi0=OK_DISK + ",format=qcow2")
        self.assertEqual(self.vm(740)[0], [])

    def test_disk_cache_unsafe(self):
        self.conf(740, scsi0=OK_DISK.replace("cache=none", "cache=unsafe"))
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "disk")])
        self.assertIn("scsi0: cache=unsafe ignores guest flushes", detail)

    def test_disk_io_uring_on_cifs_and_lvm(self):
        def add(st):
            st["storage_cfg"] += [{"storage": "smb", "type": "cifs", "content": "images"},
                                  {"storage": "vg", "type": "lvm", "vgname": "vg"}]
            st["resources"] += [{"type": "storage", "storage": "smb", "node": "hv1", "status": "available",
                                 "shared": 1},
                                {"type": "storage", "storage": "vg", "node": "hv1", "status": "available",
                                 "shared": 0}]
            st["content"]["*/smb"] = [{"volid": "smb:740/vm-740-disk-3.qcow2", "content": "images"}]
            st["content"]["hv1/vg"] = [{"volid": "vg:vm-740-disk-4", "content": "images"}]
        self.edit(add)
        self.conf(740, scsi0=OK_DISK + ",aio=io_uring", scsi1="smb:740/vm-740-disk-3.qcow2,aio=io_uring,size=8G",
                  scsi2="vg:vm-740-disk-4,aio=io_uring,size=8G")
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "disk"), ("WARN", 740, "disk")])
        self.assertIn("scsi1: aio=io_uring on cifs storage", detail)
        self.assertIn("scsi2: aio=io_uring on lvm storage", detail)

    def test_memory_node_ram_full(self):
        self.edit(lambda st: st["resources"][0].update(mem=61 * GiB))
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 0, "memory")])
        self.assertIn("node RAM 95% used: OOM killer kills the largest VM", detail)
        self.edit(lambda st: st["resources"][0].update(mem=60 * GiB))
        self.assertEqual(self.vm(740)[0], [])

    def test_volume_and_snippet_missing(self):
        self.conf(740, hookscript="local:snippets/missing.pl",
                  cicustom="user=local:snippets/ci.yaml,network=local:snippets/hook.pl",
                  ide2="nfs:iso/gone.iso,media=cdrom", efidisk0="nfs:740/vm-740-disk-9.qcow2,efitype=4m,size=528K")
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "snippet"), ("ERROR", 740, "snippet"), ("ERROR", 740, "volume"),
                               ("ERROR", 740, "volume")])
        self.assertIn("hookscript: local:snippets/missing.pl not found on storage local", detail)
        self.assertIn("cicustom user: local:snippets/ci.yaml not found", detail)
        self.assertIn("ide2: nfs:iso/gone.iso not found", detail)
        self.assertIn("efidisk0: nfs:740/vm-740-disk-9.qcow2 not found", detail)
        self.assertNotIn("hook.pl", detail)

    def test_storage_unknown(self):
        self.conf(740, scsi1="gone:740/vm-740-disk-5.raw,size=1G", hookscript="old:snippets/hook.pl")
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "snippet"), ("ERROR", 740, "volume")])
        self.assertIn("scsi1: storage 'gone' does not exist: start fails", detail)
        self.assertIn("hookscript: storage 'old' does not exist", detail)

    def test_storage_disabled(self):
        self.edit(lambda st: st["storage_cfg"][0].update(disable=1))
        got, detail = self.vm(740, skip_storage=False)
        self.assertEqual(self.own(got), [("ERROR", 740, "storage")])
        self.assertIn("storage 'nfs' is disabled: start fails", detail)

    def test_storage_not_active(self):
        self.edit(lambda st: [r.update(status="unavailable") for r in st["resources"]
                              if r.get("storage") == "nfs" and r["node"] == "hv1"])
        got, detail = self.vm(740, skip_storage=False)
        self.assertEqual(self.own(got), [("ERROR", 740, "storage")])
        self.assertIn("storage 'nfs' not active on hv1 (status unavailable): start fails", detail)

    def test_storage_usage(self):
        def usage(*argv):
            got, _ = self.vm(740, *argv, skip_storage=False)
            return [g for g in got if g[1] == 0 and g[2] == "storage"]

        self.edit(lambda st: st["storage_cfg"][0].update(options="vers=4.1"))
        self.assertEqual(usage(), [("WARN", 0, "storage")])  # 90%
        self.assertEqual(usage("--max-usage", "89"), [("WARN", 0, "storage")])
        self.assertEqual(usage("--max-usage", "90"), [])
        self.assertEqual(usage("--max-usage", "0"), [])

        def full(st):
            st["storage_cfg"][0]["options"] = "vers=4.1"
            for r in st["resources"]:
                if r.get("storage") == "nfs":
                    r["disk"] = 95
        self.edit(full)
        for argv in ((), ("--max-usage", "0"), ("--max-usage", "99")):
            self.assertEqual(usage(*argv), [("ERROR", 0, "storage")], argv)
        _, detail = self.vm(740, skip_storage=False)
        self.assertIn("storage 'nfs' 95% used: thin images grow", detail)

    def test_owner_gone(self):
        self.edit(lambda st: st["content"]["*/nfs"].extend(vols("740/vm-799-disk-0.qcow2")))
        self.conf(740, scsi1="nfs:740/vm-799-disk-0.qcow2,size=1G")
        got, detail = self.vm(740)
        self.assertEqual(got, [("INFO", 740, "owner")])
        self.assertIn("scsi1: nfs:740/vm-799-disk-0.qcow2 is named for VM 799 (gone): a new VM 799 claims it", detail)

    def test_duplicate_uuid_and_vmgenid(self):
        self.conf(746, smbios1="uuid=AAAA", vmgenid="G1")
        self.conf(747, smbios1="uuid=aaaa", vmgenid="g1")  # template: not counted
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "duplicate"), ("WARN", 740, "duplicate")])
        self.assertIn("SMBIOS UUID aaaa also on VM 746: Windows activation", detail)
        self.assertIn("vmgenid g1 also on VM 746: Windows treats them as clones", detail)

    def test_state_crashed(self):
        for qmp in ("internal-error", "guest-panicked"):
            self.edit(lambda st: st["qmp_status"].update({"740": qmp}))
            got, detail = self.vm(740)
            self.assertEqual(got, [("ERROR", 740, "state")], qmp)
            self.assertIn(f"guest crashed (QEMU status {qmp})", detail)

    def test_state_paused(self):
        self.edit(lambda st: st["qmp_status"].update({"740": "paused"}))
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "state")])
        self.assertIn("QEMU status paused without lock or task: 'qm resume 740'", detail)
        self.edit(lambda st: (st["qmp_status"].update({"740": "paused"}),
                              st["tasks"].append({"upid": "UPID:hv1:9", "type": "qmigrate", "id": "740", "node": "hv1",
                                                  "starttime": NOW - 10})))
        self.assertEqual(self.vm(740)[0], [])

    def test_lock_running(self):
        self.conf(740, lock="migrate")
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "lock")])
        self.assertIn("locked 'migrate' without running task: stale? 'qm unlock 740' on hv1", detail)
        self.edit(lambda st: st["tasks"].append({"upid": "UPID:hv1:9", "type": "qmigrate", "id": "740",
                                                 "node": "hv1", "starttime": NOW - 10}))
        self.assertEqual(self.vm(740)[0], [])

    def test_ostype_windows_guest_on_linux_ostype(self):
        self.conf(740, ostype="l26")
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "ostype")])
        self.assertIn("guest runs Windows 11 Pro but ostype is l26: no Hyper-V enlightenments", detail)

    def test_no_agent(self):
        self.assertIn(("WARN", 745, "agent"), self.vm(745)[0])
        self.write(dict(self.read(), calls=[]))
        got, _ = self.vm(745, "--no-agent")
        self.assertNotIn(("WARN", 745, "agent"), got)
        self.assertFalse([c for c in self.calls("get") if "/agent/" in c[1]])

    def test_pending_not_boot_relevant(self):
        self.conf(740, PENDING={"onboot": "1", "delete": "description"})
        got, detail = self.vm(740)
        self.assertEqual(got, [("INFO", 740, "pending")])
        self.assertIn("pending changes apply at next start: description, onboot", detail)

    def test_ha_fence_and_recovery(self):
        for state in ("fence", "recovery"):
            self.edit(lambda st: st["ha_status"].append({"sid": "vm:740", "type": "service", "state": state,
                                                         "node": "hv1"}))
            got, detail = self.vm(740)
            self.assertEqual(got, [("WARN", 740, "ha")], state)
            self.assertIn(f"HA state {state}: its node failed", detail)

    def test_task_other_failures(self):
        def task(n, typ, status):
            return {"upid": f"UPID:hv1:{n}", "type": typ, "id": "740", "node": "hv1", "starttime": NOW - 600 - n,
                    "endtime": NOW - 590 - n, "status": status}
        self.edit(lambda st: st["tasks"].extend([
            task(4, "qmreboot", "VM quit/powerdown failed"), task(5, "qmigrate", "migration aborted"),
            task(6, "qmigrate", "migration aborted"), task(7, "qmshutdown", "OK"), task(8, "qmstart", "WARNINGS: 1"),
            task(9, "vzdump", "job errors")]))
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "task"), ("WARN", 740, "task")])
        self.assertIn("qmigrate failed 2x in 7d", detail)
        self.assertIn("qmreboot failed 1x in 7d", detail)
        self.assertIn("on hv1: VM quit/powerdown failed", detail)
        self.assertEqual(self.vm(740, "--tasks-since", "0")[0], [])

    def test_tasks_since(self):
        self.assertEqual(self.vm(740)[0], [])  # qmstart failure 30d ago
        got, detail = self.vm(740, "--tasks-since", "31d")
        self.assertEqual(got, [("WARN", 740, "task")])  # running VM: WARN, not ERROR
        self.assertIn("qmstart failed 1x in 31d", detail)
        self.assertIn("old failure", detail)

    def test_log_patterns(self):
        lines = ["Dec 01 10:00:00 hv1 watchdog-mux[812]: client watchdog expired - disable watchdog updates",
                 "Dec 01 10:01:00 hv1 kernel: kvm[4321]: segfault at 0 ip 0000 sp 0000 error 4",
                 "Dec 01 10:02:00 hv1 kernel: NFS: state manager: check lease failed on NFSv4 server 10.0.0.5 "
                 "with error 13",
                 "Dec 01 10:03:00 hv1 kernel: nfs4_reclaim_open_state: Lock reclaim failed!",
                 "Dec 01 10:04:00 hv1 kernel: INFO: task kvm:4321 blocked for more than 120 seconds.",
                 "Dec 01 10:05:00 hv1 kernel: INFO: task kvm:4322 blocked for more than 120 seconds."]
        self.edit(lambda st: st["node_api"]["hv1"].update(journal=lines))
        _, data, got = self.findings("740", "--skip", "storage")
        self.assertEqual(got, [("ERROR", 0, "log"), ("ERROR", 0, "log"), ("WARN", 0, "log"), ("WARN", 0, "log"),
                               ("WARN", 0, "log")])
        detail = self.detail(data, 0, "log")
        self.assertIn("HA watchdog expired: node fenced", detail)
        self.assertIn("QEMU process crashed (segfault)", detail)
        self.assertIn("NFSv4 lease/state recovery failed on server 10.0.0.5", detail)
        self.assertIn("NFSv4 lock reclaim failed", detail)
        self.assertIn("kvm hung on I/O (kernel hung-task warning): storage stall: 2x since", detail)
        self.assertEqual([f["node"] for f in data["findings"]], ["hv1"] * 5)

    def test_log_since(self):
        self.findings("740", "--skip", "storage", "--log-since", "7d")
        since = [int(c[2]["since"]) for c in self.calls("get") if c[1] == "/nodes/hv1/journal"]
        self.assertEqual(len(since), 1)
        self.assertLess(abs(since[0] - (NOW - 7 * 86400)), 120)

    def test_fetch_config_unreadable(self):
        os.remove(os.path.join(self.pve, "nodes", "hv1", "qemu-server", "740.conf"))
        got, detail = self.vm(740)
        self.assertEqual(got, [("ERROR", 740, "fetch")])
        self.assertIn("config: ", detail)

    def test_fetch_status_unreadable(self):
        self.edit(lambda st: st.update(errors={"/nodes/hv1/qemu/740/status/current": "got timeout"}))
        got, detail = self.vm(740)
        self.assertEqual(got, [("WARN", 740, "fetch")])
        self.assertIn("status: pvesh get /nodes/hv1/qemu/740/status/current: got timeout", detail)

    def test_images_fake_qemu_img(self):
        script = os.path.join(self.tmp.name, "qemu-img")

        def run(fmt, check_rc=0, check_out="{}"):
            with open(script, "w") as f:
                f.write("#!/bin/sh\nif [ \"$1\" = info ]; then\n"
                        f"  echo '[{{\"format\": \"{fmt}\", \"virtual-size\": {GiB}}}]'\n  exit 0\nfi\n"
                        f"echo '{check_out}'\nexit {check_rc}\n")
            os.chmod(script, 0o755)
            _, data, _ = self.findings("741", "--log-since", "0", "--images", "--pvesm", FAKE_PVESM,
                                       "--qemu-img", script)
            return [(f["severity"], f["detail"]) for f in data["findings"] if f["check"] == "image"]

        self.edit(lambda st: st.update(volpaths={"nfs:741/vm-741-disk-0.qcow2": "/vms/vm-741-disk-0.qcow2"}))
        self.assertEqual(run("raw"), [("WARN", "virtio0: image probes as raw, config uses qcow2")])
        self.assertEqual(run("qcow2"), [])
        got = run("qcow2", 2, '{"corruptions": 3}')
        self.assertEqual([s for s, _ in got], ["ERROR"])
        self.assertIn("virtio0: qemu-img check: 3 corruption(s)", got[0][1])
        self.assertEqual(run("qcow2", 3, '{"leaks": 5}'),
                         [("INFO", "virtio0: qemu-img check: 5 leaked cluster(s), harmless")])


@unittest.skipUnless(shutil.which("qemu-img"), "qemu-img not installed")
class Images(StateCase):
    tool = "pvevm"

    def fixture(self):
        return fixture()

    def test_images(self):
        pve = os.path.join(self.tmp.name, "pve")
        d = os.path.join(self.tmp.name, "nfs", "images", "741")
        os.makedirs(d)
        disk, efi = os.path.join(d, "vm-741-disk-0.qcow2"), os.path.join(d, "vm-741-disk-1.qcow2")
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", disk, "1G"], check=True)
        subprocess.run(["qemu-img", "create", "-q", "-u", "-f", "qcow2", "-b", os.path.join(d, "gone.qcow2"),
                        "-F", "qcow2", efi, "1M"], check=True)
        with open(disk, "r+b") as f:  # set the qcow2 'corrupt' incompatible feature bit
            f.seek(72)
            bits = int.from_bytes(f.read(8), "big") | 2
            f.seek(72)
            f.write(bits.to_bytes(8, "big"))
        confs = dict(CONFS)
        confs[("hv1", 741)] = dict(CONFS[("hv1", 741)], virtio0="nfs:741/vm-741-disk-0.qcow2,size=2G")
        write_confs(pve, confs)
        st = fixture()
        st["volpaths"] = {"nfs:741/vm-741-disk-0.qcow2": disk, "nfs:741/vm-741-disk-1.qcow2": efi}
        self.write(st)
        rc, out, err = self.run_cli("check", "741", "--json", "--pve-dir", pve, "--images", "--pvesm", FAKE_PVESM,
                                    "--log-since", "0")
        self.assertEqual(rc, 1, err)
        img = sorted((f["severity"], f["detail"]) for f in json.loads(out)["findings"] if f["check"] == "image")
        self.assertEqual([s for s, _ in img], ["ERROR", "ERROR", "INFO"])
        text = " | ".join(d for _, d in img)
        self.assertIn("efidisk0: qemu-img info failed", text)
        self.assertIn("virtio0: qcow2 marked corrupt", text)
        self.assertIn("virtio0: virtual size 1.0 GiB, config size=2G", text)


if __name__ == "__main__":
    unittest.main()
