"""Value conversions are visible, budgeted Component routes."""

import unittest

from kernal.planner import plan
from kernal.science.transforms import transform_definitions
from kernal.science.vocabularies import QUANTITY, TYPE
from kernal.store import digest


SAMPLE = "urn:project:sample:water-1"
CLOCK = "urn:project:clock:adc-1"
COMPONENTS = transform_definitions(lambda raw: digest(raw.hex()), [digest("vocabulary")])
BY_NAME = {item["id"].rsplit("/", 1)[1]: item for item in COMPONENTS}


def value_port(name, kind, direction, *, quantity=None, unit=None, role=None, subject=None):
    result = {
        "name": name,
        "type": TYPE + kind,
        "direction": direction,
        "fields": {"/value": {"value": "number"}},
    }
    if quantity:
        result["quantity_kind"] = QUANTITY + quantity
    if unit:
        result["unit"] = unit
    if role:
        result["role"] = role
    if subject:
        result["subject"] = subject
    return result


def material(name, port):
    return {
        "artifact_ref": digest(["artifact", name]),
        "blob_ref": digest(["bytes", name]),
        "media_type": "application/json",
        "vocabulary_refs": [],
        "port": dict(port, name=name, direction="out"),
    }


def target(component):
    output = component["interface"]["outputs"][0]
    check = component["contract"]["post"][0]["check_ref"]
    return {
        "target": component["title"],
        "outputs": [dict(output)],
        "acceptance": [{"check_ref": check, "evidence_kind": "test", "min_grade": 2}],
    }


class SemanticAdapterPlanning(unittest.TestCase):
    def test_temperature_point_and_difference_use_distinct_affine_rules(self):
        point = BY_NAME["celsius_point_to_kelvin"]
        point_goal = target(point)
        celsius_point = value_port(
            "reading",
            "temperature",
            "out",
            quantity="Temperature",
            unit="Cel",
            role="point",
            subject={"instance": SAMPLE},
        )
        point_plan = plan(
            point_goal,
            {(component["id"], component["version"]): component for component in COMPONENTS},
            {"value": material("reading", celsius_point)},
        )
        self.assertEqual("planned", point_plan["status"])
        self.assertEqual(point["id"], point_plan["root"]["id"])
        self.assertTrue(point_plan["connections"])
        self.assertTrue(all(connection["status"] == "direct" for connection in point_plan["connections"]))

        difference = BY_NAME["celsius_difference_to_kelvin"]
        difference_goal = target(difference)
        celsius_difference = value_port(
            "reading",
            "temperature",
            "out",
            quantity="TemperatureDifference",
            unit="Cel",
            role="difference",
            subject={"instance": SAMPLE},
        )
        difference_plan = plan(
            difference_goal,
            {(component["id"], component["version"]): component for component in COMPONENTS},
            {"value": material("reading", celsius_difference)},
        )
        self.assertEqual("planned", difference_plan["status"])
        self.assertEqual(difference["id"], difference_plan["root"]["id"])

    def test_a_temperature_point_does_not_satisfy_a_temperature_difference(self):
        difference = BY_NAME["celsius_difference_to_kelvin"]
        celsius_point = value_port(
            "reading",
            "temperature",
            "out",
            quantity="Temperature",
            unit="Cel",
            role="point",
            subject={"instance": SAMPLE},
        )
        result = plan(
            target(difference),
            {(component["id"], component["version"]): component for component in COMPONENTS},
            {"value": material("reading", celsius_point)},
        )
        self.assertIn(result["gaps"][0]["kind"], {"interface_mismatch", "missing_capability"})

    def test_mass_basis_conversion_hands_off_missing_solution_mass(self):
        converter = BY_NAME["molality_to_solution_basis"]
        materials = {
            "molality": material(
                "molality",
                value_port(
                    "molality",
                    "calcium_molality",
                    "out",
                    quantity="AmountOfSubstancePerMass",
                    unit="mmol.kg-1",
                    subject={"instance": SAMPLE},
                ),
            ),
            "water_mass": material(
                "water_mass",
                value_port(
                    "water_mass", "water_mass", "out", quantity="Mass", unit="kg",
                    subject={"instance": SAMPLE},
                ),
            ),
        }
        result = plan(
            target(converter),
            {(item["id"], item["version"]): item for item in COMPONENTS},
            materials,
        )
        self.assertEqual("partial", result["status"])
        self.assertEqual(["solution_mass"], [item["port"] for item in result["gaps"]])

    def test_clock_ticks_and_anchor_must_refer_to_the_same_clock(self):
        converter = BY_NAME["device_ticks_to_utc"]
        anchor = {
            "name": "clock_anchor",
            "type": TYPE + "clock_anchor",
            "direction": "out",
            "fields": {
                "/base_ticks": {"value": "integer"},
                "/utc_seconds": {"value": "number"},
                "/seconds_per_tick": {"value": "number"},
            },
            "subject": {"instance": CLOCK},
        }
        ticks = value_port(
            "ticks", "device_ticks", "out", subject={"instance": CLOCK}
        )
        wrong_anchor = dict(anchor, subject={"instance": "urn:project:clock:other"})
        result = plan(
            target(converter),
            {(item["id"], item["version"]): item for item in COMPONENTS},
            {
                "ticks": material("ticks", ticks),
                "clock_anchor": material("clock_anchor", wrong_anchor),
            },
        )
        self.assertEqual("interface_mismatch", result["gaps"][0]["kind"])

