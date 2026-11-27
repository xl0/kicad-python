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

from kipy import KiCad
from kipy.annotation import (
    AnnotationMatchMode,
    BackAnnotationReferenceMode,
    BackAnnotationSettings,
    ForwardAnnotationSettings,
)

"""This is an all-in-one code sample, not a useful demo.  It's a good idea to take parts of this
rather than attempting to run this script against a real project."""

kicad = KiCad()
board = kicad.get_board()
schematic = kicad.get_schematic()

forward = ForwardAnnotationSettings()
forward.match_mode = AnnotationMatchMode.AMM_UUID
forward.update_footprints = True
forward.update_fields = True
forward.transfer_groups = True
forward.delete_extra_footprints = True
forward.remove_extra_fields = True

forward.dry_run = True
forward_result = kicad.update_board_from_schematic(
    forward, board=board.document, schematic=schematic.document
)
print("Forward annotation preview:")
print(forward_result.report)

forward.dry_run = False
forward_result = kicad.update_board_from_schematic(
    forward, board=board.document, schematic=schematic.document
)
print(
    f"Forward annotation: {forward_result.new_footprint_count} new footprints, "
    f"{forward_result.error_count} errors, {forward_result.warning_count} warnings"
)
print(forward_result.report)

back = BackAnnotationSettings()
back.reference_mode = BackAnnotationReferenceMode.BARM_UPDATE_REFERENCES
back.update_footprints = True
back.update_values = True
back.update_net_names = True

back.dry_run = True
back_result = kicad.update_schematic_from_board(
    back, schematic=schematic.document, board=board.document
)
print("Back annotation preview:")
print(back_result.report)

back.dry_run = False
back_result = kicad.update_schematic_from_board(
    back, schematic=schematic.document, board=board.document
)
print(
    f"Back annotation: {back_result.change_count} changes, "
    f"{back_result.error_count} errors, {back_result.warning_count} warnings"
)
print(back_result.report)
