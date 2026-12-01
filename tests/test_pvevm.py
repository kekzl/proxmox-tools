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
OK_DISK = "nfs:100/vm-100-disk-0.qcow2,cache=none,size=32G"

CONFS = {
    ("pve1", 100): {"name": "win-ok", "ostype": "win11", "bios": "ovmf", "machine": "pc-q35-8.1+pve0",
                    "cpu": "x86-64-v2-AES", "efidisk0": "nfs:100/vm-100-disk-1.qcow2,efitype=4m,size=528K",
                    "tpmstate0": "nfs:100/vm-100-disk-2.raw,size=4M,version=v2.0", "scsi0": OK_DISK,
                    "ide2": "none,media=cdrom", "boot": "order=scsi0;ide2;net0", "agent": "1",
                    "net0": "virtio=BC:24:11:00:00:01,bridge=vmbr0", "smbios1": "uuid=aaaa", "vmgenid": "g1"},
    ("pve1", 101): {"name": "win-bad", "ostype": "win11", "efidisk0": "nfs:101/vm-101-disk-1.qcow2,size=528K",
                    "machine": "pc-q35-99.0", "virtio0": "nfs:101/vm-101-disk-0.qcow2,size=1G",
                    "ide2": "nfs:iso/win11.iso,media=cdrom", "boot": "order=scsi0;ide2",
                    "net0": "virtio=BC:24:11:00:00:02,bridge=vmbr0"},
    ("pve2", 102): {"name": "lin-ovmf", "ostype": "win10", "bios": "ovmf", "agent": "enabled=1",
                    "scsi0": "nfs:102/vm-102-disk-0.qcow2,cache=writeback,aio=native,size=8G",
                    "watchdog": "model=i6300esb,action=reset", "hotplug": "disk,network,memory",
                    "boot": "order=scsi0"},
    ("pve2", 103): {"name": "lin-missing", "ostype": "l26", "scsi0": "nfs:103/vm-103-disk-0.qcow2,size=8G",
                    "scsi1": "local-lvm:vm-103-disk-1,size=8G", "hookscript": "local:snippets/missing.pl",
                    "lock": "backup", "boot": "order=scsi0",
                    "PENDING": {"bios": "ovmf", "delete": "hookscript"}},
    ("pve1", 104): {"name": "copy", "ostype": "l26", "scsi0": "nfs:105/vm-105-disk-0.qcow2,size=8G",
                    "net0": "virtio=BC:24:11:00:00:05,bridge=vmbr0", "boot": "order=scsi0"},
    ("pve2", 105): {"name": "orig", "ostype": "l26", "cpu": "host", "agent": "1",
                    "scsi0": "nfs:105/vm-105-disk-0.qcow2,size=8G",
                    "net0": "virtio=bc:24:11:00:00:05,bridge=vmbr0", "boot": "order=scsi0"},
    ("pve2", 106): {"name": "ha-vm", "ostype": "l26", "scsi0": "nfs:106/vm-106-disk-0.qcow2,size=8G",
                    "boot": "order=scsi0"},
    ("pve1", 107): {"name": "tmpl", "template": "1", "ostype": "win11",
                    "scsi0": "nfs:107/base-107-disk-0.qcow2,size=8G"},
    ("pve3", 108): {"name": "far", "ostype": "l26", "scsi0": "nfs:108/vm-108-disk-0.qcow2,size=8G",
                    "boot": "order=scsi0"},
}
RUNNING = {100: 4, 102: 8, 105: 8, 106: 4}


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
    res = [{"type": "node", "node": "pve1", "status": "online", "maxmem": 64 * GiB, "mem": 10 * GiB},
           {"type": "node", "node": "pve2", "status": "online", "maxmem": 16 * GiB, "mem": 8 * GiB},
           {"type": "node", "node": "pve3", "status": "offline"}]
    for (node, vmid), kv in CONFS.items():
        res.append({"type": "qemu", "vmid": vmid, "node": node, "name": kv["name"],
                    "status": "running" if vmid in RUNNING else "stopped", "maxmem": RUNNING.get(vmid, 2) * GiB,
                    "template": 1 if kv.get("template") else 0})
    for node in ("pve1", "pve2"):
        res.append({"type": "storage", "storage": "nfs", "node": node, "status": "available", "shared": 1,
                    "disk": 90, "maxdisk": 100})
        res.append({"type": "storage", "storage": "local", "node": node, "status": "available", "shared": 0})
    res.append({"type": "storage", "storage": "local-lvm", "node": "pve1", "status": "available", "shared": 0})
    caps = {"capabilities/qemu/machines": [{"id": "pc-q35-8.1+pve0"}, {"id": "pc-q35-8.0"},
                                           {"id": "pc-i440fx-8.1"}],
            "capabilities/qemu/cpu": [{"name": "host"}, {"name": "kvm64"}, {"name": "x86-64-v2-AES"}]}
    upid = "UPID:pve1:00001:00000000:00000000:qmstart:101:root@pam:"
    return {
        "resources": res,
        "cluster_status": [{"type": "node", "name": "pve1", "local": 1}],
        "storage_cfg": [{"storage": "nfs", "type": "nfs", "content": "images,iso", "options": "vers=4.1,soft",
                         "server": "10.0.0.5", "export": "/vms", "path": "/mnt/pve/nfs"},
                        {"storage": "local", "type": "dir", "path": "/var/lib/vz", "content": "snippets,iso"},
                        {"storage": "local-lvm", "type": "lvmthin", "vgname": "pve", "thinpool": "data",
                         "nodes": "pve1"}],
        "content": {"*/nfs": vols("100/vm-100-disk-0.qcow2", "100/vm-100-disk-1.qcow2", "100/vm-100-disk-2.raw",
                                  "101/vm-101-disk-0.qcow2", "101/vm-101-disk-1.qcow2", "102/vm-102-disk-0.qcow2",
                                  "105/vm-105-disk-0.qcow2", "106/vm-106-disk-0.qcow2", "108/vm-108-disk-0.qcow2",
                                  "iso/win11.iso"),
                    "pve1/local": [{"volid": "local:snippets/hook.pl", "content": "snippets"}],
                    "pve2/local": []},
        "tasks": [{"upid": upid, "type": "qmstart", "id": "101", "node": "pve1", "starttime": NOW - 3600,
                   "endtime": NOW - 3590, "status": "start failed: QEMU exited with code 1"},
                  {"upid": "UPID:pve2:2", "type": "qmstart", "id": "106", "node": "pve2", "starttime": NOW - 60,
                   "endtime": NOW - 50, "status": "OK"},
                  {"upid": "UPID:pve1:3", "type": "qmstart", "id": "100", "node": "pve1",
                   "starttime": NOW - 30 * 86400, "endtime": NOW - 30 * 86400, "status": "old failure"}],
        "task_status": {upid: "start failed: QEMU exited with code 1"},
        "ha_status": [{"sid": "vm:106", "type": "service", "state": "error", "node": "pve2"},
                      {"id": "master", "type": "master"}],
        "qmp_status": {"100": "running", "102": "io-error", "105": "running", "106": "running"},
        "node_api": {
            "pve1": dict(caps, **{
                "status": {"cpuinfo": {"model": "Intel(R) Xeon(R) Gold 6338"}},
                "journal": ["Dec 01 10:00:00 pve1 kernel: nfs: server 10.0.0.5 not responding, still trying",
                            "Dec 01 10:00:30 pve1 kernel: nfs: server 10.0.0.5 not responding, still trying",
                            "Dec 01 10:05:00 pve1 kernel: nfs: server 10.0.0.5 OK"],
                "qemu/100/agent/get-osinfo": {"result": {"id": "mswindows", "pretty-name": "Windows 11 Pro"}},
            }),
            "pve2": dict(caps, **{
                "status": {"cpuinfo": {"model": "AMD EPYC 7543 32-Core Processor"}},
                "journal": ["Dec 01 09:00:00 pve2 kernel: oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),"
                            "cpuset=qemu.slice,mems_allowed=0,global_oom,task_memcg=/qemu.slice/106.scope,"
                            "task=kvm,pid=999,uid=0",
                            "Dec 01 09:00:00 pve2 kernel: Out of memory: Killed process 999 (kvm)"],
                "qemu/102/agent/get-osinfo": {"result": {"id": "debian", "pretty-name": "Debian GNU/Linux 12"}},
            }),
        },
    }


class ParseTests(unittest.TestCase):
    def test_prop(self):
        self.assertEqual(V.prop("nfs:100/a.qcow2,cache=none,size=32G", "file"),
                         {"file": "nfs:100/a.qcow2", "cache": "none", "size": "32G"})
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
        vm = V.Vm(184, "pve3", status="running", conf={"scsi0": "x", "net0": "virtio=AA:BB:CC:DD:EE:FF",
                                                         "boot": "cdn"})
        detail = V.check_vm(V.Ctx(nodes={"pve3": {"status": "online"}}), vm, Args)[0].detail
        self.assertIn("running: QEMU started with this order, check the console", detail)
        self.assertIn("pvesh set /nodes/pve3/qemu/184/config --boot 'order=scsi0;net0'", detail)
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
        self.assertEqual(V.norm_vol("100/base-100-disk-0.qcow2/101/vm-101-disk-0.qcow2"), "101/vm-101-disk-0.qcow2")
        self.assertIsNone(V.split_volid("/dev/disk/by-id/x"))
        self.assertFalse(V.agent_enabled({"agent": "enabled=0,fstrim_cloned_disks=1"}))
        self.assertEqual(V.cpu_type({}), "kvm64")


class EndToEnd(StateCase):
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

    def test_check(self):
        rc, data, got = self.findings()
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["config_source"], "files")
        self.assertEqual(data["summary"]["vms"], 8)
        self.assertEqual(got, sorted([
            ("ERROR", 101, "boot"), ("WARN", 101, "firmware"), ("INFO", 101, "firmware"), ("INFO", 101, "firmware"),
            ("WARN", 101, "cpu"), ("ERROR", 101, "machine"), ("ERROR", 101, "task"),
            ("ERROR", 102, "state"), ("WARN", 102, "firmware"), ("ERROR", 102, "disk"), ("ERROR", 102, "memory"),
            ("WARN", 102, "ostype"), ("INFO", 102, "watchdog"),
            ("ERROR", 103, "lock"), ("ERROR", 103, "volume"), ("ERROR", 103, "storage"), ("WARN", 103, "pending"),
            ("WARN", 103, "firmware"),
            ("ERROR", 104, "shared"), ("WARN", 104, "owner"), ("WARN", 104, "duplicate"),
            ("ERROR", 105, "shared"), ("WARN", 105, "duplicate"), ("WARN", 105, "cpu"), ("WARN", 105, "agent"),
            ("ERROR", 106, "ha"), ("ERROR", 106, "log"),
            ("INFO", 108, "state"),
            ("WARN", 0, "storage"), ("WARN", 0, "storage"), ("WARN", 0, "memory"), ("WARN", 0, "log"),
        ]))
        self.assertIn("boot order 'scsi0;ide2' lists no disk (virtio0)", self.detail(data, 101, "boot"))
        self.assertIn("pvesh set /nodes/pve1/qemu/101/config --boot 'order=virtio0;ide2'", self.detail(data, 101, "boot"))
        self.assertNotIn("running:", self.detail(data, 101, "boot"))
        self.assertIn("newer than QEMU on pve1 supports (max q35 8.1)", self.detail(data, 101, "machine"))
        self.assertIn("qmstart failed 1x in 7d", self.detail(data, 101, "task"))
        self.assertIn("| fake task log", self.detail(data, 101, "task"))
        self.assertIn("aio=native needs cache=none", self.detail(data, 102, "disk"))
        self.assertIn("guest runs Debian GNU/Linux 12 but ostype is win10", self.detail(data, 102, "ostype"))
        self.assertIn("pending changes apply at next start: bios, hookscript", self.detail(data, 103, "pending"))
        self.assertIn("nfs:103/vm-103-disk-0.qcow2 not found", self.detail(data, 103, "volume"))
        self.assertIn("storage 'local-lvm' is not enabled on pve2", self.detail(data, 103, "storage"))
        self.assertIn("also attached to VM 105", self.detail(data, 104, "shared"))
        self.assertIn("named for VM 105", self.detail(data, 104, "owner"))
        self.assertIn("MAC BC:24:11:00:00:05 also on VM 105", self.detail(data, 104, "duplicate"))
        self.assertIn("QEMU killed by the OOM killer", self.detail(data, 106, "log"))
        node_level = self.detail(data, 0, "storage") + self.detail(data, 0, "log") + self.detail(data, 0, "memory")
        self.assertIn("mounted 'soft'", node_level)
        self.assertIn("storage 'nfs' 90% used", node_level)
        self.assertIn("NFS server 10.0.0.5 not responding", node_level)
        self.assertIn("2x since", node_level)
        self.assertIn("may use 20.0 GiB RAM, node has 16.0 GiB", node_level)

    def test_filters_skip_and_quiet(self):
        _, data, got = self.findings("101", "--skip", "firmware", "--skip", "task", "-q", "--log-since", "0")
        self.assertEqual(got, [("ERROR", 101, "boot"), ("ERROR", 101, "machine"), ("WARN", 0, "storage"),
                               ("WARN", 0, "storage"), ("WARN", 101, "cpu")])
        self.assertFalse([c for c in self.calls("get") if c[1].endswith("/journal")])
        _, data, got = self.findings("--node", "pve1", "--templates", "--skip", "log", "--skip", "storage")
        self.assertEqual({v for _, v, _ in got}, {101, 104, 107})
        self.assertIn(("INFO", 107, "firmware"), got)
        self.assertFalse([c for c in self.calls("get") if "/agent/" in c[1] and "/102/" in c[1]])

    def test_clean_vm_and_offline_node(self):
        rc, data, got = self.findings("100", "--skip", "storage", "--log-since", "0")
        self.assertEqual((rc, got), (0, []))
        rc, data, got = self.findings("108", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [("INFO", 108, "state")])
        self.assertFalse([c for c in self.calls("get") if "/108/" in c[1]])

    def test_win11_client_vs_server(self):
        confs = dict(CONFS)
        confs[("pve1", 100)] = {k: v for k, v in CONFS[("pve1", 100)].items() if k != "tpmstate0"}
        write_confs(self.pve, confs)
        _, data, got = self.findings("100", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [("WARN", 100, "firmware")])
        self.assertIn("Windows 11 Pro without tpmstate0", self.detail(data, 100, "firmware"))
        st = fixture()
        st["node_api"]["pve1"]["qemu/100/agent/get-osinfo"]["result"]["pretty-name"] = "Windows Server 2022 Standard"
        self.write(st)
        _, _, got = self.findings("100", "--skip", "storage", "--log-since", "0")
        self.assertEqual(got, [])

    def test_api_config_source(self):
        st = fixture()
        st["configs"] = {str(vmid): {"config": {k: v for k, v in kv.items() if k != "PENDING"}}
                         for (_, vmid), kv in CONFS.items()}
        st["configs"]["103"]["pending"] = [{"key": "bios", "pending": "ovmf"}, {"key": "ostype", "value": "l26"}]
        self.write(st)
        rc, data, got = self.findings("103", "--config-source", "api", "--log-since", "0", "--skip", "storage")
        self.assertEqual(data["summary"]["config_source"], "api")
        self.assertIn("pending changes apply at next start: bios", self.detail(data, 103, "pending"))
        self.assertIn(("ERROR", 103, "volume"), got)
        self.assertFalse([c for c in self.calls("get") if c[1].endswith("/pending") and "/104/" in c[1]])

    def test_fetch_errors(self):
        st = fixture()
        st["errors"] = {"/cluster/tasks": "permission denied", "/nodes/pve1/journal": "no Sys.Syslog"}
        self.write(st)
        _, data, got = self.findings("101", "--skip", "storage")
        self.assertIn(("WARN", 0, "fetch"), got)
        self.assertNotIn(("ERROR", 101, "task"), got)
        rc, _, err = self.run_cli("check", "--pve-dir", "/nonexistent", "--config-source", "files")
        self.assertEqual(rc, 2)
        self.assertIn("/nonexistent/nodes not found", err)

    def test_list(self):
        rc, out, err = self.run_cli("list", "--pve-dir", self.pve)
        self.assertEqual(rc, 0, err)
        rows = {l.split()[0]: l.split() for l in out.splitlines() if l[:3].isdigit()}
        self.assertEqual(rows["100"][4:10], ["win11", "ovmf", "pc-q35-8.1+pve0", "x86-64-v2-AES", "scsi0", "yes"])
        self.assertEqual(rows["101"][7:9], ["kvm64", "ide2"])
        self.assertNotIn("107", rows)
        rc, out, _ = self.run_cli("list", "--json", "--pve-dir", self.pve, "103")
        self.assertEqual(json.loads(out)[0]["storages"], ["local-lvm", "nfs"])
        self.assertEqual(json.loads(out)[0]["lock"], "backup")


@unittest.skipUnless(shutil.which("qemu-img"), "qemu-img not installed")
class Images(StateCase):
    tool = "pvevm"

    def fixture(self):
        return fixture()

    def test_images(self):
        pve = os.path.join(self.tmp.name, "pve")
        d = os.path.join(self.tmp.name, "nfs", "images", "101")
        os.makedirs(d)
        disk, efi = os.path.join(d, "vm-101-disk-0.qcow2"), os.path.join(d, "vm-101-disk-1.qcow2")
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", disk, "1G"], check=True)
        subprocess.run(["qemu-img", "create", "-q", "-u", "-f", "qcow2", "-b", os.path.join(d, "gone.qcow2"),
                        "-F", "qcow2", efi, "1M"], check=True)
        with open(disk, "r+b") as f:  # set the qcow2 'corrupt' incompatible feature bit
            f.seek(72)
            bits = int.from_bytes(f.read(8), "big") | 2
            f.seek(72)
            f.write(bits.to_bytes(8, "big"))
        confs = dict(CONFS)
        confs[("pve1", 101)] = dict(CONFS[("pve1", 101)], virtio0="nfs:101/vm-101-disk-0.qcow2,size=2G")
        write_confs(pve, confs)
        st = fixture()
        st["volpaths"] = {"nfs:101/vm-101-disk-0.qcow2": disk, "nfs:101/vm-101-disk-1.qcow2": efi}
        self.write(st)
        rc, out, err = self.run_cli("check", "101", "--json", "--pve-dir", pve, "--images", "--pvesm", FAKE_PVESM,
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
