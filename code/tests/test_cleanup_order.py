"""Offline dependency-order tests; every Azure command/REST request is a stub."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import itertools
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {"AZURE_SUBSCRIPTION_ID": "00000000-0000-0000-0000-000000000000"}):
    spec = importlib.util.spec_from_file_location("cleanup_under_test", Path(__file__).resolve().parents[1] / "run_lab.py")
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)


class CleanupOrderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="nx-cleanup-order-")
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.state = {"run_id": "offline-owned-run", "resource_group": "offline-owned-group",
            "account": "offlineaccount", "task": "offlinetask", "providers": {},
            "resource_group_created": True, "cleanup_verified": False}
        self.events = []
        self.commands = []
        self.role_assignments = []
        self.deleted = []
        self.polls = {}
        self.mode = "success"
        self.task_seen = False
        self.task_delete_requested = False
        self.task_reads_after_delete = 0
        self.times = itertools.count()
        for target, name, value in [(lab, "OUT", self.output), (lab, "LEDGER", self.output / "resource-ledger.json")]:
            p = patch.object(target, name, value);p.start();self.addCleanup(p.stop)
        for p in [patch.object(lab, "az", side_effect=self.azure),
                  patch.object(lab, "rest", side_effect=self.rest),
                  patch.object(lab.time, "sleep", return_value=None),
                  patch.object(lab.time, "monotonic", side_effect=lambda: next(self.times))]:
            p.start();self.addCleanup(p.stop)

    def assignment_id(self, name):
        return lab.assignmenturl(self.state, name).split("?")[0].removeprefix(lab.ARM)

    def owned_task(self):
        return {"tags": {"RunId": self.state["run_id"]}}

    def rest(self, method, url, body=None, label=None, okay=False):
        for name in ("nexmock", "nexreal"):
            if url == lab.assignmenturl(self.state, name):
                self.assertEqual(method, "get")
                if self.mode != "success" and self.mode != "assignment-reference-stuck" and self.mode != "foreign-assignment":
                    return None
                task_id = lab.taskurl(self.state).split("?")[0].removeprefix(lab.ARM)
                if self.mode == "foreign-assignment":task_id += "-somebody-else"
                return {"properties": {"taskId": task_id}}
        if "/storageTaskAssignments?" in url:
            self.assertEqual(method, "get")
            if self.mode in ("assignment-reference-stuck", "global-reference-stuck"):
                return {"value": [{"id": self.assignment_id("nexreal" if self.task_seen else "nexmock")}]}
            if self.task_seen:
                self.events.append("task-references-empty")
                return {"value": []}
            latest = self.deleted[-1]
            self.polls[latest] = self.polls.get(latest, 0) + 1
            if self.polls[latest] == 1:
                return {"value": [{"id": self.assignment_id(latest)}]}
            self.events.append("reference-absent:" + latest)
            remaining = [name for name in ("nexmock", "nexreal") if name not in self.deleted]
            return {"value": [{"id": self.assignment_id(name)} for name in remaining]}
        self.assertEqual(url, lab.taskurl(self.state), "Unexpected REST endpoint in offline test")
        if method == "delete":
            self.assertIn("task-references-empty", self.events)
            self.events.append("delete-task")
            self.task_delete_requested = True
            return None
        self.assertEqual(method, "get")
        if not self.task_delete_requested:
            self.task_seen = True
            return self.owned_task()
        self.task_reads_after_delete += 1
        if self.mode == "task-never-absent" or (self.mode == "success" and self.task_reads_after_delete == 1):
            return self.owned_task()
        evidence = "AuthorizationFailed" if self.mode == "absence-not-proven" else "ResourceNotFound"
        lab.write(label, {"stderr": evidence})
        if evidence == "ResourceNotFound":self.events.append("task-absence-proven")
        return None

    def azure(self, args, label=None, okay=False):
        self.commands.append(args)
        if args[:4] == ["storage", "account", "task-assignment", "delete"]:
            self.assertNotIn("--no-wait", args, "Assignment delete must wait for LRO completion")
            name = args[args.index("--name") + 1]
            if name == "nexreal":self.assertIn("reference-absent:nexmock", self.events)
            self.events.extend(["delete:" + name, "lro-complete:" + name])
            self.deleted.append(name)
            return None
        if args[:2] == ["group", "show"]:return self.owned_task()
        if args[:2] == ["group", "delete"]:
            self.assertIn("task-references-empty", self.events)
            self.assertIn("task-absence-proven", self.events)
            self.events.append("delete-group")
            return None
        if args[:2] == ["group", "exists"]:return False
        if args[:2] == ["resource", "list"]:return []
        if args[:3] == ["role", "assignment", "list"]:return list(self.role_assignments)
        raise AssertionError(f"Unexpected Azure command in offline test: {args}")

    def invoke(self):
        with contextlib.redirect_stdout(io.StringIO()):lab.cleanup(self.state)

    def assert_parent_resources_preserved(self):
        self.assertNotIn("delete-group", self.events)
        self.assertFalse(any(args[:3] == ["storage", "account", "delete"] for args in self.commands))
        self.assertFalse(self.state["cleanup_verified"])

    def test_assignment_lros_and_references_are_serial_before_parent_deletion(self):
        self.invoke()
        expected = ["delete:nexmock", "lro-complete:nexmock", "reference-absent:nexmock",
            "delete:nexreal", "lro-complete:nexreal", "reference-absent:nexreal",
            "task-references-empty", "delete-task", "task-absence-proven", "delete-group"]
        self.assertEqual(self.events, expected)
        self.assertTrue(self.state["cleanup_verified"])
        self.assertEqual(json.loads((self.output / "cleanup-receipt.json").read_text())["status"], "passed")

    def test_assignment_reference_timeout_preserves_account_and_group(self):
        self.mode = "assignment-reference-stuck"
        self.times = iter([0, 601])
        with self.assertRaisesRegex(TimeoutError, "Deleted assignment still referenced"):
            self.invoke()
        self.assertEqual(self.deleted, ["nexmock"])
        self.assertNotIn("delete-task", self.events)
        self.assert_parent_resources_preserved()

    def test_orphan_task_reference_preserves_account_and_group(self):
        self.mode = "global-reference-stuck"
        self.times = iter([0, 601])
        with self.assertRaisesRegex(TimeoutError, "Task-side assignment references remain"):
            self.invoke()
        self.assertEqual(self.deleted, [])
        self.assertNotIn("delete-task", self.events)
        self.assert_parent_resources_preserved()

    def test_unconfirmed_task_delete_preserves_account_and_group(self):
        self.mode = "task-never-absent"
        self.times = iter([0, 1000, 2000])
        with self.assertRaisesRegex(TimeoutError, "Task deletion not yet confirmed"):
            self.invoke()
        self.assertIn("delete-task", self.events)
        self.assert_parent_resources_preserved()

    def test_transport_error_is_not_treated_as_task_absence(self):
        self.mode = "absence-not-proven"
        with self.assertRaisesRegex(RuntimeError, "Task absence was not confirmed"):
            self.invoke()
        self.assert_parent_resources_preserved()

    def test_foreign_assignment_is_not_deleted(self):
        self.mode = "foreign-assignment"
        with self.assertRaisesRegex(RuntimeError, "assignment ownership mismatch"):
            self.invoke()
        self.assertEqual(self.commands, [])
        self.assert_parent_resources_preserved()

    def test_already_absent_recorded_grant_is_skipped_and_owner_preserved(self):
        stale_id = lab.accountid(self.state) + "/providers/Microsoft.Authorization/roleAssignments/absent-lab-grant"
        lab.write("task-data-role.json", {"result": {"id": stale_id,
            "scope": lab.accountid(self.state),
            "roleDefinitionId": "/providers/Microsoft.Authorization/roleDefinitions/4bad4d9e-2a13-4888-94bb-c8432f6f3040",
            "principalId": "offline-task-identity"}})
        owner = {"id": "/subscriptions/" + lab.SUB + "/providers/Microsoft.Authorization/roleAssignments/preexisting-owner",
            "scope": "/subscriptions/" + lab.SUB,
            "roleDefinitionId": "/providers/Microsoft.Authorization/roleDefinitions/8e3af657-a8ff-443c-a75c-2fe8c4bcb635",
            "principalId": "offline-owner"}
        self.role_assignments = [owner]
        self.invoke()
        receipt = json.loads((self.output / "cleanup-receipt.json").read_text())
        self.assertEqual(receipt["status"], "passed")
        self.assertEqual(receipt["lab_data_role_assignments_already_absent"], [stale_id])
        self.assertEqual(receipt["lab_data_role_assignments_deleted"], [])
        self.assertEqual(receipt["lab_data_role_assignments_remaining"], [])
        self.assertFalse(any(args[:3] == ["role", "assignment", "delete"] for args in self.commands))
        self.assertEqual(self.role_assignments, [owner])
        self.assertTrue(self.state["cleanup_verified"])


if __name__ == "__main__":
    unittest.main()
