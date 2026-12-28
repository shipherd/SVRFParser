"""Lift named layer definitions through COPY without equating a copy to its input."""

from . import ast
from .name_syntax import layer_name_key, original_layer_key


class CopyIdentities:
    def __init__(self, root):
        self.root = root
        self.defs, self.copies = {}, []
        self.limit = 0

    def define(self, dest, source, count, owner):
        if dest is None or source is None:
            return
        self.defs.setdefault(dest, []).append((source, count, owner))
        if count:
            self.copies.append((dest, source, count, owner))
            self.limit += count

    def assignment(self, n, owner, frame=None, namespace=None):
        expr, count = n.expression, 0
        while isinstance(expr, ast.UnaryOp) and expr.op == "COPY":
            expr, count = expr.operand, count+1
        if not count:
            return
        if isinstance(expr, ast.LayerRef):
            source = frame.layer_key(expr.name) if frame else layer_name_key(expr.name)
        elif isinstance(expr, ast.StringLiteral):
            source = frame.layer_key(expr.value, quoted=True) if frame else layer_name_key(expr.value)
        elif isinstance(expr, ast.NumberLiteral) and type(expr.value) is int and 0 <= expr.value <= 1048575:
            source = original_layer_key(expr.value)
        else:
            return
        dest = (namespace, n.name) if namespace else layer_name_key(n.name)
        self.define(dest, source, count, owner)

    def project(self, relate):
        if not self.copies:
            return
        stable, visited, work = {}, set(), []

        def normal(key):
            # Collapse unambiguous forward and transitive paths once. A cycle
            # of unconditional definitions does not establish a layer identity.
            trail = {}
            while key not in stable and key not in trail:
                defs = self.defs.get(key, ())
                if len(defs) != 1 or defs[0][2] is not self.root:
                    stable[key] = key, 0
                    break
                source, count, _ = defs[0]
                trail[key] = count
                key = source
            result = stable.get(key)
            for k, count in reversed(trail.items()):
                if result is not None:
                    result = result[0], result[1]+count
                stable[k] = result
            return result

        def lifted(key, depth):
            end = normal(key)
            if end is None or depth+end[1] > self.limit:
                return None
            base, depth = end[0], depth+end[1]
            vertex = depth, base
            if base in self.defs and vertex not in visited:
                visited.add(vertex)
                work.append(vertex)
            return vertex

        for dest, source, depth, guard in self.copies:
            image = lifted(source, depth)
            if image is not None:
                relate(dest, image, guard)
        # Each projected equation keeps its own guard. Equality along the
        # resulting path therefore requires every participating definition.
        while work:
            vertex = work.pop()
            depth, base = vertex
            for source, count, guard in self.defs[base]:
                image = lifted(source, depth+count)
                if image is not None and vertex != image:
                    relate(vertex, image, guard)
