"""Build and check the wheel and source distribution from outside the checkout."""

from collections import Counter
import argparse
import json
import hashlib
import os
from pathlib import Path
from shutil import copytree, ignore_patterns
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def source_inventory(tree):
    """Expected archive paths and original bytes, independently of setuptools' file list."""
    wheel = {}
    sdist = {}
    package = tree / "src/noema"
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
        "docs": ("**/*.md", "**/*.svg"),
        "tests": ("**/*.py", "**/*.md"),
    }.items():
        for pattern in patterns:
            for path in (tree / directory).glob(pattern):
                if path.is_file():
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


def verify_installation(python, expected_files, directory):
    expected = {name: hashlib.sha256(content).hexdigest()
                for name, content in expected_files.items()}
    selected = directory / "expected-installed-files.json"
    selected.write_text(json.dumps(expected, sort_keys=True) + "\n")
    script = """
import hashlib, importlib, json, pathlib, sys
expected = json.loads(pathlib.Path(sys.argv[1]).read_bytes())
prefix = pathlib.Path(sys.prefix).resolve()
package = importlib.import_module('noema')
root = pathlib.Path(package.__file__).resolve().parent.parent
assert root.is_relative_to(prefix), (root, prefix)
actual = {}
for relative, checksum in expected.items():
    path = root / relative
    assert hashlib.sha256(path.read_bytes()).hexdigest() == checksum, relative
    if relative.endswith('.py'):
        name = relative[:-3].replace('/', '.')
        if name.endswith('.__init__'):
            name = name[:-9]
        module = importlib.import_module(name)
        loaded = pathlib.Path(module.__file__).resolve()
        assert loaded == path.resolve(), (name, loaded, path)
        actual[name] = str(loaded)
print(json.dumps({'prefix': str(prefix), 'modules': actual, 'files': expected}, sort_keys=True))
"""
    result = subprocess.run([python, "-I", "-B", "-c", script, selected],
                            cwd=directory, capture_output=True, text=True, check=True)
    record = json.loads(result.stdout)
    (directory / "installed-imports.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def verify(directory, root, wheelhouse=None):
    directory = Path(directory)
    # Include current uncommitted sources, starting with fresh backend build metadata.
    tree = directory / "checkout"
    copytree(
        root,
        tree,
        ignore=ignore_patterns(
            ".*", "build", "dist", "*.egg-info", "*.dist-info", "__pycache__", "*.py[cod]"
        ),
    )
    inventory = source_inventory(tree)
    archives = directory / "archives"
    if wheelhouse is None:
        subprocess.run(["uv", "build", "--out-dir", archives], cwd=tree, check=True)
    else:
        build_env = directory / "build-env"
        subprocess.run(["uv", "venv", "--python", sys.executable, build_env], check=True)
        subprocess.run([
            "uv", "pip", "install", "--python", build_env / "bin/python",
            "--no-index", "--find-links", wheelhouse,
            "setuptools==80.9.0", "wheel==0.45.1",
        ], check=True)
        archives.mkdir()
        for operation in ("build_sdist", "build_wheel"):
            subprocess.run([
                build_env / "bin/python", "-I", "-B", "-c",
                "from setuptools.build_meta import " + operation + "; "
                "import sys; " + operation + "(sys.argv[1])",
                str(archives.resolve()),
            ], cwd=tree, check=True)
    (source_archive,) = archives.glob("*.tar.gz")
    (wheel,) = archives.glob("*.whl")
    source = verify_archives(source_archive, wheel, inventory, directory / "source")

    requirements = directory / "runtime.txt"
    export = ["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--no-hashes",
              "--output-file", requirements]
    if wheelhouse is not None:
        export.append("--offline")
    subprocess.run(export, cwd=source, stdout=subprocess.DEVNULL, check=True)
    wheel_venv = directory / "wheel-env"
    subprocess.run(["uv", "venv", "--python", sys.executable, wheel_venv], check=True)
    python = wheel_venv / "bin/python"
    installation = ["uv", "pip", "install", "--python", python, "-r", requirements, wheel]
    if wheelhouse is not None:
        installation.extend(["--no-index", "--find-links", wheelhouse])
    subprocess.run(installation, check=True)
    verify_installation(python, inventory[1], directory)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    subprocess.run(
        [
            "unshare", "-Urn", "--", python, "-I", "-B",
            source / "tests" / "release" / "acceptance.py",
            "--bin-dir", python.parent,
            "--directory", directory / "acceptance",
            "--expected-prefix", wheel_venv,
        ],
        cwd=directory, env=env, check=True,
    )
    print("Installed MCP acceptance passed in an isolated network namespace.")
    summary = {"passed": True, "source": str(root), "wheel": str(wheel),
               "sdist": str(source_archive), "python": str(python),
               "wheelhouse": str(wheelhouse) if wheelhouse is not None else None}
    (directory / "distribution.json").write_text(json.dumps(summary, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--wheelhouse", type=Path)
    args = parser.parse_args()
    wheelhouse = args.wheelhouse.resolve() if args.wheelhouse is not None else None
    if args.directory is not None:
        args.directory.mkdir(parents=True, exist_ok=False)
        verify(args.directory.resolve(), args.source_root.resolve(), wheelhouse)
    else:
        with TemporaryDirectory(prefix="noema-distribution-") as temporary:
            verify(Path(temporary), args.source_root.resolve(), wheelhouse)


if __name__ == "__main__":
    main()
