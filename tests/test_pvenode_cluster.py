# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann
"""pvenode checks packages, repo, replication, corosync."""

import json
import time
import unittest

from helpers import StateCase, load_tool

N = load_tool("pvenode")
NOW = int(time.time())


def repos(*handles, errors=(), infos=()):
    return {"standard-repos": [{"handle": h, "status": s} for h, s in handles],
            "errors": list(errors), "infos": list(infos)}


def versions(**pkgs):
    return [{"Package": p.replace("_", "-"), "OldVersion": v, "Version": v, "CurrentState": "Installed"}
            for p, v in pkgs.items()]


def node_api(**over):
    api = {"version": {"version": "9.1.2"}, "status": {}, "time": {"time": NOW}, "apt/update": [],
           "certificates/info": [], "disks/list": [], "disks/zfs": [], "disks/lvmthin": [],
           "apt/versions": versions(qemu_server="9.1.1", corosync="3.1.9-pve2"),
           "apt/repositories": repos(("no-subscription", 1)), "subscription": {"status": "notfound"},
           "replication": []}
    api.update(over)
    return api


def fixture():
    return {
        "resources": [{"type": "node", "node": n, "status": "online"} for n in ("hv1", "hv2", "hv3")],
        "cluster_status": [{"type": "cluster", "name": "c", "quorate": 1, "nodes": 3}]
                          + [{"type": "node", "name": n, "online": 1} for n in ("hv1", "hv2", "hv3")],
        "corosync_nodes": [{"name": n, "nodeid": i, "ring0_addr": f"10.0.0.{i}"} for i, n in
                           enumerate(("hv1", "hv2", "hv3"), 1)],
        "ha_resources": [{"sid": "vm:741"}],
        "node_api": {
            "hv1": node_api(**{
                "apt/repositories": repos(("enterprise", 1), ("ceph-squid-enterprise", 1), ("no-subscription", 0)),
                "replication": [
                    {"id": "741-0", "guest": 741, "target": "hv2", "fail_count": 3, "last_sync": NOW - 7200,
                     "error": "command 'zfs recv' failed:\nexit code 1"},
                    {"id": "742-0", "guest": 742, "target": "hv3", "fail_count": 0, "last_sync": NOW - 60},
                    {"id": "743-0", "guest": 743, "target": "hv3", "fail_count": 9, "disable": 1}]}),
            "hv2": node_api(**{"apt/versions": versions(qemu_server="9.1.3", corosync="3.1.9-pve2")}),
            "hv3": node_api(**{"apt/repositories": repos(
                ("enterprise", 0), ("no-subscription", 0),
                infos=[{"path": "/etc/apt/sources.list", "index": 0, "kind": "warning",
                        "message": "old suite 'bookworm' configured!"},
                       {"path": "/etc/apt/sources.list", "index": 1, "kind": "origin", "message": "Debian"}])}),
        },
    }


class Units(unittest.TestCase):
    def test_corosync(self):
        one = [{"name": "a", "ring0_addr": "x"}, {"name": "b", "ring0_addr": "y"}]
        self.assertEqual([(f.severity, f.node) for f in N.corosync_findings(one, [])], [("INFO", "")])
        self.assertEqual([(f.severity, f.node) for f in N.corosync_findings(one, [{"sid": "vm:1"}])], [("WARN", "")])
        mixed = [{"name": "a", "ring0_addr": "x", "ring1_addr": "x2"}, {"name": "b", "ring0_addr": "y"}]
        got = N.corosync_findings(mixed, [])
        self.assertEqual([(f.severity, f.node, f.detail) for f in got],
                         [("WARN", "b", "1 corosync link(s), other nodes have 2")])
        two = [{"name": n, "ring0_addr": "x", "ring1_addr": "y"} for n in "ab"]
        self.assertEqual(N.corosync_findings(two, []), [])
        self.assertEqual(N.corosync_findings(one[:1], []), [])

    def test_repo(self):
        self.assertEqual(N.repo_findings(repos(("enterprise", 1)), {"status": "active"}), [])
        self.assertEqual(N.repo_findings(repos(("no-subscription", 1)), {"status": "notfound"}), [])
        got = N.repo_findings(repos(("enterprise", 1)), {"status": "notfound"})
        self.assertEqual(got, [("WARN", "enterprise enabled, subscription notfound: apt update fails with 401, "
                                        "no updates")])
        # subscription unreadable: no guess
        self.assertEqual(N.repo_findings(repos(("enterprise", 1)), None), [])
        self.assertEqual([s for s, _ in N.repo_findings(repos(("enterprise", 0)), {})], ["INFO"])
        self.assertEqual(N.repo_findings({}, {}), [])
        got = N.repo_findings(repos(("test", 1), errors=[{"path": "/etc/apt/x.list", "error": "parse error"}]), {})
        self.assertEqual(got, [("WARN", "/etc/apt/x.list: parse error")])

    def test_installed_version(self):
        self.assertEqual(N.installed_version({"OldVersion": "1", "Version": "2"}), "1")
        self.assertEqual(N.installed_version({"Version": "2"}), "2")
        self.assertIsNone(N.installed_version({"Version": "2", "CurrentState": "ConfigFiles"}))


class EndToEnd(StateCase):
    tool = "pvenode"

    def fixture(self):
        return fixture()

    def check(self, *argv):
        rc, out, err = self.run_cli("check", "--json", *argv)
        self.assertIn(rc, (0, 1), err)
        return sorted((f["severity"], f["node"], f["check"], f["detail"]) for f in json.loads(out)["findings"])

    def test_findings(self):
        got = self.check()
        self.assertEqual([g[:3] for g in got], sorted([
            ("ERROR", "hv1", "replication"), ("WARN", "hv1", "repo"), ("WARN", "", "packages"),
            ("WARN", "", "corosync"), ("INFO", "hv3", "repo"), ("WARN", "hv3", "repo")]))
        details = {g[3] for g in got}
        self.assertIn("job 741-0 741 -> hv2: 3 failure(s), last sync " + N.fmt_time(NOW - 7200)
                      + ": command 'zfs recv' failed: exit code 1", details)
        self.assertIn("ceph-squid-enterprise, enterprise enabled, subscription notfound: apt update fails with 401, "
                      "no updates", details)
        self.assertIn("qemu-server differs: 9.1.1 (hv1, hv3); 9.1.3 (hv2)", details)
        self.assertIn("/etc/apt/sources.list:0: old suite 'bookworm' configured!", details)
        self.assertIn("every node has a single corosync link: one switch or NIC failure costs quorum, "
                      "1 HA resource(s): their nodes fence (reboot)", details)

    def test_skip_and_unreadable(self):
        got = self.check("--skip", "replication", "--skip", "repo", "--skip", "packages", "--skip", "corosync")
        self.assertEqual(got, [])
        self.assertFalse([c for c in self.calls("get") if c[1].endswith(("/replication", "/apt/repositories",
                                                                         "/subscription", "/config/nodes"))])
        st = fixture()
        st["errors"] = {"/nodes/hv1/subscription": "permission check failed", "/cluster/config/nodes": "no cluster"}
        self.write(st)
        got = [g[:3] for g in self.check("--node", "hv1", "--skip", "replication")]
        self.assertEqual(got, [("WARN", "", "fetch"), ("WARN", "hv1", "fetch")])

    def test_standalone_node_skips_corosync(self):
        st = fixture()
        st["cluster_status"] = [e for e in st["cluster_status"] if e["type"] != "cluster"]
        self.write(st)
        self.assertNotIn("corosync", [g[2] for g in self.check()])
        self.assertFalse([c for c in self.calls("get") if c[1] == "/cluster/config/nodes"])


if __name__ == "__main__":
    unittest.main()
