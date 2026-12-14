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

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


def collect_proto_sources(input_path: str) -> list[str]:
    """Return the absolute path of every ``.proto`` file under *input_path*."""
    root = Path(input_path).resolve()
    return sorted(str(path) for path in root.rglob("*.proto"))


def _protoc_command() -> list[str]:
    """Return the protoc invocation to generate code with.

    The protoc that the build environment pinned (``protoc-wheel-0``) is used
    rather than whatever ``protoc`` comes first on ``PATH``, so that the
    generated code always matches the protobuf runtime.
    """
    try:
        import protoc
    except ImportError:
        pass
    else:
        executable = getattr(protoc, "PROTOC_EXE", "")
        if executable and os.path.isfile(executable):
            return [Path(executable).as_posix()]

    found = shutil.which("protoc")
    return [Path(found).as_posix()] if found else ["protoc"]


def _protol_command() -> list[str]:
    """Return the protoletariat invocation to post-process the code with."""
    try:
        import protoletariat  # noqa: F401
    except ImportError:
        pass
    else:
        return [sys.executable, "-m", "protoletariat"]

    found = shutil.which("protol")
    return [Path(found).as_posix()] if found else ["protol"]


def verify_generated_imports(output_path: str | os.PathLike[str]) -> None:
    """Fail if protoc's absolute imports survived post-processing.

    protoc emits imports such as ``from common.types import enums_pb2``, which
    only resolve when the top-level proto package happens to be installed on
    its own.  protoletariat rewrites them in place to relative imports
    (``from ...common.types import enums_pb2``), but it exits successfully
    without rewriting anything when it cannot find the generated files, so the
    output is checked rather than the exit code.
    """
    output = Path(output_path)
    packages = sorted(
        entry.name for entry in output.iterdir() if entry.is_dir() and entry.name != "__pycache__"
    )
    if not packages:
        return

    alternatives = "|".join(map(re.escape, packages))
    pattern = re.compile(rf"^(?:from|import)\s+(?:{alternatives})\b", re.MULTILINE)

    unrewritten = []
    for module in sorted(output.rglob("*_pb2.py")):
        text = module.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            unrewritten.append(f"  {module.relative_to(output).as_posix()}: {match.group(0)}")

    if unrewritten:
        raise RuntimeError(
            "protobuf post-processing did not rewrite absolute imports, so the generated "
            "package would fail to import once installed:\n"
            + "\n".join(unrewritten)
            + "\nCheck that both tools come from the build environment."
        )


def generate_protos(
    input_path: str,
    output_path: str,
    protoc: str | None = None,
    protol: str | None = None,
) -> None:
    proto_path = Path(input_path).resolve().as_posix()
    proto_out = Path(output_path).resolve().as_posix()
    Path(proto_out).mkdir(parents=True, exist_ok=True)

    sources = collect_proto_sources(input_path)
    protoc_cmd = [protoc] if protoc else _protoc_command()
    protol_cmd = [protol] if protol else _protol_command()

    print(f"Generating Python classes from protobuf files (protoc: {' '.join(protoc_cmd)})...")
    subprocess.run(
        [
            *protoc_cmd,
            "--python_out=" + proto_out,
            "--mypy_out=" + proto_out,
            "--proto_path=" + proto_path,
            "--experimental_allow_proto3_optional",  # Needed for old protoc versions
            *sources,
        ],
        check=True,
    )

    print(f"Post-processing with protoletariat (protol: {' '.join(protol_cmd)})...")
    subprocess.run(
        [
            *protol_cmd,
            "--dont-create-package",
            "--in-place",
            "--exclude-google-imports",
            "--python-out",
            proto_out,
            "protoc",
            "--protoc-path",
            shlex.join(protoc_cmd),
            "--experimental_allow_proto3_optional",  # Needed for old protoc versions
            "--proto-path",
            proto_path,
            *sources,
        ],
        check=True,
    )

    verify_generated_imports(proto_out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("--input", default="kicad/api/proto")
    parser.add_argument("--output", default="kipy/proto")
    parser.add_argument(
        "--protoc",
        help="Path to protoc (default: the protoc installed in the build environment)",
    )
    parser.add_argument(
        "--protol",
        help="Path to protoletariat (default: the protoletariat installed "
        "in the build environment)",
    )

    args = parser.parse_args()

    generate_protos(
        os.path.abspath(args.input), os.path.abspath(args.output), args.protoc, args.protol
    )
