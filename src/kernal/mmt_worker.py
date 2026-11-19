"""JSON-RPC client for one isolated MMT JVM worker."""

from __future__ import annotations

import json
import os
import queue
import select
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Self

from .mmt_runtime import load_runtime
from .state import ResearchError

MAX_MESSAGE_BYTES = 16 * 1024 * 1024


class WorkerTransportError(ResearchError):
    """The worker process or its JSON-RPC transport failed."""


class MMTWorkerClient:
    def __init__(
        self, workspace: str | Path, *, timeout_seconds: float = 15.0, runtime=None
    ):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.timeout_seconds = timeout_seconds
        runtime = runtime or load_runtime()
        self.process = subprocess.Popen(
            [
                runtime["java"],
                f"-Duser.home={self.workspace}",
                "-cp",
                runtime["worker_classpath"],
                "noema.WorkerMain",
                str(self.workspace),
            ],
            cwd=self.workspace,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self._stderr_queue: queue.Queue[bytes] = queue.Queue()
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, name="noema-mmt-stderr", daemon=True
        )
        self._stderr_thread.start()
        self._next_id = 1
        self._stdout_buffer = bytearray()
        self._closed = False

    def _drain_stderr(self) -> None:
        assert self.process.stderr is not None
        while chunk := self.process.stderr.read(4096):
            try:
                self._stderr_queue.put_nowait(chunk)
            except queue.Full:
                try:
                    self._stderr_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._stderr_queue.put_nowait(chunk)
                except queue.Full:
                    pass

    def stderr_tail(self) -> str:
        chunks: list[bytes] = []
        while True:
            try:
                chunks.append(self._stderr_queue.get_nowait())
            except queue.Empty:
                break
        return b"".join(chunks).decode("utf-8", errors="replace")

    def request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if self._closed or self.process.poll() is not None:
            raise WorkerTransportError("MMT Worker is not running")
        request_id = self._next_id
        self._next_id += 1
        message = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        }
        payload = (
            json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n"
        ).encode()
        if len(payload) > MAX_MESSAGE_BYTES:
            raise WorkerTransportError("MMT request exceeds the message size limit")
        assert self.process.stdin is not None
        try:
            view = memoryview(payload)
            while view:
                written = self.process.stdin.write(view)
                if not written:
                    raise BrokenPipeError("worker input closed")
                view = view[written:]
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise WorkerTransportError(
                f"MMT Worker input closed: {self.stderr_tail()}"
            ) from exc

        response = self._read_response()
        if response.get("jsonrpc") != "2.0" or response.get("id") != request_id:
            raise WorkerTransportError(
                "MMT Worker returned an invalid or mismatched response id"
            )
        if ("result" in response) == ("error" in response):
            raise WorkerTransportError(
                "MMT Worker response must contain exactly one of result/error"
            )
        if "error" in response:
            error = response["error"]
            if not isinstance(error, dict):
                raise WorkerTransportError("MMT Worker error must be an object")
            raise WorkerTransportError(
                f"MMT Worker protocol error {error.get('code')}: {error.get('message')}"
            )
        result = response["result"]
        if not isinstance(result, dict):
            raise WorkerTransportError("MMT Worker result must be an object")
        return result

    def _read_response(self) -> dict[str, Any]:
        assert self.process.stdout is not None
        deadline = time.monotonic() + self.timeout_seconds
        fd = self.process.stdout.fileno()
        while True:
            newline = self._stdout_buffer.find(b"\n")
            if newline >= 0:
                line = bytes(self._stdout_buffer[:newline])
                del self._stdout_buffer[: newline + 1]
                try:
                    value = json.loads(line)
                except (UnicodeError, json.JSONDecodeError) as exc:
                    raise WorkerTransportError(
                        f"MMT Worker emitted invalid JSON: {self.stderr_tail()}"
                    ) from exc
                if not isinstance(value, dict):
                    raise WorkerTransportError(
                        "MMT Worker response must be a JSON object"
                    )
                return value
            if len(self._stdout_buffer) > MAX_MESSAGE_BYTES:
                raise WorkerTransportError(
                    "MMT Worker response exceeds the message size limit"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WorkerTransportError(
                    f"MMT Worker timed out: {self.stderr_tail()}"
                )
            readable, _, _ = select.select([fd], [], [], remaining)
            if not readable:
                raise WorkerTransportError(
                    f"MMT Worker timed out: {self.stderr_tail()}"
                )
            chunk = os.read(fd, 65536)
            if not chunk:
                raise WorkerTransportError(
                    f"MMT Worker exited before replying: {self.stderr_tail()}"
                )
            self._stdout_buffer.extend(chunk)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.process.poll() is None:
            try:
                request_id = self._next_id
                payload = (
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "method": "worker.shutdown",
                            "params": {},
                        },
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode()
                assert self.process.stdin is not None
                self.process.stdin.write(payload)
                self.process.stdin.flush()
                response = self._read_response()
                if response.get("id") != request_id or not response.get(
                    "result", {}
                ).get("closed"):
                    raise WorkerTransportError("worker shutdown response mismatch")
                self.process.wait(timeout=self.timeout_seconds)
            except (OSError, WorkerTransportError, subprocess.TimeoutExpired):
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
        if self.process.stdin is not None:
            self.process.stdin.close()
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.process.stderr is not None:
            self._stderr_thread.join(timeout=2)
            self.process.stderr.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
