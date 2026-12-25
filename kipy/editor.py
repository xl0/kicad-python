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
# OUT OF OR IN connection WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Shared commands for document editors (board, schematic, etc)."""

from __future__ import annotations

import pathlib
import uuid
from collections.abc import Iterable, Sequence
from typing import Any, Generic, TypeVar

from google.protobuf.empty_pb2 import Empty
from google.protobuf.message import Message

from kipy.client import KiCadClient
from kipy.common_types import Commit
from kipy.errors import ApiError
from kipy.geometry import Box2
from kipy.proto.common.commands import editor_commands_pb2, project_commands_pb2
from kipy.proto.common.types import KIID, DocumentSpecifier, KiCadObjectType, base_types_pb2
from kipy.util import pack_any
from kipy.wrapper import Item, Wrapper

_ItemT_co = TypeVar("_ItemT_co", bound=Item, covariant=True)


class EditorCommandsHandler(Generic[_ItemT_co]):
    """Mixin implementing the commands that KiCad handles identically for every
    open editor document.

    Subclasses must provide ``_kicad`` (a :class:`KiCadClient`), ``_doc`` (the
    :class:`DocumentSpecifier` of the open document), and ``_item_from_message``, which
    converts a generic packed message into the document's concrete type.
    """

    _kicad: KiCadClient
    _doc: DocumentSpecifier

    def _item_from_message(self, message: Any) -> _ItemT_co:
        """Converts a packed protobuf message into a concrete item wrapper"""
        raise NotImplementedError

    def _message_from_item(self, item: Wrapper) -> Message:
        """Converts a concrete item wrapper into a protobuf message to send"""
        return item.proto

    def save(self) -> None:
        command = project_commands_pb2.SaveDocument()
        command.document.CopyFrom(self._doc)
        self._kicad.send(command, Empty)

    def save_as(
        self, filename: str, overwrite: bool = False, include_project: bool = True
    ) -> None:
        """
        Saves the document to a new file.  Does not open the newly-saved file.

        :param filename: The path to save the document to
        :param overwrite: If True, the file will be overwritten if it already exists
        :param include_project: If True, the project will be saved along with the document
        """
        path = pathlib.Path(filename)
        command = editor_commands_pb2.SaveCopyOfDocument()
        command.document.CopyFrom(self._doc)
        command.path = str(path.resolve())
        command.options.overwrite = overwrite
        command.options.include_project = include_project
        self._kicad.send(command, Empty)

    def revert(self, only_if_unmodified: bool = False) -> None:
        """Reverts the document to the last saved state

        :param only_if_unmodified: Refuse (:class:`ApiError`, ``AS_BAD_REQUEST``) if the document
            has unsaved changes.  KiCad checks and reloads in one step.  Added in 0.x.y (KiCad 11);
            older versions ignore it and discard the changes.
        """
        command = editor_commands_pb2.RevertDocument()
        command.document.CopyFrom(self._doc)
        command.only_if_unmodified = only_if_unmodified
        self._kicad.send(command, Empty)

    def begin_commit(self) -> Commit:
        """Begins a commit transaction on the document, returning a :class:`Commit` object
        that can be used to push or drop (cancel) the commit.  Each commit represents a set of
        changes that can be undone or redone as a single operation.

        If you do not call :meth:`begin_commit`, any changes made to the document will be
        committed immediately, which will result in multiple steps being added to the undo
        history.

        If you call :meth:`begin_commit`, changes made to the document will not be reflected
        in the editor until you call :meth:`push_commit`.  This allows you to group multiple
        changes into a single undo step.
        """
        command = editor_commands_pb2.BeginCommit()
        command.header.document.CopyFrom(self._doc)
        return Commit(self._kicad.send(command, editor_commands_pb2.BeginCommitResponse).id)

    def push_commit(self, commit: Commit, message: str = "", refill_zones: bool = False) -> bool:
        """If a commit is open, pushes the changes to the document and closes the commit.  This
        will result in a single undo step being added to the undo history.

        A commit belongs to the connection it was begun on: KiCad drops it when that is closed.

        :param refill_zones: Boards only: refill the zones the changes touch, in the same undo step
        :return: with refill_zones, whether zones still wait to be filled, as the user has cancelled that
        """
        command = editor_commands_pb2.EndCommit()
        command.id.CopyFrom(commit.id)
        command.header.document.CopyFrom(self._doc)
        command.action = editor_commands_pb2.CommitAction.CMA_COMMIT
        command.message = message

        if refill_zones:  # an older KiCad doesn't have it
            command.refill_zones = True
        return self._kicad.send(command, editor_commands_pb2.EndCommitResponse).zones_stale

    def undo_commit(self, commit: Commit | str) -> Commit:
        """Undoes a commit made through the API, if it is still the last change to the document.

        :param commit: The commit, or the message it was pushed with
        :raises ApiError: If the user or a client has changed the document since, or KiCad runs
            without a window
        """
        command = editor_commands_pb2.UndoCommit()
        command.header.document.CopyFrom(self._doc)
        if isinstance(commit, str):
            command.message = commit
        else:
            command.id.CopyFrom(commit.id)
        return Commit(self._kicad.send(command, editor_commands_pb2.UndoCommitResponse).id)

    def redo_commit(self, commit: Commit | str) -> Commit:
        """Redoes a commit made through the API, if it is the last one that was undone and nothing
        has changed since.

        :param commit: The commit, or the message it was pushed with
        """
        command = editor_commands_pb2.RedoCommit()
        command.header.document.CopyFrom(self._doc)
        if isinstance(commit, str):
            command.message = commit
        else:
            command.id.CopyFrom(commit.id)
        return Commit(self._kicad.send(command, editor_commands_pb2.RedoCommitResponse).id)

    def get_unsaved_changes(self) -> editor_commands_pb2.UnsavedChangesResponse:
        """What changed in the document since it was saved, through the API and by the user"""
        command = editor_commands_pb2.GetUnsavedChanges()
        command.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.UnsavedChangesResponse)

    def get_changes_since(self, since: str = "") -> editor_commands_pb2.ChangesSinceResponse:
        """What the user and all clients, this one included, did to the document since an earlier call

        :param since: The ``now`` of that call's result.  Without it the result has only ``now``.
        :return: If ``complete`` is false, more has happened than ``changes`` tells, or the document
            was read from its files again: whatever is known of it may be out of date
        :raises ApiError: Without a window
        """
        command = editor_commands_pb2.GetChangesSince(since=since)
        command.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.ChangesSinceResponse)

    def highlight_nets(self, nets: Sequence[str]) -> Sequence[str]:
        """Highlights nets in this document's editor, and no others; an empty list ends it.

        :return: The nets that are highlighted.  A schematic can show only one.
        :raises ApiError: If the document has none of the nets
        """
        command = editor_commands_pb2.SetHighlightedNets(net_names=nets)
        command.document.CopyFrom(self._doc)
        response = self._kicad.send(command, editor_commands_pb2.SetHighlightedNetsResponse)
        return response.documents[0].net_names

    def get_highlighted_nets(self) -> Sequence[str]:
        """The nets the user has highlighted, whatever is selected.  In a schematic it can also be
        a bus."""
        command = editor_commands_pb2.GetHighlightedNets()
        command.header.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.HighlightedNetsResponse).net_names

    def get_view(self) -> editor_commands_pb2.EditorViewResponse:
        """What the editor is showing to the user; ``.text`` has it in words"""
        command = editor_commands_pb2.GetEditorView()
        command.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.EditorViewResponse)

    def capture_view(self) -> editor_commands_pb2.SnapshotResponse:
        """A PNG of the canvas as the user sees it, with their selection and highlighting.

        :return: ``path`` of the picture, which KiCad removes when it exits or has written some 20
            more; its size, and the ``area`` it shows
        """
        command = editor_commands_pb2.CaptureView()
        command.header.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.SnapshotResponse)

    def render_area(
        self,
        area: Box2 | None = None,
        items: Sequence[_ItemT_co] = (),
        margin: int | None = None,
        width: int = 0,
        height: int = 0,
    ) -> editor_commands_pb2.SnapshotResponse:
        """A PNG of a part of the document, in the layers and colors the user has made visible,
        without moving their view.  Of a schematic only the sheet that is open can be drawn.

        :param area: What to draw.  With neither area nor items, the whole board or sheet
        :param items: Draw their surroundings.  Not together with area
        :param margin: What to add on each side, in nanometers.  By default nothing for an area,
            else a part of its size
        :param width: In pixels.  If only one of width and height is given, the other follows
        :return: As of :meth:`capture_view`
        """
        command = editor_commands_pb2.RenderArea(width=width, height=height)
        command.header.document.CopyFrom(self._doc)
        command.items.extend(item.id for item in items)

        if area is not None:
            command.area.position.CopyFrom(area.pos.proto)
            command.area.size.CopyFrom(area.size.proto)

        if margin is not None:
            command.margin.value_nm = margin

        return self._kicad.send(command, editor_commands_pb2.SnapshotResponse)

    def drop_commit(self, commit: Commit) -> None:
        """Cancels a commit, discarding any changes made since the commit was opened"""
        command = editor_commands_pb2.EndCommit()
        command.id.CopyFrom(commit.id)
        command.header.document.CopyFrom(self._doc)
        command.action = editor_commands_pb2.CommitAction.CMA_DROP
        self._kicad.send(command, editor_commands_pb2.EndCommitResponse)

    def apply_edits(
        self,
        edits: Sequence[Message],
        message: str = "",
        as_read: Iterable[editor_commands_pb2.ItemsAsRead] = (),
        refill_zones: bool = False,
        allow_new_nets: bool = False,
        id: KIID | None = None,
        unchanged_since: str = "",
    ) -> editor_commands_pb2.ApplyEditsResponse:
        """Makes several edits in one request: all of them, as one undo step, or none.  Nobody else
        can change anything in between, so there is no need for :meth:`begin_commit`.

        .. versionadded:: 0.x.y (KiCad 11)

        :param edits: What ``create_command``, ``update_command``, ``remove_command``,
            ``move_command`` and so on return, in the order in which to do it.  Created items keep
            the ids they have here, so that a later edit can name them
        :param as_read: Items the edits rely on, see :meth:`as_read`.  If one of them was changed
            or deleted since, nothing is done
        :param refill_zones: Boards only: refill the zones the changes touch, in the same undo step
        :param allow_new_nets: Boards only: make the nets that items name and the board doesn't have.
            Otherwise nothing is done then
        :param id: The id of the undo step, by default a new one.  If no answer came, call this again
            with the same id: edits that KiCad has made already are not made twice
        :param unchanged_since: Boards only: a :meth:`revision`.  If anything on the board was changed
            since, new items included, nothing is done
        :return: Look at its ``status``.  Only with ``AES_OK`` and ``AES_ALREADY_APPLIED`` the edits
            were made; ``message`` and more say why not.  ``responses`` has that to each edit
        """
        command = editor_commands_pb2.ApplyEdits(
            message=message,
            refill_zones=refill_zones,
            allow_new_nets=allow_new_nets,
            unchanged_since=unchanged_since,
        )
        command.header.document.CopyFrom(self._doc)
        command.id.value = id.value if id is not None else str(uuid.uuid4())
        command.as_read.extend(as_read)
        command.edits.extend(pack_any(edit) for edit in edits)
        return self._kicad.send(command, editor_commands_pb2.ApplyEditsResponse)

    def as_read(self, items: Iterable[Wrapper]) -> editor_commands_pb2.ItemsAsRead:
        """Items of this document, or of the sheet it is bound to, as KiCad gave them, whatever was
        done to these objects since: for :meth:`apply_edits`.  Not for new ones, nor for parts of
        others: for a pad, name its footprint."""
        message = editor_commands_pb2.ItemsAsRead()
        message.header.document.CopyFrom(self._doc)

        for item in items:
            if item._as_read is None:
                raise ValueError(f"{item!r} was not read from KiCad on its own")

            message.items.append(item._as_read)

        return message

    def create_command(self, items: Iterable[Wrapper]) -> editor_commands_pb2.CreateItems:
        """What :meth:`create_items` sends, for :meth:`apply_edits`"""
        command = editor_commands_pb2.CreateItems()
        command.header.document.CopyFrom(self._doc)
        command.items.extend(pack_any(self._message_from_item(item)) for item in items)
        return command

    def update_command(self, items: Iterable[Wrapper]) -> editor_commands_pb2.UpdateItems:
        """What :meth:`update_items` sends, for :meth:`apply_edits`"""
        command = editor_commands_pb2.UpdateItems()
        command.header.document.CopyFrom(self._doc)
        command.items.extend(pack_any(self._message_from_item(item)) for item in items)
        return command

    def remove_command(self, items: Iterable[KIID]) -> editor_commands_pb2.DeleteItems:
        """What :meth:`remove_items_by_id` sends, for :meth:`apply_edits`"""
        command = editor_commands_pb2.DeleteItems(item_ids=items)
        command.header.document.CopyFrom(self._doc)
        return command

    def create_items(self, items: Wrapper | Iterable[Wrapper]) -> list[_ItemT_co]:
        command = self.create_command([items] if isinstance(items, Wrapper) else items)
        response = self._kicad.send(command, editor_commands_pb2.CreateItemsResponse)

        if response.status != base_types_pb2.ItemRequestStatus.IRS_OK:
            raise ApiError(f"Failed to create items: {response.status}")

        failures: list[str] = []
        results: list[_ItemT_co] = []
        for result in response.created_items:
            status = result.status
            if status.code != editor_commands_pb2.ItemStatusCode.ISC_OK:
                failures.append(
                    f"{status.error_message} ({editor_commands_pb2.ItemStatusCode.Name(status.code)})"
                )
            else:
                results.append(self._item_from_message(result.item))

        if len(failures) > 0:
            raise ApiError(f"Failed to create items: {'; '.join(failures)}")
        return results

    def get_items(
        self,
        types: KiCadObjectType.ValueType | Sequence[KiCadObjectType.ValueType] | None = None,
    ) -> Sequence[_ItemT_co]:
        """Retrieves items from the document, optionally filtering to a single or set of types.

        Providing no ``types`` filter will result in all valid types for the given document
        being retrieved on KiCad 10.0.7 and newer, and is an error on older versions."""
        return self._get_items(types, self._doc)

    def _get_items(
        self,
        types: KiCadObjectType.ValueType | Sequence[KiCadObjectType.ValueType] | None,
        document: DocumentSpecifier,
    ) -> Sequence[_ItemT_co]:
        command = editor_commands_pb2.GetItems()
        command.header.document.CopyFrom(document)

        if isinstance(types, int):
            command.types.append(types)
        elif types is not None:
            command.types.extend(types)

        return [
            self._item_from_message(item)
            for item in self._kicad.send(command, editor_commands_pb2.GetItemsResponse).items
        ]

    def get_items_by_id(self, ids: KIID | Sequence[KIID]) -> Sequence[_ItemT_co]:
        """
        Retrieves items from the document by their KIID (internal unique identifier)

        .. versionadded:: 0.7.0 (KiCad 10.0.0)
        """
        command = editor_commands_pb2.GetItemsById()
        command.header.document.CopyFrom(self._doc)

        if isinstance(ids, KIID):
            command.items.append(ids)
        else:
            command.items.extend(ids)

        return [
            self._item_from_message(item)
            for item in self._kicad.send(command, editor_commands_pb2.GetItemsResponse).items
        ]

    def update_items(self, items: _ItemT_co | Sequence[_ItemT_co]) -> list[_ItemT_co]:
        """Updates the properties of one or more items in the document.  The items must already
        exist, and are matched by internal UUID.  All other properties of the items are updated
        from those passed in this call.

        Returns the updated items, which may be different from the input items if any updates
        failed to apply (for example, if any properties were out of range and were clamped)

        A pad or field of a footprint can be updated on its own as :meth:`get_items_by_id` returns
        it, in board coordinates.  One taken from a footprint is in the footprint's coordinates on
        KiCad 11 and is refused: update the footprint instead."""
        command = self.update_command([items] if isinstance(items, Wrapper) else items)

        if len(command.items) == 0:
            return []

        response = self._kicad.send(command, editor_commands_pb2.UpdateItemsResponse)

        if response.status != base_types_pb2.ItemRequestStatus.IRS_OK:
            raise ApiError(f"Failed to update items: {response.status}")

        failures: list[str] = []
        results: list[_ItemT_co] = []
        for result in response.updated_items:
            status = result.status
            if status.code != editor_commands_pb2.ItemStatusCode.ISC_OK:
                failures.append(
                    f"{status.error_message} ({editor_commands_pb2.ItemStatusCode.Name(status.code)})"
                )
            else:
                results.append(self._item_from_message(result.item))

        if len(failures) > 0:
            raise ApiError(f"Failed to update items: {'; '.join(failures)}")
        return results

    def remove_items(self, items: _ItemT_co | Sequence[_ItemT_co]) -> None:
        """Deletes one or more items from the document"""
        self.remove_items_by_id(
            items.id if isinstance(items, Item) else [item.id for item in items]
        )

    def remove_items_by_id(self, items: KIID | Sequence[KIID]) -> None:
        """
        Deletes one or more items from the document using their unique IDs

        .. versionadded:: 0.4.0
        """
        command = self.remove_command([items] if isinstance(items, KIID) else items)

        if len(command.item_ids) == 0:
            return

        response = self._kicad.send(command, editor_commands_pb2.DeleteItemsResponse)

        if response.status != base_types_pb2.ItemRequestStatus.IRS_OK:
            raise ApiError(f"Failed to delete items: {response.status}")

        failed_items: dict[str, editor_commands_pb2.ItemDeletionStatus.ValueType] = {}
        for result in response.deleted_items:
            if result.status != editor_commands_pb2.ItemDeletionStatus.IDS_OK:
                failed_items[result.id.value] = result.status

        if len(failed_items) > 0:
            failures = "; ".join(
                f"{item_id}: {editor_commands_pb2.ItemDeletionStatus.Name(status)}"
                for item_id, status in failed_items.items()
            )
            raise ApiError(f"Failed to delete items: {failures}")

    def get_as_string(self) -> str:
        """Returns the document as a string in KiCad's native file format"""
        command = editor_commands_pb2.SaveDocumentToString()
        command.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.SavedDocumentResponse).contents

    def get_selection_as_string(self) -> str:
        """Returns the current selection as a string in KiCad's native file format"""
        command = editor_commands_pb2.SaveSelectionToString()
        return self._kicad.send(command, editor_commands_pb2.SavedSelectionResponse).contents

    def get_selection(
        self,
        types: KiCadObjectType.ValueType | Sequence[KiCadObjectType.ValueType] | None = None,
    ) -> Sequence[_ItemT_co]:
        """Retrieves the items in the current selection, optionally filtering by type"""
        command = editor_commands_pb2.GetSelection()
        command.header.document.CopyFrom(self._doc)

        if isinstance(types, int):
            command.types.append(types)
        else:
            command.types.extend(types or [])

        return [
            self._item_from_message(item)
            for item in self._kicad.send(command, editor_commands_pb2.SelectionResponse).items
        ]

    def describe_selection(
        self, detail: editor_commands_pb2.SelectionDetail.ValueType | None = None
    ) -> str:
        """What the user has selected and highlighted, in words and in terms of the design: parts
        with the nets of their pins, nets with their pins and routing.  Empty if it is nothing.

        :param detail: ``SD_BRIEF`` is one line, ``SD_NORMAL`` a few; by default everything
        """
        command = editor_commands_pb2.DescribeSelection()
        command.header.document.CopyFrom(self._doc)

        if detail is not None:
            command.detail = detail

        return self._kicad.send(command, editor_commands_pb2.DescribeSelectionResponse).text

    def add_to_selection(self, items: _ItemT_co | Sequence[_ItemT_co]) -> Sequence[_ItemT_co]:
        """Adds one or more items to the current selection

        :param items: The items to add to the selection
        :return: The updated selection
        """
        command = editor_commands_pb2.AddToSelection()
        command.header.document.CopyFrom(self._doc)

        if isinstance(items, Item):
            command.items.append(items.id)
        else:
            command.items.extend(item.id for item in items)

        return [
            self._item_from_message(item)
            for item in self._kicad.send(command, editor_commands_pb2.SelectionResponse).items
        ]

    def remove_from_selection(self, items: _ItemT_co | Sequence[_ItemT_co]) -> Sequence[_ItemT_co]:
        """Removes one or more items from the current selection

        :param items: The items to remove from the selection
        :return: The updated selection
        """
        command = editor_commands_pb2.RemoveFromSelection()
        command.header.document.CopyFrom(self._doc)

        if isinstance(items, Item):
            command.items.append(items.id)
        else:
            command.items.extend(item.id for item in items)

        return [
            self._item_from_message(item)
            for item in self._kicad.send(command, editor_commands_pb2.SelectionResponse).items
        ]

    def clear_selection(self) -> None:
        command = editor_commands_pb2.ClearSelection()
        command.header.document.CopyFrom(self._doc)
        self._kicad.send(command, Empty)

    def focus_on_items(
        self,
        items: _ItemT_co | Sequence[_ItemT_co],
        margin: int | None = None,
    ) -> None:
        """Pans and zooms the editor view to fit the given item or items.

        Only available when connected to a GUI KiCad instance.  The items must all be in
        this document; for schematics they must also all be on the same sheet (see
        :meth:`Schematic.focus_on_items` or :meth:`Schematic.for_sheet`).

        :param items: The item or items to fit in the view
        :param margin: Optional margin to add around the items' bounding box, in nanometers

        .. versionadded:: 0.x.0 (KiCad 11)
        """
        self._focus_on_items(items, self._doc, margin)

    def _focus_on_items(
        self,
        items: _ItemT_co | Sequence[_ItemT_co],
        document: DocumentSpecifier,
        margin: int | None = None,
    ) -> None:
        command = editor_commands_pb2.FocusOnItems()
        command.document.CopyFrom(document)

        if isinstance(items, Item):
            command.items.append(items.id)
        else:
            command.items.extend(item.id for item in items)

        if margin is not None:
            command.margin.value_nm = margin

        self._kicad.send(command, Empty)

    def revision(self) -> str:
        """Another text after every change of an item, net, net class or rule of a board, empty for
        other documents: ask for it before reading the board, for ``unchanged_since`` of
        :meth:`apply_edits`.  At times it changes without a change.

        .. versionadded:: 0.x.y (KiCad 11)"""
        command = editor_commands_pb2.GetDocumentModifiedState()
        command.document.CopyFrom(self._doc)
        return self._kicad.send(
            command, editor_commands_pb2.GetDocumentModifiedStateResponse
        ).revision

    def is_document_modified(self) -> bool:
        """Returns true if this document has been modified (either interactively or by the API)
        since it was last saved.

        .. versionadded:: 0.x.0 (KiCad 11)"""
        command = editor_commands_pb2.GetDocumentModifiedState()
        command.document.CopyFrom(self._doc)
        return self._kicad.send(command, editor_commands_pb2.GetDocumentModifiedStateResponse).state in (
            editor_commands_pb2.DocumentModifiedState.DMS_MODIFIED,
            editor_commands_pb2.DocumentModifiedState.DMS_CONFLICT,
        )
