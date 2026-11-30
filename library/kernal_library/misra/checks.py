from math import isclose


def reference(outputs, parameters):
    report = outputs["report"]
    reference = {
        "b1": 238.94212918,
        "b2": 0.00055015643181,
        "rss": 0.12455138894,
        "b1_sd": 2.7070075241,
        "b2_sd": 0.0000072668688436,
    }
    return (
        report["data_sha256"] == "8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974"
        and report["samples"] == 14
        and report["input_property"] == "pressure"
        and report["output_property"] == "volume"
        and all(isclose(report[k], v, rel_tol=1e-8) for k, v in reference.items())
    )
