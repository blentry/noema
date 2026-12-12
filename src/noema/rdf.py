"""RDF terms shared by Noema's model, planner, and interpreter."""

from pyoxigraph import NamedNode

NOEMA = "https://w3id.org/noema/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
RDF_TYPE = NamedNode(RDF + "type")
RDFS_LABEL = NamedNode(RDFS + "label")
BFO = "http://purl.obolibrary.org/obo/BFO_"
