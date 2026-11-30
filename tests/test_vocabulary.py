"""Fixed vocabulary identity, search, mapping and import behavior."""

from tempfile import TemporaryDirectory
import unittest

from kernal.contracts import validate
from kernal.store import Problem, Store
from kernal.registration import register_package
from kernal.vocabulary import Context, import_vocabulary, standard_package, terms


TYPE = "urn:noema:type:"


def package(identifier, definitions, mappings=(), dependencies=()):
    return {
        "schema": "noema.package/3",
        "id": identifier,
        "version": "1.0.0",
        "dependencies": list(dependencies),
        "vocabulary": {
            "prefixes": {},
            "terms": definitions,
            "mappings": list(mappings),
        },
    }


def artifact(identifier, label, definition, aliases=None):
    result = {
        "id": TYPE + identifier,
        "kind": "artifact_type",
        "label": label,
        "definition": definition,
        "example": definition,
        "encoding": "json",
    }
    if aliases:
        result["aliases"] = aliases
    return result


class VocabularyTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.store = Store(self.temp.name)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def register(self, doc):
        return register_package(self.store, doc)

    def test_curated_qudt_and_ucum_terms_are_offline_and_case_sensitive(self):
        ref = self.register(standard_package(self.store))
        context = Context(self.store, None, [ref])

        celsius = context.unit("Cel")
        kelvin = context.unit("K")
        self.assertNotEqual(celsius["id"], kelvin["id"])
        self.assertEqual(celsius["offset"], "5463/20")
        self.assertIn(
            "http://qudt.org/vocab/quantitykind/TemperatureDifference",
            celsius["quantity_kinds"],
        )
        self.assertEqual(context.unit("m/s2")["id"], context.unit("m.s-2")["id"])
        self.assertEqual(context.unit("mmol/kg")["id"], context.unit("mmol.kg-1")["id"])
        self.assertEqual(
            context.term("http://qudt.org/vocab/quantitykind/Torque")["dimension"],
            context.term("http://qudt.org/vocab/quantitykind/Energy")["dimension"],
        )
        with self.assertRaises(Problem):
            context.unit("cel")

    def test_identical_english_meaning_with_language_aliases_resolves_once(self):
        doc = package(
            "urn:noema:test:voltage-vocabulary",
            [
                artifact(
                    "voltage",
                    "Voltage",
                    "Electrical potential difference.",
                    {"zh": ["电压"]},
                )
            ],
        )
        ref = self.register(doc)
        ctx = Context(self.store, None, [ref])

        self.assertEqual(ctx.term(TYPE + "voltage")["label"], "Voltage")
        result = terms(
            self.store, {"query": "电压", "language": "zh", "package_ref": ref}, 3
        )
        self.assertEqual(result["terms"][0]["id"], TYPE + "voltage")
        self.assertEqual(result["terms"][0]["label"], "电压")
        self.assertEqual(result["terms"][0]["package_refs"], [ref])
        exact = terms(self.store, {"id": TYPE + "voltage", "package_ref": ref}, 3)
        self.assertEqual(exact["terms"][0]["meaning_ref"], result["terms"][0]["meaning_ref"])

    def test_same_label_with_different_meanings_remains_ambiguous(self):
        left = self.register(
            package(
                "urn:noema:test:electrical",
                [artifact("potential", "Potential", "Electrical potential.")],
            )
        )
        right = self.register(
            package(
                "urn:noema:test:mechanical",
                [
                    artifact(
                        "potential",
                        "Potential",
                        "Energy per unit mass in a gravitational field.",
                    )
                ],
            )
        )

        with self.assertRaises(Problem) as error:
            Context(self.store, None, [left, right]).term(TYPE + "potential")
        self.assertEqual(error.exception.code, "ambiguity")

        result = terms(self.store, {"query": "Potential", "language": "en"}, 5)
        matches = [row for row in result["terms"] if row["label"] == "Potential"]
        self.assertEqual(len({row["meaning_ref"] for row in matches}), 2)

    def test_mapping_directions_related_terms_and_required_facts(self):
        narrow = TYPE + "signed_trace"
        wide = TYPE + "numeric_trace"
        other = TYPE + "telemetry"
        doc = package(
            "urn:noema:test:mappings",
            [
                artifact("signed_trace", "Signed trace", "Integer-valued JSON samples."),
                artifact("numeric_trace", "Numeric trace", "JSON samples with values."),
                artifact("telemetry", "Telemetry", "Arbitrary telemetry values."),
            ],
            [
                {
                    "source": narrow,
                    "target": wide,
                    "relation": "refines",
                    "basis": "Integers are JSON numbers.",
                },
                {
                    "source": narrow,
                    "target": other,
                    "relation": "related",
                    "basis": "Both can represent sampled data.",
                },
                {
                    "source": wide,
                    "target": other,
                    "relation": "refines",
                    "basis": "The local test requires a calibration fact.",
                    "requires": [{"check_ref": "urn:noema:claim:calibrated"}],
                },
            ],
        )
        ref = self.register(doc)
        context = Context(self.store, None, [ref])

        self.assertTrue(context.relation(narrow, wide, "artifact_type"))
        self.assertFalse(context.relation(wide, narrow, "artifact_type"))
        self.assertFalse(context.relation(narrow, other, "artifact_type"))
        self.assertFalse(context.relation(wide, other, "artifact_type"))
        self.assertTrue(
            context.relation(
                wide,
                other,
                "artifact_type",
                facts=[{"check_ref": "urn:noema:claim:calibrated"}],
            )
        )
        self.assertEqual(
            context.required_facts(wide, other, "artifact_type"),
            [{"check_ref": "urn:noema:claim:calibrated"}],
        )
        self.assertEqual(context.witness(narrow, wide, "artifact_type")[0]["relation"], "refines")

    def test_local_shadow_conflict_inside_dependency_scope_is_rejected(self):
        parent = self.register(
            package(
                "urn:noema:test:parent",
                [artifact("reading", "Reading", "Temperature reading.")],
            )
        )
        child = package(
            "urn:noema:test:child",
            [artifact("reading", "Reading", "Electrical potential.")],
            dependencies=[parent],
        )
        with self.assertRaises(Problem) as error:
            self.register(child)
        self.assertEqual(error.exception.code, "version_conflict")

    def test_discovery_pages_remain_snapshot_bound_after_new_aliases(self):
        self.register(
            package(
                "urn:noema:test:one",
                [artifact("current", "Current", "Flow of electric charge.")],
            )
        )
        self.register(
            package(
                "urn:noema:test:two",
                [artifact("current_limit", "Current limit", "Maximum electric current.")],
            )
        )
        initial = terms(
            self.store,
            {"query": "current", "language": "en", "registry_key": self.store.snapshot()},
            1,
        )
        self.register(
            package(
                "urn:noema:test:later",
                [artifact("charge_flow", "Current flow", "Flow of electric charge.")],
            )
        )
        page = terms(self.store, {"cursor": initial["next_cursor"]}, 1)
        replay = terms(self.store, {"cursor": initial["next_cursor"]}, 1)
        self.assertEqual(page, replay)
        self.assertEqual(page["registry_key"], initial["registry_key"])
        self.assertNotIn(
            TYPE + "charge_flow", {row["id"] for row in initial["terms"] + page["terms"]}
        )

    def test_vocabulary_only_package_schema_and_idempotent_registration(self):
        doc = package(
            "urn:noema:test:vocabulary-only",
            [artifact("reading", "Reading", "A typed JSON result.")],
        )
        validate("package", doc)
        first = self.register(doc)
        row_count = self.store.db.execute("SELECT COUNT(*) FROM vocabulary_words").fetchone()[0]
        again = self.register(doc)
        new_count = self.store.db.execute("SELECT COUNT(*) FROM vocabulary_words").fetchone()[0]
        self.assertEqual(first, again)
        self.assertEqual(row_count, new_count)

    def test_selected_rdf_import_is_pinned_and_keeps_unsafe_hierarchy_retrieval_only(self):
        quantity = "https://example.test/q/temperature"
        difference = "https://example.test/q/temperature-difference"
        unit = "https://example.test/u/cel"
        ttl = f"""
            @prefix qudt: <http://qudt.org/schema/qudt/> .
            @prefix unit: <http://qudt.org/vocab/unit/> .
            @prefix quantitykind: <http://qudt.org/vocab/quantitykind/> .
            @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
            <{quantity}> a qudt:QuantityKind ; skos:prefLabel "Temperature"@en ;
              qudt:hasDimensionVector <https://example.test/dim/temp> .
            <{difference}> a qudt:QuantityKind ; skos:prefLabel "Temperature difference"@en ;
              qudt:hasDimensionVector <https://example.test/dim/temp> ;
              skos:broader <{quantity}> .
            <{unit}> a qudt:Unit ; skos:prefLabel "degree Celsius"@en ;
              qudt:ucumCode "Cel" ; qudt:hasDimensionVector <https://example.test/dim/temp> ;
              qudt:conversionMultiplier 1.0 ; qudt:conversionOffset 273.15 ;
              qudt:unitForQuantityKind <{quantity}> .
        """.encode()
        blob_ref = self.store.blob(ttl)
        imported = import_vocabulary(
            self.store,
            {
                "blob_ref": blob_ref,
                "revision": "fixture-1",
                "iri": "https://example.test/fixture",
                "terms": [quantity, difference, unit],
                "license": "CC0-1.0",
            },
        )
        ref = self.register(imported)
        context = Context(self.store, None, [ref])
        imported_unit = context.unit("Cel")
        self.assertEqual(imported_unit["offset"], "5463/20")
        self.assertTrue(
            any(
                mapping["relation"] == "related"
                and mapping["source"] == difference
                and mapping["target"] == quantity
                and mapping["predicate"].endswith("broader")
                for mapping in imported["vocabulary"]["mappings"]
            )
        )
        self.assertFalse(context.relation(difference, quantity, "quantity_kind"))


if __name__ == "__main__":
    unittest.main()
