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

"""Live tests for library table mutation and footprint/symbol documents.

Requires``pytest --live`` plus a usable ``kicad-cli``.  See ``tests/conftest.py``.
"""

import os
import tempfile
from typing import cast

import pytest

from kipy import KiCad
from kipy.board_types import BoardLayer, BoardText
from kipy.common_types import LibraryIdentifier, LibraryTableEntry
from kipy.errors import ApiError, LibraryCommandError
from kipy.kicad import LibraryCommandStatus, LibraryTableScope, LibraryType
from kipy.proto.common.types import DocumentType, KiCadObjectType
from kipy.schematic_types import SchematicText

pytestmark = pytest.mark.live


def _lib_id(library: str, name: str) -> LibraryIdentifier:
    lib_id = LibraryIdentifier()
    lib_id.library = library
    lib_id.name = name
    return lib_id


def _table_entry(
    nickname: str,
    uri: str,
    library_type: LibraryType.ValueType,
) -> LibraryTableEntry:
    entry = LibraryTableEntry()
    entry.nickname = nickname
    entry.uri = uri
    entry.type = library_type
    entry.scope = LibraryTableScope.LTS_PROJECT
    return entry


def test_library_table_and_footprint_document(kicad: KiCad) -> None:
    temp_dir = tempfile.mkdtemp(prefix="kipy-live-lib-")
    board_doc = kicad.create_document(
        os.path.join(temp_dir, "lib_test.kicad_pcb"), DocumentType.DOCTYPE_PCB
    )

    try:
        kicad.load_all_libraries([LibraryType.LT_FOOTPRINT])

        entry = _table_entry(
            "KipyLiveFp", "${KIPRJMOD}/KipyLiveFp.pretty", LibraryType.LT_FOOTPRINT
        )
        kicad.add_library_table_entry(entry, LibraryTableScope.LTS_PROJECT)

        table = kicad.get_library_table(LibraryType.LT_FOOTPRINT, LibraryTableScope.LTS_PROJECT)
        assert table.valid
        assert table.path.endswith("fp-lib-table")
        rows = {row.nickname: row for row in table.rows}
        assert rows["KipyLiveFp"].uri == "${KIPRJMOD}/KipyLiveFp.pretty"
        assert rows["KipyLiveFp"].plugin_type == "KiCad"

        with pytest.raises(LibraryCommandError) as exc:
            kicad.add_library_table_entry(entry, LibraryTableScope.LTS_PROJECT)
        assert exc.value.code == LibraryCommandStatus.Code.LCS_ALREADY_EXISTS

        kicad.create_library(LibraryType.LT_FOOTPRINT, LibraryTableScope.LTS_PROJECT, "KipyLiveFp")

        with pytest.raises(LibraryCommandError):
            kicad.create_library(
                LibraryType.LT_FOOTPRINT, LibraryTableScope.LTS_PROJECT, "KipyLiveFp"
            )

        fp_id = _lib_id("KipyLiveFp", "LiveFp")
        fp_doc = kicad.create_document(fp_id, DocumentType.DOCTYPE_FOOTPRINT)

        footprint = kicad.get_footprint()
        assert footprint.library == "KipyLiveFp"
        assert footprint.name == "LiveFp"

        text = BoardText()
        text.value = "LiveFootprintText"
        text.layer = BoardLayer.BL_F_SilkS
        footprint.create_items(text)
        footprint.save()

        kicad.close_document(fp_doc)
        kicad.open_document(fp_id, DocumentType.DOCTYPE_FOOTPRINT)

        footprint = kicad.get_footprint()
        items = footprint.get_items(KiCadObjectType.KOT_PCB_TEXT)
        assert len(items) == 1
        assert cast(BoardText, items[0]).value == "LiveFootprintText"

        cast(BoardText, items[0]).value = "UpdatedFootprintText"
        footprint.update_items(items[0])
        footprint.save()

        copy_id = _lib_id("KipyLiveFp", "LiveFpCopy")
        footprint.save_as(copy_id)
        with pytest.raises(ApiError):
            footprint.save_as(copy_id)
        footprint.save_as(copy_id, overwrite=True)
        footprint.save_as("LiveFpCopyStr")

        kicad.close_document(fp_doc)
        kicad.open_document(copy_id, DocumentType.DOCTYPE_FOOTPRINT)
        copied = kicad.get_footprint()
        assert copied.name == "LiveFpCopy"
        copied_items = copied.get_items(KiCadObjectType.KOT_PCB_TEXT)
        assert len(copied_items) == 1
        assert cast(BoardText, copied_items[0]).value == "UpdatedFootprintText"

        copied.remove_items(copied_items[0])
        assert copied.get_items(KiCadObjectType.KOT_PCB_TEXT) == []

        kicad.delete_library_table_entry(
            LibraryType.LT_FOOTPRINT, "KipyLiveFp", LibraryTableScope.LTS_PROJECT
        )
        table = kicad.get_library_table(LibraryType.LT_FOOTPRINT, LibraryTableScope.LTS_PROJECT)
        assert all(row.nickname != "KipyLiveFp" for row in table.rows)
    finally:
        kicad.close_document(board_doc)


def test_symbol_document_round_trip(kicad: KiCad) -> None:
    temp_dir = tempfile.mkdtemp(prefix="kipy-live-lib-")
    board_doc = kicad.create_document(
        os.path.join(temp_dir, "lib_test.kicad_pcb"), DocumentType.DOCTYPE_PCB
    )

    try:
        kicad.load_all_libraries([LibraryType.LT_SYMBOL])

        entry = _table_entry(
            "KipyLiveSym", "${KIPRJMOD}/KipyLiveSym.kicad_sym", LibraryType.LT_SYMBOL
        )
        kicad.add_library_table_entry(entry, LibraryTableScope.LTS_PROJECT)
        kicad.create_library(LibraryType.LT_SYMBOL, LibraryTableScope.LTS_PROJECT, "KipyLiveSym")

        sym_id = _lib_id("KipyLiveSym", "LiveSym")
        sym_doc = kicad.create_document(sym_id, DocumentType.DOCTYPE_SYMBOL)

        symbol = kicad.get_symbol()
        assert symbol.library == "KipyLiveSym"
        assert symbol.name == "LiveSym"

        text = SchematicText()
        text.value = "LiveSymbolText"
        symbol.create_items(text)
        symbol.save()

        kicad.close_document(sym_doc)
        kicad.open_document(sym_id, DocumentType.DOCTYPE_SYMBOL)

        symbol = kicad.get_symbol()
        items = symbol.get_items(KiCadObjectType.KOT_SCH_TEXT)
        assert len(items) == 1
        assert cast(SchematicText, items[0]).value == "LiveSymbolText"

        copy_id = _lib_id("KipyLiveSym", "LiveSymCopy")
        symbol.save_as(copy_id)
        with pytest.raises(ApiError):
            symbol.save_as(copy_id)
        symbol.save_as(copy_id, overwrite=True)
        symbol.save_as("LiveSymCopyStr")

        kicad.close_document(sym_doc)
        kicad.open_document(copy_id, DocumentType.DOCTYPE_SYMBOL)
        copied = kicad.get_symbol()
        assert copied.name == "LiveSymCopy"
        copied_items = copied.get_items(KiCadObjectType.KOT_SCH_TEXT)
        assert len(copied_items) == 1
        assert cast(SchematicText, copied_items[0]).value == "LiveSymbolText"
    finally:
        kicad.close_document(board_doc)
