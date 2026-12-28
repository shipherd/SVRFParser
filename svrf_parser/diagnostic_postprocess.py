"""Diagnostic reclassification and policy helpers for validation."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from .diagnostics import SEVERITY_WARNING
from .name_syntax import ascii_name_key
from .unresolved_policy import is_unresolved_symbol_code
from .validation_common import (
    is_pathlike_filename,
    make_diagnostic,
    with_include_stack,
)

_UNDEFINED_SYMBOL_CODES = frozenset(
    {
        "semantic.reference.undefined",
        "semantic.reference.companion_candidate",
        "semantic.reference.external_candidate",
        "semantic.reference.scalar_undefined",
        "semantic.reference.local_scope_only",
        "semantic.varref.undefined",
    }
)

_CONDITIONAL_SYMBOL_CODES = frozenset({
    "semantic.reference.conditional", "semantic.reference.unavailable_branch",
})


def summarize_conditional_references(diagnostics):
    """Group repeated availability notices without suppressing their findings."""
    grouped = []
    indexes = {}
    for diagnostic in diagnostics:
        metadata = diagnostic.metadata or {}
        symbol = metadata.get("symbol")
        if diagnostic.code not in _CONDITIONAL_SYMBOL_CODES or not symbol:
            grouped.append(diagnostic)
            continue
        key = (diagnostic.filename, diagnostic.include_stack, diagnostic.code,
               ascii_name_key(str(symbol)), metadata.get("reference_context"))
        if key not in indexes:
            indexes[key] = len(grouped)
            grouped.append(diagnostic)
            continue
        index = indexes[key]
        first = grouped[index]
        details = dict(first.metadata or {})
        details["occurrence_count"] = details.get("occurrence_count", 1) + metadata.get("occurrence_count", 1)
        grouped[index] = replace(first, metadata=details)
    return grouped


def undefined_symbol_name(diagnostic):
    if diagnostic.code not in _UNDEFINED_SYMBOL_CODES:
        return None
    metadata = getattr(diagnostic, "metadata", None) or {}
    symbol = metadata.get("symbol")
    if symbol:
        return str(symbol)
    if diagnostic.code in {
        "semantic.reference.undefined",
        "semantic.reference.companion_candidate",
        "semantic.reference.external_candidate",
        "semantic.reference.scalar_undefined",
        "semantic.reference.local_scope_only",
    }:
        prefixes = (
            "Unknown layer or variable reference ",
            "Unresolved scalar parameter-like identifier ",
            "Reference ",
        )
        for prefix in prefixes:
            if diagnostic.message.startswith(prefix):
                tail = diagnostic.message[len(prefix) :]
                return tail.split(" ", 1)[0]
        return None
    if diagnostic.code == "semantic.varref.undefined":
        prefix = "Description variable reference ^"
        suffix = " has no matching VARIABLE"
        if diagnostic.message.startswith(prefix) and diagnostic.message.endswith(suffix):
            return diagnostic.message[len(prefix) : -len(suffix)]
    return None


def _external_context_preview():
    from .symbol_convention import SYMBOL_CONVENTION_REGISTRY

    contexts = tuple(
        value.replace("_", " ")
        for value in SYMBOL_CONVENTION_REGISTRY.external_unresolved_contexts
        if value != "companion_deck"
    )
    return ", ".join(contexts)


class CompanionIndex:
    """Sibling evidence is local to one validation and one source directory."""

    def __init__(self, filenames):
        self._paths = {name: Path(name).resolve() for name in filenames if is_pathlike_filename(name)}
        self._known = frozenset(self._paths.values())
        self._files = {}
        self._hits = {}

    def _siblings(self, directory):
        try:
            siblings = sorted(directory.iterdir())
        except OSError:
            return
        for path in siblings:
            if path in self._known:
                continue
            try:
                if not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved in self._known:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except (OSError, RuntimeError):
                continue
            yield resolved.name, text

    def preview(self, filename, symbol):
        directory = self._paths[filename].parent
        key = directory, ascii_name_key(symbol)
        if key not in self._hits:
            if directory not in self._files:
                self._files[directory] = tuple(self._siblings(directory))
            pattern = re.compile(rf"(?<!\w){re.escape(symbol)}(?!\w)", re.ASCII | re.IGNORECASE)
            names = []
            for name, text in self._files[directory]:
                if pattern.search(text):
                    if len(names) == 3:
                        names.append("...")
                        break
                    names.append(name)
            self._hits[key] = ", ".join(names)
        return self._hits[key]


def reclassify_unresolved_reference_diagnostics(doc, diagnostics, companions):
    if not is_pathlike_filename(doc.filename):
        return diagnostics

    rewritten = []
    external_contexts = _external_context_preview()
    for diagnostic in diagnostics:
        if diagnostic.code != "semantic.reference.undefined":
            rewritten.append(diagnostic)
            continue
        name = undefined_symbol_name(diagnostic)
        if not name:
            rewritten.append(diagnostic)
            continue
        preview = companions.preview(doc.filename, name)
        if preview:
            rewritten.append(
                replace(
                    diagnostic,
                    code="semantic.reference.companion_candidate",
                    message=(
                        f"Reference {name} has no visible plaintext definition in this file "
                        f"but appears in sibling companion SVRF files ({preview})"
                    ),
                )
            )
            continue
        rewritten.append(
            replace(
                diagnostic,
                code="semantic.reference.external_candidate",
                message=(
                    f"Reference {name} has no visible plaintext definition in this file or sibling "
                    f"companion decks; it may come from {external_contexts}"
                ),
            )
        )
    return rewritten


def warn_encrypted_blocks_may_define_symbols(doc, diagnostics, warnings, encrypted):
    if encrypted is None:
        return

    names = []
    seen = set()
    for diagnostic in diagnostics:
        name = undefined_symbol_name(diagnostic)
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
        if len(names) > 5:
            break

    if not names:
        return

    preview = ", ".join(names[:5])
    if len(names) > 5:
        preview = f"{preview}, ..."
    warnings.append(
        with_include_stack(
            make_diagnostic(
                SEVERITY_WARNING,
                "validation.encrypted_blocks.possible_hidden_definitions",
                "This file contains encrypted SVRF blocks; some unresolved symbols may be defined there"
                f" ({preview})",
                filename=doc.filename,
                line=encrypted.line,
                col=encrypted.col,
                end_line=encrypted.end_line,
                end_col=encrypted.end_col,
                start_offset=encrypted.start_offset,
                end_offset=encrypted.end_offset,
                snippet=encrypted.source_text,
            ),
            encrypted.include_stack,
        )
    )


def warn_limited_support_features(doc, warnings, matches):
    for match in matches:
        notice = match.notice
        node = match.node
        warnings.append(
            with_include_stack(
                make_diagnostic(
                    SEVERITY_WARNING,
                    notice.warning_code,
                    notice.message,
                    filename=node.filename or doc.filename,
                    line=node.line,
                    col=node.col,
                    end_line=node.end_line,
                    end_col=node.end_col,
                    start_offset=node.start_offset,
                    end_offset=node.end_offset,
                    snippet=node.source_text,
                ),
                node.include_stack,
            )
        )


def unresolved_diagnostic_key(diagnostic):
    name = undefined_symbol_name(diagnostic)
    if not name:
        return None
    return (diagnostic.filename, ascii_name_key(name), diagnostic.code)


def apply_unresolved_symbol_policy(
    diagnostics,
    *,
    strict,
    unresolved_policy,
    symbol_manifest,
    policy_summary,
    is_manifest_suppressible_code,
):
    if strict or unresolved_policy == "strict":
        count = sum(is_unresolved_symbol_code(diag.code) for diag in diagnostics)
        policy_summary.raw_unresolved_count += count
        policy_summary.deduped_unresolved_count += count
        policy_summary.remaining_unresolved_count += count
        return diagnostics

    kept = []
    seen = set()
    deduped_unresolved = 0
    remaining_unresolved = 0
    manifest_resolved = 0
    for diagnostic in diagnostics:
        if not is_unresolved_symbol_code(diagnostic.code):
            kept.append(diagnostic)
            continue
        policy_summary.raw_unresolved_count += 1
        key = unresolved_diagnostic_key(diagnostic)
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        deduped_unresolved += 1
        name = undefined_symbol_name(diagnostic)
        if (
            name
            and symbol_manifest is not None
            and is_manifest_suppressible_code(diagnostic.code)
            and symbol_manifest.resolves_symbol(diagnostic.filename, name)
        ):
            manifest_resolved += 1
            policy_summary.manifest_resolved_symbols.add(ascii_name_key(name))
            continue
        remaining_unresolved += 1
        kept.append(diagnostic)
    policy_summary.deduped_unresolved_count += deduped_unresolved
    policy_summary.manifest_resolved_count += manifest_resolved
    policy_summary.remaining_unresolved_count += remaining_unresolved
    return kept
