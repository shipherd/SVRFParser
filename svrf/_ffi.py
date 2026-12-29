"""Private C17 binding. Load only an explicit library or a local CMake build."""

from __future__ import annotations

import ctypes as c
from functools import lru_cache
import os
from pathlib import Path
import sys

Ptr, Size, Int, CString = c.c_void_p, c.c_size_t, c.c_int, c.c_char_p


class String(c.Structure):
    _fields_ = [("data", Ptr), ("size", Size)]

    def bytes(self):
        # Some ctypes runtimes narrow string_at's length to a signed C int.
        if self.size > 0x7fffffff:
            return bytes((c.c_char * self.size).from_address(self.data))
        return c.string_at(self.data, self.size) if self.size else b""

    def text(self):
        return self.bytes().decode("utf-8", "replace")


class Position(c.Structure):
    _fields_ = [(name, Size) for name in ("byte", "offset", "line", "column")]


class Span(c.Structure):
    _fields_ = [("begin", Position), ("end", Position)]


class Location(c.Structure):
    _fields_ = [("filename", String), ("source", String), ("span", Span),
                ("include_stack", c.POINTER(String)), ("include_depth", Size)]


class Diagnostic(c.Structure):
    _fields_ = [("code", CString), ("message", String), ("severity", Int),
                ("span", Span), ("origin", Location), ("symbol", String),
                ("reference_context", CString), ("occurrences", Size)]


class Options(c.Structure):
    _fields_ = [("strict", Int), ("max_nesting", Size)]


Reader = c.CFUNCTYPE(Int, Ptr, String, c.POINTER(String), c.POINTER(String))


class Validation(c.Structure):
    _fields_ = [("parser", Options), ("run_directory", CString), ("filename", CString),
                ("skip_includes", Int), ("ignore_commented_includes", Int),
                ("reader", Ptr), ("reader_context", Ptr), ("practical", Int),
                ("keep_unclassified", Int), ("manifest", Ptr),
                ("companion_paths", c.POINTER(CString)), ("companion_count", Size)]


class Nodes(c.Structure):
    _fields_ = [("items", c.POINTER(Ptr)), ("size", Size)]


class Symbol(c.Structure):
    _fields_ = [("name", String), ("kind", CString), ("declaration", Ptr),
                ("scope", Ptr), ("conditional", Int)]


class Reference(c.Structure):
    _fields_ = [("name", String), ("role", CString), ("status", CString),
                ("site", Ptr), ("owner", Ptr), ("targets", c.POINTER(Size)),
                ("target_count", Size), ("conditional", Int)]


class Analysis(c.Structure):
    _fields_ = [("symbols", c.POINTER(Symbol)), ("symbol_count", Size),
                ("references", c.POINTER(Reference)), ("reference_count", Size)]


def _layout():
    # A different enum width or packing can preserve sizeof while moving fields.
    sizes = [2, *map(c.sizeof, (Size, Ptr, Int, Int, Int, Int, Int, Reader))]
    for struct in (Options, Validation, Diagnostic, Location, Span, String,
                   Position, Nodes, Symbol, Reference, Analysis):
        sizes.extend((c.sizeof(struct), c.alignment(struct)))
        sizes.extend(getattr(struct, name).offset for name, _ in struct._fields_)
    return (Size * len(sizes))(*sizes)


def _path():
    configured = os.environ.get("SVRF_LIBRARY")
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            raise ValueError("SVRF_LIBRARY must name an absolute library path")
        return path
    name = {"win32": "svrf_runtime.dll", "darwin": "libsvrf_runtime.dylib"}.get(
        sys.platform, "libsvrf_runtime.so")
    build = Path(__file__).resolve().parent.parent / "build"
    for preset in ("msvc", "gcc", "release"):
        candidate = build / preset / "native" / name
        if candidate.is_file():
            return candidate
    raise RuntimeError("Build the SVRF shared runtime or set SVRF_LIBRARY")


@lru_cache(maxsize=1)
def library():
    lib = c.CDLL(os.fspath(_path()))

    def bind(name, result, *args):
        try:
            fn = getattr(lib, "svrf_" + name)
        except AttributeError as exc:
            raise RuntimeError(f"Missing svrf_{name}; rebuild the SVRF shared runtime") from exc
        fn.argtypes, fn.restype = args, result
        return fn

    check = bind("abi_compatible", Int, c.c_uint, Size, Size, Size, Size)
    if not check(2, *map(c.sizeof, (Options, Validation, Diagnostic, Location))):
        raise RuntimeError("SVRF runtime ABI mismatch; rebuild the shared library")
    layout = _layout()
    if not bind("abi_layout", Int, c.POINTER(Size), Size)(layout, len(layout)):
        raise RuntimeError("SVRF runtime field layout mismatch; rebuild the shared library")
    out = c.POINTER(Ptr)
    bind("parse", Int, CString, Size, c.POINTER(Options), out)
    bind("validate", Int, CString, Size, c.POINTER(Validation), out)
    bind("analyze", Int, CString, Size, c.POINTER(Validation), out)
    bind("semantics", c.POINTER(Analysis), Ptr)
    bind("validate_incremental", Int, Ptr, CString, Size, c.POINTER(Options), out, c.POINTER(Size))
    bind("free", None, Ptr)
    bind("valid", Int, Ptr)
    bind("root", Ptr, Ptr)
    bind("diagnostic_count", Size, Ptr)
    bind("diagnostic_at", c.POINTER(Diagnostic), Ptr, Size)
    bind("input", String, Ptr)
    bind("source", String, Ptr, Span)
    bind("locate", Location, Ptr, Span)
    bind("typeof", Int, Ptr)
    bind("node_kind", CString, Ptr)
    bind("value_span", Span, Ptr)
    bind("field_name", CString, Ptr, Size)
    bind("at", Ptr, Ptr, Size)
    bind("count", Size, Ptr)
    bind("text", String, Ptr)
    bind("boolean", Int, Ptr)
    bind("index_create", Int, Ptr, out)
    bind("index_get", Int, Ptr, CString, c.POINTER(Nodes))
    bind("index_free", None, Ptr)
    bind("split_keywords", Size, Ptr, c.POINTER(Span), Size)
    return lib
