from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.mmt_runtime import _fetch_verified
from kernal.state import ResearchError


class VerifiedRuntimeDownloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.destination = Path(self.temp.name) / "runtime.jar"
        self.payload = b"pinned runtime bytes"
        self.digest = hashlib.sha256(self.payload).hexdigest()

    def test_download_is_verified_then_atomically_published(self) -> None:
        with patch(
            "kernal.mmt_runtime.urllib.request.urlopen",
            return_value=io.BytesIO(self.payload),
        ):
            result = _fetch_verified(
                "https://runtime.invalid/jar",
                self.destination,
                self.digest,
                offline=False,
            )
        self.assertEqual(result.read_bytes(), self.payload)
        self.assertFalse(list(self.destination.parent.glob("*.part")))

    def test_offline_requires_a_verified_cache_entry(self) -> None:
        with self.assertRaisesRegex(ResearchError, "not cached"):
            _fetch_verified(
                "https://runtime.invalid/jar",
                self.destination,
                self.digest,
                offline=True,
            )

    def test_bad_digest_does_not_replace_existing_file(self) -> None:
        self.destination.write_bytes(b"previous cache")
        with patch(
            "kernal.mmt_runtime.urllib.request.urlopen",
            return_value=io.BytesIO(self.payload),
        ):
            with self.assertRaisesRegex(ResearchError, "SHA-256 mismatch"):
                _fetch_verified(
                    "https://runtime.invalid/jar",
                    self.destination,
                    "0" * 64,
                    offline=False,
                    force=True,
                )
        self.assertEqual(self.destination.read_bytes(), b"previous cache")
        self.assertFalse(list(self.destination.parent.glob("*.part")))


if __name__ == "__main__":
    unittest.main()
