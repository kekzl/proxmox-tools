# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann

import json
import os
import unittest

from helpers import StateCase, load_tool

L = load_tool("pvelint")

GOOD_VM = {"scsihw": "virtio-scsi-single", "scsi0": "local-lvm:vm-740-disk-0,discard=on,iothread=1,size=32G",
           "agent": "1", "net0": "virtio=BC:24:11:00:07:40,bridge=vmbr0,firewall=1", "cpu": "x86-64-v2-AES",
           "ostype": "l26", "ide2": "none,media=cdrom", "efidisk0": "san:vm-740-disk-1,size=4M"}
BAD_VM = {"scsi0": "local-lvm:vm-741-disk-0,size=32G", "sata0": "local-lvm:vm-741-disk-1,backup=0,size=8G",
          "net0": "e1000=BC:24:11:00:07:41,bridge=vmbr0", "sockets": "2", "ostype": "other",
          "ide2": "local:iso/debian.iso,media=cdrom"}
COROSYNC_2 = "nodelist {\n  node {\n    name: hv1\n  }\n  node {\n    name: hv2\n  }\n}\nquorum {\n  provider: corosync_votequorum\n}\n"


def fixture():
    vm = [(740, "hv1", "web-01", GOOD_VM), (741, "hv1", "erp-02", BAD_VM),
          (742, "hv2", "db-03", {**GOOD_VM, "scsihw": "virtio-scsi-pci", "scsi0": "san:vm-742-disk-0,iothread=1"}),
          (743, "hv2", "git-04", {**GOOD_VM, "scsi0": "local-zfs:vm-743-disk-0,discard=on,iothread=1"}),
          (760, "hv1", "tpl-base", BAD_VM)]
    ct = [(750, "hv1", "ct-priv", {"rootfs": "local-lvm:subvol-750-disk-0,size=8G",
                                   "mp0": "local-lvm:subvol-750-disk-1,mp=/data,size=8G",
                                   "mp1": "/srv/share,mp=/share", "net0": "name=eth0,bridge=vmbr0,firewall=1"}),
          (751, "hv2", "ct-ok", {"rootfs": "nfs:751/vm-751-disk-0.raw,size=8G", "unprivileged": "1",
                                 "mp0": "nfs:751/vm-751-disk-1.raw,mp=/data,backup=1"})]
    res = [{"type": "node", "node": n, "status": "online"} for n in ("hv1", "hv2")]
    res += [{"type": "qemu", "vmid": i, "node": n, "name": nm, "template": int(i == 760)} for i, n, nm, _ in vm]
    res += [{"type": "lxc", "vmid": i, "node": n, "name": nm} for i, n, nm, _ in ct]
    return {
        "resources": res,
        "configs": {str(i): {"config": c} for i, _, _, c in vm + ct},
        "storage_cfg": [{"storage": "local", "type": "dir", "path": "/var/lib/vz"},
                        {"storage": "local-lvm", "type": "lvmthin"}, {"storage": "local-zfs", "type": "zfspool"},
                        {"storage": "san", "type": "lvm", "shared": 1}, {"storage": "nfs", "type": "nfs",
                                                                         "prune-backups": "keep-daily=7"},
                        {"storage": "pbs", "type": "pbs"}],
        "ha_resources": [{"sid": "vm:741"}, {"sid": "vm:742"}, {"sid": "vm:743"}],
        "replication": [{"id": "743-0", "guest": 743, "target": "hv1"}],
        "backup_jobs": [
            {"id": "daily", "type": "vzdump", "storage": "local", "compress": "gzip", "mode": "stop", "all": 1},
            {"id": "pbs", "type": "vzdump", "storage": "pbs", "mode": "snapshot", "all": 1},
            {"id": "nfs", "type": "vzdump", "storage": "nfs", "compress": "zstd", "mode": "snapshot", "all": 1},
            {"id": "old", "type": "vzdump", "enabled": 0, "storage": "local", "compress": "0"}],
        "firewall_options": {"enable": 0},
        "cluster_options": {"keyboard": "de"},
        "tfa": [{"userid": "alice@pve", "entries": [{"type": "totp", "id": "t1"}]},
                {"userid": "root@pam", "entries": [{"type": "recovery", "id": "r1"}]}],
        "users": [{"userid": "root@pam", "enable": 1, "tokens": [{"tokenid": "ci", "privsep": 0},
                                                                 {"tokenid": "mon", "privsep": 1}]},
                  {"userid": "alice@pve", "enable": 1}, {"userid": "bob@pve", "enable": 1},
                  {"userid": "carol@corp-ad", "enable": 1}, {"userid": "dave@pve", "enable": 0}],
    }


class Units(unittest.TestCase):
    def test_parse_conf_applies_pending(self):
        conf = L.parse_conf("cores: 2\nagent: 0\n\n[PENDING]\nagent: 1\ndelete: cores\n\n[snap1]\nagent: 0\n")
        self.assertEqual(conf, {"agent": "1"})

    def test_retention(self):
        self.assertTrue(L.retention_set("keep-daily=7,keep-weekly=4"))
        self.assertTrue(L.retention_set({"keep-last": 3}))
        self.assertFalse(L.retention_set("keep-all=1"))
        self.assertFalse(L.retention_set("keep-last=0"))
        self.assertFalse(L.retention_set(None))

    def test_volumes(self):
        g = L.Guest(1, "lxc", "n", conf=fixture()["configs"]["750"]["config"])
        self.assertEqual([k for k, _, _ in L.volumes(g)], ["mp0", "rootfs"])
        g = L.Guest(2, "qemu", "n", conf=GOOD_VM)
        self.assertEqual([k for k, _, _ in L.volumes(g)], ["efidisk0", "scsi0"])


class EndToEnd(StateCase):
    tool = "pvelint"

    def setUp(self):
        super().setUp()
        self.pve = os.path.join(self.tmp.name, "pve")
        os.makedirs(self.pve)
        with open(os.path.join(self.pve, "corosync.conf"), "w") as f:
            f.write(COROSYNC_2)
        self.extra_args = ("--pve-dir", self.pve)

    def fixture(self):
        return fixture()

    def check(self, *argv):
        rc, out, err = self.run_cli("check", "--json", *argv)
        self.assertIn(rc, (0, 1), err)
        data = json.loads(out)
        return rc, sorted(((f["vmid"], f["rule"]) for f in data["findings"]), key=lambda x: (x[0] is None, x[0] or 0, x[1])), data

    def test_rules_per_guest(self):
        rc, got, data = self.check()
        self.assertEqual(rc, 1)
        by = {}
        for vmid, rule in got:
            by.setdefault(vmid, []).append(rule)
        self.assertNotIn(740, by)
        self.assertNotIn(751, by)
        self.assertNotIn(760, by)  # template
        self.assertEqual(sorted(by[741]), sorted(["scsihw", "bus", "discard", "agent", "nic", "cpu", "numa", "ostype",
                                                  "iso", "ha-local", "no-backup"]))
        self.assertEqual(by[742], ["iothread-pci"])
        self.assertEqual(by[743], ["ha-replica"])
        self.assertEqual(sorted(by[750]), ["no-backup", "privileged"])
        self.assertEqual(sorted(by[None]), sorted(["backup-retention", "backup-local", "backup-compress",
                                                   "backup-mode", "firewall", "tfa-root", "tfa", "token-privsep",
                                                   "migration-net", "two-node"]))
        self.assertEqual(data["summary"]["guests"], 6)

    def test_details(self):
        rc, out, err = self.run_cli("check")
        self.assertEqual(rc, 1, err)
        self.assertIn("scsi0 on lsi: qm set 741 --scsihw virtio-scsi-single", out)
        self.assertIn("sata0 on IDE/SATA", out)
        self.assertIn("sata0 (local-lvm), scsi0 (local-lvm) without discard=on", out)
        self.assertIn("net0 e1000: virtio", out)
        self.assertIn("CPU type kvm64 (default when unset): qm set 741 --cpu x86-64-v2-AES", out)
        self.assertIn("ide2 local:iso/debian.iso: qm set 741 --ide2 none,media=cdrom", out)
        self.assertIn("disks on local-lvm: move to shared storage or add a replication job", out)
        self.assertIn("sata0 not in backups", out)
        self.assertIn("mp0 not in backups: add backup=1 to the mount point", out)
        self.assertIn("storage local keeps all backups", out)
        self.assertIn("compress=gzip: set zstd", out)
        self.assertIn("4 NIC(s) with firewall=1 (740/net0, 742/net0, 743/net0, 750/net0)", out)
        self.assertIn("1 user(s) without a second factor: bob@pve", out)
        self.assertIn("token root@pam!ci has privsep=0", out)
        self.assertIn("2 nodes, no QDevice", out)
        self.assertNotIn("token root@pam!mon", out)
        self.assertNotIn("job old", out)
        self.assertNotIn("job pbs", out)
        self.assertNotIn("job nfs", out)

    def test_cluster_settings_ok(self):
        st = fixture()
        st["firewall_options"] = {"enable": 1}
        st["cluster_options"] = {"migration": {"type": "secure", "network": "10.0.1.0/24"}}
        st["tfa"].append({"userid": "root@pam", "entries": [{"type": "webauthn", "id": "w1"}]})
        st["tfa"].append({"userid": "bob@pve", "entries": [{"type": "totp", "id": "t2"}]})
        self.write(st)
        with open(os.path.join(self.pve, "corosync.conf"), "a") as f:
            f.write("quorum {\n  device {\n    model: net\n  }\n}\n")
        _, got, _ = self.check()
        cluster = {r for v, r in got if v is None}
        self.assertFalse(cluster & {"firewall", "migration-net", "tfa-root", "tfa", "two-node"}, cluster)

    def test_filters_skip_quiet_templates(self):
        _, got, _ = self.check("741", "--skip", "cpu", "--skip", "agent", "-q")
        self.assertEqual(sorted({r for v, r in got if v == 741}), ["bus", "ha-local", "iso", "scsihw"])
        self.assertEqual({v for v, _ in got}, {741, None})
        _, got, _ = self.check("--type", "lxc", "--skip", "privileged")
        self.assertEqual({r for v, r in got if v is not None}, {"no-backup"})
        _, got, _ = self.check("--templates", "760")
        self.assertIn((760, "scsihw"), got)

    def test_unreadable(self):
        st = fixture()
        st["errors"] = {"/access/tfa": "permission check failed", "/cluster/backup": "permission check failed"}
        del st["configs"]["742"]
        self.write(st)
        rc, out, err = self.run_cli("check", "--json")
        f = {(x["vmid"], x["rule"], x["severity"]) for x in json.loads(out)["findings"] if x["rule"] == "fetch"}
        self.assertEqual(f, {(None, "fetch", "INFO"), (None, "fetch", "WARN"), (742, "fetch", "WARN")})
        rules = {x["rule"] for x in json.loads(out)["findings"]}
        self.assertFalse(rules & {"tfa-root", "tfa", "backup-retention"})

    def test_files_source_matches_api(self):
        st = fixture()
        for vmid, c in st["configs"].items():
            vm = next(r for r in st["resources"] if r.get("vmid") == int(vmid))
            d = os.path.join(self.pve, "nodes", vm["node"], "qemu-server" if vm["type"] == "qemu" else "lxc")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, f"{vmid}.conf"), "w") as f:
                f.write("".join(f"{k}: {v}\n" for k, v in c["config"].items()))
        _, api, _ = self.check("--config-source", "api")
        _, files, _ = self.check("--config-source", "files")
        self.assertEqual(api, files)
        self.assertEqual(len([c for c in self.calls("get") if c[1].endswith("/config")]), 6)  # api run only

    def test_single_node_skips_cluster_only_rules(self):
        st = fixture()
        st["resources"] = [r for r in st["resources"] if r.get("node") != "hv2" or r["type"] != "node"]
        self.write(st)
        _, got, _ = self.check()
        self.assertFalse({r for _, r in got} & {"iso", "migration-net", "two-node"})


class Rules(StateCase):
    tool = "pvelint"

    def test_rules_listed(self):
        rc, out, err = self.run_cli("rules", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual([r["rule"] for r in json.loads(out)], list(L.RULES))


if __name__ == "__main__":
    unittest.main()
