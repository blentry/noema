"""Elastic cantilever, bonded top-surface gauge and quarter-bridge weighing circuit.

Geometry is in mm, forces in N, elastic modulus in MPa and output mass in g.
Small deflections, linear isotropic elasticity, a point load at the tip and
an ideal instrumentation amplifier apply to this software case.
"""

from __future__ import annotations

from hashlib import sha256
import importlib.metadata
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


def _positive(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Expected a finite positive physical parameter")
    return value


def geometry(inputs, parameters):
    import cadquery as cq

    beam = inputs["beam"]
    dims = [_positive(beam[key]) for key in ("length_mm", "width_mm", "height_mm")]
    poisson = float(beam["poisson"])
    if not math.isfinite(poisson) or not -1.0 < poisson < 0.5:
        raise ValueError("Isotropic Poisson ratio must be between -1 and 0.5")
    _positive(beam["young_mpa"])
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "cantilever.step"
        solid = cq.Workplane("XY").box(*dims, centered=(False, True, True))
        cq.exporters.export(solid, str(path))
        step = path.read_bytes()
        step = re.sub(rb"(FILE_NAME\('[^']*',')[^']*(')", rb"\g<1>1970-01-01T00:00:00\2", step)
        step = re.sub(
            rb"Open CASCADE STEP translator 7\.9 [0-9]+", b"Open CASCADE STEP translator 7.9", step
        )
        return {"step": step}


def _point_node(nodes, point):
    tag, xyz = min(nodes, key=lambda pair: math.dist(pair[1], point))
    if math.dist(xyz, point) > 1e-5:
        raise ValueError(f"The structured mesh has no gauge or tip node at {point}")
    return int(tag)


def _mesh(step_path, beam, size, work):
    import gmsh

    length, height = beam["length_mm"], beam["height_mm"]
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.open(str(step_path))
        for _, tag in gmsh.model.getEntities(1):
            distance = gmsh.model.occ.getMass(1, tag)
            gmsh.model.mesh.setTransfiniteCurve(tag, max(2, round(distance / size)) + 1)
        for _, tag in gmsh.model.getEntities(2):
            gmsh.model.mesh.setTransfiniteSurface(tag)
            gmsh.model.mesh.setRecombine(2, tag)
        volumes = gmsh.model.getEntities(3)
        if len(volumes) != 1:
            raise ValueError("Expected one cantilever solid")
        volume = volumes[0][1]
        gmsh.model.mesh.setTransfiniteVolume(volume)
        group = gmsh.model.addPhysicalGroup(3, [volume])
        gmsh.model.setPhysicalName(3, group, "beam")
        gmsh.option.setNumber("Mesh.SecondOrderIncomplete", 1)
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.setOrder(2)
        tags, coordinates, _ = gmsh.model.mesh.getNodes()
        nodes = list(zip(tags, coordinates.reshape(-1, 3), strict=True))
        tip = _point_node(nodes, (length, 0, 0))
        gauges = [_point_node(nodes, (x, 0, height / 2)) for x in beam["gauge_x_mm"]]
        fixed = sorted(int(tag) for tag, xyz in nodes if abs(xyz[0]) < 1e-6)
        count = sum(len(ids) for ids in gmsh.model.mesh.getElements(3, volume)[1])
        inp = work / "mesh.inp"
        gmsh.write(str(inp))
    finally:
        gmsh.finalize()

    lines = []
    keep = False
    for line in inp.read_text().splitlines():
        if line.startswith("*"):
            header = line.upper()
            keep = header == "*NODE" or header.startswith("*ELEMENT, TYPE=C3D20,")
            if keep and header.startswith("*ELEMENT"):
                line = "*ELEMENT, TYPE=C3D20, ELSET=BEAM"
        if keep:
            lines.append(line)
    if not any("ELSET=BEAM" in line for line in lines) or not fixed:
        raise ValueError("No quadratic brick elements or clamped nodes")
    lines.append("*NSET,NSET=ROOT")
    for i in range(0, len(fixed), 12):
        lines.append(",".join(map(str, fixed[i : i + 12])))
    lines.extend(["*NSET,NSET=READOUT", ",".join(map(str, [tip, *gauges]))])
    return {
        "size_mm": size,
        "elements": count,
        "tip_node": tip,
        "gauge_nodes": gauges,
        "geometry_deck": "\n".join(lines) + "\n",
    }


def mesh(inputs, parameters):
    beam = inputs["beam"]
    start, end = beam["gauge_x_mm"]
    if not 0 < start < end < beam["length_mm"]:
        raise ValueError("The axial gauge span must be inside the beam")
    coarse, fine = beam["mesh_sizes_mm"]
    if not 0 < fine < coarse:
        raise ValueError("Supply decreasing coarse and fine mesh sizes")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        step = work / "cantilever.step"
        step.write_bytes(inputs["step"])
        return {
            "meshes": {
                "step_sha256": sha256(inputs["step"]).hexdigest(),
                "gmsh": importlib.metadata.version("gmsh"),
                "meshes": [_mesh(step, beam, s, work) for s in (coarse, fine)],
            }
        }


def _responses(model, beam, loads, work):
    masses = loads["grams"]
    tip = model["tip_node"]
    left, right = model["gauge_nodes"]
    gauge_length = beam["gauge_x_mm"][1] - beam["gauge_x_mm"][0]
    modulus = _positive(beam["young_mpa"])
    deck = [
        "*MATERIAL,NAME=STEEL",
        "*ELASTIC",
        f"{modulus},{beam['poisson']}",
        "*SOLID SECTION,ELSET=BEAM,MATERIAL=STEEL",
        "*BOUNDARY",
        "ROOT,1,3",
    ]
    for mass in masses:
        force = loads["load_direction"] * mass * loads["gravity_m_s2"] / 1000.0
        deck.extend(
            [
                "*STEP",
                "*STATIC",
                "*CLOAD,OP=NEW",
                f"{tip},3,{force}",
                "*NODE PRINT,NSET=READOUT",
                "U",
                "*END STEP",
            ]
        )
    (work / "scale.inp").write_text(model["geometry_deck"] + "\n".join(deck) + "\n")
    process = subprocess.run(
        [os.environ.get("CCX", "ccx"), "-i", "scale"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=120,
        env=dict(os.environ, OMP_NUM_THREADS="1"),
    )
    if process.returncode or "Job finished" not in process.stdout:
        raise RuntimeError(f"CalculiX failed: {process.stdout[-2000:]} {process.stderr[-1000:]}")
    blocks = re.split(
        r"displacements\s+\([^)]*\)\s+for set READOUT and time[^\n]*",
        (work / "scale.dat").read_text(),
        flags=re.I,
    )[1:]
    if len(blocks) != len(masses):
        raise ValueError("Missing CalculiX load step records")
    rows = []
    for mass, block in zip(masses, blocks, strict=True):
        displacements = {}
        for line in block.splitlines():
            fields = line.split()
            if len(fields) == 4 and fields[0].isdigit():
                displacements[int(fields[0])] = list(map(float, fields[1:]))
        ux1, ux2 = displacements[left][0], displacements[right][0]
        rows.append(
            {
                "mass_g": mass,
                "tip_z_mm": displacements[tip][2],
                "gauge_strain": (ux2 - ux1) / gauge_length,
            }
        )
    version = re.search(r"CalculiX Version ([\d.]+)", process.stdout)
    return {
        "mesh_size_mm": model["size_mm"],
        "elements": model["elements"],
        "calculix": version[1] if version else "unknown",
        "rows": rows,
    }


def deformation(inputs, parameters):
    beam, sweep = inputs["beam"], inputs["loads"]
    if sweep["load_direction"] not in (-1, 1):
        raise ValueError("Load direction must choose positive or negative z")
    grams = sweep["grams"]
    if (
        len(grams) < 3
        or min(grams) != 0
        or max(grams) <= 0
        or len(set(grams)) < 3
        or not all(math.isfinite(g) and g >= 0 for g in grams)
    ):
        raise ValueError("A sweep needs distinct nonnegative tare, span and intermediate loads")
    _positive(sweep["gravity_m_s2"])
    length = beam["length_mm"]
    rigidity = beam["young_mpa"] * beam["width_mm"] * beam["height_mm"] ** 3 / 12
    max_force = max(grams) * sweep["gravity_m_s2"] / 1000
    predicted_ratio = max_force * length**2 / (3 * rigidity)
    # At w/L <= 0.05 the Euler–Bernoulli tip slope is <= 0.075 rad;
    # dropping the slope term in the curvature changes it by less than 1%.
    response = []
    if predicted_ratio <= 0.05:
        with TemporaryDirectory() as tmp:
            response = [_responses(m, beam, sweep, Path(tmp)) for m in inputs["meshes"]["meshes"]]
    return {
        "bending": {
            "beam": beam,
            "gravity_m_s2": sweep["gravity_m_s2"],
            "step_sha256": inputs["meshes"]["step_sha256"],
            "small_deflection": {"predicted_tip_over_length": predicted_ratio, "limit": 0.05},
            "resolutions": response,
        }
    }


def _beam_oracle(data):
    """Euler–Bernoulli bending with a tensile top face under a downward tip load."""
    beam = data["beam"]
    length, width, height = (beam[key] for key in ("length_mm", "width_mm", "height_mm"))
    rigidity = beam["young_mpa"] * width * height**3 / 12.0
    gauge_x = sum(beam["gauge_x_mm"]) / 2.0
    if len(data["resolutions"]) != 2:
        return False
    coarse, fine = data["resolutions"]
    if coarse["elements"] >= fine["elements"] or len(coarse["rows"]) != len(fine["rows"]):
        return False
    for a, b in zip(coarse["rows"], fine["rows"], strict=True):
        force = b["mass_g"] * data["gravity_m_s2"] / 1000
        tip = -force * length**3 / (3 * rigidity)
        if max(abs(tip), abs(a["tip_z_mm"]), abs(b["tip_z_mm"])) > 0.05 * length:
            return False
        strain = force * (length - gauge_x) * height / (2 * rigidity)
        for label, ref in [("tip_z_mm", tip), ("gauge_strain", strain)]:
            if not (
                math.isclose(b[label], ref, rel_tol=0.05, abs_tol=1e-12)
                and math.isclose(a[label], b[label], rel_tol=0.03, abs_tol=1e-12)
            ):
                return False
    return True


def _circuit(config, strains):
    """Solve one static quarter bridge per load with a shared voltage reference."""
    r, gf, v, gain, offset = (
        config[k]
        for k in ("resistance_ohm", "gauge_factor", "excitation_v", "amplifier_gain", "offset_v")
    )
    polarity = config["bridge_polarity"]
    if polarity not in (-1, 1):
        raise ValueError("Bridge polarity must select one wiring direction")
    for value in (r, gf, v, gain):
        _positive(value)
    deck = [
        "Bonded strain gauge quarter bridges",
        f"Vs supply 0 {v}",
        f"Voffset bias 0 {offset}",
        f"Rref_top supply ref {r}",
        f"Rref_base ref 0 {r}",
    ]
    names = []
    for index, strain in enumerate(strains):
        node = f"strain{index}"
        high, low = (node, "ref") if polarity == 1 else ("ref", node)
        name = f"out{index}"
        deck.extend(
            [
                f"Rtop{index} supply {node} {r}",
                f"Rg{index} {node} 0 {r * (1 + gf * strain)}",
                f"E{index} {name} bias {high} {low} {gain}",
            ]
        )
        names.append(name)
    deck.extend(
        [
            ".control",
            "set numdgt=14",
            "set wr_singlescale",
            "op",
            "wrdata levels.txt " + " ".join("v(" + n + ")" for n in names),
            "quit",
            ".endc",
            ".end",
        ]
    )
    with TemporaryDirectory() as temp:
        work = Path(temp)
        circuit = "\n".join(deck) + "\n"
        (work / "scale.cir").write_text(circuit)
        res = subprocess.run(
            ["ngspice", "-b", "scale.cir"], cwd=work, capture_output=True, text=True, timeout=30
        )
        if res.returncode or not (work / "levels.txt").is_file():
            raise RuntimeError(f"ngspice bridge failed: {res.stdout[-1200:]} {res.stderr[-800:]}")
        levels = list(map(float, (work / "levels.txt").read_text().split()[1:]))
        if len(levels) != len(strains):
            raise ValueError("Missing SPICE voltage output")
    return circuit, levels


def bridge(inputs, parameters):
    bending, config = inputs["bending"], inputs["wiring"]
    rows = bending["resolutions"][-1]["rows"]
    circuit, levels = _circuit(config, [r["gauge_strain"] for r in rows])
    masses = [row["mass_g"] for row in rows]
    calibration = config["calibration_g"]
    if (
        len(calibration) != 2
        or calibration[0] != 0
        or calibration[1] <= 0
        or any(x not in masses for x in calibration)
    ):
        raise ValueError("Provide an in-sweep zero tare and a positive span load")
    i0, i1 = masses.index(calibration[0]), masses.index(calibration[1])
    zero = levels[i0]
    span = levels[i1] - zero
    if abs(span) < 1e-12:
        raise ValueError("Missing bridge span")
    # Preserve the defined positive mass direction. A reversed bridge is
    # retained as an execution artifact, then rejected by the independent check.
    gain = round((calibration[1] - calibration[0]) * 1000.0 / abs(span))
    dwell = _positive(config["dwell_s"])
    times, volts = [], []
    for i, level in enumerate(levels):
        times.extend([(i + f) * dwell for f in (0, 0.9)])
        volts.extend([level, level])
    return {
        "signal": {
            "time_s": times,
            "voltage_v": volts,
            "resistance_ohm": config["filter_r_ohm"],
            "capacitance_f": config["filter_c_f"],
            "zero_uv": round(zero * 1e6),
            "gain_milli_per_v": gain,
            "unit": "g",
        },
        "bridge_result": {
            "wiring": config,
            "levels_v": levels,
            "rows": rows,
            "calibration_g": list(calibration),
            "circuit": circuit,
        },
    }


def _bridge_oracle(result):
    config = result["wiring"]
    for row, level in zip(result["rows"], result["levels_v"], strict=True):
        dr = config["gauge_factor"] * row["gauge_strain"]
        expected = config["offset_v"] + config["amplifier_gain"] * config["excitation_v"] * dr / (
            4 + 2 * dr
        )
        if not math.isclose(level, expected, rel_tol=1e-8, abs_tol=1e-9):
            return False
    return True


def weigh(inputs, parameters):
    adc, result = inputs["measurement"], inputs["bridge_result"]
    bending = inputs["bending"]
    if adc["unit"] != "g" or len(adc["milli_units"]) != 2 * len(result["rows"]):
        raise ValueError("Unexpected weighing ADC record")
    predicted = [v / 1000 for v in adc["milli_units"][1::2]]
    observations = [
        {"reference_g": row["mass_g"], "measured_g": mass, "error_g": mass - row["mass_g"]}
        for row, mass in zip(result["rows"], predicted, strict=True)
    ]
    return {
        "scale_report": {
            "observations": observations,
            "calibration_g": result["calibration_g"],
            "load_tolerance_g": result["wiring"]["load_tolerance_g"],
            "fine_mesh_elements": bending["resolutions"][-1]["elements"],
            "fine_tip_z_mm": [r["tip_z_mm"] for r in result["rows"]],
            "fine_gauge_strain": [r["gauge_strain"] for r in result["rows"]],
            "bridge_levels_v": result["levels_v"],
            "adc_codes": adc["adc_code"][1::2],
        }
    }


def check(values, parameters):
    stage = parameters["stage"]
    if stage == "geometry":
        value = values["step"]
        return value.startswith(b"ISO-10303-21;") and b"MANIFOLD_SOLID_BREP" in value
    if stage == "mesh":
        coarse, fine = values["meshes"]["meshes"]
        return 0 < coarse["elements"] < fine["elements"] and all(
            "*ELEMENT, TYPE=C3D20" in m["geometry_deck"] for m in (coarse, fine)
        )
    if stage == "deformation":
        return _beam_oracle(values["bending"])
    if stage == "bridge":
        return _bridge_oracle(values["bridge_result"]) and all(
            0 <= v <= 3.3 for v in values["signal"]["voltage_v"]
        )
    if stage == "weigh":
        report = values["scale_report"]
        calibration = report["calibration_g"]
        holdout = [row for row in report["observations"] if row["reference_g"] not in calibration]
        tolerance = _positive(report["load_tolerance_g"])
        return bool(holdout) and all(
            abs(row["measured_g"] - row["reference_g"]) <= tolerance
            for row in report["observations"]
        )
    return None


def doctor():
    """Exercise STEP exchange, mesh refinement, FEA readout and static SPICE bridges."""
    beam = {
        "length_mm": 100.0,
        "width_mm": 10.0,
        "height_mm": 10.0,
        "gauge_x_mm": [40, 60],
        "mesh_sizes_mm": [5, 2.5],
        "young_mpa": 210000.0,
        "poisson": 0.3,
    }
    loads = {"grams": [0, 1000, 400], "gravity_m_s2": 9.80665, "load_direction": -1}
    step = geometry({"beam": beam}, {})
    if not check(step, {"stage": "geometry"}):
        raise ValueError("Invalid STEP solid")
    meshes = mesh({"beam": beam, **step}, {})
    if not check(meshes, {"stage": "mesh"}):
        raise ValueError("Invalid coarse/fine mesh")
    bending = deformation({"beam": beam, "loads": loads, **meshes}, {})
    if not check(bending, {"stage": "deformation"}):
        raise ValueError("Beam is outside its analytical or refinement tolerance")
    reversed_load = deformation(
        {"beam": beam, "loads": dict(loads, load_direction=1), **meshes}, {}
    )["bending"]
    if _beam_oracle(reversed_load):
        raise ValueError("The upward load negative control was not detected")
    circuit, levels = _circuit(
        {
            "resistance_ohm": 350,
            "gauge_factor": 2,
            "excitation_v": 5,
            "amplifier_gain": 12000,
            "offset_v": 1.5,
            "bridge_polarity": 1,
        },
        [0.0, 1e-5],
    )
    if not math.isclose(levels[1], 1.5 + 60000 * 2e-5 / (4 + 4e-5), abs_tol=1e-8):
        raise ValueError("SPICE bridge disagrees with divider calculation")
    reversed_circuit, reversed_levels = _circuit(
        {
            "resistance_ohm": 350,
            "gauge_factor": 2,
            "excitation_v": 5,
            "amplifier_gain": 12000,
            "offset_v": 1.5,
            "bridge_polarity": -1,
        },
        [0.0, 1e-5],
    )
    if _bridge_oracle(
        {
            "wiring": {
                "resistance_ohm": 350,
                "gauge_factor": 2,
                "excitation_v": 5,
                "amplifier_gain": 12000,
                "offset_v": 1.5,
            },
            "rows": [{"gauge_strain": 0.0}, {"gauge_strain": 1e-5}],
            "levels_v": reversed_levels,
        }
    ):
        raise ValueError("The reversed bridge negative control was not detected")
    data = bending["bending"]
    return {
        "cadquery": importlib.metadata.version("cadquery"),
        "gmsh": meshes["meshes"]["gmsh"],
        "calculix": data["resolutions"][-1]["calculix"],
        "meshes": data["resolutions"],
        "step_sha256": data["step_sha256"],
        "bridge_v": levels,
        "bridge_netlist_sha256": sha256(circuit.encode()).hexdigest(),
        "reversed_bridge_netlist_sha256": sha256(reversed_circuit.encode()).hexdigest(),
        "negative_controls": {"upward_force": "detected", "reversed_bridge": "detected"},
    }
