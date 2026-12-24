# Copyright The KiCad Developers
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import pytest

from kipy.common_types import Rectangle, Text
from kipy.geometry import Vector2
from kipy.schematic_types import (
    SchematicField,
    SchematicGraphicShape,
    SchematicPin,
    SchematicSymbol,
    SchematicSymbolChild,
    SchematicSymbolInstance,
    SchematicText,
    SchematicTextBox,
)


def test_symbol_child_round_trip_all_types() -> None:
    definition = SchematicSymbol()
    definition.add_item(SchematicPin())
    definition.add_item(SchematicField())
    definition.add_item(SchematicGraphicShape())
    definition.add_item(SchematicText())
    definition.add_item(SchematicTextBox())

    restored = SchematicSymbol(proto=definition.proto)
    assert [type(child.item) for child in restored.items] == [
        SchematicPin,
        SchematicField,
        SchematicGraphicShape,
        SchematicText,
        SchematicTextBox,
    ]


def test_symbol_add_item_wraps_concrete_items() -> None:
    definition = SchematicSymbol()
    pin = SchematicPin()
    definition.add_item(pin)
    assert len(definition.items) == 1
    assert type(definition.items[0]) is SchematicSymbolChild
    assert definition.items[0].item is pin
    assert definition.items[0].unit is None
    assert not definition.items[0].is_private

    definition.add_item(SchematicPin(), unit=2, is_private=True)
    wrapped = definition.items[1]
    assert type(wrapped) is SchematicSymbolChild
    assert wrapped.unit == 2
    assert wrapped.is_private

    child = SchematicSymbolChild()
    child.item = SchematicPin()
    definition.add_item(child, unit=3, is_private=True)
    assert definition.items[2] is child
    assert child.unit == 3
    assert child.is_private

    assert child.body_style is None
    child.body_style = 2
    assert child.proto.body_style.style == 2
    child.body_style = None
    assert child.body_style is None


def test_symbol_child_rejects_bare_graphic_shapes() -> None:
    definition = SchematicSymbol()
    with pytest.raises(TypeError):
        definition.add_item(Rectangle.from_coords(Vector2.from_xy(0, 0), Vector2.from_xy(1, 1)))  # type: ignore
    with pytest.raises(TypeError):
        definition.add_item(Text())  # type: ignore

    child = SchematicSymbolChild()
    with pytest.raises(TypeError):
        child.item = Rectangle.from_coords(Vector2.from_xy(0, 0), Vector2.from_xy(1, 1))  # type: ignore


def test_symbol_definition_pin_edits_propagate_to_parent_proto() -> None:
    symbol = SchematicSymbolInstance()
    pin = SchematicPin()
    pin.number = "1"
    pin.name = "original"
    pin.proto.custom_properties.add(key="example.tag", value="original-value")
    symbol.definition.add_item(pin, unit=1)

    symbol = SchematicSymbolInstance(proto=symbol.proto)
    edited = symbol.definition.pins[0]
    edited.name = "edited"
    edited.custom_properties[0].value = "updated-value"

    decoded = SchematicSymbolInstance(proto=symbol.proto)
    pin = decoded.definition.pins[0]
    assert pin.name == "edited"
    assert {prop.key: prop.value for prop in pin.custom_properties} == {
        "example.tag": "updated-value"
    }


def test_symbol_child_edits_after_pack_propagate() -> None:
    definition = SchematicSymbol()
    pin = SchematicPin()
    pin.number = "1"
    pin.name = "original"
    definition.add_item(pin)
    definition.add_item(SchematicPin())

    cached = definition.pins[0]
    _ = definition.proto
    cached.name = "edited"

    decoded = SchematicSymbol(proto=definition.proto)
    assert decoded.pins[0].name == "edited"


def test_symbol_proto_read_without_items_access_preserves_children() -> None:
    definition = SchematicSymbol()
    definition.add_item(SchematicPin())
    received = SchematicSymbol(proto=definition.proto)
    assert len(received.proto.items) == 1
