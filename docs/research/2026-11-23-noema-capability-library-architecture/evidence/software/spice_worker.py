"""Read one KiCad SPICE netlist and return waveform metrics using libngspice."""

import ctypes as ct
import ctypes.util
import json
import sys
from pathlib import Path


class VectorInfo(ct.Structure):
    _fields_ = [
        ("name", ct.c_char_p), ("type", ct.c_int), ("flags", ct.c_short),
        ("real", ct.POINTER(ct.c_double)), ("complex", ct.c_void_p), ("length", ct.c_int),
    ]


def main(netlist):
    lib = ct.CDLL(ctypes.util.find_library("ngspice") or "libngspice.so.0")
    callbacks = []
    errors = []

    def callback(signature, func):
        entry = ct.CFUNCTYPE(ct.c_int, *signature)(func)
        callbacks.append(entry)
        return ct.cast(entry, ct.c_void_p)

    def log_line(line, _identifier, _user):
        text = line.decode(errors="replace")
        if "error" in text.lower():
            errors.append(text)
        return 0

    def controlled_exit(status, immediate, quitting, identifier, user):
        errors.append(f"ngspice exit {status}")
        return 0

    ptr, integer, boolean = ct.c_void_p, ct.c_int, ct.c_bool
    lib.ngSpice_Init.argtypes = [ptr] * 7
    lib.ngSpice_Circ.argtypes = [ct.POINTER(ct.c_char_p)]
    lib.ngSpice_Command.argtypes = [ct.c_char_p]
    lib.ngGet_Vec_Info.argtypes = [ct.c_char_p]
    lib.ngGet_Vec_Info.restype = ct.POINTER(VectorInfo)
    status = lib.ngSpice_Init(
        callback([ct.c_char_p, integer, ptr], log_line), None,
        callback([integer, boolean, boolean, integer, ptr], controlled_exit),
        None, None, None, None,
    )
    lines = netlist.read_bytes().splitlines()
    circuit = (ct.c_char_p * (len(lines) + 1))(*lines, None)
    if status or lib.ngSpice_Circ(circuit) or lib.ngSpice_Command(b"run") or errors:
        raise RuntimeError(f"ngspice failed: {errors}")

    def vector(name):
        item = lib.ngGet_Vec_Info(name.encode())
        if not item or not item.contents.real or item.contents.length < 1:
            raise ValueError(f"Missing real output vector: {name}")
        return item.contents.real[:item.contents.length]

    time = vector("time")
    source = vector("v(/signal_in)")
    output = vector("v(/rect_out)")
    if not (len(source) == len(output) == len(time) > 9000 and abs(time[-1] - 0.010) < 1e-9):
        raise ValueError("Unexpected transient sampling")
    if not (-1.01 <= min(source) < -0.98 and 0.98 < max(source) <= 1.01 and 0.35 < max(output) < 0.45):
        raise ValueError("Bad input or rectifier output amplitude")
    print(json.dumps({"samples": len(time), "end_s": time[-1], "source_min_v": min(source),
                      "source_max_v": max(source), "rectified_peak_v": max(output)}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
