"""Replay trusted KiCad demo rules, rectifier simulation, and a freestanding ARM build."""

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def cmd(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True, timeout=60).stdout.strip()


def rules(demo, work):
    project = demo / "royalblue54L_feather/nfc_antenna/RoyalBlue54L-NFC-Antenna"
    checks = {}
    for scope, action, suffix in [("sch", "erc", "kicad_sch"), ("pcb", "drc", "kicad_pcb")]:
        input_file = project / f"{project.name}.{suffix}"
        out = work / f"{action}.json"
        args = ["kicad-cli", scope, action, "--severity-error", "--format", "json",
                "--exit-code-violations", "-o", out, input_file]
        result = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=60)
        if result.returncode not in (0, 5):
            raise RuntimeError(f"{action} tool error ({result.returncode}): {result.stderr}")
        report = json.loads(out.read_text())
        if action == "erc":
            violations = [v for sheet in report["sheets"] for v in sheet["violations"]]
        else:
            violations = report["violations"] + report["unconnected_items"] + report["schematic_parity"]
        findings = sorted((v["type"], v["severity"]) for v in violations)
        expected = 0 if action == "erc" else 5
        expected_findings = [] if action == "erc" else [("copper_edge_clearance", "error")] * 2
        if result.returncode != expected or findings != expected_findings:
            raise ValueError(f"{action}: unexpected findings for pinned demo {findings}")
        checks[action] = {"return_code": result.returncode, "findings": findings,
                          "source_sha256": hashlib.sha256(input_file.read_bytes()).hexdigest()}
    return checks


def rectifier(demo, work):
    source = demo / "simulation/rectifier/rectifier.kicad_sch"
    netlist = work / "rectifier.cir"
    cmd(["kicad-cli", "sch", "export", "netlist", "--format", "spice", "-o", netlist, source], work)
    worker = Path(__file__).resolve().with_name("spice_worker.py")
    result = json.loads(cmd([sys.executable, worker, netlist], work))
    result.update({"schematic_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                   "model_sha256": hashlib.sha256(source.with_name("diode.mod").read_bytes()).hexdigest()})
    return result


def firmware(work):
    source, elf = work / "sample.c", work / "sample.elf"
    source.write_text("volatile unsigned count;\nvoid reset(void) { for (;;) ++count; }\n")
    compiler = "arm-none-eabi-gcc"
    cmd([compiler, "-mcpu=cortex-m4", "-mthumb", "-ffreestanding", "-nostdlib", "-Os",
         "-Wl,--build-id=none,-e,reset,-Ttext=0x08000000", source, "-o", elf], work)
    raw = elf.read_bytes()
    kind, architecture = struct.unpack_from("<HH", raw, 16)
    address, = struct.unpack_from("<I", raw, 24)
    if raw[:6] != b"\x7fELF\x01\x01" or (kind, architecture, address) != (2, 40, 0x08000001):
        raise ValueError("Expected a little-endian ARM Thumb executable at 0x08000001")
    return {"compiler": cmd([compiler, "-dumpfullversion"], work), "entry": hex(address),
            "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


if __name__ == "__main__":
    demos = Path(os.environ.get("KICAD_DEMOS", "/usr/share/kicad/demos")).resolve()
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        print(json.dumps({"kicad": cmd(["kicad-cli", "version"], work),
                          "libngspice_package": cmd(["dpkg-query", "-W", "-f=${Version}", "libngspice0"], work),
                          "checks": rules(demos, work), "rectifier": rectifier(demos, work),
                          "firmware": firmware(work)}, indent=2))
