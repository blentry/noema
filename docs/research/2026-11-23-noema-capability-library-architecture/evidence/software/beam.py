"""Verify a small-deflection cantilever using STEP, quadratic solids and a tip load."""

import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

import cadquery as cq
import gmsh


LENGTH, WIDTH, HEIGHT = 100.0, 10.0, 10.0  # mm
YOUNG, POISSON, LOAD = 210000.0, 0.3, 1.0  # MPa, dimensionless, N


def solve(step_file, work, size):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.open(str(step_file))
        # Recombine six structured STEP faces into all-hex quadratic solids.
        for _, line in gmsh.model.getEntities(1):
            length = gmsh.model.occ.getMass(1, line)
            gmsh.model.mesh.setTransfiniteCurve(line, round(length / size) + 1)
        for _, face in gmsh.model.getEntities(2):
            gmsh.model.mesh.setTransfiniteSurface(face)
            gmsh.model.mesh.setRecombine(2, face)
        volumes = gmsh.model.getEntities(3)
        if len(volumes) != 1:
            raise ValueError("Expected one beam solid")
        volume = volumes[0][1]
        gmsh.model.mesh.setTransfiniteVolume(volume)
        # Physical groups give meaning to the load and support surfaces.
        face_tags = {}
        for label, x in [("root", 0.0), ("tip", LENGTH)]:
            selected = [tag for _, tag in gmsh.model.getEntities(2)
                        if math.isclose(gmsh.model.occ.getCenterOfMass(2, tag)[0], x, abs_tol=1e-6)]
            if len(selected) != 1:
                raise ValueError(f"Ambiguous STEP surface for {label}")
            group = gmsh.model.addPhysicalGroup(2, selected)
            gmsh.model.setPhysicalName(2, group, label)
            face_tags[label] = group
        group = gmsh.model.addPhysicalGroup(3, [volume])
        gmsh.model.setPhysicalName(3, group, "solid")
        gmsh.option.setNumber("Mesh.SecondOrderIncomplete", 1)
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.setOrder(2)
        gmsh.write(str(work / "mesh.inp"))
        faces = {label: gmsh.model.mesh.getNodesForPhysicalGroup(2, group)
                 for label, group in face_tags.items()}
        # Nearest-to-center nodes exist on the even subdivisions used below.
        tags, xyz = faces["tip"]
        tip = min(zip(tags, xyz.reshape(-1, 3)), key=lambda pair: pair[1][1]**2 + pair[1][2]**2)
        if max(abs(tip[1][1]), abs(tip[1][2])) > 1e-5:
            raise ValueError("Missing tip center node")
        root_tags = sorted(map(int, faces["root"][0]))
        count = sum(len(ids) for ids in gmsh.model.mesh.getElements(3, volume)[1])
    finally:
        gmsh.finalize()

    # Keep only volume elements. Gmsh also exports 2-D physical surfaces.
    lines = []
    keep = False
    for line in (work / "mesh.inp").read_text().splitlines():
        if line.startswith("*"):
            key = line.upper()
            keep = key == "*NODE" or key.startswith("*ELEMENT, TYPE=C3D20,")
            if keep and key.startswith("*ELEMENT"):
                line = "*ELEMENT,TYPE=C3D20,ELSET=BEAM"
        if keep:
            lines.append(line)
    lines.append("*NSET,NSET=ROOT")
    for start in range(0, len(root_tags), 12):
        lines.append(",".join(str(value) for value in root_tags[start:start+12]))
    lines.extend(["*NSET,NSET=TIP", str(tip[0]), "*MATERIAL,NAME=STEEL", "*ELASTIC",
                  f"{YOUNG},{POISSON}", "*SOLID SECTION,ELSET=BEAM,MATERIAL=STEEL",
                  "*BOUNDARY", "ROOT,1,3", "*STEP", "*STATIC", "*CLOAD", f"{tip[0]},3,{-LOAD}",
                  "*NODE PRINT,NSET=TIP", "U", "*END STEP"])
    (work / "beam.inp").write_text("\n".join(lines) + "\n")
    ccx = os.environ.get("CCX", "ccx")
    result = subprocess.run([ccx, "-i", "beam"], cwd=work, text=True, capture_output=True, timeout=120)
    if result.returncode or "Job finished" not in result.stdout:
        raise RuntimeError(f"ccx failure ({result.returncode}): {result.stdout[-1600:]} {result.stderr[-1200:]}")
    displacement = (work / "beam.dat").read_text()
    match = re.search(rf"^\s*{tip[0]}\s+[-+0-9.E]+\s+[-+0-9.E]+\s+([-+0-9.E]+)", displacement, re.M)
    if not match:
        raise ValueError("Missing CalculiX displacement")
    version = re.search(r"CalculiX Version ([\d.]+)", result.stdout)
    if not version:
        raise ValueError("Missing solver identification")
    return {"mesh_size_mm": size, "solid_elements": count, "tip_z_mm": float(match[1]),
            "calculix": version[1]}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        step = work / "beam.step"
        solid = cq.Workplane("XY").box(LENGTH, WIDTH, HEIGHT, centered=(False, True, True))
        cq.exporters.export(solid, str(step))
        meshes = [solve(step, work, size) for size in (5.0, 2.5)]
        reference = -LOAD * LENGTH**3 / (3 * YOUNG * (WIDTH * HEIGHT**3 / 12))
        relative_error = abs(meshes[-1]["tip_z_mm"] / reference - 1)
        refinement_change = abs(meshes[-1]["tip_z_mm"] - meshes[0]["tip_z_mm"]) / abs(reference)
        if relative_error > 0.05 or refinement_change > 0.03:
            raise ValueError(f"Beam fixture outside tolerance: {meshes}, {reference}")
        print(json.dumps({"cadquery": cq.__version__, "gmsh": gmsh.__version__,
                          "euler_bernoulli_tip_z_mm": reference, "meshes": meshes,
                          "fine_relative_error": relative_error, "normalized_refinement_change": refinement_change}, indent=2))
