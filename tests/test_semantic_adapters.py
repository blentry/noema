"""Value conversions are visible, budgeted Component routes."""

import unittest
from copy import deepcopy
from tempfile import TemporaryDirectory

from kernal.planner import plan
from kernal_library.vocabularies import domain_package
from kernal_library.authoring import Author
from kernal_library.value_conversion import definitions
from kernal_library.vocabularies import LOCAL_QUANTITY, QUANTITY, TYPE
from kernal.store import Store, digest
from kernal.registration import register_package
from kernal.vocabulary import standard_package
from kernal import semantics


SAMPLE = "urn:project:sample:water-1"
CLOCK = "urn:project:clock:adc-1"



def value_port(name, kind, direction, *, quantity=None, unit=None, role=None, subject=None):
    result = {
        "name": name,
        "type": TYPE + kind,
        "direction": direction,
        "fields": {"/value": {"value": "number"}},
    }
    if quantity:
        result["quantity_kind"] = quantity if quantity.startswith("urn:") else QUANTITY + quantity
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


def component(identifier, inputs, outputs, post):
    return {
        "schema": "noema.component/3",
        "id": "ncap://test.local/semantic/" + identifier,
        "version": "1.0.0",
        "title": identifier,
        "summary": identifier,
        "status": "published",
        "license": "LicenseRef-Local",
        "provenance": {"ref": digest(identifier)},
        "vocabulary_refs": [],
        "interface": {"inputs": inputs, "outputs": outputs},
        "contract": {"pre": [], "post": [{"check_ref": post}]},
        "effects": ["pure"],
        "realizations": [
            {
                "kind": "bound",
                "id": "python",
                "binding": {"type": "python", "function": "run"},
                "executor_digest": digest(identifier + " source"),
                "checked_by": [digest(identifier + " publication")],
            }
        ],
    }


class SemanticAdapterPlanning(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.store = Store(self.directory.name)
        self.standard_ref = register_package(self.store, standard_package(self.store))
        self.domain_ref = register_package(
            self.store, domain_package(dependencies=[self.standard_ref])
        )
        author = Author(self.store, definitions.__package__, [self.standard_ref, self.domain_ref])
        definitions.define(author)
        self.components = author.members
        self.by_name = {c["id"].rsplit("/", 1)[-1]: c for c in self.components}
        self.mapping_vocabulary_ref = register_package(
            self.store,
            {
                "schema": "noema.package/3",
                "id": "urn:test:vocabulary:conditional",
                "version": "1.0.0",
                "dependencies": [self.domain_ref],
                "vocabulary": {
                    "prefixes": {},
                    "terms": [
                        {
                            "id": "urn:test:type:source_reading",
                            "kind": "artifact_type",
                            "label": "Source reading",
                            "definition": "A locally calibrated source reading.",
                            "encoding": "json",
                        },
                        {
                            "id": "urn:test:type:qualified_reading",
                            "kind": "artifact_type",
                            "label": "Qualified reading",
                            "definition": "A reading satisfying calibration qualification.",
                            "encoding": "json",
                        },
                    ],
                    "mappings": [
                        {
                            "source": "urn:test:type:source_reading",
                            "target": "urn:test:type:qualified_reading",
                            "relation": "refines",
                            "basis": "Only after the source calibration check passes.",
                            "requires": [{"check_ref": "urn:test:check:calibration_valid"}],
                        }
                    ],
                },
            },
        )
        self.vocabulary_refs = [
            self.standard_ref,
            self.domain_ref,
            self.mapping_vocabulary_ref,
        ]

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def solve(self, goal, catalog, materials):
        with semantics.use(self.store, self.store.snapshot(), self.vocabulary_refs):
            return plan(
                goal,
                catalog,
                materials,
                semantic_facts=(),
            )

    def test_temperature_point_and_difference_use_distinct_affine_rules(self):
        point = self.by_name["celsius_point_to_kelvin"]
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
        point_plan = self.solve(
            point_goal,
            {(component["id"], component["version"]): component for component in self.components},
            {"value": material("reading", celsius_point)},
        )
        self.assertEqual("planned", point_plan["status"])
        self.assertEqual(point["id"], point_plan["root"]["id"])
        self.assertTrue(point_plan["connections"])
        self.assertTrue(all(connection["status"] == "direct" for connection in point_plan["connections"]))

        difference = self.by_name["celsius_difference_to_kelvin"]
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
        difference_plan = self.solve(
            difference_goal,
            {(component["id"], component["version"]): component for component in self.components},
            {"value": material("reading", celsius_difference)},
        )
        self.assertEqual("planned", difference_plan["status"])
        self.assertEqual(difference["id"], difference_plan["root"]["id"])

    def test_a_temperature_point_does_not_satisfy_a_temperature_difference(self):
        difference = self.by_name["celsius_difference_to_kelvin"]
        celsius_point = value_port(
            "reading",
            "temperature",
            "out",
            quantity="Temperature",
            unit="Cel",
            role="point",
            subject={"instance": SAMPLE},
        )
        result = self.solve(
            target(difference),
            {(component["id"], component["version"]): component for component in self.components},
            {"value": material("reading", celsius_point)},
        )
        self.assertIn(result["gaps"][0]["kind"], {"interface_mismatch", "missing_capability"})

    def test_planner_inserts_value_converter_between_material_and_consumer(self):
        consumer = component(
            "thermal_consumer",
            [
                value_port(
                    "temperature",
                    "temperature",
                    "in",
                    quantity="Temperature",
                    unit="K",
                    role="point",
                    subject={"instance": SAMPLE},
                )
            ],
            [{"name": "report", "type": TYPE + "water_loop_report", "direction": "out"}],
            "urn:noema:check:thermal.accepted",
        )
        celsius = value_port(
            "reading",
            "temperature",
            "out",
            quantity="Temperature",
            unit="Cel",
            role="point",
            subject={"instance": SAMPLE},
        )
        definitions = [*self.components, consumer]
        result = self.solve(
            target(consumer),
            {(item["id"], item["version"]): item for item in definitions},
            {"temperature": material("temperature", celsius)},
        )
        self.assertEqual("planned", result["status"], result)
        self.assertEqual("composite", result["root"]["kind"])
        child_ids = [item["id"] for item in result["root"]["children"]]
        self.assertIn(self.by_name["celsius_point_to_kelvin"]["id"], child_ids)
        self.assertEqual(3, len(result["connections"]))

    def test_two_equally_valid_converters_are_reported_as_ambiguous(self):
        consumer = component(
            "ambiguous_thermal_consumer",
            [
                value_port(
                    "temperature", "temperature", "in", quantity="Temperature", unit="K",
                    role="point", subject={"instance": SAMPLE},
                )
            ],
            [{"name": "report", "type": TYPE + "water_loop_report", "direction": "out"}],
            "urn:noema:check:thermal.accepted",
        )
        alternate = deepcopy(self.by_name["celsius_point_to_kelvin"])
        alternate["id"] = "ncap://test.local/conversion/alternate_celsius_point"
        alternate["title"] = "Alternate Celsius point conversion"
        source = value_port(
            "reading", "temperature", "out", quantity="Temperature", unit="Cel",
            role="point", subject={"instance": SAMPLE},
        )
        catalog = [*self.components, alternate, consumer]
        result = self.solve(
            target(consumer),
            {(item["id"], item["version"]): item for item in catalog},
            {"temperature": material("temperature", source)},
        )
        self.assertEqual("ambiguity", result["gaps"][0]["kind"], result)

    def test_conversion_search_reports_budget_exhaustion(self):
        consumer = component(
            "bounded_thermal_consumer",
            [
                value_port(
                    "temperature", "temperature", "in", quantity="Temperature", unit="K",
                    role="point", subject={"instance": SAMPLE},
                )
            ],
            [{"name": "report", "type": TYPE + "water_loop_report", "direction": "out"}],
            "urn:noema:check:thermal.accepted",
        )
        source = value_port(
            "reading", "temperature", "out", quantity="Temperature", unit="Cel",
            role="point", subject={"instance": SAMPLE},
        )
        with semantics.use(self.store, self.store.snapshot(), self.vocabulary_refs):
            result = plan(
                target(consumer),
                {
                    **{(item["id"], item["version"]): item for item in self.components},
                    (consumer["id"], consumer["version"]): consumer,
                },
                {"temperature": material("temperature", source)},
                budget={"expansions": 1, "wall_ms": 10000},
            )
        self.assertEqual("unknown", result["status"], result)
        self.assertEqual("budget_shortfall", result["gaps"][0]["kind"])

    def test_conditional_type_mapping_needs_a_selected_producer_guarantee(self):
        source = component(
            "conditional_source",
            [],
            [{"name": "reading", "type": "urn:test:type:source_reading", "direction": "out"}],
            "urn:test:check:unqualified",
        )
        target_component = component(
            "conditional_sink",
            [{"name": "reading", "type": "urn:test:type:qualified_reading", "direction": "in"}],
            [{"name": "report", "type": TYPE + "water_loop_report", "direction": "out"}],
            "urn:test:check:customer_accepted",
        )
        target_component["contract"]["post"].append(
            {"check_ref": "urn:test:check:calibration_valid"}
        )
        request = target(target_component)
        request["constraints"] = [{"check_ref": "urn:test:check:calibration_valid"}]
        catalog = {
            (item["id"], item["version"]): item
            for item in (source, target_component)
        }
        pending = self.solve(request, catalog, {})
        self.assertNotEqual("planned", pending["status"], pending)

        source["contract"]["post"].append(
            {"check_ref": "urn:test:check:calibration_valid"}
        )
        ready = self.solve(request, catalog, {})
        self.assertEqual("planned", ready["status"], ready)
        witness = ready["connections"][0]["witness"]["relations"]["type"]["path"]
        self.assertEqual("refines", witness[0]["relation"], witness)

    def test_mass_basis_conversion_hands_off_missing_solution_mass(self):
        converter = self.by_name["molality_to_solution_basis"]
        materials = {
            "molality": material(
                "molality",
                value_port(
                    "molality",
                    "calcium_molality",
                    "out",
                    quantity=LOCAL_QUANTITY + "molality",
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
        result = self.solve(
            target(converter),
            {(item["id"], item["version"]): item for item in self.components},
            materials,
        )
        self.assertEqual("partial", result["status"])
        self.assertEqual(["solution_mass"], [item["port"] for item in result["gaps"]])

    def test_clock_ticks_and_anchor_must_refer_to_the_same_clock(self):
        converter = self.by_name["device_ticks_to_utc"]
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
            {(item["id"], item["version"]): item for item in self.components},
            {
                "ticks": material("ticks", ticks),
                "clock_anchor": material("clock_anchor", wrong_anchor),
            },
        )
        self.assertEqual("interface_mismatch", result["gaps"][0]["kind"])

