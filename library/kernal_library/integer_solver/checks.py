def solved(outputs, parameters):
    report = outputs["report"]
    return report["status"] == "unique" and report["substitution_checked"] is True
