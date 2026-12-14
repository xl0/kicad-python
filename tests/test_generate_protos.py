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

"""Tests for the build-time protobuf code generation."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTO_INPUT = REPO_ROOT / "kicad" / "api" / "proto"

sys.path.insert(0, str(REPO_ROOT))

from tools.generate_protos import (
    collect_proto_sources,
    generate_protos,
    verify_generated_imports,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_collect_proto_sources_finds_nested_files_under_relative_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "proto" / "board.proto", "")
    _write(tmp_path / "proto" / "common" / "types" / "base_types.proto", "")
    monkeypatch.chdir(tmp_path)

    sources = collect_proto_sources("proto")

    assert [Path(source).name for source in sources] == ["board.proto", "base_types.proto"]
    assert all(Path(source).is_file() for source in sources)


def test_verify_generated_imports_rejects_absolute_proto_imports(tmp_path: Path) -> None:
    output = tmp_path / "out"
    _write(
        output / "common" / "types" / "base_types_pb2.py",
        "from common.types import enums_pb2 as common_dot_types_dot_enums__pb2\n",
    )

    with pytest.raises(RuntimeError, match="base_types_pb2.py"):
        verify_generated_imports(output)


def test_verify_generated_imports_rejects_legacy_import_form(tmp_path: Path) -> None:
    output = tmp_path / "out"
    _write(output / "common" / "types" / "base_types_pb2.py", "")
    _write(
        output / "board" / "board_types_pb2.py",
        "import common.types.base_types_pb2 as common_dot_types_dot_base_types__pb2\n",
    )

    with pytest.raises(RuntimeError, match="board_types_pb2.py"):
        verify_generated_imports(output)


def test_verify_generated_imports_accepts_rewritten_imports(tmp_path: Path) -> None:
    output = tmp_path / "out"
    _write(
        output / "common" / "types" / "base_types_pb2.py",
        "from google.protobuf import field_mask_pb2 as google_dot_protobuf_dot_field__mask__pb2\n"
        "from ...common.types import enums_pb2 as common_dot_types_dot_enums__pb2\n",
    )

    verify_generated_imports(output)


@pytest.mark.skipif(not PROTO_INPUT.is_dir(), reason="kicad submodule not initialized")
@pytest.mark.skipif(shutil.which("protoc") is None, reason="protoc not installed")
@pytest.mark.skipif(os.name == "nt", reason="the stub tool is a POSIX shell script")
def test_generate_protos_fails_when_post_processing_rewrites_nothing(tmp_path: Path) -> None:
    """protoletariat exits 0 without rewriting when it cannot find the generated files.

    The build must not ship a package whose modules cannot be imported.
    """
    stub_protol = tmp_path / "protol"
    stub_protol.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    stub_protol.chmod(0o755)

    with pytest.raises(RuntimeError, match="did not rewrite"):
        generate_protos(str(PROTO_INPUT), str(tmp_path / "out"), protol=str(stub_protol))


@pytest.mark.skipif(not PROTO_INPUT.is_dir(), reason="kicad submodule not initialized")
@pytest.mark.skipif(shutil.which("protoc") is None, reason="protoc not installed")
def test_generate_protos_rewrites_absolute_imports(tmp_path: Path) -> None:
    output = tmp_path / "out"

    generate_protos(str(PROTO_INPUT), str(output))

    verify_generated_imports(output)
    base_types = (output / "common" / "types" / "base_types_pb2.py").read_text(encoding="utf-8")
    assert "from ...common.types import enums_pb2" in base_types
