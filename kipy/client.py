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

from collections.abc import Callable
from time import sleep
from typing import ClassVar, TypeVar

import pynng
from google.protobuf.message import Message

from kipy.errors import ApiError, ConnectionError, KiCadError
from kipy.proto.common import ApiCapability, ApiRequest, ApiResponse, ApiStatusCode, tasks_pb2


class KiCadClient:
    # Capabilities this version of kicad-python understands and advertises to KiCad.
    SUPPORTED_CAPABILITIES: ClassVar[frozenset[ApiCapability.ValueType]] = frozenset(
        {ApiCapability.AC_FOOTPRINT_DEFINITION_LOCAL_COORDINATES}
    )

    def __init__(
        self,
        socket_path: str,
        client_name: str,
        kicad_token: str,
        timeout_ms: int,
    ) -> None:
        self._socket_path = socket_path
        self._client_name = client_name
        self._kicad_token = kicad_token
        self._timeout_ms = timeout_ms
        self._connected = False
        self._active_capabilities: set[ApiCapability.ValueType] = set()
        self._capabilities_negotiated = False

    def close(self) -> None:
        if self._connected:
            self._conn.close()
            self._connected = False
        self._active_capabilities.clear()
        self._capabilities_negotiated = False

    def _connect(self) -> None:
        if self._connected:
            self._conn.close()

        self._active_capabilities.clear()
        self._capabilities_negotiated = False

        try:
            self._conn: pynng.Req0 = pynng.Req0(
                dial=self._socket_path,
                block_on_dial=True,
                send_timeout=self._timeout_ms,
                recv_timeout=self._timeout_ms,
                # By default nng sends a request again after 60 s without an answer, and a KiCad that
                # was only slow would do the edit twice
                resend_time=-1,
            )
            self._connected = True
        except pynng.exceptions.NNGException as e:
            self._connected = False
            raise ConnectionError(f"Failed to connect to KiCad: {e}") from None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def active_capabilities(self) -> frozenset[ApiCapability.ValueType]:
        """Capabilities KiCad accepted for the most recent request/reply exchange.

        Empty when the connected server does not support capabilities or before any exchange
        has taken place.
        """
        return frozenset(self._active_capabilities)

    def is_capability_active(self, capability: ApiCapability.ValueType) -> bool:
        """Returns True if the server activated the given capability for the most recent exchange."""
        return capability in self._active_capabilities

    def ensure_capabilities_negotiated(self) -> None:
        """Exchanges a trivial command if needed so that active_capabilities is known."""
        if self._capabilities_negotiated:
            return

        from google.protobuf.empty_pb2 import Empty

        from kipy.proto.common.commands import base_commands_pb2

        self.send(base_commands_pb2.Ping(), Empty)

    R = TypeVar("R", bound=Message)

    def send(self, command: Message, response_type: type[R]) -> R:
        if not self._connected:
            self._connect()

        envelope = ApiRequest()
        envelope.message.Pack(command)
        envelope.header.kicad_token = self._kicad_token
        envelope.header.client_name = self._client_name
        envelope.header.client_capabilities.extend(
            sorted(
                capability
                for capability in self.SUPPORTED_CAPABILITIES
                if capability != ApiCapability.AC_UNSPECIFIED
            )
        )

        try:
            self._conn.send(envelope.SerializeToString())
        except pynng.exceptions.NNGException as e:
            self._connected = False
            self._active_capabilities.clear()
            self._capabilities_negotiated = False
            raise ConnectionError(f"Failed to send command to KiCad: {e}") from None

        try:
            reply_data = self._conn.recv_msg()
        except pynng.exceptions.NNGException as e:
            self._connected = False
            self._active_capabilities.clear()
            self._capabilities_negotiated = False

            if isinstance(e, pynng.exceptions.Timeout):
                raise ConnectionError(
                    f"No reply from KiCad within {self._timeout_ms / 1000:g} s: it may still be working "
                    f"on this {type(command).__name__}, or do it later"
                ) from None

            raise ConnectionError(f"Error receiving reply from KiCad: {e}") from None

        reply = ApiResponse()
        reply.ParseFromString(reply_data.bytes)

        self._active_capabilities = set(reply.header.active_capabilities)
        self._capabilities_negotiated = True

        if reply.status.status == ApiStatusCode.AS_OK:
            response = response_type()

            if not reply.message.Unpack(response):
                raise ApiError(
                    f"Failed to unpack {response_type.__name__} from the response to {type(command).__name__}"
                )

            if self._kicad_token == "":
                self._kicad_token = reply.header.kicad_token

            return response
        else:
            raise ApiError(
                f"KiCad returned error: {reply.status.error_message}",
                raw_message=reply.status.error_message,
                code=reply.status.status,
            )

    def run_task(
        self,
        start: Message,
        result: Callable[..., Message],
        response_type: type[R],
        poll_interval_seconds: float = 0.2,
    ) -> R:
        """Starts a background task with ``start``, polls its status until it is no longer
        running, and returns the ``response_type`` reply to ``result(token=...)``.  Raises
        :class:`KiCadError` if the task failed or was cancelled.

        .. versionadded:: 0.x.y (KiCad 11)
        """
        token = self.send(start, tasks_pb2.StartTaskResponse).token
        status = tasks_pb2.GetTaskStatus(token=token)
        while (
            state := self.send(status, tasks_pb2.TaskStatusResponse)
        ).state == tasks_pb2.TS_RUNNING:
            sleep(poll_interval_seconds)
        if state.state != tasks_pb2.TS_COMPLETED:
            raise KiCadError(
                f"{type(start).__name__} ended in {tasks_pb2.TaskState.Name(state.state)}: "
                f"{state.error_message}"
            )
        return self.send(result(token=token), response_type)
