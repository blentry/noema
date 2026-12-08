"""Presence predicates used by the published data and engineering contracts."""


def output_present(outputs, parameters):
    port = parameters.get("port")
    return port in outputs if port else bool(outputs)


def material_present(outputs, parameters):
    return bool(outputs) and all(outputs.values())
