"""Document comparison shared by the tests that compare with AIPE-Core's fixtures."""

from __future__ import annotations


def differences(a, b, path="$", ignore=("description", "id", "provenance", "operating_point")):
    """Structural and numerical (nine significant digits) differences between two document dictionaries."""
    found = []
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key in ignore:
                continue
            if key not in a or key not in b:
                found.append(f"{path}.{key}: only in one document")
            else:
                found += differences(a[key], b[key], f"{path}.{key}", ignore)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: lengths {len(a)} and {len(b)}"]
        for index, (x, y) in enumerate(zip(a, b, strict=True)):
            found += differences(x, y, f"{path}[{index}]", ignore)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if abs(a - b) > 1e-8 * max(abs(a), abs(b)) and abs(a - b) > 1e-13:
            found.append(f"{path}: {a!r} and {b!r}")
    elif a != b:
        found.append(f"{path}: {a!r} and {b!r}")
    return found
