# Copyright The KiCad Developers
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the “Software”), to deal
# in the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
# the Software, and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
# FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
# COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
# IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

"""Tests for footprint-local coordinate handling in kicad-python."""

from __future__ import annotations

from kipy.board_types import BoardLayer, FootprintInstance, Pad, unwrap
from kipy.geometry import Angle, Vector2


def _make_footprint(local_coordinates: bool) -> FootprintInstance:
    footprint = FootprintInstance(local_coordinates=local_coordinates)
    footprint.layer = BoardLayer.BL_F_Cu

    pad = Pad()
    pad.position = Vector2.from_xy_mm(2, 0)
    footprint.definition.add_item(pad)
    return footprint


def test_local_coordinate_setters_leave_children_unchanged() -> None:
    footprint = _make_footprint(local_coordinates=True)
    footprint.position = Vector2.from_xy_mm(10, 10)
    footprint.orientation = Angle.from_degrees(90)

    assert footprint.position == Vector2.from_xy_mm(10, 10)
    assert footprint.orientation.degrees == 90
    assert footprint.definition.pads[0].position == Vector2.from_xy_mm(2, 0)


def test_legacy_coordinate_setters_move_and_rotate_children() -> None:
    footprint = _make_footprint(local_coordinates=False)
    footprint.position = Vector2.from_xy_mm(10, 10)
    footprint.orientation = Angle.from_degrees(90)

    assert footprint.position == Vector2.from_xy_mm(10, 10)
    assert footprint.orientation.degrees == 90
    assert footprint.definition.pads[0].position == Vector2.from_xy_mm(10, 8)


def test_local_coordinates_are_converted_for_legacy_servers() -> None:
    footprint = _make_footprint(local_coordinates=True)
    footprint.position = Vector2.from_xy_mm(10, 10)
    footprint.orientation = Angle.from_degrees(90)

    converted = footprint._board_coordinate_proto()
    pads = [unwrap(item) for item in converted.definition.items]

    assert converted.position.x_nm == 10_000_000
    assert converted.position.y_nm == 10_000_000
    assert converted.orientation.value_degrees == 90
    assert isinstance(pads[0], Pad)
    assert pads[0].position == Vector2.from_xy_mm(10, 8)
