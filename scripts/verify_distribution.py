"""Build and check the wheel and source distribution from outside the checkout."""

import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    with TemporaryDirectory(prefix="kernal-distribution-") as temporary:
        directory = Path(temporary)
        archives = directory / "archives"
        subprocess.run(["uv", "build", "--out-dir", archives], cwd=ROOT, check=True)
        (source_archive,) = archives.glob("*.tar.gz")
        (wheel,) = archives.glob("*.whl")
        source_tree = directory / "source"
        with tarfile.open(source_archive) as archive:
            archive.extractall(source_tree, filter="data")
        (source,) = source_tree.iterdir()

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
        for script in ("acceptance.py", "accept_projects.py"):
            command = [python, source / "scripts" / script, "--bin-dir", python.parent]
            if script == "accept_projects.py":
                command.extend(["--output", directory / "wheel-projects"])
            subprocess.run(command, cwd=directory, env=env, check=True)

        # The workbench is delivered with the source and needs the local engineering tools.
        subprocess.run(
            ["uv", "sync", "--locked", "--group", "lab"], cwd=source, env=env, check=True
        )
        subprocess.run(
            [source / ".venv/bin/python", "scripts/setup-workbench.py", "doctor"],
            cwd=source,
            env=env,
            check=True,
        )


if __name__ == "__main__":
    main()
