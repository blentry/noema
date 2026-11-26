"""Install native WSL tools and pin upstream example data for offline runs."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256, md5
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory, NamedTemporaryFile
from urllib.request import Request, urlopen

WORKBENCH_ROOT = Path(__file__).resolve().parent
ROOT = WORKBENCH_ROOT.parent
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "kernal-workbench"
PREFIX = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "kernal-workbench"
ARCHIVE = "phreeqc-3.8.6-17100.tar.gz"


def download(url, destination, expected, algorithm=sha256):
    from time import sleep

    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and algorithm(destination.read_bytes()).hexdigest() == expected:
        return
    for attempt in range(3):
        try:
            with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
                pending = Path(stream.name)
                try:
                    with urlopen(
                        Request(url, headers={"User-Agent": "kernal-workbench/1"}), timeout=75
                    ) as response:
                        shutil.copyfileobj(response, stream)
                    stream.flush()
                    if algorithm(pending.read_bytes()).hexdigest() != expected:
                        raise ValueError(f"Unexpected content digest from {url}")
                    pending.replace(destination)
                finally:
                    pending.unlink(missing_ok=True)
            return
        except OSError:
            if attempt == 2:
                raise
            sleep(1 + attempt)


def prepend_paths(variable, paths):
    existing = os.environ.get(variable, "").split(os.pathsep)
    entries = [str(path) for path in paths if path.is_dir()] + [
        value for value in existing if value
    ]
    if entries:
        os.environ[variable] = os.pathsep.join(dict.fromkeys(entries))


def activate():
    packages = PREFIX / "debs"
    prepend_paths("PATH", (PREFIX / "bin", packages / "usr/bin"))
    lib = packages / "usr/lib/x86_64-linux-gnu"
    prepend_paths("LD_LIBRARY_PATH", (lib, lib / "blas", lib / "lapack"))
    if (lib / "qemu").is_dir():
        os.environ["QEMU_MODULE_DIR"] = str(lib / "qemu")
    data = PREFIX / "share/doc/phreeqc"
    os.environ.setdefault("PHREEQC_DATABASE", str(data / "database/phreeqc.dat"))
    os.environ.setdefault("PHREEQC_EXAMPLE2", str(data / "examples/ex2"))


def native_packages():
    # An existing system install wins. When sudo is unavailable the same native
    # Ubuntu binaries and their dependencies can live in the WSL user's prefix.
    tools = {
        "kicad-cli": "kicad",
        "gcc": "gcc",
        "g++": "g++",
        "make": "make",
        "arm-none-eabi-gcc": "gcc-arm-none-eabi",
        "qemu-system-arm": "qemu-system-arm",
        "ngspice": "ngspice",
        "ccx": "calculix-ccx",
    }
    missing = [pkg for tool, pkg in tools.items() if not shutil.which(tool)]
    if not missing:
        return
    command = ["apt-get", "-y", "--no-install-recommends", "install", *missing]
    if os.geteuid() == 0:
        subprocess.run(command, check=True)
        return
    if (
        shutil.which("sudo")
        and subprocess.run(["sudo", "-n", "true"], stderr=subprocess.DEVNULL).returncode == 0
    ):
        subprocess.run(["sudo", "-n", *command], check=True)
        return
    output = subprocess.check_output(["apt-get", "--print-uris", *command[1:]], text=True)
    requests = [shlex.split(line) for line in output.splitlines() if line.startswith("'")]
    directory = PREFIX / "debs"
    directory.mkdir(parents=True, exist_ok=True)

    def fetch_deb(row):
        url, filename, _, check = row
        path = CACHE / "debs" / filename
        algorithm, checksum = check.split(":", 1)
        download(url, path, checksum, {"SHA256": sha256, "MD5Sum": md5}[algorithm])
        return path

    with ThreadPoolExecutor(max_workers=6) as pool:
        for path in pool.map(fetch_deb, requests):
            subprocess.run(["dpkg-deb", "-x", path, directory], check=True)
    activate()


def install():
    subprocess.run(["uv", "sync", "--locked", "--group", "lab"], cwd=ROOT, check=True)
    activate()
    native_packages()
    reference = next(item for item in sources() if item["id"] == "usgs-phreeqc-3.8.6-17100")
    archive = CACHE / "data" / reference["cache_file"]
    download(reference["url"], archive, reference["sha256"])
    binary = PREFIX / "bin/phreeqc"
    installed_data = PREFIX / "share/doc/phreeqc"
    expected = reference["members"]
    if not os.access(binary, os.X_OK) or any(
        not (installed_data / expected[key]["path"]).is_file()
        or fingerprint(installed_data / expected[key]["path"]) != expected[key]["sha256"]
        for key in ("database", "example")
    ):
        PREFIX.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=CACHE) as where:
            with tarfile.open(archive) as tar:
                tar.extractall(where, filter="data")
            source = Path(where) / ARCHIVE.removesuffix(".tar.gz")
            for cmd in (
                ["./configure", f"--prefix={PREFIX}"],
                ["make", "-j4"],
                ["make", "install"],
            ):
                subprocess.run(cmd, cwd=source, check=True)
    activate()


def sources():
    return json.loads((WORKBENCH_ROOT / "benchmarks/sources.json").read_text(encoding="utf-8"))


def fetch():
    entries = sources()
    for entry in entries:
        if "cache_file" in entry:
            download(entry["url"], CACHE / "data" / entry["cache_file"], entry["sha256"])
        if (
            "repository_file" in entry
            and fingerprint(ROOT / entry["repository_file"]) != entry["sha256"]
        ):
            raise ValueError(f"Bundled benchmark source has changed: {entry['repository_file']}")
    return entries


def fingerprint(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def inventory():
    """Identify the binaries, scientific packages and input versions used by this report."""
    from importlib.metadata import version
    import platform

    programs = {}
    release = next(item for item in sources() if item["id"].startswith("usgs-phreeqc-"))
    versioned_source = release["version"].split("-")[0]
    for tool, flag in (
        ("ngspice", "--version"),
        ("kicad-cli", "version"),
        ("gcc", "--version"),
        ("arm-none-eabi-gcc", "--version"),
        ("qemu-system-arm", "--version"),
        ("ccx", "-v"),
        ("phreeqc", None),
    ):
        which = shutil.which(tool)
        if not which:
            raise FileNotFoundError(
                f"Missing {tool}; run python3 scripts/setup-workbench.py install"
            )
        path = Path(which).resolve()
        if flag:
            rc = subprocess.run([path, flag], capture_output=True, text=True, timeout=10)
            lines = (rc.stdout + "\n" + rc.stderr).splitlines()
            output = next(
                (line.strip(" *") for line in lines if any(c.isdigit() for c in line)), None
            )
            if not output:
                raise ValueError(f"Could not read the version of {path}")
        else:
            with TemporaryDirectory() as directory:
                dest = Path(directory)
                (dest / "identify.pqi").write_text("SOLUTION 1\nEND\n")
                rc = subprocess.run(
                    [path, "identify.pqi", "identify.pqo", os.environ["PHREEQC_DATABASE"]],
                    cwd=dest,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=True,
                )
            match = re.search(r"PHREEQC-(\d+\.\d+\.\d+)", rc.stdout + rc.stderr)
            if not match or match[1] != versioned_source:
                raise ValueError(f"{path} does not report PHREEQC {versioned_source}")
            output = match[0]
        programs[tool] = {"path": str(path), "version": output, "sha256": fingerprint(path)}
    database = Path(os.environ["PHREEQC_DATABASE"])
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "programs": programs,
        "packages": {
            p: version(p)
            for p in (
                "cadquery",
                "gmsh",
                "CoolProp",
                "numpy",
                "scipy",
                "cvc5",
                "sympy",
                "jsonschema",
                "kernal",
            )
        },
        "phreeqc_source": {"version": release["version"], "sha256": release["sha256"]},
        "phreeqc_database": {"path": str(database), "sha256": fingerprint(database)},
        "uv_lock_sha256": fingerprint(ROOT / "uv.lock"),
        "benchmark_manifest_sha256": fingerprint(WORKBENCH_ROOT / "benchmarks/sources.json"),
    }
