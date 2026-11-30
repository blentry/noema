from .reference import matches


def check(outputs, parameters):
    ref = parameters["reference"]
    if not matches(outputs, ref["expected"]):
        return False
    name = ref["name"]
    if name == "synthesize_function":
        # Evaluate the emitted expression at independent samples of this specification.
        namespace = {}
        exec(outputs["report"]["source"], namespace)
        return all(namespace["identity"](x) == x for x in (-17, 0, 47))
    return True
