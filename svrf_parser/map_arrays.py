"""Compile-time consistency of array cell definitions and automatic cell prefixes."""

from math import isclose
from sys import float_info

from . import ast
from .map_policies import _Choice, _NOT_STRING, _proof, _value, report, verdict
from .preprocessor_guards import coverage
from .substitute_polygon import invalid_ring

_DEFAULT = object()


def _keys(spec):
    values = [spec.default, *(v for _, v in spec.rows)] if isinstance(spec, _Choice) else (spec,)
    return {v for v in values if isinstance(v, str) and v}


def _different(a, b):
    if len(a) != len(b):
        return True
    return any(len(x) != len(y) or any(m is not None and n is not None and
               not isclose(m, n, rel_tol=8*float_info.epsilon) for m,n in zip(x,y)) for x,y in zip(a,b))


def _matching(spec, index, shape, query):
    def evaluate(q, pivots):
        key = _value(spec, q, pivots)
        wrong = set()
        for (prior, previous), paths in index.get(key, {}).items():
            if (shape is None or _different(shape, previous)) and _value(prior, q, pivots) == key:
                wrong.update(paths)
        return coverage(wrong, q)
    return _proof(query, evaluate)


def _remember(index, spec, shape, path):
    for name in _keys(spec):
        index.setdefault(name, {}).setdefault((spec, shape), set()).add(path)


class MapArrays:
    def __init__(self):
        self.cells = {}
        self.prefixes = {}

    def check(self, files, v, args, region, key, output):
        own, sizes, pending = {}, set(), []
        layer = [v.output_numbers.get(id(f)) for f in args[1:] if not isinstance(f, (ast.GeometryOption, ast.StringLiteral))]
        layer = tuple((layer + [0, 0])[:2])
        for i, f in enumerate(args):
            if not isinstance(f, ast.GeometryOption) or f.kind not in ("AREF", "AUTOREF"):
                continue
            site = f.arguments[0] if f.arguments else f
            name = files.policies.string(site) if site is not f else _DEFAULT
            if isinstance(name, _Choice) or name == "":
                def bad(q, pivots):
                    val = _value(name, q, pivots)
                    return 2 if val is _NOT_STRING or f.kind == "AREF" and val == "" else 0
                report(v, _proof(region,bad), site, "semantic.check_map.array_name", "Expected a single string array name or prefix")
            if f.kind == "AUTOREF":
                if output is not None:
                    self._prefix(files,v,name,site,region,key,output)
                continue
            w,h = (v.output_numbers.get(id(n)) for n in f.arguments[1:3])
            shape = [(*layer,w,h)]
            for j in range(i+1,len(args)):
                child = args[j]
                if not isinstance(child,ast.GeometryOption) or child.kind not in {"MAXIMUM PITCH","SUBSTITUTE"}:
                    break
                if child.kind == "SUBSTITUTE":
                    coords = tuple(v.output_numbers.get(id(n)) for n in child.arguments)
                    shape.append(coords)
                    if len(coords) == 4 and any(a is not None and b is not None and a >= b for a,b in zip(coords[:2],coords[2:])):
                        v.error("semantic.check_map.substitute_rectangle", "Two coordinate pairs must give the lower-left then upper-right corners", child)
                    elif len(coords) >= 6 and invalid_ring(coords):
                        v.error("semantic.check_map.substitute_polygon", "Substitute points must form a simple, orientable polygon", child)
            shape = tuple(shape)
            if w is not None and h is not None and min(w,h)>0:
                size = tuple(sorted((w,h)))
                if size in sizes:
                    v.error("semantic.check_map.aref_dimensions", "Two AREFs in one map cannot select the same rectangle size", f)
                sizes.add(size)
            if own:
                report(v,_matching(name,own,None,region),site,"semantic.check_map.aref_name_duplicate","An AREF cell name cannot repeat in one map")
            if self.cells:
                report(v,_matching(name,self.cells,shape,region),site,"semantic.check_map.aref_definition",
                       "A reused AREF cell must have matching layer, datatype, dimensions and substitute points")
            _remember(own,name,None,region)
            pending.append((name,shape))
        for name,shape in pending:
            _remember(self.cells,name,shape,region)

    def _prefix(self, files, v, name, site, region, key, output):
        def evaluate(q,pivots):
            levels = []
            a = _value(name,q,pivots)
            for target, _, owner, _ in files.worlds(q):
                wrong = set()
                for source in files.sources(key,output,target)[1]:
                    for prior, paths in self.prefixes.get(source,{}).items():
                        b = _value(prior,q,pivots)
                        if (name is _DEFAULT) != (prior is _DEFAULT) or isinstance(a,str) and isinstance(b,str) and a != b:
                            wrong.update(paths)
                levels.append(files.level(wrong,q,owner))
            return verdict(levels)
        report(v,_proof(region,evaluate),site,"semantic.check_map.autoref_prefix","AUTOREFs for one file must specify the same prefix or all omit it")
        self.prefixes.setdefault(output,{}).setdefault(name,set()).add(region)
