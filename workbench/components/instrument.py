"""Shared RC front end, 12-bit ADC and signed fixed-point calibration firmware."""

from __future__ import annotations

import base64
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
import hashlib
import math
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

VREF_UV = 3_300_000
ADC_MAX = 4095


def _run(args, work, *, timeout=60):
    process = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=timeout)
    if process.returncode:
        raise RuntimeError(
            f"{args[0]} exited {process.returncode}: {(process.stderr + process.stdout)[-2400:]}"
        )
    return process.stdout + process.stderr


def _schematic(resistance, capacitance):
    """Author a two-part KiCad sheet with embedded symbols; ground is the return net."""

    def uid(name):
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, "kernal.rc." + name))

    def embedded(kind):
        body = (
            "(rectangle (start -1.27 1) (end 1.27 -1) (stroke (width 0.2) (type default)) (fill (type none)))"
            if kind == "R"
            else "(polyline (pts (xy -0.25 1.27) (xy -0.25 -1.27)) (stroke (width 0.2) (type default)) (fill (type none))) "
            "(polyline (pts (xy 0.25 1.27) (xy 0.25 -1.27)) (stroke (width 0.2) (type default)) (fill (type none)))"
        )
        pin_length = 2.54 if kind == "R" else 3.56
        return f'''(symbol "Lab:{kind}" (in_bom yes) (on_board yes)
          (property "Reference" "{kind}" (at 0 3 0) (effects (font (size 1 1))))
          (property "Value" "{kind}" (at 0 -3 0) (effects (font (size 1 1))))
          (symbol "{kind}_0_1" {body})
          (symbol "{kind}_1_1"
            (pin passive line (at -3.81 0 0) (length {pin_length}) (name "~" (effects (font (size 1 1)))) (number "1" (effects (font (size 1 1)))))
            (pin passive line (at 3.81 0 180) (length {pin_length}) (name "~" (effects (font (size 1 1)))) (number "2" (effects (font (size 1 1)))))))'''

    def part(kind, value, x):
        return f'''(symbol (lib_id "Lab:{kind}") (at {x} 76.2 0) (unit 1) (in_bom yes) (on_board yes)
          (uuid "{uid(kind)}")
          (property "Reference" "{kind}1" (at {x} 72.39 0) (effects (font (size 1 1))))
          (property "Value" "{value:.12g}" (at {x} 80.01 0) (effects (font (size 1 1))))
          (instances (project "sensor" (path "/{uid("root")}" (reference "{kind}1") (unit 1)))))'''

    # Global labels preserve the SPICE node names across the exported sheet.
    def label(name, x):
        return f'''(global_label "{name}" (shape bidirectional) (at {x} 76.2 0)
          (effects (font (size 1 1)) (justify left)) (uuid "{uid(name)}"))'''

    return f'''(kicad_sch (version 20250114) (generator "kernal") (uuid "{uid("root")}") (paper "A4")
      (lib_symbols {embedded("R")} {embedded("C")})
      {part("R", resistance, 76.20)} {part("C", capacitance, 91.44)}
      (wire (pts (xy 80.01 76.2) (xy 87.63 76.2)) (stroke (width 0) (type default)) (uuid "{uid("wire")}"))
      {label("stimulus", 72.39)} {label("filtered", 80.01)} {label("return_node", 95.25)}
      (sheet_instances (path "/" (page "1"))))'''


def _netlist(work, resistance, capacitance):
    sheet = work / "sensor.kicad_sch"
    sheet.write_text(_schematic(resistance, capacitance))
    _run(
        [
            "kicad-cli",
            "sch",
            "export",
            "netlist",
            "--format",
            "spice",
            "-o",
            "sensor.cir",
            sheet.name,
        ],
        work,
    )
    text = (work / "sensor.cir").read_text()
    elements = {}
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0] in {"R1", "C1"}:
            elements[fields[0]] = set(fields[1:3])
    if elements != {"R1": {"stimulus", "filtered"}, "C1": {"filtered", "return_node"}}:
        raise ValueError(f"Unexpected exported RC topology: {elements}")
    return text


def _spice(work, resistance, capacitance, drive, times):
    original = _netlist(work, resistance, capacitance)
    # Keep the exported topology; add the excitation, reference and transient testbench.
    lines = [line for line in original.splitlines() if line.strip().lower() != ".end"]
    shortest_step = min(b - a for a, b in zip(times, times[1:]))
    max_step = shortest_step / 16
    # ngspice can round its end time just below the last requested sample.
    # PWL sources hold their final value, so sample inside the integration interval.
    stop_time = times[-1] + max_step
    commands = [
        "Vreturn return_node 0 0",
        f"Vinput stimulus 0 {drive}",
        ".options reltol=1e-7 abstol=1e-12 method=gear",
        f".tran {max_step:.14g} {stop_time:.14g} 0 {max_step:.14g}",
    ]
    # t=0 is the DC operating point. Query later knots in ngspice's own interpolation.
    for i, t in enumerate(times[1:], 1):
        commands.append(f".measure tran sample_{i} FIND v(filtered) AT={t:.14g}")
    (work / "transient.cir").write_text("\n".join(lines + commands + [".end", ""]))
    log = _run(["ngspice", "-b", "transient.cir"], work)
    measured = dict(
        (int(i), float(v)) for i, v in re.findall(r"^sample_(\d+)\s*=\s*(\S+)", log, re.M)
    )
    if set(measured) != set(range(1, len(times))):
        raise ValueError("Ngspice did not report every requested sample: " + log[-1400:])
    return original, [measured[i] for i in range(1, len(times))]


# The calibrator is compiled from these exact bytes for both targets. The target
# adapter supplies only the output stream and Cortex-M vector table.
FIRMWARE = r"""
#include <stdint.h>
#include "samples.h"

#ifdef __arm__
static int semihost(int op, const void *arg) {
    register int r0 __asm__("r0") = op;
    register const void *r1 __asm__("r1") = arg;
    __asm__ volatile ("bkpt 0xab" : "+r"(r0) : "r"(r1) : "memory");
    return r0;
}
static void emit(const char *line) { semihost(4, line); }
#else
#include <stdio.h>
static void emit(const char *line) { fputs(line, stdout); }
#endif

static int64_t nearest(int64_t numerator, int64_t denominator) {
    if (numerator < 0) return -((-numerator + denominator / 2) / denominator);
    return (numerator + denominator / 2) / denominator;
}
static void hex8(char *buffer, uint32_t n) {
    static const char digits[] = "0123456789abcdef";
    for (int i = 7; i >= 0; --i) {
        buffer[i] = digits[n & 15u];
        n >>= 4u;
    }
}
int main(void) {
    const int64_t reference = 3300000, maximum = 4095;
    for (unsigned i = 0; i < sizeof(samples_uv)/sizeof(samples_uv[0]); ++i) {
        int64_t uv = samples_uv[i];
        if (uv < 0) uv = 0;
        if (uv > reference) uv = reference;
        uint32_t code = (uint32_t)nearest(uv * maximum, reference);
        int32_t value = (int32_t)nearest(((int64_t)code * reference - zero_uv * maximum)
                                        * gain_milli_per_v, maximum * 1000000);
        char line[20];
        line[0] = 'S'; hex8(line+1, code); line[9] = ' ';
        hex8(line+10, (uint32_t)value); line[18] = '\n'; line[19] = '\0';
        emit(line);
    }
    return 0;
}
#ifdef __arm__
void reset(void) {
    int status = main();
    const uint32_t end[2] = {0x20026, (uint32_t)status};
    semihost(0x20, end);
    for (;;) {}
}
__attribute__((section(".vectors"),used))
static const uintptr_t vectors[] = {0x20010000, (uintptr_t)reset};
#endif
"""

LINKER = """ENTRY(reset)
MEMORY {
    FLASH (rx) : ORIGIN = 0x00000000, LENGTH = 256K
    RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 64K
}
SECTIONS {
    .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) } > FLASH
    .data : { *(.data*) } > RAM AT> FLASH
    .bss : { *(.bss*) *(COMMON) } > RAM
}
"""


def _decode_samples(log):
    result = []
    for code, reading in re.findall(r"^S([0-9a-f]{8}) ([0-9a-f]{8})$", log, re.M):
        value = int(reading, 16)
        if value >= 2**31:
            value -= 2**32
        result.append((int(code, 16), value))
    return result


def _rounded(fraction):
    """Nearest integer, with a half rounded away from zero."""
    return (1 if fraction >= 0 else -1) * math.floor(abs(fraction) + Fraction(1, 2))


def _reference(uv, zero, gain):
    code = _rounded(Fraction(min(max(uv, 0), VREF_UV) * ADC_MAX, VREF_UV))
    calibrated = (Fraction(code * VREF_UV, ADC_MAX) - zero) * Fraction(gain, 1_000_000)
    return code, _rounded(calibrated)


def _firmware(work, microvolts, zero, gain):
    if not 0 <= zero <= VREF_UV or not 0 < gain <= 100_000_000:
        raise ValueError("Calibration offset/gain exceeds the signed fixed-point range")
    (work / "samples.h").write_text(
        "static const int32_t samples_uv[] = {" + ",".join(map(str, microvolts)) + "};\n"
        f"static const int64_t zero_uv = {zero}, gain_milli_per_v = {gain};\n"
    )
    (work / "instrument.c").write_text(FIRMWARE)
    (work / "memory.ld").write_text(LINKER)
    cflags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
    _run(["gcc", *cflags, "-o", "host", "instrument.c"], work)
    _run(
        [
            "arm-none-eabi-gcc",
            *cflags,
            "-mcpu=cortex-m3",
            "-mthumb",
            "-ffreestanding",
            "-nostdlib",
            "-Wl,--build-id=none",
            "-Tmemory.ld",
            "instrument.c",
            "-lgcc",
            "-o",
            "firmware.elf",
        ],
        work,
    )
    host = _decode_samples(_run([str(work / "host")], work))
    arm = _decode_samples(
        _run(
            [
                "qemu-system-arm",
                "-M",
                "lm3s6965evb",
                "-cpu",
                "cortex-m3",
                "-nographic",
                "-monitor",
                "none",
                "-serial",
                "none",
                "-semihosting-config",
                "enable=on,target=native",
                "-kernel",
                "firmware.elf",
            ],
            work,
        )
    )
    expected = [_reference(uv, zero, gain) for uv in microvolts]
    if host != expected or arm != expected:
        raise ValueError(
            f"Host, Cortex-M or exact arithmetic disagreed: {host[:5]}, {arm[:5]}, {expected[:5]}"
        )
    return arm, (work / "firmware.elf").read_bytes()


def _analytical(times, volts, tau):
    # Exact solution across a linearly ramped voltage input on each interval.
    result = [volts[0]]
    for i in range(1, len(times)):
        dt = times[i] - times[i - 1]
        rise = -math.expm1(-dt / tau)
        slope = (volts[i] - volts[i - 1]) / dt
        result.append(result[-1] + (volts[i - 1] - result[-1]) * rise + slope * (dt - tau * rise))
    return result


def _microvolts(volts):
    return int((Decimal(str(volts)) * 1_000_000).to_integral_value(rounding=ROUND_HALF_UP))


def run(inputs, parameters):
    signal = inputs["signal"]
    times = list(map(float, signal["time_s"]))
    volts = list(map(float, signal["voltage_v"]))
    resistance = float(signal["resistance_ohm"])
    capacitance = float(signal["capacitance_f"])
    zero, gain = signal["zero_uv"], signal["gain_milli_per_v"]
    if (
        len(times) != len(volts)
        or len(times) < 2
        or times[0] != 0
        or not all(math.isfinite(x) for x in (*times, *volts, resistance, capacitance))
        or any(b <= a for a, b in zip(times, times[1:]))
        or min(resistance, capacitance) <= 0
    ):
        raise ValueError(
            "RC simulation needs positive R/C and a finite voltage trace with increasing time from zero"
        )
    if type(zero) is not int or type(gain) is not int or not signal["unit"]:
        raise ValueError(
            "Calibration requires integer zero_uv, gain_milli_per_v and engineering unit"
        )
    if any(not 0 <= v <= VREF_UV / 1e6 for v in volts):
        raise ValueError("Input crosses the ADC rails")
    drive = "PWL(" + " ".join(f"{t:.14g} {v:.14g}" for t, v in zip(times, volts)) + ")"
    with tempfile.TemporaryDirectory(prefix="kernal-instrument-") as directory:
        work = Path(directory)
        netlist, samples = _spice(work, resistance, capacitance, drive, times)
        filtered = [volts[0], *samples]
        microvolts = list(map(_microvolts, filtered))
        result, elf = _firmware(work, microvolts, zero, gain)
        report = {
            "time_s": times,
            "input_v": volts,
            "filtered_v": filtered,
            "adc_code": [r[0] for r in result],
            "milli_units": [r[1] for r in result],
            "unit": signal["unit"],
            "adc_bits": 12,
            "vref_uv": VREF_UV,
            "zero_uv": zero,
            "gain_milli_per_v": gain,
            "resistance_ohm": resistance,
            "capacitance_f": capacitance,
            "rc_netlist": netlist,
            "cortex_m3_elf_sha256": hashlib.sha256(elf).hexdigest(),
            "cortex_m3_elf_base64": base64.b64encode(elf).decode("ascii"),
            "firmware_sha256": hashlib.sha256(FIRMWARE.encode()).hexdigest(),
        }
        return {"measurement": report}


def check(values, parameters):
    try:
        report = values["measurement"]
        times, volts, filtered = report["time_s"], report["input_v"], report["filtered_v"]
        if len(times) != len(volts) or len(times) != len(filtered) or len(times) < 2:
            return False
        analytic = _analytical(times, volts, report["resistance_ohm"] * report["capacitance_f"])
        if not all(
            math.isclose(v, e, abs_tol=0.0001, rel_tol=0.0004)
            for v, e in zip(filtered, analytic, strict=True)
        ):
            return False
        expected = [
            _reference(_microvolts(v), report["zero_uv"], report["gain_milli_per_v"])
            for v in filtered
        ]
        elf = base64.b64decode(report["cortex_m3_elf_base64"], validate=True)
        # The two ELF header bytes for e_machine identify EM_ARM on this little-endian target.
        return (
            elf[:6] == b"\x7fELF\x01\x01"
            and elf[18:20] == b"\x28\x00"
            and hashlib.sha256(elf).hexdigest() == report["cortex_m3_elf_sha256"]
            and report["vref_uv"] == VREF_UV
            and report["adc_bits"] == 12
            and expected == list(zip(report["adc_code"], report["milli_units"], strict=True))
        )
    except (ArithmeticError, KeyError, TypeError, ValueError):
        return False


def doctor():
    results = []
    with tempfile.TemporaryDirectory(prefix="kernal-rc-check-") as directory:
        work = Path(directory)
        for capacitance in [1e-6, 2e-6]:
            tau = 1000 * capacitance
            netlist, samples = _spice(
                work, 1000, capacitance, "PULSE(0 1 0 1n 1n 1 2)", [0, tau, 5 * tau]
            )
            error = abs(samples[0] - (1 - math.exp(-1)))
            if error > 0.001 or abs(samples[-1] - (1 - math.exp(-5))) > 0.001:
                raise ValueError(
                    f"RC step disagrees with analytical solution at tau={tau}: {samples}"
                )
            results.append(
                {
                    "tau_s": tau,
                    "voltage_at_tau_v": samples[0],
                    "error_v": error,
                    "netlist_sha256": hashlib.sha256(netlist.encode()).hexdigest(),
                }
            )
        uv = [-1, 0, 109999, 110000, 110001, VREF_UV, VREF_UV + 1]
        decoded, elf = _firmware(work, uv, 1_650_000, 1000)
        return {
            "rc_step": results,
            "adc_boundary_uv": uv,
            "decoded": decoded,
            "cortex_m3_elf_sha256": hashlib.sha256(elf).hexdigest(),
        }
