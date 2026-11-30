"""Visit every selected call with its unambiguous path."""


def walk(node, path="root"):
    yield path, node
    for child in node["children"]:
        yield from walk(child, path + "/" + child["call_id"])
