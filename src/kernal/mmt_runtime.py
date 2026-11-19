"""Verified local installation of the pinned MMT worker toolchain."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .state import ResearchError

MMT_VERSION = "v27.0.0"
MMT_URL = "https://github.com/UniFormal/MMT/releases/download/v27.0.0/mmt.jar"
MMT_SHA256 = "e481c037e5785f3e6da4fa3110b683a98aced3ea9a0a7499f374a7d194565c3d"
SBT_VERSION = "1.9.3"
SBT_URL = (
    "https://repo.maven.apache.org/maven2/org/scala-sbt/sbt-launch/1.9.3/"
    "sbt-launch-1.9.3.jar"
)
SBT_SHA256 = "9f75e6e26dad5d7222377a2fa07e99e3829b3d3d5a6f041b723c56baf1fa11d1"
LF_COMMIT = "547cbaf1c82ebb9da19ae682c07da00857850ce5"
LF_SOURCE_URL = (
    f"https://gl.mathhub.info/MMT/urtheories/-/raw/{LF_COMMIT}/source/lf.mmt"
)
LF_SOURCE_SHA256 = "ec9a1e8c9d62ae4e542eb330bf6d7ef8d389379842ebfb7af890fca231ccd51d"
LF_META_URL = (
    f"https://gl.mathhub.info/MMT/urtheories/-/raw/{LF_COMMIT}/source/meta.mmt"
)
LF_META_SHA256 = "5c1e055b8653e2244f35b94bd150732f143a239cfd850a992f6df37fec1b6466"
LF_MODULE_EXPRESSIONS_URL = (
    "https://gl.mathhub.info/MMT/urtheories/-/raw/"
    f"{LF_COMMIT}/source/module-expressions.mmt"
)
LF_MODULE_EXPRESSIONS_SHA256 = (
    "59b8b0e59c1915a349f3ab2457db90ad084e0563eceb0a08cdf2ddd1d3c709d2"
)
LF_MANIFEST_URL = (
    f"https://gl.mathhub.info/MMT/urtheories/-/raw/{LF_COMMIT}/META-INF/MANIFEST.MF"
)
LF_MANIFEST_SHA256 = "0c90b8b364b164b7bb3830b55db005947f590762f416e4fceb80fc418b2c91f9"
ARTIFACT_SIZES = {
    "mmt.jar": 83_109_509,
    "sbt-launch.jar": 3_844_237,
    "lf.mmt": 2_000,
    "meta.mmt": 2_273,
    "module-expressions.mmt": 986,
    "MANIFEST.MF": 237,
}


def user_cache_dir() -> Path:
    if value := os.environ.get("XDG_CACHE_HOME"):
        root = Path(value).expanduser()
    elif sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library/Caches"
    else:
        root = Path.home() / ".cache"
    return root / "noema"


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _fetch_verified(
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    offline: bool,
    force: bool = False,
    status: Callable[[str], None] | None = None,
) -> Path:
    if destination.is_file() and _digest(destination) == expected_sha256 and not force:
        return destination
    if offline:
        raise ResearchError(f"verified runtime file is not cached: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.part")
    expected_size = ARTIFACT_SIZES.get(destination.name)
    last_error: Exception | None = None
    for attempt in range(6):
        offset = temporary.stat().st_size if temporary.exists() else 0
        if offset and _digest(temporary) == expected_sha256:
            os.replace(temporary, destination)
            return destination
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=60
            ) as response:
                response_status = getattr(response, "status", None)
                if response_status is None and hasattr(response, "getcode"):
                    response_status = response.getcode()
                append = offset > 0 and response_status == 206
                if append and not response.headers.get("Content-Range", "").startswith(
                    f"bytes {offset}-"
                ):
                    raise ResearchError(
                        "download server returned an inconsistent Content-Range"
                    )
                if offset > 0 and not append:
                    offset = 0
                mode = "ab" if append else "wb"
                digest = hashlib.sha256()
                if append:
                    with temporary.open("rb") as previous:
                        for block in iter(lambda: previous.read(1024 * 1024), b""):
                            digest.update(block)
                total = offset
                with temporary.open(mode) as output:
                    while block := response.read(1024 * 1024):
                        output.write(block)
                        digest.update(block)
                        total += len(block)
                        if status and total and total % (16 * 1024 * 1024) < len(block):
                            status(
                                f"Downloaded {total // (1024 * 1024)} MiB of {destination.name}"
                            )
                    output.flush()
                    os.fsync(output.fileno())
            if expected_size is not None and total != expected_size:
                raise OSError(f"incomplete download ({total} of {expected_size} bytes)")
            if digest.hexdigest() != expected_sha256:
                temporary.unlink(missing_ok=True)
                raise ResearchError(f"SHA-256 mismatch for {destination.name}")
            os.replace(temporary, destination)
            return destination
        except ResearchError:
            raise
        except (OSError, urllib.error.URLError) as exc:
            last_error = exc
            if attempt < 5:
                time.sleep(min(2**attempt, 16))
    raise ResearchError(f"could not download {url}: {last_error}") from last_error


def _check_java() -> tuple[str, str]:
    java = shutil.which("java")
    if not java:
        raise ResearchError("Java 17 is required; install a JDK and rerun kernal setup")
    result = subprocess.run(
        [java, "-version"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ResearchError("Java version check failed")
    version_text = result.stderr or result.stdout
    match = re.search(r'version "([^\"]+)"', version_text)
    if not match:
        raise ResearchError("could not parse Java version output")
    version = match.group(1)
    major = int(version.split(".", 1)[0])
    if major != 17:
        raise ResearchError(
            f"Java 17 is required for this MMT runtime; found {version}"
        )
    return java, version


def _atomic_json(path: Path, value: dict[str, str]) -> None:
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".part", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=True, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _ensure_knowledge_archive(path: Path) -> None:
    manifest = path / "META-INF" / "MANIFEST.MF"
    if manifest.is_file():
        identifiers = [
            line.partition(":")[2].strip()
            for line in manifest.read_text(encoding="utf-8").splitlines()
            if line.partition(":")[0].strip().lower() == "id"
        ]
        if identifiers != ["Noema/knowledge"]:
            raise ResearchError(f"unexpected MMT archive id in {manifest}")
        return
    if manifest.exists():
        raise ResearchError(f"archive manifest is not a regular file: {manifest}")
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        "id: Noema/knowledge\n"
        "dependencies: Noema/core,MMT/urtheories\n"
        "content-base: http://noema.local/knowledge\n",
        encoding="utf-8",
    )


def setup_runtime(*, offline: bool = False, force: bool = False) -> dict[str, str]:
    java, java_version = _check_java()
    cache = user_cache_dir()
    mmt_jar = _fetch_verified(
        MMT_URL,
        cache / "mmt" / MMT_VERSION / "mmt.jar",
        MMT_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )
    sbt_launcher = _fetch_verified(
        SBT_URL,
        cache / "sbt" / SBT_VERSION / "sbt-launch.jar",
        SBT_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )
    archive = cache / "archives" / "MMT" / "urtheories"
    _fetch_verified(
        LF_SOURCE_URL,
        archive / "source" / "lf.mmt",
        LF_SOURCE_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )
    _fetch_verified(
        LF_META_URL,
        archive / "source" / "meta.mmt",
        LF_META_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )
    _fetch_verified(
        LF_MODULE_EXPRESSIONS_URL,
        archive / "source" / "module-expressions.mmt",
        LF_MODULE_EXPRESSIONS_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )
    core_archive = Path(__file__).with_name("archives") / "Noema" / "core"
    knowledge_archive = Path.cwd() / ".kernal" / "knowledge"
    _fetch_verified(
        LF_MANIFEST_URL,
        archive / "META-INF" / "MANIFEST.MF",
        LF_MANIFEST_SHA256,
        offline=offline,
        status=lambda message: print(message, file=sys.stderr),
    )

    worker_project = Path(__file__).with_name("worker")
    required = (
        worker_project / "build.sbt",
        worker_project / "project" / "build.properties",
        worker_project / "src" / "main" / "scala" / "noema" / "WorkerMain.scala",
    )
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise ResearchError(
            "MMT Worker project is incomplete: " + ", ".join(map(str, missing))
        )

    source_files = [
        worker_project / "build.sbt",
        worker_project / "project/build.properties",
        *sorted((worker_project / "src").rglob("*.scala")),
    ]
    source_digest = hashlib.sha256()
    for path in source_files:
        source_digest.update(str(path.relative_to(worker_project)).encode())
        source_digest.update(path.read_bytes())
    build_dir = cache / "worker" / MMT_VERSION / source_digest.hexdigest()
    build_dir.mkdir(parents=True, exist_ok=True)
    build_project = build_dir / "project-source"
    for path in source_files:
        dest = build_project / path.relative_to(worker_project)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.read_bytes() != path.read_bytes():
            shutil.copyfile(path, dest)
    command = [
        java,
        f"-Dsbt.boot.directory={cache / 'sbt' / 'boot'}",
        f"-Dsbt.global.base={cache / 'sbt' / 'global'}",
        f"-Dsbt.ivy.home={cache / 'sbt' / 'ivy'}",
        f"-Dnoema.mmt.jar={mmt_jar}",
        f"-Dnoema.build.dir={build_dir}",
        "-jar",
        str(sbt_launcher),
    ]
    tasks: list[str] = []
    if offline:
        tasks.append("set offline := true")
    if force:
        tasks.append("clean")
    tasks.extend(("package", "writeRuntimeClasspath"))
    command.extend(tasks)
    result = subprocess.run(
        command, cwd=build_project, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        details = "\n".join(
            part.strip() for part in (result.stdout, result.stderr) if part.strip()
        )
        raise ResearchError(f"MMT Worker build failed: {details[-4000:]}")

    worker_jar = build_dir / "noema-mmt-worker.jar"
    classpath_file = build_dir / "runtime.classpath"
    if not worker_jar.is_file() or not classpath_file.is_file():
        raise ResearchError("MMT Worker build did not produce its runtime artifacts")
    dependencies = classpath_file.read_text(encoding="utf-8").strip()
    classpath = os.pathsep.join((str(worker_jar), dependencies))
    runtime = {
        "mmt_version": MMT_VERSION,
        "mmt_jar": str(mmt_jar),
        "mmt_sha256": MMT_SHA256,
        "lf_commit": LF_COMMIT,
        "lf_archive": str(archive),
        "core_archive": str(core_archive),
        "knowledge_archive": str(knowledge_archive),
        "worker_jar": str(worker_jar),
        "worker_sha256": _digest(worker_jar),
        "worker_source_sha256": source_digest.hexdigest(),
        "worker_classpath": classpath,
        "java": java,
        "java_version": java_version,
    }
    runtime_path = cache / "runtime.json"
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    from .mmt_worker import MMTWorkerClient

    with tempfile.TemporaryDirectory(prefix="noema-setup-check-") as raw:
        snapshot = Path(raw)
        entries = []
        for name, source in (("MMT/urtheories", archive), ("Noema/core", core_archive)):
            destination = snapshot / "archives" / name
            shutil.copytree(
                source,
                destination,
                ignore=shutil.ignore_patterns(
                    "target", "content", "errors", "relational", "narration"
                ),
            )
            entries.append({"id": name, "path": "archives/" + name})
        with MMTWorkerClient(snapshot, timeout_seconds=30, runtime=runtime) as worker:
            for method, params in (
                ("workspace.load", {"archives": entries}),
                (
                    "document.check",
                    {"document_uri": "http://noema.local/arith?Ints_Core"},
                ),
                (
                    "judgment.check",
                    {
                        "theory": "http://noema.local/arith?Ints_Core",
                        "kind": "has_type",
                        "term": "-12345678901234567890",
                        "type": "Int",
                    },
                ),
            ):
                response = worker.request(method, params)
                if response.get("operation_status") != "completed" or (
                    method == "judgment.check" and response.get("judgment") != "yes"
                ):
                    raise ResearchError(f"MMT setup self-check failed: {response}")
    _ensure_knowledge_archive(knowledge_archive)
    _atomic_json(runtime_path, runtime)
    return {"status": "ready", "runtime_file": str(runtime_path), **runtime}


def load_runtime() -> dict[str, str]:
    path = user_cache_dir() / "runtime.json"
    try:
        runtime = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResearchError("MMT runtime is not set up; run `kernal setup`") from exc
    if runtime.get("mmt_version") != MMT_VERSION:
        raise ResearchError(
            "cached MMT runtime has an unsupported version; run `kernal setup`"
        )
    if not Path(runtime.get("worker_jar", "")).is_file():
        raise ResearchError("cached MMT Worker is missing; run `kernal setup`")
    if _digest(Path(runtime["worker_jar"])) != runtime.get("worker_sha256"):
        raise ResearchError(
            "cached MMT Worker failed SHA-256 verification; run `kernal setup`"
        )
    if _digest(Path(runtime["mmt_jar"])) != MMT_SHA256:
        raise ResearchError(
            "cached MMT jar failed SHA-256 verification; run `kernal setup`"
        )
    worker_project = Path(__file__).with_name("worker")
    digest = hashlib.sha256()
    for source in [
        worker_project / "build.sbt",
        worker_project / "project/build.properties",
        *sorted((worker_project / "src").rglob("*.scala")),
    ]:
        digest.update(str(source.relative_to(worker_project)).encode())
        digest.update(source.read_bytes())
    if runtime.get("worker_source_sha256") != digest.hexdigest():
        raise ResearchError(
            "Worker sources changed; run kernal setup before starting research"
        )
    archive = Path(runtime["lf_archive"])
    for relative, expected in (
        ("source/lf.mmt", LF_SOURCE_SHA256),
        ("source/meta.mmt", LF_META_SHA256),
        ("source/module-expressions.mmt", LF_MODULE_EXPRESSIONS_SHA256),
        ("META-INF/MANIFEST.MF", LF_MANIFEST_SHA256),
    ):
        if _digest(archive / relative) != expected:
            raise ResearchError(
                "canonical LF source cache failed verification; run kernal setup"
            )
    runtime["core_archive"] = str(Path(__file__).with_name("archives") / "Noema/core")
    return runtime
