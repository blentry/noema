"""Compare a pinned, independent physical observation using absolute error bounds."""

from dataclasses import dataclass

from pyoxigraph import Literal, NamedNode

from .. import material_values
from ..scope_evidence import TYPE, _blob, _json_material, n

GENERATED_BY = NamedNode("http://www.w3.org/ns/prov#wasGeneratedBy")


@dataclass(frozen=True)
class MeasurementResult:
    kind: str
    stage: str
    code: str
    detail: str = ""


def verify(case, outputs, load):
    """A measured output, its calibration and absolute uncertainty share one coordinate."""
    f = case.f
    try:
        obs = f.one(case.oracle, "measurement")
        error = f.one(case.oracle, "uncertainty")
        cal = f.one(error, "calibration")
        measured = f.one(obs, "material")
        for item in case.ancestors([measured, obs]):
            producers = f.values(item, GENERATED_BY)
            if Literal("simulation") in f.values(item, "evidenceKind") or any(
                case.types.path(p, n("Simulation")) is not None for p in producers
            ):
                raise ValueError("Simulated observations cannot supply physical evidence")
        name = f.one(obs, "portName").value
        pointer = f.one(obs, "pointer").value
        port = case.outputs[name]
        facet = f.indexed(port, "field", "pointer")[pointer] if pointer else port
        unit = f.one(obs, "hasUnit")
        instrument = f.one(obs, "instrument")
        if (
            n("Measurement") not in f.values(obs, TYPE)
            or n("Calibration") not in f.values(cal, TYPE)
            or n("AbsoluteErrorBound") not in f.values(error, TYPE)
            or f.one(error, "measurement") != obs
            or f.one(error, "hasUnit") != unit
            or f.one(cal, "hasUnit") != unit
            or f.one(cal, "instrument") != instrument
            or f.one(obs, "subjectInstance")
            != (f.one(facet, "subjectInstance", True) or f.one(port, "subjectInstance"))
            or f.one(facet, "hasUnit") != unit
        ):
            raise ValueError("Measurement coordinates do not match")
        for prop in (
            "role",
            "quantityKind",
            "property",
            "frame",
            "positiveDirection",
            "environment",
            "geometry",
            "protocol",
        ):
            if f.values(obs, prop) != (f.values(facet, prop) or f.values(port, prop)):
                raise ValueError("Measurement coordinates do not match")
        acquisition = f.one(obs, "acquisitionId")
        if not acquisition.value.strip() or not f.one(obs, "method").value.strip():
            raise ValueError("Measurement requires an acquisition and method")
        basis = f.one(cal, "basis")
        _blob(basis, load)
        case.measurement_basis.update(
            [obs, error, cal, basis, measured, f.one(measured, "source")]
        )
        data, origins = case.lineage(case.materials.values(), load)
        measured_data, measured_origins = case.lineage([measured], load)
        if data & measured_data or origins & (measured_origins | {acquisition}):
            raise ValueError("Observation contributed to the prediction")
        if any(
            not f.values(m, "acquisitionId") for m in case.ancestors(case.materials.values())
        ):
            raise ValueError("Input acquisition independence is unknown")
        value = material_values.number(
            material_values.at(_json_material(f, measured, load), f.one(obs, "observationPointer").value)
        )
        residual = abs(
            value
            - material_values.number(material_values.at(outputs["output/" + name], pointer))
        )
        radius = material_values.number(f.one(error, "bound").value)
        tolerance = material_values.number(f.one(case.oracle, "absoluteTolerance").value)
        if min(radius, tolerance) < 0:
            raise ValueError("Negative absolute bound")
        case.comparison.update(
            residual=Literal(str(residual)),
            uncertaintyBound=Literal(str(radius)),
            absoluteTolerance=Literal(str(tolerance)),
            hasUnit=unit,
            measurement=obs,
            uncertainty=error,
            calibration=cal,
        )
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, OSError) as exc:
        return MeasurementResult("unknown", "validation", "invalid_measurement", str(exc))
    if residual + radius <= tolerance:
        return MeasurementResult("accept", "validation", "pass")
    if residual - radius > tolerance:
        return MeasurementResult("reject", "validation", "measurement_mismatch")
    return MeasurementResult("unknown", "validation", "uncertainty_overlap")
