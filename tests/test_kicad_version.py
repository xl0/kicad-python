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

"""Tests for KiCad API version resolution and sdist-safe pre-build handling."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(REPO_ROOT))

import build
from tools.kicad_version import resolve_kicad_api_version


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_resolve_uses_git_describe(tmp_path: Path) -> None:
    repo = tmp_path / "kicad"
    _init_repo(repo)
    (repo / "file.txt").write_text("one\n", encoding="utf-8")
    _commit(repo, "first")
    _git(repo, "tag", "-a", "1.2.3", "-m", "release")
    (repo / "file.txt").write_text("two\n", encoding="utf-8")
    _commit(repo, "second")

    assert re.fullmatch(r"1\.2\.3-1-g[0-9a-f]+", resolve_kicad_api_version(repo))


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_resolve_falls_back_to_cmake_and_sha(tmp_path: Path) -> None:
    repo = tmp_path / "kicad"
    _init_repo(repo)
    cmake = repo / "cmake" / "KiCadVersion.cmake"
    cmake.parent.mkdir(parents=True)
    cmake.write_text('set( KICAD_SEMANTIC_VERSION "10.99.0-unknown" )\n', encoding="utf-8")
    _commit(repo, "no tags here")

    assert re.fullmatch(r"10\.99\.0-unknown-g[0-9a-f]+", resolve_kicad_api_version(repo))

    plain = tmp_path / "plain"
    plain_cmake = plain / "cmake" / "KiCadVersion.cmake"
    plain_cmake.parent.mkdir(parents=True)
    plain_cmake.write_text('set( KICAD_SEMANTIC_VERSION "10.99.0-unknown" )\n', encoding="utf-8")
    assert resolve_kicad_api_version(plain) == "10.99.0-unknown"

    empty = tmp_path / "empty"
    empty.mkdir()
    assert resolve_kicad_api_version(empty) == "unknown"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_resolve_ignores_enclosing_repository_for_non_git_directory(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    _init_repo(outer)
    (outer / "file.txt").write_text("one\n", encoding="utf-8")
    _commit(outer, "first")
    _git(outer, "tag", "-a", "1.2.3", "-m", "release")

    nested = outer / "kipy-source"
    nested.mkdir()
    assert resolve_kicad_api_version(nested) == "unknown"

    cmake = nested / "cmake" / "KiCadVersion.cmake"
    cmake.parent.mkdir(parents=True)
    cmake.write_text('set( KICAD_SEMANTIC_VERSION "10.99.0-unknown" )\n', encoding="utf-8")
    assert resolve_kicad_api_version(nested) == "10.99.0-unknown"


def test_pre_build_preserves_generated_files_when_building_from_sdist(tmp_path: Path) -> None:
    proto_file = tmp_path / "kipy" / "proto" / "example_pb2.py"
    proto_file.parent.mkdir(parents=True)
    proto_file.write_text("# sentinel proto\n", encoding="utf-8")
    version_file = tmp_path / "kipy" / "kicad_api_version.py"
    version_file.write_text('# sentinel version\nKICAD_API_VERSION = "x"\n', encoding="utf-8")

    build.pre_build(tmp_path)

    assert proto_file.read_text(encoding="utf-8") == "# sentinel proto\n"
    assert (
        version_file.read_text(encoding="utf-8") == '# sentinel version\nKICAD_API_VERSION = "x"\n'
    )


def test_pre_build_rejects_incomplete_sdist_tree(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="generated"):
        build.pre_build(tmp_path)
