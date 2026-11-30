def verified(outputs, parameters):
    report = outputs["report"]
    if report["status"] == "unknown":
        return None
    return report["status"] == "verified" and report["verification"]["result"] == "unsat"
