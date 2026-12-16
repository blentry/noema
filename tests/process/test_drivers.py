"""Exercise local drivers through real interpreter, command and CWL processes."""

from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import venv

from noema import drivers
from noema.model import digest


class DriverFixture:
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / "component"
        self.directory.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        self.blobs = {}

    def write(self, raw):
        ref = digest(raw)
        self.blobs[ref] = raw
        return ref

    def file(self, name, text):
        path = self.directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return name

    def execute(self, driver, inputs=None, **kwargs):
        return drivers.execute(
            driver,
            inputs or {},
            directory=self.directory,
            project_root=self.project,
            read=self.blobs.__getitem__,
            write=self.write,
            **kwargs,
        )

    def python(self, text, **kwargs):
        self.file("run.py", text)
        return {"kind": "python", "source": "run.py", "runtime": sys.executable, **kwargs}


class DriverTests(DriverFixture, unittest.TestCase):
    def identity(self, driver):
        return drivers.identity(
            driver, directory=self.directory, project_root=self.project, read=self.blobs.__getitem__
        )

    def test_identity_checks_runtime_and_files_without_importing_scientific_code(self):
        marker = self.root / "scientific-import"
        driver = self.python(
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('imported')\n"
            "def run(inputs, parameters): return True\n",
            packages={"cwltool": version("cwltool")},
            modules={"helper.py": {"artifact": self.write(b"raise RuntimeError('not imported')")}},
        )
        before = self.identity(driver)
        self.assertFalse(marker.exists())
        self.assertEqual(
            before["files"]["helper.py"], digest(b"raise RuntimeError('not imported')")
        )
        self.assertEqual(before, self.execute(driver)["environment"])
        self.assertTrue(marker.exists())
        self.assertEqual(self.identity(driver), before)

    def test_identity_changes_when_a_runtime_profile_or_file_changes(self):
        (self.project / ".noema").mkdir()
        profiles = self.project / ".noema/runtimes.json"
        profiles.write_text(json.dumps({"selected": sys.executable}))
        driver = self.python(
            "def run(inputs, parameters): return True\n", runtime="profile:selected"
        )
        before = self.identity(driver)
        alias = self.root / "python-alias"
        alias.symlink_to(sys.executable)
        profiles.write_text(json.dumps({"selected": str(alias)}))
        after = self.identity(driver)
        self.assertNotEqual(before, after)
        self.assertEqual(after["runtime"]["path"], str(alias))
        self.file("run.py", "def run(inputs, parameters): return False\n")
        changed_source = self.identity(driver)
        self.assertNotEqual(after["entry_sha256"], changed_source["entry_sha256"])

    def test_identity_rechecks_distribution_metadata_on_each_call(self):
        env_root = self.root / "venv"
        venv.EnvBuilder(symlinks=True).create(env_root)
        site = env_root / "lib" / ("python" + ".".join(platform.python_version_tuple()[:2]))
        distribution = site / "site-packages/noema_probe-1.dist-info"
        distribution.mkdir()
        metadata = distribution / "METADATA"
        metadata.write_text("Metadata-Version: 2.1\nName: noema-probe\nVersion: 1\n")
        driver = self.python(
            "raise AssertionError('scientific code must not run')\n",
            runtime=str(env_root / "bin/python"),
            packages={"noema-probe": "1"},
        )
        self.assertEqual(self.identity(driver)["packages"], {"noema-probe": "1"})
        metadata.write_text("Metadata-Version: 2.1\nName: noema-probe\nVersion: 2\n")
        with self.assertRaisesRegex(drivers.DriverError, "Package version mismatch"):
            self.identity(driver)

    def test_native_identity_rehashes_executable_and_binds_current_tool_environment(self):
        executable = self.root / "native"
        executable.write_bytes(b"first executable identity")
        executable.chmod(0o755)
        driver = {
            "kind": "command",
            "argv": [str(executable)],
            "tools": {"NOEMA_DRIVER_TEST_TOOL": "missing"},
            "options": {"tool": "NOEMA_DRIVER_TEST_TOOL"},
        }
        with patch.dict(os.environ, {"NOEMA_DRIVER_TEST_TOOL": sys.executable}):
            before = self.identity(driver)
            executable.write_bytes(b"second executable identity")
            after = self.identity(driver)
        self.assertNotEqual(before["runtime"]["digest"], after["runtime"]["digest"])
        with patch.dict(os.environ, {"NOEMA_DRIVER_TEST_TOOL": "/usr/bin/true"}):
            changed_tool = self.identity(driver)
        self.assertNotEqual(after["tools"], changed_tool["tools"])
        self.assertEqual(changed_tool["env"]["NOEMA_TOOL_NOEMA_DRIVER_TEST_TOOL"], "/usr/bin/true")

    def test_identity_rejects_corrupt_declared_material_and_interpreter_pins(self):
        driver = self.python("def run(inputs, parameters): return True\n")
        ref = self.write(b"resource")
        self.blobs[ref] = b"wrong resource"
        with self.assertRaisesRegex(drivers.DriverError, "Artifact checksum mismatch"):
            self.identity({**driver, "resources": {"data": {"artifact": ref}}})
        with self.assertRaisesRegex(drivers.DriverError, "Artifact checksum mismatch"):
            self.identity({**driver, "parameters": {"nested": [{"artifact": ref}]}})
        (self.project / ".noema").mkdir()
        (self.project / ".noema/runtimes.json").write_text(
            json.dumps({"broken": {"python": sys.executable, "digest": "sha256:" + "0" * 64}})
        )
        with self.assertRaisesRegex(drivers.DriverError, "Runtime checksum mismatch"):
            self.identity({**driver, "runtime": "profile:broken"})

    def test_native_python_values_and_logs_are_kept_separate(self):
        driver = self.python(
            "import sys\n"
            "def check(inputs, parameters):\n"
            "    print('user output')\n"
            "    print('user diagnostic', file=sys.stderr)\n"
            "    return inputs['x'] == parameters['expected']\n",
            function="check",
            parameters={"expected": 7},
        )
        result = self.execute(driver, {"x": 7})
        self.assertIs(result["value"], True)
        self.assertEqual(set(result), {"value", "artifacts", "environment", "stdout", "stderr"})
        self.assertEqual(result["stdout"], "user output\n")
        self.assertEqual(result["stderr"], "user diagnostic\n")
        self.assertEqual(result["environment"]["python"], platform.python_version())
        self.assertEqual(result["environment"]["executable"], sys.executable)
        self.assertEqual(
            result["environment"]["entry_sha256"],
            digest((self.directory / "run.py").read_bytes())[7:],
        )
        self.assertEqual(result["artifacts"], {})
        self.assertIs(self.execute(driver, {"x": 6})["value"], False)

    def test_recursive_artifacts_and_bytes_use_lossless_tagged_transport(self):
        raw = b"\x00\xff\x80message"
        ref = self.write(raw)
        driver = self.python(
            "def run(inputs, parameters):\n"
            "    assert isinstance(inputs['items'][0]['raw'], bytes)\n"
            "    assert parameters['raw'] == inputs['items'][0]['raw']\n"
            "    return {'raw': parameters['raw'], 'tag': ['bytes', 'literal'], 'pair': (1, 2)}\n",
            parameters={"raw": {"artifact": ref}},
        )
        result = self.execute(driver, {"items": [{"raw": {"artifact": ref}}]})
        self.assertEqual(result["value"], {"raw": raw, "tag": ["bytes", "literal"], "pair": (1, 2)})
        self.assertEqual(result["artifacts"], {"raw": ref})

    def test_python_bytes_already_in_inputs_and_parameters_remain_bytes(self):
        driver = self.python(
            "def run(inputs, parameters): return inputs['x'] + parameters['x']\n",
            parameters={"x": b"\xff"},
        )
        result = self.execute(driver, {"x": b"\x00"})
        self.assertEqual(result["value"], b"\x00\xff")
        self.assertEqual(result["artifacts"], {"value": digest(b"\x00\xff")})

    def test_binary_artifact_paths_do_not_collide_on_the_value_key_or_slashes(self):
        driver = self.python(
            "def run(inputs, parameters):\n"
            "    return {'value': {'raw': b'a'}, 'raw': b'b',"
            " 'a/b': b'c', 'a': {'b': b'd'}}\n"
        )
        self.assertEqual(
            self.execute(driver)["artifacts"],
            {
                "value/raw": digest(b"a"),
                "raw": digest(b"b"),
                "a~1b": digest(b"c"),
                "a/b": digest(b"d"),
            },
        )

    def test_entry_file_relative_imports_and_explicit_sibling_resources(self):
        self.file(
            "wrapper.py",
            "from .helper import offset\n"
            "from pathlib import Path\n"
            "import comparator\n"
            "def run(inputs, parameters):\n"
            "    root = Path(__file__).parent.parent\n"
            "    assert not (root / 'answer.json').exists()\n"
            "    return comparator.value() + offset + int((root / 'dependency/data').read_text())\n",
        )
        self.file("helper.py", "offset = 2\n")
        self.file(
            "oracle.py",
            "from pathlib import Path\n"
            "def value(): return int((Path(__file__).parent / 'resources/n').read_text())\n",
        )
        self.file("number", "3")
        self.file("answer.json", "99999")
        ref = self.write(b"4")
        result = self.execute(
            {
                "kind": "python",
                "source": "wrapper.py",
                "entry_file": "unit/run.py",
                "runtime": sys.executable,
                "modules": {"unit/helper.py": "helper.py", "unit/comparator.py": "oracle.py"},
                "resources": {"unit/resources/n": "number", "dependency/data": {"artifact": ref}},
            }
        )
        self.assertEqual(result["value"], 9)
        self.assertEqual(
            set(result["environment"]["files"]),
            {
                "unit/run.py",
                "unit/helper.py",
                "unit/comparator.py",
                "unit/resources/n",
                "dependency/data",
            },
        )

    def test_worker_has_no_engine_dependency(self):
        driver = self.python(
            "import sys\n"
            "def run(inputs, parameters):\n"
            "    return any(key == 'noema' or key.startswith('noema.') for key in sys.modules)\n"
        )
        self.assertIs(self.execute(driver)["value"], False)

    def test_runtime_profile_preserves_the_venv_executable(self):
        env_root = self.root / "venv"
        venv.EnvBuilder(symlinks=True).create(env_root)
        executable = str(env_root / "bin/python")
        runtime_digest = digest(Path(executable).read_bytes())
        (self.project / ".noema").mkdir()
        profiles = {"plain": executable, "pinned": {"python": executable, "digest": runtime_digest}}
        (self.project / ".noema/runtimes.json").write_text(json.dumps(profiles))
        driver = self.python("import sys\ndef run(inputs, parameters): return sys.prefix\n")
        for profile in profiles:
            with self.subTest(profile=profile):
                result = self.execute({**driver, "runtime": "profile:" + profile})
                self.assertEqual(result["value"], str(env_root))
                self.assertEqual(result["environment"]["executable"], executable)
                self.assertEqual(result["environment"]["runtime"]["path"], executable)
                self.assertEqual(result["environment"]["runtime"]["digest"], runtime_digest)

    def test_package_and_version_requirements_are_checked_before_user_code(self):
        driver = self.python("raise AssertionError('source must not run')\n")
        for requirements, pattern in [
            ({"python_version": "0.0"}, "Python version mismatch"),
            ({"packages": {"cwltool": "0.0"}}, "Package version mismatch"),
            ({"packages": {"noema-driver-missing-distribution": "1"}}, "PackageNotFoundError"),
        ]:
            with self.subTest(requirements=requirements):
                with self.assertRaisesRegex(drivers.DriverError, pattern) as caught:
                    self.execute({**driver, **requirements})
                self.assertNotIn("source must not run", caught.exception.stderr)
        driver = self.python(
            "def run(inputs, parameters): return 3\n",
            python_version=".".join(platform.python_version_tuple()[:2]),
            packages={"cwltool": version("cwltool")},
        )
        self.assertEqual(
            self.execute(driver)["environment"]["packages"], {"cwltool": version("cwltool")}
        )

    def test_runtime_and_artifact_pins_are_verified(self):
        driver = self.python("def run(inputs, parameters): return inputs\n")
        (self.project / ".noema").mkdir()
        (self.project / ".noema/runtimes.json").write_text(
            json.dumps({"broken": {"python": sys.executable, "digest": "sha256:" + "0" * 64}})
        )
        with self.assertRaisesRegex(drivers.DriverError, "Runtime checksum mismatch"):
            self.execute({**driver, "runtime": "profile:broken"})
        ref = self.write(b"real")
        self.blobs[ref] = b"wrong"
        with self.assertRaisesRegex(drivers.DriverError, "Artifact checksum mismatch"):
            self.execute(driver, {"x": {"artifact": ref}})

    def test_python_failure_keeps_stderr_and_does_not_retry(self):
        counter = self.root / "attempts"
        driver = self.python(
            "from pathlib import Path\nimport sys\n"
            "def run(inputs, parameters):\n"
            "    path = Path(parameters['counter'])\n"
            "    path.write_text(path.read_text() + 'x' if path.exists() else 'x')\n"
            "    print('before failure')\n"
            "    print('diagnostic', file=sys.stderr)\n"
            "    raise ValueError('actual failure')\n",
            parameters={"counter": str(counter)},
        )
        with self.assertRaisesRegex(drivers.DriverError, "actual failure") as caught:
            self.execute(driver)
        self.assertEqual(counter.read_text(), "x")
        self.assertEqual(caught.exception.stdout, "before failure\n")
        self.assertIn("diagnostic", caught.exception.stderr)
        self.assertIn("ValueError: actual failure", caught.exception.stderr)
        self.assertEqual(caught.exception.diagnostics["returncode"], 1)

    def test_timeout_captures_logs(self):
        driver = self.python(
            "import time\ndef run(inputs, parameters):\n"
            "    print('started', flush=True)\n    time.sleep(60)\n"
        )
        with self.assertRaisesRegex(drivers.DriverError, "timeout") as caught:
            self.execute(driver, timeout=1)
        self.assertEqual(caught.exception.stdout, "started\n")
        self.assertEqual(caught.exception.diagnostics["timeout"], 1)

    def test_declared_tools_bind_absolute_parameters_and_record_hashes(self):
        driver = self.python(
            "import os\ndef run(inputs, parameters):\n"
            "    return [parameters['solver'], os.environ['MY_SOLVER'],\n"
            "            os.environ['NOEMA_TOOL_MY_SOLVER'], parameters['config']]\n",
            parameters={"config": {"method": "exact", "value": 4}},
            tools={"MY_SOLVER": "missing-fallback"},
            options={"solver": "MY_SOLVER"},
            env={"MY_SOLVER": sys.executable},
        )
        result = self.execute(driver)
        self.assertEqual(result["value"], [sys.executable] * 3 + [{"method": "exact", "value": 4}])
        self.assertEqual(
            result["environment"]["tools"], {"MY_SOLVER": digest(Path(sys.executable).read_bytes())}
        )
        self.assertEqual(result["environment"]["tool_paths"], {"MY_SOLVER": sys.executable})

    def test_native_named_outputs_parameters_and_explicit_inputs(self):
        self.file(
            "native.py",
            "from pathlib import Path\nimport json, os, sys\n"
            "p = json.loads(Path('parameters.json').read_text())\n"
            "given = json.loads(Path('inputs.json').read_text())\n"
            "Path('out.json').write_text(json.dumps({'value': given['x'] + p['offset'],"
            " 'argv': sys.argv[1:], 'env': os.environ['CUSTOM']}))\n"
            "Path('out.txt').write_text(p['message'])\n"
            "Path('out.bin').write_bytes(Path('raw.dat').read_bytes())\n"
            "print('native log')\nprint('native diagnostic', file=sys.stderr)\n",
        )
        raw = b"\x00\xffnative"
        ref = self.write(raw)
        driver = {
            "kind": "command",
            "argv": ["ignored", "native.py", "$(literal)", "a;b"],
            "runtime": {
                "path": sys.executable,
                "digest": digest(Path(sys.executable).read_bytes()),
                "options": {"config": 5},
            },
            "resources": {"native.py": "native.py"},
            "env": {"CUSTOM": "chosen"},
            "parameters": {"offset": 3, "message": "hello"},
            "outputs": {
                "report": {"path": "out.json", "format": "json"},
                "message": {"path": "out.txt", "format": "text"},
                "binary": {"path": "out.bin", "format": "binary"},
            },
        }
        before = self.identity(driver)
        result = self.execute(driver, {"x": 4, "raw.dat": {"artifact": ref}})
        self.assertEqual(before, result["environment"])
        self.assertEqual(
            result["value"],
            {
                "report": {"value": 7, "argv": ["$(literal)", "a;b"], "env": "chosen"},
                "message": "hello",
                "binary": raw,
            },
        )
        self.assertEqual(result["stdout"], "native log\n")
        self.assertEqual(result["stderr"], "native diagnostic\n")
        self.assertEqual(result["environment"]["runtime"]["options"], {"config": 5})
        for name in ("report", "message", "binary"):
            self.assertIn(name, result["artifacts"])
        self.assertEqual(self.blobs[result["artifacts"]["binary"]], raw)

    def test_native_exit_and_output_errors_retain_diagnostics(self):
        for code, outputs, pattern in [
            ("import sys; print('native error', file=sys.stderr); sys.exit(7)", {}, "status 7"),
            ("print('no output')", {"x": {"path": "missing", "format": "json"}}, "missing"),
            (
                "from pathlib import Path; Path('bad').write_text('bad json'); print('logged')",
                {"x": {"path": "bad", "format": "json"}},
                "Driver failed",
            ),
        ]:
            with self.subTest(pattern=pattern):
                with self.assertRaisesRegex(drivers.DriverError, pattern) as caught:
                    self.execute(
                        {
                            "kind": "command",
                            "argv": [sys.executable, "-c", code],
                            "outputs": outputs,
                        }
                    )
                self.assertIn("returncode", caught.exception.diagnostics)
                if pattern == "status 7":
                    self.assertEqual(caught.exception.stderr, "native error\n")
                else:
                    self.assertTrue(caught.exception.stdout)

    def test_invalid_output_declaration_is_rejected_before_command_execution(self):
        marker = self.root / "must-not-run"
        with self.assertRaisesRegex(drivers.DriverError, "Unsupported output format"):
            self.execute(
                {
                    "kind": "command",
                    "argv": [
                        sys.executable,
                        "-c",
                        f"from pathlib import Path; Path({str(marker)!r}).touch()",
                    ],
                    "outputs": {"x": {"path": "out", "format": "unknown"}},
                }
            )
        self.assertFalse(marker.exists())

    def test_native_output_symlink_cannot_capture_an_undeclared_host_file(self):
        host = self.root / "host"
        host.write_bytes(b"secret")
        with self.assertRaisesRegex(drivers.DriverError, "escapes"):
            self.execute(
                {
                    "kind": "command",
                    "argv": [
                        sys.executable,
                        "-c",
                        "from pathlib import Path; Path('out').symlink_to(" + repr(str(host)) + ")",
                    ],
                    "outputs": {"x": {"path": "out", "format": "binary"}},
                }
            )

    def test_invalid_paths_and_timeout_are_rejected(self):
        driver = self.python("def run(inputs, parameters): return True\n")
        for path in ("../oracle.py", "/oracle.py", "a/../oracle.py", "a\\oracle.py"):
            with self.subTest(path=path):
                with self.assertRaisesRegex(drivers.DriverError, "relative"):
                    self.execute({**driver, "entry_file": path})
        for timeout in (0, -1, True, 1.5):
            with self.subTest(timeout=timeout):
                with self.assertRaisesRegex(drivers.DriverError, "positive integer"):
                    self.execute(driver, timeout=timeout)

    def test_artifact_writer_must_return_the_correct_digest(self):
        driver = self.python("def run(inputs, parameters): return b'result'\n")
        with self.assertRaisesRegex(drivers.DriverError, "incorrect SHA-256"):
            drivers.execute(
                driver,
                {},
                directory=self.directory,
                project_root=self.project,
                read=self.blobs.__getitem__,
                write=lambda raw: "sha256:" + "0" * 64,
            )


MAIN = """cwlVersion: v1.2
class: Workflow
inputs: {raw: File}
outputs:
  report: {type: File, outputSource: second/report}
steps:
  first:
    run: tools/sort.cwl
    in: {raw: raw}
    out: [report]
  second:
    run: tools/sort.cwl
    in: {raw: first/report}
    out: [report]
"""

TOOL = """cwlVersion: v1.2
class: CommandLineTool
baseCommand: sort
arguments: [-r]
inputs:
  raw: {type: File, inputBinding: {position: 1}}
stdout: sorted.txt
outputs:
  report: stdout
"""


class CwlDriverTests(DriverFixture, unittest.TestCase):
    def test_pinned_main_and_identity_match_execution_environment(self):
        main = self.write(TOOL.encode())
        raw = self.write(b"one\ntwo\n")
        driver = {"kind": "cwl", "main": {"artifact": main}, "runtime": sys.executable}
        before = drivers.identity(
            driver, directory=self.directory, project_root=self.project, read=self.blobs.__getitem__
        )
        result = self.execute(driver, {"raw": {"artifact": raw}}, timeout=90)
        self.assertEqual(before, result["environment"])
        self.assertEqual(before["files"], {"main.cwl": main})
        self.assertEqual(self.blobs[result["value"]["report"]["location"]], b"two\none\n")

    def test_real_reference_workflow_uses_only_declared_local_resources(self):
        self.file("main.cwl", MAIN)
        tool = self.write(TOOL.encode())
        raw = self.write(b"apple\ncherry\nbanana\n")
        driver = {
            "kind": "cwl",
            "main": "main.cwl",
            "runtime": sys.executable,
            "resources": {"tools/sort.cwl": {"artifact": tool}},
        }
        result = self.execute(driver, {"raw": {"artifact": raw}}, timeout=90)
        file = result["value"]["report"]
        self.assertEqual(file["class"], "File")
        self.assertEqual(self.blobs[file["location"]], b"cherry\nbanana\napple\n")
        self.assertEqual(result["artifacts"]["report"], file["location"])
        self.assertEqual(result["environment"]["cwltool_version"], version("cwltool"))
        self.assertIn("completed success", result["stderr"])

    def test_cwl_rejects_undeclared_or_remote_workflow_imports(self):
        self.file("main.cwl", MAIN.replace("tools/sort.cwl", "https://example.invalid/tool.cwl"))
        raw = self.write(b"input")
        with self.assertRaises(drivers.DriverError) as caught:
            self.execute(
                {"kind": "cwl", "main": "main.cwl", "runtime": sys.executable},
                {"raw": {"artifact": raw}},
                timeout=90,
            )
        self.assertIn("https://example.invalid/tool.cwl", caught.exception.stderr)
        self.assertIn("undefined reference", caught.exception.stderr)

    def test_cwl_file_inputs_use_the_artifact_contract(self):
        self.file("sort.cwl", TOOL)
        raw = self.write(b"one\ntwo\n")
        result = self.execute(
            {"kind": "cwl", "main": "sort.cwl", "runtime": sys.executable},
            {"raw": {"class": "File", "artifact": raw, "basename": "raw.txt"}},
            timeout=90,
        )
        self.assertEqual(self.blobs[result["value"]["report"]["location"]], b"two\none\n")
        with self.assertRaisesRegex(drivers.DriverError, "artifact references"):
            self.execute(
                {"kind": "cwl", "main": "sort.cwl", "runtime": sys.executable},
                {
                    "raw": {
                        "class": "File",
                        "artifact": raw,
                        "path": "/unlisted",
                        "basename": "raw.txt",
                    }
                },
            )


if __name__ == "__main__":
    unittest.main()
