from __future__ import annotations

import json
from pathlib import Path

from kernal.equation import SympyIntegerEquationMethod
from kernal.int_function import Cvc5IntFunctionMethod
from kernal.organization import EquationBoundFunctionMethod
from kernal.reassessment import IntegerConditionReassessmentMethod
from kernal.transfer import IntegerFunctionInstantiationMethod


BUDGET = {"max_method_calls": 1, "method_timeout_ms": 15000}
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def request(case="identity"):
    return json.loads((EXAMPLES / f"conditional_{case}.json").read_text())


def declaration(value, name):
    return next(item for item in value["declarations"] if item["local_id"] == name)


def methods():
    return (IntegerConditionReassessmentMethod(), EquationBoundFunctionMethod(),
            Cvc5IntFunctionMethod(), SympyIntegerEquationMethod(),
            IntegerFunctionInstantiationMethod())


def advance(core, submitted, timeout=15000):
    return core.advance({"study_ref": submitted["study_ref"],
                         "budget": {**BUDGET, "method_timeout_ms": timeout}})


def claim(core, submitted, *names):
    return core.submit({"study_ref": submitted["study_ref"], "condition_claims": [
        {"problem_ref": submitted["problem_refs"][0],
         "condition_ref": submitted["local_refs"][name]}
        for name in names
    ]})


def candidate(core, case="identity", value=None):
    submitted = core.submit(value or request(case))
    steps = [advance(core, submitted) for _ in range(4 if case == "organized_clamp" else 1)]
    return submitted, steps[-1]
