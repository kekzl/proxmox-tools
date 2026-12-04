# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann

import json
import time
import unittest

from helpers import StateCase, load_tool

N = load_tool("pvenode")
NOW = int(time.time())
DAY, GiB = 86400, 1024 ** 3
# no repo, subscription or replication finding
CLEAN_REPO = {"apt/repositories": {"standard-repos": [{"handle": "no-subscription", "status": 1}]},
              "subscription": {"status": "notfound"}, "replication": []}


def certs(days_left):
    return [{"filename": "pve-root-ca.pem", "notafter": NOW + 3000 * DAY},
            {"filename": "pve-ssl.pem", "notafter": NOW + days_left * DAY}]


def fixture():
    return {
        "resources": [{"type": "node", "node": n, "status": s}
                      for n, s in (("pve1", "online"), ("pve2", "online"), ("pve3", "offline"))],
        "cluster_status": [{"type": "cluster", "name": "c", "quorate": 1, "nodes": 3},
                           {"type": "node", "name": "pve1", "online": 1}, {"type": "node", "name": "pve2", "online": 1},
                           {"type": "node", "name": "pve3", "online": 0}],
        "storage_cfg": [{"storage": "ceph", "type": "rbd", "pool": "vms"}],
        "ceph_status": {"health": {"status": "HEALTH_WARN", "checks": {
            "OSD_DOWN": {"severity": "HEALTH_WARN", "summary": {"message": "1 osds down"}}}}},
        "node_api": {
            "pve1": {
                "version": {"version": "8.2.4", "release": "8.2"},
                "status": {"current-kernel": {"release": "6.8.12-4-pve"}, "uptime": 40 * DAY,
                           "rootfs": {"used": 10 * GiB, "total": 100 * GiB}},
                "time": {"time": NOW},
                "apt/versions": [{"Package": "pve-manager", "Version": "8.2.4", "CurrentState": "Installed"},
                                 {"Package": "proxmox-kernel-6.8.12-4-pve-signed", "CurrentState": "Installed"},
                                 {"Package": "proxmox-kernel-6.8.12-10-pve-signed", "CurrentState": "Installed"},
                                 {"Package": "proxmox-kernel-6.11.0-1-pve-signed", "CurrentState": "ConfigFiles"}],
                "apt/update": [{"Package": "pve-manager"}, {"Package": "libc6"}],
                "certificates/info": certs(10),
                "disks/list": [{"devpath": "/dev/sda", "model": "SSD1", "health": "PASSED"},
                               {"devpath": "/dev/sdb", "model": "HDD2", "health": "FAILED"},
                               {"devpath": "/dev/sdc", "health": "UNKNOWN"}],
                "disks/zfs": [{"name": "rpool", "health": "ONLINE", "alloc": 90 * GiB, "size": 100 * GiB}],
                "disks/lvmthin": [{"vg": "pve", "lv": "data", "used": 50 * GiB, "lv_size": 100 * GiB,
                                   "metadata_used": 97, "metadata_size": 100}],
                **CLEAN_REPO,
            },
            "pve2": {
                "version": {"version": "8.1.3", "release": "8.1"},
                "status": {"kversion": "Linux 6.5.13-1-pve #1 SMP PREEMPT_DYNAMIC PMX 6.5.13-1", "uptime": 3 * DAY,
                           "rootfs": {"used": 90 * GiB, "total": 100 * GiB}},
                "time": {"time": NOW + 60},
                "apt/versions": [{"Package": "pve-kernel-6.5.13-1-pve", "CurrentState": "Installed"}],
                "apt/update": [],
                "certificates/info": certs(200),
                "disks/list": [],
                "disks/zfs": [{"name": "tank", "health": "DEGRADED", "alloc": 1, "size": 100}],
                "disks/lvmthin": [],
                **CLEAN_REPO,
            },
        },
    }


class ParseTests(unittest.TestCase):
    def test_kernel(self):
        self.assertGreater(N.kernel_key("6.8.12-10-pve"), N.kernel_key("6.8.12-4-pve"))
        self.assertEqual(N.running_kernel({"kversion": "Linux 5.15.102-1-pve #1 SMP"}), "5.15.102-1-pve")
        self.assertEqual(N.running_kernel({"current-kernel": {"release": "6.8.12-4-pve"}}), "6.8.12-4-pve")
        self.assertIsNone(N.running_kernel({}))
        self.assertEqual(N.newest_kernel(fixture()["node_api"]["pve1"]["apt/versions"]), "6.8.12-10-pve")
        self.assertIsNone(N.newest_kernel([{"Package": "proxmox-kernel-6.8"}]))

    def test_ceph_expected(self):
        self.assertTrue(N.ceph_expected([{"type": "rbd", "pool": "x"}]))
        self.assertFalse(N.ceph_expected([{"type": "rbd", "monhost": "10.0.0.1"}, {"type": "dir"}]))


class EndToEnd(StateCase):
    tool = "pvenode"

    def fixture(self):
        return fixture()

    def findings(self, *argv):
        rc, out, err = self.run_cli("check", "--json", *argv)
        self.assertIn(rc, (0, 1), err)
        return rc, sorted((f["severity"], f["node"], f["check"]) for f in json.loads(out)["findings"])

    def test_check(self):
        rc, got = self.findings()
        self.assertEqual(rc, 1)
        self.assertEqual(got, sorted([
            ("WARN", "pve1", "kernel"), ("INFO", "pve1", "updates"), ("WARN", "pve1", "cert"),
            ("ERROR", "pve1", "smart"), ("WARN", "pve1", "zfs"), ("ERROR", "pve1", "thin"),
            ("WARN", "pve2", "rootfs"), ("ERROR", "pve2", "zfs"),
            ("WARN", "pve3", "offline"), ("WARN", "", "version"), ("WARN", "", "time"), ("WARN", "", "ceph"),
        ]))

    def test_details(self):
        rc, out, _ = self.run_cli("check", "--node", "pve1")
        self.assertIn("running 6.8.12-4-pve, newest installed 6.8.12-10-pve: reboot pending", out)
        self.assertIn("thin pool pve/data metadata 97% used", out)
        self.assertIn("/dev/sdb HDD2 SMART health FAILED", out)
        self.assertIn("2 update(s) pending: libc6, pve-manager", out)
        self.assertIn("HEALTH_WARN: 1 osds down", out)
        self.assertNotIn("pve2", out)
        rc, out, _ = self.run_cli("check")
        self.assertIn("pve-manager differs: 8.1.3 (pve2); 8.2.4 (pve1)", out)
        self.assertIn("3 node(s), 2 online: 3 error, 8 warn, 1 info", out)

    def test_skip_thresholds_and_errors(self):
        st = fixture()
        st["errors"] = {"/nodes/pve2/disks/list": "permission check failed"}
        st["cluster_status"][0]["quorate"] = 0
        self.write(st)
        rc, got = self.findings("--node", "pve2", "--skip", "zfs", "--skip", "rootfs")
        self.assertEqual(got, [("ERROR", "", "quorum"), ("WARN", "", "ceph"), ("WARN", "pve2", "fetch")])
        rc, got = self.findings("--node", "pve1", "--max-usage", "0", "--cert-warn", "5d", "--skip", "ceph",
                                "--skip", "smart", "--skip", "kernel", "-q")
        self.assertEqual(got, [("ERROR", "", "quorum"), ("ERROR", "pve1", "thin")])
        self.assertFalse([c for c in self.calls("get") if c[1].endswith("/disks/list") and "pve1" in c[1]])
        rc, _, err = self.run_cli("check", "--node", "nope")
        self.assertEqual(rc, 2)
        self.assertIn("node(s) not found: nope", err)

    def test_list(self):
        rc, out, err = self.run_cli("list")
        self.assertEqual(rc, 0, err)
        rows = {l.split()[0]: l.split() for l in out.splitlines() if l.startswith("pve")}
        self.assertEqual(rows["pve1"][1:5], ["online", "8.2.4", "6.8.12-4-pve", "yes"])
        self.assertEqual(rows["pve2"][4], "no")
        self.assertEqual(rows["pve3"][1], "offline")
        rc, out, _ = self.run_cli("list", "--json")
        data = {r["node"]: r for r in json.loads(out)}
        self.assertEqual(data["pve1"]["updates"], 2)
        self.assertEqual(data["pve1"]["cert_expires"], NOW + 10 * DAY)
        self.assertFalse([c for c in self.calls("get") if "/disks/" in c[1]])


def clean_node(time_offset=0):
    return {"version": {"version": "8.2.4", "release": "8.2"},
            "status": {"current-kernel": {"release": "6.8.12-4-pve"}, "uptime": DAY,
                       "rootfs": {"used": 10 * GiB, "total": 100 * GiB}},
            "time": {"time": NOW + time_offset},
            "apt/versions": [{"Package": "proxmox-kernel-6.8.12-4-pve-signed", "CurrentState": "Installed"}],
            "apt/update": [],
            "certificates/info": certs(3000),
            "disks/list": [{"devpath": "/dev/sda", "model": "SSD1", "health": "PASSED"}],
            "disks/zfs": [{"name": "rpool", "health": "ONLINE", "alloc": 10 * GiB, "size": 100 * GiB}],
            "disks/lvmthin": [{"vg": "pve", "lv": "data", "used": 10, "lv_size": 100,
                               "metadata_used": 10, "metadata_size": 100}],
            **CLEAN_REPO}


def clean_fixture():
    return {"resources": [{"type": "node", "node": n, "status": "online"} for n in ("hv1", "hv2")],
            "cluster_status": [{"type": "cluster", "name": "c", "quorate": 1, "nodes": 2},
                               {"type": "node", "name": "hv1", "online": 1},
                               {"type": "node", "name": "hv2", "online": 1}],
            "storage_cfg": [{"storage": "local", "type": "dir"}],
            "node_api": {"hv1": clean_node(), "hv2": clean_node()}}


class Checks(StateCase):
    """One test per README check row: finding (severity, node, check) and its threshold flag."""

    tool = "pvenode"

    def fixture(self):
        return clean_fixture()

    def edit(self, fn):
        st = clean_fixture()
        fn(st)
        self.write(st)

    def hv1(self, **kv):
        self.edit(lambda st: st["node_api"]["hv1"].update(kv))

    def findings(self, *argv):
        rc, out, err = self.run_cli("check", "--json", *argv)
        self.assertIn(rc, (0, 1), err)
        data = json.loads(out)["findings"]
        self.assertEqual(rc, 1 if any(f["severity"] != "INFO" for f in data) else 0)
        return sorted((f["severity"], f["node"], f["check"]) for f in data), " | ".join(f["detail"] for f in data)

    def test_clean(self):
        self.assertEqual(self.findings()[0], [])

    def test_offline(self):
        self.edit(lambda st: (st["resources"][1].update(status="offline"), st["cluster_status"][2].update(online=0)))
        self.assertEqual(self.findings()[0], [("WARN", "hv2", "offline")])
        self.assertFalse([c for c in self.calls("get") if c[1].startswith("/nodes/hv2/")])
        self.edit(lambda st: st["cluster_status"][2].update(online=0))  # cluster status wins over resources
        self.assertEqual(self.findings()[0], [("WARN", "hv2", "offline")])

    def test_fetch(self):
        self.edit(lambda st: st.update(errors={"/nodes/hv1/apt/update": "permission check failed",
                                               "/cluster/status": "timeout"}))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "", "fetch"), ("WARN", "hv1", "fetch")])
        self.assertIn("apt/update: pvesh get /nodes/hv1/apt/update: permission check failed", detail)
        self.assertIn("/cluster/status: ", detail)

    def test_version(self):
        self.edit(lambda st: st["node_api"]["hv2"]["version"].update(version="8.1.3"))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "", "version")])
        self.assertIn("pve-manager differs: 8.1.3 (hv2); 8.2.4 (hv1)", detail)
        self.assertEqual(self.findings("--node", "hv1")[0], [])

    def test_kernel(self):
        pkgs = [{"Package": "proxmox-kernel-6.8.12-4-pve-signed", "CurrentState": "Installed"},
                {"Package": "pve-kernel-6.8.12-9-pve", "CurrentState": "Installed"},
                {"Package": "proxmox-kernel-6.11.0-1-pve-signed", "CurrentState": "ConfigFiles"}]
        self.hv1(**{"apt/versions": pkgs})
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "hv1", "kernel")])
        self.assertIn("running 6.8.12-4-pve, newest installed 6.8.12-9-pve: reboot pending", detail)
        self.hv1(**{"apt/versions": pkgs[:1] + [{"Package": "proxmox-kernel-6.5.13-1-pve-signed"}]})
        self.assertEqual(self.findings()[0], [])

    def test_updates(self):
        self.hv1(**{"apt/update": [{"Package": p} for p in ("zlib1g", "libc6", "pve-manager", "qemu-server", "a")]})
        got, detail = self.findings()
        self.assertEqual(got, [("INFO", "hv1", "updates")])
        self.assertIn("5 update(s) pending: a, libc6, pve-manager, qemu-server, ...", detail)
        self.assertEqual(self.findings("-q")[0], [])

    def test_cert_expired(self):
        self.hv1(**{"certificates/info": certs(-1)})
        got, detail = self.findings("--cert-warn", "0")
        self.assertEqual(got, [("ERROR", "hv1", "cert")])
        self.assertIn("pve-ssl.pem expired ", detail)

    def test_cert_expiring(self):
        self.hv1(**{"certificates/info": certs(10)})
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "hv1", "cert")])
        self.assertIn("pve-ssl.pem expires ", detail)
        self.assertEqual(self.findings("--cert-warn", "9d")[0], [])
        self.assertEqual(self.findings("--cert-warn", "0")[0], [])
        self.assertEqual(self.findings("--cert-warn", "11d")[0], [("WARN", "hv1", "cert")])

    def test_usage_warn(self):
        self.edit(lambda st: (st["node_api"]["hv1"]["status"]["rootfs"].update(used=90 * GiB),
                              st["node_api"]["hv1"]["disks/zfs"][0].update(alloc=90 * GiB),
                              st["node_api"]["hv1"]["disks/lvmthin"][0].update(used=90, metadata_used=86),
                              st["node_api"]["hv2"]["status"]["rootfs"].update(used=85 * GiB)))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "hv1", "rootfs"), ("WARN", "hv1", "thin"), ("WARN", "hv1", "thin"),
                               ("WARN", "hv1", "zfs")])
        self.assertIn("root filesystem 90% used (90.0 GiB / 100.0 GiB)", detail)
        self.assertIn("pool rpool 90% used", detail)
        self.assertIn("thin pool pve/data data 90% used", detail)
        self.assertIn("thin pool pve/data metadata 86% used", detail)
        self.assertNotIn("85%", detail)  # strictly above --max-usage
        self.assertEqual(self.findings("--max-usage", "86")[0],
                         [("WARN", "hv1", "rootfs"), ("WARN", "hv1", "thin"), ("WARN", "hv1", "zfs")])
        self.assertEqual(self.findings("--max-usage", "90")[0], [])
        self.assertEqual(self.findings("--max-usage", "0")[0], [])
        self.assertEqual(len(self.findings("--max-usage", "84")[0]), 5)

    def test_usage_error_at_95(self):
        self.edit(lambda st: (st["node_api"]["hv1"]["status"]["rootfs"].update(used=95 * GiB),
                              st["node_api"]["hv1"]["disks/zfs"][0].update(alloc=99 * GiB),
                              st["node_api"]["hv1"]["disks/lvmthin"][0].update(used=96, metadata_used=95),
                              st["node_api"]["hv2"]["status"]["rootfs"].update(used=94 * GiB)))
        expected = [("ERROR", "hv1", "rootfs"), ("ERROR", "hv1", "thin"), ("ERROR", "hv1", "thin"),
                    ("ERROR", "hv1", "zfs")]
        self.assertEqual(self.findings("--max-usage", "0")[0], expected)
        self.assertEqual(self.findings("--max-usage", "99")[0], expected)
        self.assertEqual(self.findings()[0], expected + [("WARN", "hv2", "rootfs")])

    def test_zfs_health(self):
        self.edit(lambda st: (st["node_api"]["hv1"]["disks/zfs"][0].update(health="DEGRADED"),
                              st["node_api"]["hv2"]["disks/zfs"].append({"name": "tank", "health": "FAULTED"})))
        got, detail = self.findings("--max-usage", "0")
        self.assertEqual(got, [("ERROR", "hv1", "zfs"), ("ERROR", "hv2", "zfs")])
        self.assertIn("pool rpool DEGRADED: zpool status -x", detail)
        self.assertIn("pool tank FAULTED", detail)

    def test_smart(self):
        disks = [{"devpath": f"/dev/sd{c}", "health": h} for c, h in zip("abcdef", ("PASSED", "OK", "UNKNOWN", "N/A",
                                                                                     "", "passed"))]
        self.hv1(**{"disks/list": disks})
        self.assertEqual(self.findings()[0], [])
        self.hv1(**{"disks/list": disks + [{"devpath": "/dev/nvme0n1", "model": "NVME1", "health": "FAILED!"}]})
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", "hv1", "smart")])
        self.assertIn("/dev/nvme0n1 NVME1 SMART health FAILED!", detail)

    def test_time_skew(self):
        self.edit(lambda st: st["node_api"]["hv2"]["time"].update(time=NOW + 30))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", "", "time")])
        self.assertRegex(detail, r"\(> 5s\): hv1 \+0s, hv2 \+(29|30)s")
        self.assertEqual(self.findings("--max-skew", "20")[0], [("WARN", "", "time")])
        self.assertEqual(self.findings("--max-skew", "40")[0], [])
        self.assertEqual(self.findings("--max-skew", "0")[0], [])
        self.assertEqual(self.findings("--node", "hv1")[0], [])  # one node, no spread

    def test_ceph(self):
        health = {"status": "HEALTH_ERR", "checks": {
            "PG_DAMAGED": {"severity": "HEALTH_ERR", "summary": {"message": "1 pg inconsistent"}},
            "OSD_DOWN": {"severity": "HEALTH_WARN", "summary": {"message": "2 osds down"}}}}
        self.edit(lambda st: st.update(storage_cfg=[{"storage": "vms", "type": "rbd", "pool": "vms"}],
                                       ceph_status={"health": health}))
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", "", "ceph")])
        self.assertEqual(detail, "HEALTH_ERR: 2 osds down; 1 pg inconsistent")
        health["status"] = "HEALTH_WARN"
        self.edit(lambda st: st.update(storage_cfg=[{"storage": "fs", "type": "cephfs"}],
                                       ceph_status={"health": health}))
        self.assertEqual(self.findings()[0], [("WARN", "", "ceph")])
        health["status"] = "HEALTH_OK"
        self.edit(lambda st: st.update(storage_cfg=[{"storage": "fs", "type": "cephfs"}],
                                       ceph_status={"health": health}))
        self.assertEqual(self.findings()[0], [])

    def test_ceph_external_not_queried(self):
        self.edit(lambda st: st.update(storage_cfg=[{"storage": "vms", "type": "rbd", "monhost": "10.0.0.7"}],
                                       ceph_status={"health": {"status": "HEALTH_ERR"}}))
        self.assertEqual(self.findings()[0], [])
        self.assertFalse([c for c in self.calls("get") if c[1] == "/cluster/ceph/status"])

    def test_quorum(self):
        self.edit(lambda st: st["cluster_status"][0].update(quorate=0))
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", "", "quorum")])
        self.assertIn("cluster 'c' not quorate", detail)
        self.assertEqual(self.findings("--skip", "quorum")[0], [])

    def test_node_and_skip_filters(self):
        self.edit(lambda st: [st["node_api"][n].update({"certificates/info": certs(1),
                                                        "apt/update": [{"Package": "x"}]}) for n in ("hv1", "hv2")])
        self.assertEqual(self.findings()[0], [("INFO", "hv1", "updates"), ("INFO", "hv2", "updates"),
                                              ("WARN", "hv1", "cert"), ("WARN", "hv2", "cert")])
        self.write(dict(self.read(), calls=[]))
        got, _ = self.findings("--node", "hv2", "--skip", "cert")
        self.assertEqual(got, [("INFO", "hv2", "updates")])
        calls = [c[1] for c in self.calls("get")]
        self.assertFalse([p for p in calls if p.startswith("/nodes/hv1/")])
        self.assertFalse([p for p in calls if p.endswith("/certificates/info")])
        got, _ = self.findings("--node", "hv1", "--node", "hv2", "--skip", "updates")
        self.assertEqual(got, [("WARN", "hv1", "cert"), ("WARN", "hv2", "cert")])


if __name__ == "__main__":
    unittest.main()
