# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann

import json
import time
import unittest

from helpers import StateCase, load_tool

B = load_tool("pvebackup")
NOW = int(time.time())
H, DAY, GiB = 3600, 86400, 1024 ** 3


def bk(storage, vmid, age, verify=None, size_gib=2):
    e = {"volid": f"{storage}:backup/vm/{vmid}/{NOW - age}", "vmid": vmid, "ctime": NOW - age,
         "size": size_gib * GiB, "content": "backup", "format": "pbs-vm"}
    if verify:
        e["verification"] = {"state": verify, "upid": "UPID:x"}
    return e


def fixture():
    res = [{"type": "node", "node": "pve1", "status": "online"}, {"type": "node", "node": "pve2", "status": "online"},
           {"type": "node", "node": "pve3", "status": "offline"}]
    for node in ("pve1", "pve2"):
        res.append({"type": "storage", "node": node, "storage": "pbs", "shared": 1, "status": "available",
                    "content": "backup", "disk": 90 * GiB, "maxdisk": 100 * GiB})
        res.append({"type": "storage", "node": node, "storage": "local", "shared": 0, "status": "available",
                    "content": "iso,backup", "disk": GiB, "maxdisk": 100 * GiB})
    res += [{"type": "qemu", "vmid": v, "node": "pve1", "name": f"g{v}"} for v in (100, 101, 102, 103, 104)]
    res.append({"type": "qemu", "vmid": 200, "node": "pve1", "name": "tpl", "template": 1})
    return {
        "resources": res,
        "content": {
            "*/pbs": [bk("pbs", 100, 2 * H, "ok"), bk("pbs", 101, 3 * DAY), bk("pbs", 104, DAY, "failed"),
                      bk("pbs", 104, 2 * DAY, "ok"), bk("pbs", 900, 30 * DAY)],
            "pve1/local": [bk("local", 100, 10 * DAY), {"volid": "local:iso/x.iso", "content": "iso"}],
            "pve2/local": [],
        },
        "not_backed_up": [{"vmid": 102, "name": "g102", "type": "qemu"}],
        "backup_jobs": [{"id": "backup-1", "enabled": 1}, {"id": "backup-2", "enabled": 0, "schedule": "sun 01:00"}],
        "node_tasks": {
            "pve1": [{"type": "vzdump", "status": "job errors", "starttime": NOW - DAY, "endtime": NOW - DAY + 60,
                      "id": ""},
                     {"type": "vzdump", "status": "OK", "starttime": NOW - H, "endtime": NOW - H + 60},
                     {"type": "vzdump", "status": "unable to open", "starttime": NOW - 20 * DAY,
                      "endtime": NOW - 20 * DAY, "id": "101"}],
            "pve2": [],
        },
    }


class EndToEnd(StateCase):
    tool = "pvebackup"

    def fixture(self):
        return fixture()

    def test_check(self):
        rc, out, err = self.run_cli("check", "--json")
        self.assertEqual(rc, 1, err)
        data = json.loads(out)
        got = sorted((f["severity"], f["vmid"] or 0, f["check"]) for f in data["findings"])
        self.assertEqual(got, sorted([
            ("WARN", 101, "age"), ("WARN", 102, "nojob"), ("ERROR", 103, "none"), ("ERROR", 104, "verify"),
            ("WARN", 0, "usage"), ("INFO", 0, "jobs"), ("WARN", 0, "failed"),
            ("INFO", 900, "deleted-guest"),
        ]))
        self.assertEqual(data["summary"]["guests"], 5)
        self.assertEqual(data["summary"]["backups"], 5)
        self.assertEqual(data["summary"]["storages"], 3)

    def test_check_filters_and_thresholds(self):
        rc, out, _ = self.run_cli("check", "100", "--max-usage", "95", "--failed-since", "0")
        self.assertEqual(rc, 0, out)
        self.assertIn("1 guest(s), 2 backup(s) on 3 storage(s): 0 error, 0 warn, 1 info", out)
        rc, out, _ = self.run_cli("check", "101", "--max-age", "4d", "--failed-since", "30d", "-q", "--json")
        self.assertEqual(rc, 1)
        got = sorted((f["vmid"] or 0, f["check"]) for f in json.loads(out)["findings"])
        self.assertEqual(got, [(0, "failed"), (0, "usage")])  # 101 failed 20d ago, newer backup 3d ago
        rc, out, _ = self.run_cli("check", "101", "--max-age", "4d", "--failed-since", "30d", "--json")
        got = {(f["vmid"], f["check"], f["severity"]) for f in json.loads(out)["findings"]}
        self.assertIn((101, "failed", "INFO"), got)

    def test_failed_tasks_follow_guest_filters(self):
        st = fixture()
        st["node_tasks"]["pve1"].append({"type": "vzdump", "status": "ERROR: timeout", "starttime": NOW - H,
                                         "endtime": NOW - H + 60, "id": "103"})
        self.write(st)
        rc, out, _ = self.run_cli("check", "--json")
        got = {(f["vmid"], f["check"], f["severity"]) for f in json.loads(out)["findings"]}
        self.assertIn((103, "failed", "WARN"), got)
        for argv in (["--name", "^g100$"], ["--type", "lxc"], ["--node", "pve2"]):
            rc, out, _ = self.run_cli("check", "--json", *argv)
            got = {(f["vmid"], f["check"]) for f in json.loads(out)["findings"]}
            self.assertNotIn((103, "failed"), got, argv)

    def test_unavailable_storage_reported(self):
        st = fixture()
        for r in st["resources"]:
            if r.get("storage") == "local" and r["node"] == "pve1":
                r["status"] = "unknown"
            if r.get("storage") == "pbs":
                r["status"] = "unknown"
        self.write(st)
        rc, out, _ = self.run_cli("check", "--json")
        details = [f["detail"] for f in json.loads(out)["findings"] if f["check"] == "scan"]
        self.assertEqual(len(details), 2, details)
        self.assertTrue(any("local on pve1 status 'unknown'" in d for d in details), details)
        self.assertTrue(any("shared storage pbs not available on any node" in d for d in details), details)

    def test_coverage_unknown(self):
        st = fixture()
        st["errors"] = {"/cluster/backup-info/not-backed-up": "permission denied"}
        self.write(st)
        rc, out, _ = self.run_cli("check", "102,103", "--json")
        got = {(f["vmid"], f["check"], f["severity"]) for f in json.loads(out)["findings"]}
        self.assertIn((102, "none", "WARN"), got)
        self.assertIn((None, "jobs", "INFO"), got)

    def test_list(self):
        rc, out, err = self.run_cli("list")
        self.assertEqual(rc, 0, err)
        lines = {l.split()[0]: l.split() for l in out.splitlines() if l[:1].isdigit()}
        self.assertEqual(lines["100"][3], "yes")
        self.assertEqual(lines["100"][7], "2", lines["100"])
        self.assertEqual(lines["102"][3], "no")
        self.assertNotIn("200", lines)
        rc, out, _ = self.run_cli("list", "--templates", "--json")
        self.assertIn(200, [g["vmid"] for g in json.loads(out)])


def clean_fixture():
    res = [{"type": "node", "node": "hv1", "status": "online"},
           {"type": "storage", "node": "hv1", "storage": "pbs", "shared": 1, "status": "available",
            "content": "backup", "disk": 10 * GiB, "maxdisk": 100 * GiB},
           {"type": "qemu", "vmid": 100, "node": "hv1", "name": "web"},
           {"type": "lxc", "vmid": 101, "node": "hv1", "name": "dns"},
           {"type": "qemu", "vmid": 200, "node": "hv1", "name": "tpl", "template": 1}]
    return {"resources": res,
            "content": {"*/pbs": [bk("pbs", 100, 2 * DAY), bk("pbs", 100, H), bk("pbs", 101, H)]},
            "not_backed_up": [], "backup_jobs": [{"id": "backup-1", "enabled": 1}], "node_tasks": {"hv1": []}}


class Checks(StateCase):
    """One test per README check row: finding (severity, vmid, check) and its threshold flag."""

    tool = "pvebackup"

    def fixture(self):
        return clean_fixture()

    def edit(self, fn):
        st = clean_fixture()
        fn(st)
        self.write(st)

    def backups(self, *entries):
        self.edit(lambda st: st["content"].update({"*/pbs": list(entries)}))

    def task(self, age, end_age=None, vmid="100", status="ERROR: backup write failed"):
        end = NOW - (age if end_age is None else end_age) + 60
        return {"type": "vzdump", "status": status, "starttime": NOW - age, "endtime": end, "id": vmid}

    def findings(self, *argv):
        rc, out, err = self.run_cli("check", "--json", *argv)
        self.assertIn(rc, (0, 1), err)
        data = json.loads(out)["findings"]
        self.assertEqual(rc, 1 if any(f["severity"] != "INFO" for f in data) else 0)
        return sorted((f["severity"], f["vmid"] or 0, f["check"]) for f in data), " | ".join(f["detail"] for f in data)

    def test_clean(self):
        self.assertEqual(self.findings()[0], [])

    def test_none(self):
        self.backups(bk("pbs", 100, H))
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", 101, "none")])
        self.assertIn("in a backup job but no backup on any scanned storage", detail)

    def test_verify_latest_failed(self):
        self.backups(bk("pbs", 100, 2 * DAY, "ok"), bk("pbs", 100, H, "failed"), bk("pbs", 101, H))
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", 100, "verify")])
        self.assertIn(f"latest backup failed verification: pbs:backup/vm/100/{NOW - H}", detail)

    def test_verify_older_failed(self):
        self.backups(bk("pbs", 100, 3 * DAY, "failed"), bk("pbs", 100, 2 * DAY, "failed"), bk("pbs", 100, H, "ok"),
                     bk("pbs", 101, H))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", 100, "verify")])
        self.assertEqual(detail, "2 older backup(s) failed verification")

    def test_nojob(self):
        self.edit(lambda st: st.update(not_backed_up=[{"vmid": 101, "type": "lxc"}]))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", 101, "nojob")])
        self.assertIn("not in any backup job, last backup 1h old", detail)
        self.edit(lambda st: (st.update(not_backed_up=[{"vmid": 101}]), st["content"]["*/pbs"].pop()))
        self.assertEqual(self.findings()[0], [("WARN", 101, "nojob")])  # no backup, no job: no 'none' ERROR

    def test_age(self):
        self.backups(bk("pbs", 100, 30 * H), bk("pbs", 101, 25 * H))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", 100, "age")])
        self.assertIn("last backup 30h old (> 26h)", detail)
        self.assertEqual(self.findings("--max-age", "31h")[0], [])
        self.assertEqual(self.findings("--max-age", "0")[0], [])
        self.assertEqual(self.findings("--max-age", "24h")[0], [("WARN", 100, "age"), ("WARN", 101, "age")])

    def test_count(self):
        self.assertEqual(self.findings("--min-count", "1")[0], [])
        got, detail = self.findings("--min-count", "2")
        self.assertEqual(got, [("WARN", 101, "count")])
        self.assertEqual(detail, "1 backup(s) (< 2)")
        self.assertEqual(self.findings("--min-count", "3")[0], [("WARN", 100, "count"), ("WARN", 101, "count")])

    def test_failed(self):
        self.edit(lambda st: st["node_tasks"]["hv1"].append(self.task(30 * 60)))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", 100, "failed")])
        self.assertIn("vzdump on hv1 at ", detail)
        self.assertIn(": ERROR: backup write failed", detail)
        self.assertNotIn("newer backup exists", detail)
        self.assertEqual(self.findings("--failed-since", "20m")[0], [])
        self.assertEqual(self.findings("--failed-since", "0")[0], [])

    def test_failed_with_newer_backup(self):
        self.edit(lambda st: st["node_tasks"]["hv1"].append(self.task(3 * DAY)))
        got, detail = self.findings()
        self.assertEqual(got, [("INFO", 100, "failed")])
        self.assertIn("newer backup exists", detail)
        self.assertEqual(self.findings("--failed-since", "2d")[0], [])
        self.assertEqual(self.findings("-q")[0], [])

    def test_failed_ignores_ok_and_warnings(self):
        self.edit(lambda st: st["node_tasks"]["hv1"].extend([
            self.task(30 * 60, status="OK"), self.task(30 * 60, status="WARNINGS: 1"),
            dict(self.task(30 * 60), endtime=None)]))
        self.assertEqual(self.findings()[0], [])

    def test_usage(self):
        self.edit(lambda st: st["resources"][1].update(disk=90 * GiB))
        got, detail = self.findings()
        self.assertEqual(got, [("WARN", 0, "usage")])
        self.assertEqual(detail, "storage pbs 90% full (90.0 GiB / 100.0 GiB)")
        self.assertEqual(self.findings("--max-usage", "90")[0], [])
        self.assertEqual(self.findings("--max-usage", "0")[0], [])
        self.assertEqual(self.findings("--max-usage", "89")[0], [("WARN", 0, "usage")])

    def test_scan_not_listable(self):
        self.edit(lambda st: st["content"].clear())
        got, detail = self.findings()
        self.assertEqual(got, [("ERROR", 100, "none"), ("ERROR", 101, "none"), ("WARN", 0, "scan")])
        self.assertIn("cannot list pbs on hv1: ", detail)

    def test_scan_unavailable(self):
        self.edit(lambda st: st["resources"][1].update(status="unknown"))
        got, detail = self.findings("-q")
        self.assertEqual(got, [("ERROR", 100, "none"), ("ERROR", 101, "none")])
        got, detail = self.findings()
        self.assertIn(("INFO", 0, "scan"), got)
        self.assertIn("shared storage pbs not available on any node, its backups are not counted", detail)
        self.assertFalse([c for c in self.calls("get") if "/storage/pbs/content" in c[1]])

    def test_jobs_disabled(self):
        self.edit(lambda st: st["backup_jobs"].append({"id": "backup-2", "enabled": 0, "schedule": "sun 01:00"}))
        got, detail = self.findings()
        self.assertEqual(got, [("INFO", 0, "jobs")])
        self.assertEqual(detail, "backup job backup-2 disabled (sun 01:00)")

    def test_deleted_guest(self):
        self.edit(lambda st: st["content"]["*/pbs"].extend([bk("pbs", 900, 30 * DAY, size_gib=3),
                                                            bk("pbs", 900, 20 * DAY, size_gib=1)]))
        got, detail = self.findings()
        self.assertEqual(got, [("INFO", 900, "deleted-guest")])
        self.assertIn("2 backup(s), 4.0 GiB, guest no longer exists", detail)
        for argv in (["100"], ["all"], ["--node", "hv1"], ["--type", "qemu"], ["--name", "."]):
            got, _ = self.findings(*argv)
            self.assertEqual(got, [] if argv != ["all"] else [("INFO", 900, "deleted-guest")], argv)

    def test_templates(self):
        got, _ = self.findings("--templates")
        self.assertEqual(got, [("ERROR", 200, "none")])
        self.edit(lambda st: st["content"]["*/pbs"].append(bk("pbs", 200, 40 * DAY)))
        self.assertEqual(self.findings()[0], [])
        self.assertEqual(self.findings("--templates")[0], [("WARN", 200, "age")])
        self.assertEqual(self.findings("200")[0], [])


if __name__ == "__main__":
    unittest.main()
