"""Offline lifecycle tests; all Azure operations are injected stubs."""
from __future__ import annotations

import contextlib
import builtins
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "run_and_cleanup.py"
spec = importlib.util.spec_from_file_location("tested_orchestrator", MODULE_PATH)
orchestrator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(orchestrator)


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ledger = self.root / "resource-ledger.json"
        self.events = []
        self.capture_calls = []
        self.lab = SimpleNamespace(LEDGER=self.ledger, ROOT=self.root,
            now=lambda: "2026-12-12T00:00:00Z", write=self.write,
            deploy=self.deploy, run=self.run_stage, cleanup=self.cleanup)

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding="utf-8")

    def state(self):
        return json.loads(self.ledger.read_text(encoding="utf-8"))

    def deploy(self):
        self.events.append("deploy")
        self.ledger.write_text(json.dumps({"created_at": "new-run", "cleanup_verified": False}), encoding="utf-8")

    def run_stage(self, state, kind):
        self.events.append(kind)
        if kind == "RunOnce":
            self.assertTrue(state["MockRun"])
        state[kind] = True
        self.ledger.write_text(json.dumps(state), encoding="utf-8")

    def cleanup(self, state):
        self.events.append("cleanup")
        state["cleanup_verified"] = True
        self.ledger.write_text(json.dumps(state), encoding="utf-8")

    def capture(self, command, **kwargs):
        self.capture_calls.append((command, kwargs))

    def invoke(self, argv=None):
        return orchestrator.main([] if argv is None else argv,
            lab_module=self.lab, run_command=self.capture)

    def test_from_zero_deploys_then_mock_real_cleanup_and_report(self):
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.events, ["deploy", "MockRun", "RunOnce", "cleanup"])
        self.assertTrue(self.state()["cleanup_verified"])
        self.assertEqual(len(self.capture_calls), 1)
        self.assertEqual(self.capture_calls[0][1], {"check": True})

    def test_refused_duplicate_does_not_clean_existing_ledger(self):
        original = b'{"created_at":"existing-run","cleanup_verified":false}'
        self.ledger.write_bytes(original)
        def refuse():
            self.events.append("deploy")
            raise RuntimeError("Existing lab still exists")
        self.lab.deploy = refuse
        with self.assertRaisesRegex(RuntimeError, "Existing lab"):
            self.invoke()
        self.assertEqual(self.events, ["deploy"])
        self.assertEqual(self.ledger.read_bytes(), original)
        self.assertEqual(self.capture_calls, [])

    def test_partial_new_deployment_is_cleaned(self):
        def partial():
            self.deploy()
            raise RuntimeError("Provisioning failed after new ledger")
        self.lab.deploy = partial
        with self.assertRaisesRegex(RuntimeError, "Provisioning failed"):
            self.invoke()
        self.assertEqual(self.events, ["deploy", "cleanup"])
        self.assertTrue(self.state()["cleanup_verified"])
        self.assertEqual(self.capture_calls, [])

    def test_mock_failure_skips_real_but_cleans_new_lab(self):
        def mock_fails(state, kind):
            self.events.append(kind)
            raise RuntimeError("Mock failed")
        self.lab.run = mock_fails
        with self.assertRaisesRegex(RuntimeError, "Mock failed"):
            self.invoke()
        self.assertEqual(self.events, ["deploy", "MockRun", "cleanup"])
        self.assertEqual(self.capture_calls, [])

    def test_real_failure_still_cleans(self):
        def real_fails(state, kind):
            if kind == "MockRun":return self.run_stage(state, kind)
            self.events.append(kind)
            raise RuntimeError("Real check failed")
        self.lab.run = real_fails
        with self.assertRaisesRegex(RuntimeError, "Real check failed"):
            self.invoke()
        self.assertEqual(self.events, ["deploy", "MockRun", "RunOnce", "cleanup"])
        self.assertEqual(self.capture_calls, [])

    def test_unverified_cleanup_is_a_failure_not_a_success_report(self):
        self.lab.cleanup = lambda state: self.events.append("cleanup")
        with self.assertRaisesRegex(RuntimeError, "did not verify resource absence"):
            self.invoke()
        self.assertEqual(self.capture_calls, [])
        self.assertTrue((self.root / "cleanup-error.json").exists())

    def test_execution_and_cleanup_failures_both_survive(self):
        def mock_fails(state, kind):raise RuntimeError("Mock failure")
        def cleanup_fails(state):raise TimeoutError("Cleanup blocked")
        self.lab.run = mock_fails
        self.lab.cleanup = cleanup_fails
        with self.assertRaises(ExceptionGroup) as caught:
            self.invoke()
        self.assertEqual([type(e) for e in caught.exception.exceptions], [RuntimeError, TimeoutError])
        self.assertTrue((self.root / "execution-error.json").exists())
        self.assertTrue((self.root / "cleanup-error.json").exists())
        self.assertEqual(self.capture_calls, [])

    def test_deploy_returning_old_ledger_cannot_reuse_or_clean_it(self):
        original = b'{"created_at":"existing-run","cleanup_verified":false}'
        self.ledger.write_bytes(original)
        self.lab.deploy = lambda: self.events.append("deploy")
        with self.assertRaisesRegex(RuntimeError, "did not create a new ledger"):
            self.invoke()
        self.assertEqual(self.events, ["deploy"])
        self.assertEqual(self.ledger.read_bytes(), original)

    def test_previous_completed_ledger_does_not_prevent_new_owned_cleanup(self):
        self.ledger.write_text('{"created_at":"old-run","cleanup_verified":true}', encoding="utf-8")
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.state()["created_at"], "new-run")
        self.assertEqual(self.events, ["deploy", "MockRun", "RunOnce", "cleanup"])

    def test_help_is_offline_and_does_not_read_or_create_ledger(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.invoke(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(self.events, [])
        self.assertFalse(self.ledger.exists())

    def test_python_310_exits_before_runner_import_or_any_resource_work(self):
        original_import = builtins.__import__
        attempted_runner_imports = []
        def guarded_import(name, *args, **kwargs):
            if name == "run_lab":
                attempted_runner_imports.append(name)
                raise AssertionError("Azure runner imported before Python-version validation")
            return original_import(name, *args, **kwargs)
        stderr = io.StringIO()
        with patch.object(orchestrator.sys, "version_info", (3, 10, 14)), \
             patch("builtins.__import__", side_effect=guarded_import), \
             contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as caught:
            orchestrator.main([], run_command=self.capture)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("Python 3.11 or newer", stderr.getvalue())
        self.assertIn("no lab was started", stderr.getvalue())
        self.assertEqual(attempted_runner_imports, [])
        self.assertEqual(self.events, [])
        self.assertEqual(self.capture_calls, [])
        self.assertFalse(self.ledger.exists())


if __name__ == "__main__":
    unittest.main()
