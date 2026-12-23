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
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM
# THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

"""Live tests for geometry properties and moving/rotating board items.

These tests talk to a real, headless KiCad started via ``kicad-cli api-server``.
They are skipped unless ``pytest --live`` is passed and a ``kicad-cli`` binary is
available (via the ``KICAD_CLI`` environment variable, a repo-root ``.env`` file,
or the default install locations).  See ``tests/conftest.py``.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import cast

import pytest

from kipy import KiCad
from kipy.board import Board
from kipy.board_types import ArcTrack, BoardLayer, BoardPolygon, FootprintInstance, Pad, Track
from kipy.geometry import Angle, Vector2
from kipy.proto.board import board_rules_pb2, board_tasks_pb2
from kipy.proto.common import tasks_pb2
from kipy.proto.common.types import (
    DocumentType,
    LibraryLoadStatus,
    LibraryType,
)
from kipy.util.units import from_mm

pytestmark = pytest.mark.live


def _make_footprint(reference: str, pad_offset_mm: tuple[float, float]) -> FootprintInstance:
    footprint = FootprintInstance()
    footprint.layer = BoardLayer.BL_F_Cu
    footprint.reference_field.text.value = reference
    pad = Pad()
    pad.position = Vector2.from_xy_mm(*pad_offset_mm)
    footprint.definition.add_item(pad)
    return footprint


def _fetch_footprint(board: Board, footprint: FootprintInstance) -> FootprintInstance:
    """Re-fetches a footprint from the board, proving the round trip to KiCad."""
    fetched = [fp for fp in board.get_footprints() if fp.id == footprint.id]
    assert len(fetched) == 1
    return fetched[0]


def _fetch_track(board: Board, track: Track | ArcTrack) -> Track | ArcTrack:
    fetched = [t for t in board.get_tracks() if t.id == track.id]
    assert len(fetched) == 1
    return fetched[0]


def _run_drc(kicad: KiCad, board: Board) -> board_tasks_pb2.DrcTaskResult:
    """Runs the KiCad DRC task and returns its result once complete."""
    response = kicad._client.send(
        board_tasks_pb2.StartDrcTask(board=board.document),
        tasks_pb2.StartTaskResponse,
    )
    token = response.token
    deadline = time.monotonic() + 30.0

    while True:
        status = kicad._client.send(
            tasks_pb2.GetTaskStatus(token=token), tasks_pb2.TaskStatusResponse
        )
        if status.state != tasks_pb2.TS_RUNNING:
            break
        if time.monotonic() >= deadline:
            pytest.fail("timed out waiting for DRC task to complete")
        time.sleep(0.05)

    assert status.state == tasks_pb2.TS_COMPLETED, status.error_message
    return kicad._client.send(
        board_tasks_pb2.GetDrcTaskResult(token=token), board_tasks_pb2.DrcTaskResult
    )


def _load_footprint_libraries(kicad: KiCad) -> None:
    kicad.load_all_libraries([LibraryType.LT_FOOTPRINT])
    statuses = kicad.wait_for_libraries([LibraryType.LT_FOOTPRINT], timeout_s=30.0)
    test_lib = next(status for status in statuses if status.nickname == "TestLib")
    assert test_lib.status == LibraryLoadStatus.LLS_LOADED, test_lib.error_message


def test_footprint_position_view_is_mutable(board: Board) -> None:
    """The position property returns a live view of the item's proto: mutating it
    in place must be visible locally and persist through update_items."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    assert created.position == Vector2.from_xy(0, 0)

    created.position.x = from_mm(20)
    created.position.y = from_mm(30)
    assert created.position == Vector2.from_xy_mm(20, 30)

    board.update_items([created])
    fetched = _fetch_footprint(board, created)
    assert fetched.position == Vector2.from_xy_mm(20, 30)


def test_footprint_position_view_supports_iadd(board: Board) -> None:
    """+= on the position view mutates the underlying proto in place."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    created.position += Vector2.from_xy_mm(5, 0)

    board.update_items([created])
    fetched = _fetch_footprint(board, created)
    assert fetched.position == Vector2.from_xy_mm(5, 0)


def test_footprint_created_with_initial_pose_keeps_local_children(board: Board) -> None:
    """A new footprint can have its placement set before creation."""
    footprint = _make_footprint("R1", (1, 0))
    footprint.position = Vector2.from_xy_mm(10, 10)
    footprint.orientation = Angle.from_degrees(90)

    created = cast(FootprintInstance, board.create_items(footprint)[0])
    fetched = _fetch_footprint(board, created)

    assert fetched.position == Vector2.from_xy_mm(10, 10)
    assert fetched.orientation.degrees == pytest.approx(90)
    assert fetched.definition.pads[0].position == Vector2.from_xy_mm(1, 0)


def test_footprint_position_setter_keeps_local_children(board: Board) -> None:
    """Assigning a new position only changes the footprint placement; children are local."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    created.position = Vector2.from_xy_mm(10, 10)
    board.update_items([created])

    fetched = _fetch_footprint(board, created)
    assert fetched.position == Vector2.from_xy_mm(10, 10)
    assert fetched.definition.pads[0].position == Vector2.from_xy_mm(1, 0)
    assert fetched.reference_field.text.position == Vector2.from_xy_mm(0, 0)


def test_footprint_orientation_view_is_mutable(board: Board) -> None:
    """The orientation property returns a live view: mutating it in place must be
    visible locally and persist through update_items."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    assert created.orientation.degrees == 0

    created.orientation.degrees = 45
    assert created.orientation.degrees == pytest.approx(45)

    board.update_items([created])
    fetched = _fetch_footprint(board, created)
    assert fetched.orientation.degrees == pytest.approx(45)


def test_footprint_orientation_setter_keeps_local_children(board: Board) -> None:
    """Changing the orientation leaves the footprint-local child coordinates untouched."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (2, 0)))[0])
    created.orientation = Angle.from_degrees(90)
    board.update_items([created])

    fetched = _fetch_footprint(board, created)
    assert fetched.orientation.degrees == pytest.approx(90)
    assert fetched.definition.pads[0].position == Vector2.from_xy_mm(2, 0)


def test_footprint_orientation_setter_normalizes(board: Board) -> None:
    """The setter normalizes to [-180, 180) while leaving local children unchanged."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (2, 0)))[0])
    created.orientation = Angle.from_degrees(450)
    board.update_items([created])

    fetched = _fetch_footprint(board, created)
    assert fetched.orientation.degrees == pytest.approx(90)
    assert fetched.definition.pads[0].position == Vector2.from_xy_mm(2, 0)


def test_footprint_orientation_setter_does_not_mutate_argument(board: Board) -> None:
    """The setter must not normalize the caller's Angle object in place."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    angle = Angle.from_degrees(370)
    created.orientation = angle
    assert angle.degrees == pytest.approx(370)


def test_footprint_rotation_round_trip_matches_expected_positions(board: Board) -> None:
    """A footprint rotated through 0/90/180/270 degrees keeps its local child coordinates.

    Angles are stored normalized to [-180, 180), so 270 comes back as -90.
    """
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (2, 0)))[0])
    # (set degrees, expected stored degrees)
    expected = [(0, 0), (90, 90), (180, 180), (270, -90)]

    for degrees, stored in expected:
        created.orientation = Angle.from_degrees(degrees)
        board.update_items([created])
        fetched = _fetch_footprint(board, created)
        assert fetched.orientation.degrees == pytest.approx(stored)
        assert fetched.definition.pads[0].position == Vector2.from_xy_mm(2, 0)


def test_pad_angle_view_is_mutable_and_persists(board: Board) -> None:
    """PadStack.angle returns a live view; mutating it persists through
    update_items."""
    created = cast(FootprintInstance, board.create_items(_make_footprint("R1", (1, 0)))[0])
    fetched = _fetch_footprint(board, created)

    pad = fetched.definition.pads[0]
    pad.padstack.angle.degrees = 30
    board.update_items([fetched])

    refetched = _fetch_footprint(board, created)
    assert refetched.definition.pads[0].padstack.angle.degrees == pytest.approx(30)


def test_track_start_view_is_mutable_and_persists(board: Board) -> None:
    """Track start/end are live views; += moves the endpoint and persists."""
    track = Track()
    track.layer = BoardLayer.BL_F_Cu
    track.start = Vector2.from_xy_mm(10, 10)
    track.end = Vector2.from_xy_mm(30, 10)
    track.width = from_mm(0.2)
    created = cast(Track, board.create_items(track)[0])

    fetched = _fetch_track(board, created)
    fetched.start += Vector2.from_xy_mm(1, 0)
    board.update_items([fetched])

    refetched = _fetch_track(board, created)
    assert refetched.start == Vector2.from_xy_mm(11, 10)
    assert refetched.end == Vector2.from_xy_mm(30, 10)


def test_footprint_non_cardinal_graphics_survive_save_reload(kicad: KiCad, tmp_path: Path) -> None:
    """Rotating a footprint with non-cardinal-angle graphics keeps exact local coordinates.

    The saved and reloaded board must also pass library parity: no
    ``lib_footprint_mismatch`` violations after reopening the project.
    """
    # TODO(JE) update once we have lib creation APIs
    library = tmp_path / "TestLib.pretty"
    library.mkdir()
    (library / "RotatedGraphic.kicad_mod").write_text(
        """(footprint "RotatedGraphic"
  (version 20241229)
  (generator "test")
  (layer "F.Cu")
  (attr smd)
  (property "Reference" "REF**" (at 0 -2 0) (layer "F.SilkS")
    (uuid "11111111-1111-1111-1111-111111111111")
    (effects (font (size 1 1) (thickness 0.15))))
  (property "Value" "RotatedGraphic" (at 0 2 0) (layer "F.Fab")
    (uuid "22222222-2222-2222-2222-222222222222")
    (effects (font (size 1 1) (thickness 0.15))))
  (fp_poly
    (pts (xy 0 0) (xy 2 2) (xy 0 4) (xy -2 2))
    (stroke (width 0.1) (type solid))
    (fill none)
    (layer "F.SilkS")
    (uuid "33333333-3333-3333-3333-333333333333"))
  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Paste" "F.Mask")
    (uuid "44444444-4444-4444-4444-444444444444"))
)
"""
    )
    (tmp_path / "fp-lib-table").write_text(
        f"""(fp_lib_table
  (version 7)
  (lib (name "TestLib")(type "KiCad")(uri "{library.as_posix()}")(options "")(descr ""))
)
"""
    )
    board_path = tmp_path / "live.kicad_pcb"
    expected_local = [
        Vector2.from_xy(0, 0),
        Vector2.from_xy_mm(2, 2),
        Vector2.from_xy_mm(0, 4),
        Vector2.from_xy_mm(-2, 2),
    ]

    def polygon_points(footprint: FootprintInstance) -> list[Vector2]:
        shapes = footprint.definition.shapes
        assert len(shapes) == 1
        shape = shapes[0]
        assert isinstance(shape, BoardPolygon)
        return [node.point for node in shape.polygons[0].outline.nodes]

    hard_angles = [18.0, 22.5, 36.0, 7.5, 3.75]
    doc = kicad.create_document(str(board_path), DocumentType.DOCTYPE_PCB)
    try:
        _load_footprint_libraries(kicad)
        board = kicad.get_board()
        footprint = board.place_footprint_from_library(
            "TestLib:RotatedGraphic", Vector2.from_xy_mm(50, 50), Angle.from_degrees(30)
        )
        assert polygon_points(footprint) == expected_local

        for angle in hard_angles:
            footprint.orientation = Angle.from_degrees(angle)
            board.update_items([footprint])
            updated = _fetch_footprint(board, footprint)
            assert updated.orientation.degrees == pytest.approx(angle)
            assert polygon_points(updated) == expected_local

        final_angle = hard_angles[-1]
        board.save()
        kicad.close_document(doc)
        doc = kicad.open_document(str(board_path), DocumentType.DOCTYPE_PCB)
        _load_footprint_libraries(kicad)

        board = kicad.get_board()
        reloaded = board.get_footprints()[0]
        assert reloaded.orientation.degrees == pytest.approx(final_angle)
        assert reloaded.definition.id.library == "TestLib"
        assert reloaded.definition.id.name == "RotatedGraphic"
        assert polygon_points(reloaded) == expected_local

        result = _run_drc(kicad, board)
        violation_types = {violation.error_type for violation in result.violations}
        assert board_rules_pb2.DRCET_LIB_FOOTPRINT_MISMATCH not in violation_types
        assert board_rules_pb2.DRCET_LIB_FOOTPRINT_ISSUES not in violation_types
    finally:
        kicad.close_document(doc)


def test_track_rotate_via_geometry_helper(board: Board) -> None:
    """Rotating both endpoints of a track with Vector2.rotate lands them where
    KiCad's own rotation would."""
    track = Track()
    track.layer = BoardLayer.BL_F_Cu
    track.start = Vector2.from_xy_mm(10, 10)
    track.end = Vector2.from_xy_mm(20, 10)
    track.width = from_mm(0.2)
    created = cast(Track, board.create_items(track)[0])

    fetched = _fetch_track(board, created)
    center = Vector2.from_xy_mm(10, 10)
    angle = Angle.from_degrees(90)
    fetched.start = fetched.start.rotate(angle, center)
    fetched.end = fetched.end.rotate(angle, center)
    board.update_items([fetched])

    refetched = _fetch_track(board, created)
    assert refetched.start == Vector2.from_xy_mm(10, 10)
    assert refetched.end == Vector2.from_xy_mm(10, 0)
