from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.mmt_worker import MMTWorkerClient, WorkerTransportError


class WorkerTransportTests(unittest.TestCase):
    def client(self, script, timeout=0.2):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        with (
            patch(
                "kernal.mmt_worker.load_runtime",
                return_value={"java": "java", "worker_classpath": "unused"},
            ),
            patch("kernal.mmt_worker.subprocess.Popen", return_value=process),
        ):
            worker = MMTWorkerClient(Path(temp.name), timeout_seconds=timeout)
        self.addCleanup(worker.close)
        return worker

    def test_wrong_id_is_transport_failure(self):
        worker = self.client(
            'import sys,json;sys.stdin.readline();print(json.dumps({"jsonrpc":"2.0","id":999,"result":{}}))'
        )
        with self.assertRaisesRegex(WorkerTransportError, "mismatched"):
            worker.request("document.parse", {})

    def test_timeout_is_transport_failure_and_worker_is_reaped(self):
        worker = self.client("import sys,time;sys.stdin.readline();time.sleep(10)")
        with self.assertRaisesRegex(WorkerTransportError, "timed out"):
            worker.request("document.parse", {})
        worker.close()
        self.assertIsNotNone(worker.process.poll())

    def test_invalid_json_is_not_a_scientific_negative(self):
        worker = self.client('import sys;sys.stdin.readline();print("not json")')
        with self.assertRaisesRegex(WorkerTransportError, "invalid JSON"):
            worker.request("document.parse", {})

    def test_result_and_error_together_are_rejected(self):
        worker = self.client(
            'import sys,json;r=json.loads(sys.stdin.readline());print(json.dumps({"jsonrpc":"2.0","id":r["id"],"result":{},"error":{}}))'
        )
        with self.assertRaisesRegex(WorkerTransportError, "exactly one"):
            worker.request("document.parse", {})
