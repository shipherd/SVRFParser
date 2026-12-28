"""Joint prerequisites for conditional LVS MATRIX settings."""

from .preprocessor_guards import compatible, coverage, split_query


def matrix_severity(controls, required, conflict, region):
    """Return 0 for valid, 1 for possible conflict, 2 for definite conflict."""
    budget = 128

    def visit(query):
        nonlocal budget
        uncertain = coverage(controls[conflict], query)
        if uncertain == 2:
            return 2
        pivot = None
        for key in required:
            paths = controls[key]
            level = coverage(paths, query)
            if not level:
                return 2
            if level == 1:
                uncertain += 1
                if pivot is None:
                    pivot = paths

        # Only multiple partial conditions can jointly rule out every branch.
        if uncertain < 2:
            return uncertain
        if not budget:
            return 1
        budget -= 1
        owner = next(p for p in pivot if compatible(p, query))
        left, right = split_query(query, owner)
        return 2 if visit(left) == 2 and visit(right) == 2 else 1

    return visit(region)
