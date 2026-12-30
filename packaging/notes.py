"""Print what CHANGELOG.md says about a version, for the release page.   python packaging/notes.py v0.1.0

Fails when the tag, the code and the changelog do not agree, so a wrong tag stops the release before anything is built.
"""

import os
import re
import sys

from build import TOP, version


def notes(tag, changes, code):
    """The text below "## 0.1.0 (2026-01-31)"."""
    if tag != "v" + code:
        raise SystemExit(f"the tag is {tag}, but the code says {code}")
    found = re.search(rf"^## {re.escape(code)} \((.*?)\)\n(.*?)(?=^## |\Z)", changes, re.M | re.S)
    if not found:
        raise SystemExit(f"CHANGELOG.md has no part '## {code} (date)'")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", found[1]):
        raise SystemExit(f"CHANGELOG.md says '{found[1]}' for {code}: put the date there")
    return found[2].strip()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with open(os.path.join(TOP, "CHANGELOG.md"), encoding="utf-8") as f:
        print(notes(sys.argv[1], f.read(), version()))
