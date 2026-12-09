"""Build and check the wheel and source distribution from outside the checkout."""

from collections import Counter
import os
from pathlib import Path
from shutil import copytree, ignore_patterns
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def source_inventory(tree):
    """Expected archive paths and original bytes, independently of setuptools' file list."""
    wheel = {}
    sdist = {}
    package = tree / "src/kernal"
    external_pilot = tree / "docs/research/2026-12-09-external-ai"
    for path in package.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            wheel[path.relative_to(package.parent).as_posix()] = content
            sdist[path.relative_to(tree).as_posix()] = content

    for name in (
        "AGENTS.md",
        "CONTEXT.md",
        "MANIFEST.in",
        "README.md",
        "pyproject.toml",
        "uv.lock",
    ):
        sdist[name] = (tree / name).read_bytes()
    for directory, patterns in {
        "scripts": ("*.py",),
        "docs": ("**/*.md", "**/*.json"),
        "tests": ("**/*.py",),
    }.items():
        for pattern in patterns:
            for path in (tree / directory).glob(pattern):
                if path.is_file() and not path.is_relative_to(external_pilot):
                    sdist[path.relative_to(tree).as_posix()] = path.read_bytes()
    return sdist, wheel


def check_members(label, names, read, sources, generated):
    expected = sources.keys() | generated
    counts = Counter(names)
    missing = expected - counts.keys()
    extra = counts.keys() - expected
    duplicates = {name for name, count in counts.items() if count > 1}
    if missing or extra or duplicates:
        raise ValueError(
            f"{label} membership mismatch: missing={sorted(missing)}, "
            f"unexpected={sorted(extra)}, duplicates={sorted(duplicates)}"
        )
    for name, content in sources.items():
        if read(name) != content:
            raise ValueError(f"{label} differs from the source tree: {name}")
    print(
        f"{label}: verified {len(sources)} source files and {len(generated)} packaging files.",
        flush=True,
    )


def verify_archives(sdist_path, wheel_path, inventory, unpack_to):
    sdist_files, wheel_files = inventory
    project = tomllib.loads(sdist_files["pyproject.toml"].decode("utf-8"))["project"]
    name = project["name"]
    release = f"{name}-{project['version']}"
    egg_files = {
        "PKG-INFO",
        "SOURCES.txt",
        "dependency_links.txt",
        "entry_points.txt",
        "requires.txt",
        "top_level.txt",
    }
    metadata = {f"src/{name}.egg-info/{file}" for file in egg_files} | {"PKG-INFO", "setup.cfg"}
    with tarfile.open(sdist_path) as archive:
        names = []
        for member in archive:
            if member.isdir():
                continue
            if not member.isfile() or not member.name.startswith(release + "/"):
                raise ValueError(f"Unexpected sdist member: {member.name}")
            names.append(member.name.removeprefix(release + "/"))

        def read(name):
            with archive.extractfile(f"{release}/{name}") as stream:
                return stream.read()

        check_members("sdist", names, read, sdist_files, metadata)
        archive.extractall(unpack_to, filter="data")

    with ZipFile(wheel_path) as archive:
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        generated = {
            f"{release}.dist-info/{file}"
            for file in ("METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt")
        }
        check_members("wheel", names, archive.read, wheel_files, generated)
    return unpack_to / release


def main():
    with TemporaryDirectory(prefix="kernal-distribution-") as temporary:
        directory = Path(temporary)
        # Include current uncommitted sources, starting with fresh backend build metadata.
        tree = directory / "checkout"
        copytree(
            ROOT,
            tree,
            ignore=ignore_patterns(
                ".*", "build", "dist", "*.egg-info", "*.dist-info", "__pycache__", "*.py[cod]"
            ),
        )
        inventory = source_inventory(tree)
        archives = directory / "archives"
        subprocess.run(["uv", "build", "--out-dir", archives], cwd=tree, check=True)
        (source_archive,) = archives.glob("*.tar.gz")
        (wheel,) = archives.glob("*.whl")
        source = verify_archives(source_archive, wheel, inventory, directory / "source")

        # Resolve the wheel's dependencies from the release's own lockfile.
        requirements = directory / "runtime.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--no-hashes",
                "--output-file",
                requirements,
            ],
            cwd=source,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        wheel_venv = directory / "wheel-env"
        subprocess.run(["uv", "venv", "--python", sys.executable, wheel_venv], check=True)
        python = wheel_venv / "bin/python"
        subprocess.run(
            ["uv", "pip", "install", "--python", python, "-r", requirements, wheel], check=True
        )
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        # The installed client and its CLI/MCP children inherit a fresh Linux
        # network namespace. Only build and dependency installation use the host network.
        subprocess.run(
            [
                "unshare",
                "-Urn",
                "--",
                python,
                "-I",
                source / "scripts/acceptance.py",
                "--bin-dir",
                python.parent,
            ],
            cwd=directory,
            env=env,
            check=True,
        )
        print("Installed CLI and MCP acceptance passed in an isolated network namespace.")


if __name__ == "__main__":
    main()
