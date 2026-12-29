"""Unified runtime view over dialect, family, and support metadata."""

from __future__ import annotations

from dataclasses import dataclass

from . import ast
from .dialect_profile import (
    ProgramDialectProfile,
    analyze_program_dialects,
    iter_program_profile_matches,
    merge_program_dialect_profiles,
    profile_from_matches,
)
from .support_notice import SUPPORT_NOTICE_REGISTRY


@dataclass(frozen=True, slots=True)
class LimitedSupportMatch:
    notice: object
    node: object


@dataclass(frozen=True, slots=True)
class ValidationFeatures:
    profile: ProgramDialectProfile
    notices: tuple[LimitedSupportMatch, ...]
    opaque_by_file: dict[str, ast.EncryptedBlock]


def validation_features(program):
    """Collect first occurrences and profile counts from the same expanded AST."""
    opaque = {}
    notices = {}

    def matches():
        for entry, node in iter_program_profile_matches(program):
            if isinstance(node, ast.EncryptedBlock) and node.parse_status == "opaque":
                opaque.setdefault(node.filename or program.filename, node)
            notice = SUPPORT_NOTICE_REGISTRY.get(entry.name)
            if (notice is not None and notice.emit_warning and entry.support_level != "full"
                    and notice.name not in notices):
                notices[notice.name] = LimitedSupportMatch(notice, node)
            yield entry, node

    profile = profile_from_matches(matches())
    return ValidationFeatures(profile, tuple(notices.values()), opaque)


def analyze_program_profile(program):
    return analyze_program_dialects(program)


def merge_program_profiles(programs):
    return merge_program_dialect_profiles(analyze_program_profile(program) for program in programs)


def iter_limited_support_matches(program):
    seen = set()
    for entry, node in iter_program_profile_matches(program):
        notice = SUPPORT_NOTICE_REGISTRY.get(entry.name)
        if notice is None or not notice.emit_warning or entry.support_level == "full" or notice.name in seen:
            continue
        seen.add(notice.name)
        yield LimitedSupportMatch(notice=notice, node=node)
