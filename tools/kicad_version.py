# Copyright The KiCad Developers
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the “Software”), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Resolve the KiCad API version from a source tree or a shallow submodule."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_SEMANTIC_VERSION_RE = re.compile(r'set\(\s*KICAD_SEMANTIC_VERSION\s+"([^"]+)"\s*\)')


def _git_output(kicad_dir: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=kicad_dir,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None

    if result.returncode != 0:
        return None

    output = result.stdout.strip()
    return output or None


def _at_worktree_root(kicad_dir: Path) -> bool:
    """Return whether *kicad_dir* is the root of its own git worktree."""
    top_level = _git_output(kicad_dir, "rev-parse", "--show-toplevel")
    return top_level is not None and Path(top_level).resolve() == kicad_dir.resolve()


def resolve_kicad_api_version(kicad_dir: Path) -> str:
    """Return the version string for the KiCad source tree at *kicad_dir*.

    Uses ``git describe --long`` when full history and tags are available.
    Shallow submodule checkouts have neither, so fall back to the semantic
    version in ``cmake/KiCadVersion.cmake`` plus the abbreviated commit hash.
    """
    is_worktree_root = _at_worktree_root(kicad_dir)
    if is_worktree_root:
        description = _git_output(kicad_dir, "describe", "--long")
        if description:
            return description

    cmake_version = kicad_dir / "cmake" / "KiCadVersion.cmake"
    try:
        cmake_text = cmake_version.read_text(encoding="utf-8")
    except OSError:
        return "unknown"

    match = _SEMANTIC_VERSION_RE.search(cmake_text)
    if not match:
        return "unknown"

    semantic = match.group(1)
    if is_worktree_root:
        sha = _git_output(kicad_dir, "rev-parse", "--short=12", "HEAD")
        if sha:
            return f"{semantic}-g{sha}"
    return semantic
