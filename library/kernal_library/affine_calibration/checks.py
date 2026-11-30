from fractions import Fraction


def converted(outputs, parameters):
    report = outputs["report"]
    return Fraction(report["slope"]) > 0 and "intercept" in report


def adapted(outputs, parameters):
    return all(
        key in outputs["report"] for key in ("domain", "slope", "intercept", "input", "output")
    )


def supported(outputs, parameters):
    status = outputs["report"]["assessment"]
    return None if status in {"unknown", "conditional", "unsupported"} else status == "supported"


def fitted(outputs, parameters):
    return (
        supported(outputs, parameters) and outputs["report"]["certificate"]["unique_finite_minimum"]
    )
