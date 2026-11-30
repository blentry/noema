"""Library registration in dependency order. Membership is explicit and independent of paths."""

from importlib.resources import files

from kernal.registration import register_package
from kernal.semantics import use
from kernal.store import digest
from kernal.vocabulary import standard_package

from . import engineering, vocabularies
from .affine_calibration import definitions as affine_calibration
from .authoring import Author
from .integer_programs import definitions as integer_programs
from .integer_solver import definitions as integer_solver
from .misra import definitions as misra
from .sampled_feedback import definitions as sampled_feedback
from .value_conversion import definitions as value_conversion


PACKAGES = {
    "urn:noema:package:math": (integer_solver, integer_programs, affine_calibration),
    "urn:noema:package:statistics": (misra,),
    "urn:noema:package:mechatronics": (sampled_feedback,),
    "urn:noema:package:transforms": (value_conversion,),
}


def register(store):
    standard = register_package(store, standard_package(store))
    terms = register_package(store, vocabularies.domain_package(dependencies=[standard]))
    refs = sorted([standard, terms])
    checker = files(__package__).joinpath("reference.py").read_bytes()
    packages = []
    for identifier, definitions in PACKAGES.items():
        pins, cases, methods = [], [], []
        for definition in definitions:
            author = Author(store, definition.__package__, refs)
            definition.define(author)
            with use(store, store.snapshot(), refs):
                cases.extend(author.cases(checker, getattr(definition, "REFERENCE_CHECKER", None)))
            pins.extend(
                {"id": c["id"], "version": c["version"], "digest": digest(c)}
                for c in author.members
            )
            if hasattr(definition, "methods"):
                methods.extend(definition.methods(author))
        package = {
            "schema": "noema.package/3",
            "id": identifier,
            "version": "1.0.0",
            "dependencies": refs,
            "pins": pins,
            "cases": cases,
        }
        if methods:
            package["methods"] = methods
        packages.append(register_package(store, package))
    packages.extend(engineering.register(store))
    return packages
