"""Independent checks against measurements, reference values and numerical bounds."""

import math
from hashlib import sha256


def check(outputs, parameters):
    ref, inputs = parameters["reference"], parameters["inputs"]
    stage = ref["stage"]
    if stage == "geometry":
        step = outputs["step"]
        return (
            step.startswith(b"ISO-10303-21;")
            and step.rstrip().endswith(b"END-ISO-10303-21;")
            and b"MANIFOLD_SOLID_BREP" in step
        )
    if stage == "mesh":
        coarse, fine = outputs["meshes"]["meshes"]
        return (
            sha256(inputs["step"]).hexdigest() == outputs["meshes"]["step_sha256"]
            and fine["elements"] > coarse["elements"] > 0
            and all("*ELEMENT, TYPE=C3D20" in x["geometry_deck"] for x in (coarse, fine))
        )
    if stage == "deformation":
        beam, sweep = inputs["beam"], inputs["loads"]
        resolutions = outputs["bending"]["resolutions"]
        if len(resolutions) != 2:
            return False
        bending = resolutions[-1]["rows"]
        stiffness = (
            3
            * beam["young_mpa"]
            * (beam["width_mm"] * beam["height_mm"] ** 3 / 12)
            / beam["length_mm"] ** 3
        )
        return all(
            abs(row["tip_z_mm"]) <= 0.05 * beam["length_mm"] and math.isclose(
                row["tip_z_mm"] * stiffness,
                sweep["load_direction"] * g * sweep["gravity_m_s2"] / 1000,
                rel_tol=ref["beam_rel_tol"],
                abs_tol=1e-8,
            )
            for g, row in zip(sweep["grams"], bending, strict=True)
        )
    if stage == "bridge":
        cfg = inputs["wiring"]
        levels = outputs["bridge_result"]["levels_v"]
        rows = inputs["bending"]["resolutions"][-1]["rows"]
        # Voltage difference of the strained and reference dividers.
        for voltage, row in zip(levels, rows, strict=True):
            ratio = 1 + cfg["gauge_factor"] * row["gauge_strain"]
            expected = cfg["offset_v"] + cfg["amplifier_gain"] * cfg["excitation_v"] * (
                ratio / (1 + ratio) - 0.5
            )
            if not math.isclose(voltage, expected, rel_tol=1e-7, abs_tol=1e-9):
                return False
        return bool(levels)
    if stage in {"weigh", "scale"}:
        observed = outputs["scale_report"]["observations"]
        return all(
            abs(mass - row["measured_g"]) <= ref["mass_error_g"]
            for mass, row in zip(ref["test_masses_g"], observed, strict=True)
        )
    raise ValueError(f"Unknown reference check: {stage}")
