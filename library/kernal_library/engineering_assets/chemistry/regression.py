"""Replay a grade-accepted JSON answer without the original source tree."""

import json


def check(outputs, parameters):
    def canonical(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)

    passed = canonical(outputs["answer"]) == canonical(parameters["reference"]["answer"])
    return {"passed": passed, "scope": parameters["scope"]}
