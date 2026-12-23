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

"""Wrapper for a footprint open in a footprint editor document"""

from __future__ import annotations

from typing import Any, cast

from google.protobuf.empty_pb2 import Empty

from kipy.board_types import (
    BoardItem,
    BoardShape,
    Dimension,
    Group,
    to_concrete_board_shape,
    to_concrete_dimension,
    unwrap,
)
from kipy.client import KiCadClient
from kipy.common_types import LibraryIdentifier
from kipy.editor import EditorCommandsHandler
from kipy.proto.common.commands import editor_commands_pb2
from kipy.proto.common.types import DocumentSpecifier


class FootprintDocument(EditorCommandsHandler["BoardItem"]):
    """A footprint open in the footprint editor.

    .. versionadded:: 0.x.0 (KiCad 11.0)
    """

    def __init__(self, kicad: KiCadClient, document: DocumentSpecifier) -> None:
        self._kicad = kicad
        self._doc = document

    def __repr__(self) -> str:
        return f"FootprintDocument(library={self.library!r}, name={self.name!r})"

    @property
    def client(self) -> KiCadClient:
        return self._kicad

    @property
    def document(self) -> DocumentSpecifier:
        return self._doc

    @property
    def library(self) -> str:
        """The nickname of the library containing this footprint"""
        return self._doc.lib_id.library_nickname

    @property
    def name(self) -> str:
        """The footprint name within its library"""
        return self._doc.lib_id.entry_name

    def _item_from_message(self, message: Any) -> BoardItem:
        """Converts a packed protobuf message into a concrete board item wrapper"""
        item = unwrap(message)
        assert isinstance(item, BoardItem)

        if isinstance(item, Group):
            item._item_resolver = self.get_items_by_id
        elif isinstance(item, BoardShape):
            item = to_concrete_board_shape(cast(BoardShape, item))
        elif isinstance(item, Dimension):
            item = to_concrete_dimension(cast(Dimension, item))

        return item

    def save_as(  # type: ignore[override]
        self, name: str | LibraryIdentifier, overwrite: bool = False
    ) -> None:
        """Saves a copy of this footprint to a library.

        :param name: The destination, either a :class:`LibraryIdentifier` or a
            ``"NewName"`` (same library) / ``"Library:NewName"`` string
        :param overwrite: If True, an existing footprint of the same name is replaced
        """
        if isinstance(name, LibraryIdentifier):
            library = name.library or self.library
            entry = name.name
        else:
            library, sep, entry = name.partition(":")
            if not sep:
                library, entry = self.library, name

        if not library or not entry:
            raise ValueError("save_as requires a library nickname and a footprint name")

        command = editor_commands_pb2.SaveCopyOfDocument()
        command.document.CopyFrom(self._doc)
        command.library_id.library_nickname = library
        command.library_id.entry_name = entry
        command.options.overwrite = overwrite
        self._kicad.send(command, Empty)
