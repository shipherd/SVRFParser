"""Read fields and source positions from either implementation's public JSON."""
def offsets(node):
    site = node.get("span", node)
    return site["start_offset"], site["end_offset"]


def descendants(node):
    if isinstance(node, dict):
        if "type" in node:
            yield node
        for child in node.values():
            yield from descendants(child)
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from descendants(child)
