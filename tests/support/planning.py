"""Shared builders for route planning tests."""

import unittest

from pyoxigraph import NamedNode, RdfFormat, Store

from noema.rdf import NOEMA


def iri(local):
    return NamedNode("urn:test:" + local)


def n(local):
    return NamedNode(NOEMA + local)


def call(component, graph):
    return {"component": iri(component).value, "graph": iri(graph).value}


class RouteFixture(unittest.TestCase):
    def setUp(self):
        self.db = Store()

    def load(self, graph, turtle):
        prefixes = """@prefix : <urn:test:> . @prefix n: <https://w3id.org/noema/> .
            @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
            @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
        """
        self.db.load(input=prefixes + turtle, format=RdfFormat.TURTLE, to_graph=iri(graph))
        return iri(graph)

    def goal(self, properties):
        return self.load("goal", ":g a n:Goal ; " + properties + " .")
