#!/usr/bin/env python3
"""Deploy the disposable lab, run mock/real checks, and finally verify cleanup."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import traceback


def main(argv=None, *, lab_module=None, run_command=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    if sys.version_info < (3, 11):
        parser.error("Python 3.11 or newer is required (ExceptionGroup support). Run this wrapper with python3.11+; no lab was started.")
    # --help and module import must not require credentials or import the Azure runner.
    if lab_module is None:
        import run_lab as lab_module
    lab = lab_module
    run_command = subprocess.run if run_command is None else run_command
    prior = lab.LEDGER.read_bytes() if lab.LEDGER.exists() else None
    execution_error = None
    cleanup_error = None
    try:
        lab.deploy()
        if not lab.LEDGER.exists() or lab.LEDGER.read_bytes() == prior:
            raise RuntimeError("Deploy did not create a new ledger; refusing to run a prior lab")
        lab.run(json.loads(lab.LEDGER.read_text(encoding="utf-8")), "MockRun")
        lab.run(json.loads(lab.LEDGER.read_text(encoding="utf-8")), "RunOnce")
    except Exception as exc:
        execution_error = exc
        lab.write("execution-error.json", {
            "at": lab.now(), "error": str(exc),
            "traceback": "".join(traceback.format_exception(exc)),
        })
    finally:
        # A refused duplicate deploy leaves the old bytes unchanged. Never clean
        # that existing run. A new partial deployment writes its own ledger before
        # provisioning, so it still enters cleanup even when deploy raises.
        if lab.LEDGER.exists() and lab.LEDGER.read_bytes() != prior:
            try:
                lab.cleanup(json.loads(lab.LEDGER.read_text(encoding="utf-8")))
                final = json.loads(lab.LEDGER.read_text(encoding="utf-8"))
                if not final.get("cleanup_verified"):
                    raise RuntimeError("Cleanup did not verify resource absence; inspect cleanup-receipt.json")
            except Exception as exc:
                cleanup_error = exc
                lab.write("cleanup-error.json", {
                    "at": lab.now(), "error": str(exc),
                    "traceback": "".join(traceback.format_exception(exc)),
                })
    if execution_error is not None and cleanup_error is not None:
        raise ExceptionGroup("Lab execution and cleanup both failed", [execution_error, cleanup_error])
    if execution_error is not None:
        raise execution_error
    if cleanup_error is not None:
        raise cleanup_error
    run_command([sys.executable, str(lab.ROOT / "code/capture_results.py")], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
