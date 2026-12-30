"""Connection-scoped command state and fail-closed control."""
import asyncio
from collections.abc import Awaitable, Callable
import logging
from typing import Protocol

from .const import IDLE_DISCONNECT_SECONDS, WRITE_UUID
from .protocol import OFF, encode_command, validate_level

_LOGGER = logging.getLogger(__name__)


class Client(Protocol):
    @property
    def is_connected(self) -> bool: ...
    async def write_gatt_char(self, characteristic: str, data: bytes, *, response: bool) -> None: ...
    async def disconnect(self) -> None: ...


class ControlError(Exception):
    """A command could not be sent or the connection could not be closed."""


class Controller:
    """Serialize complete state writes; never auto-resume after connection loss."""

    def __init__(self, connect: Callable[[Callable[[Client], None]], Awaitable[Client]],
                 changed: Callable[[], None], *,
                 idle_disconnect_seconds: float = IDLE_DISCONNECT_SECONDS) -> None:
        self._connect = connect
        self._changed = changed
        self._lock = asyncio.Lock()
        self._client: Client | None = None
        self._epoch = 0
        self._requests = [0, 0, 0]
        self._cleanup_tasks: set[asyncio.Task] = set()
        self._idle_disconnect_seconds = idle_disconnect_seconds
        self._idle_timer: asyncio.TimerHandle | None = None
        self._idle_token = 0
        self._idle_closing_client: Client | None = None
        self._fault = False
        self._closed = False
        self.levels: tuple[int, int, int] | None = OFF

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    def disconnected(self, client: Client) -> None:
        """Called by BLE on the event loop; ignore stale client callbacks."""
        if client is self._client:
            self._client = None
            self._cancel_idle_disconnect()
            # A clean, intentional idle close does not invalidate a fresh
            # command that arrives while the close is in progress.
            if client is not self._idle_closing_client:
                self._epoch += 1
            self._fault = False
            self.levels = OFF
            self._changed()

    def _check_epoch(self, epoch: int) -> None:
        if epoch != self._epoch or self._closed:
            raise ControlError("Connection or stop state changed; issue a fresh command")

    async def _send(self, client: Client, levels: tuple[int, int, int]) -> None:
        if not client.is_connected:
            raise ControlError("Bluetooth connection was lost")
        async with asyncio.timeout(5):
            await client.write_gatt_char(WRITE_UUID, encode_command(levels), response=False)
        if not client.is_connected:
            raise ControlError("Bluetooth connection was lost during the write")

    async def _disconnect(self, *, idle: bool = False) -> bool:
        """Release the connection; keep a failed client available for stop retry."""
        self._cancel_idle_disconnect()
        client = self._client
        idle_close = idle and client is not None and client.is_connected
        if client is not None and client.is_connected:
            if idle_close:
                self._idle_closing_client = client
            try:
                async with asyncio.timeout(8):
                    await client.disconnect()
            except Exception:
                _LOGGER.warning("Unable to close J-Paean Bluetooth connection", exc_info=True)
            finally:
                self._idle_closing_client = None
        if client is not None and client.is_connected:
            self._epoch += 1
            self._fault = True
            self.levels = None
            self._changed()
            return False
        if self._client is client:
            self._client = None
        if not idle_close:
            self._epoch += 1
        self._fault = False
        self.levels = OFF
        self._changed()
        return True

    async def _fail(self) -> None:
        """Do not replay a failed command; try to stop by disconnecting."""
        self._epoch += 1
        self.levels = None
        self._fault = True
        self._changed()
        await self._disconnect()

    def _cancel_idle_disconnect(self) -> None:
        """Invalidate even a timeout callback already waiting for the lock."""
        self._idle_token += 1
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    async def _release_idle_connection(
        self, client: Client, epoch: int, token: int
    ) -> None:
        """Disconnect only the same session if it has remained all-zero."""
        async with self._lock:
            if (
                token == self._idle_token
                and self._client is client
                and self._epoch == epoch
                and self.levels == OFF
                and not self._closed
                and not self._fault
            ):
                if not await self._disconnect(idle=True):
                    _LOGGER.warning(
                        "J-Paean idle disconnect failed; use Stop all and check the device physically"
                    )

    def _schedule_idle_disconnect(self, client: Client, epoch: int) -> None:
        self._cancel_idle_disconnect()
        token = self._idle_token

        def expired() -> None:
            if token != self._idle_token:
                return
            self._idle_timer = None
            task = asyncio.create_task(self._release_idle_connection(client, epoch, token))
            self._cleanup_tasks.add(task)
            task.add_done_callback(self._cleanup_tasks.discard)

        self._idle_timer = asyncio.get_running_loop().call_later(
            self._idle_disconnect_seconds, expired
        )

    async def set_level(self, channel: int, value: float) -> None:
        if channel not in (0, 1, 2):
            raise ValueError("Invalid channel")
        value = validate_level(value)
        epoch = self._epoch
        self._requests[channel] += 1
        request = self._requests[channel]
        async with self._lock:
            # Ignore superseded requests that have not written anything yet.
            if request != self._requests[channel]:
                return
            self._check_epoch(epoch)
            if self._fault:
                raise ControlError("Previous command failed; use Stop all before continuing")
            # A client can have gone away before its callback was delivered.
            if self._client is not None and not self._client.is_connected:
                self.disconnected(self._client)
                raise ControlError("Bluetooth connection was lost; issue a fresh command")
            assert self.levels is not None
            target = list(self.levels)
            target[channel] = value
            levels = tuple(target)
            if levels == self.levels:
                return
            phase = "write"
            try:
                if not self.connected:
                    phase = "connect"
                    # Only a fresh explicit nonzero request may open a connection.
                    async with asyncio.timeout(45):
                        client = await self._connect(self.disconnected)
                    self._client = client
                    self._check_epoch(epoch)
                    phase = "initial all-off write"
                    # Start each new session with an explicit all-off command.
                    await self._send(client, OFF)
                    self._check_epoch(epoch)
                    # An older slider position must not activate output after a
                    # newer position arrived while Bluetooth was connecting.
                    if request != self._requests[channel]:
                        self._schedule_idle_disconnect(client, epoch)
                        return
                phase = "write"
                client = self._client
                if client is None:
                    raise ControlError("Bluetooth connection was lost")
                self._check_epoch(epoch)
                if levels != OFF:
                    self._cancel_idle_disconnect()
                await self._send(client, levels)
                self._check_epoch(epoch)
                self.levels = levels
                self._changed()
                if levels == OFF:
                    self._schedule_idle_disconnect(client, epoch)
            except asyncio.CancelledError:
                await self._fail()
                raise
            except Exception as exc:
                _LOGGER.warning(
                    "J-Paean %s failed (%s): %s",
                    phase, type(exc).__name__, exc, exc_info=True,
                )
                await self._fail()
                raise ControlError("Command failed; no automatic replay. Check the device and switch it off physically if needed.") from exc

    async def stop_all(self) -> None:
        """Invalidate queued writes, send zero, then release the BLE connection."""
        self._epoch += 1
        self._cancel_idle_disconnect()
        async with self._lock:
            error = None
            if self.connected:
                try:
                    await self._send(self._client, OFF)
                except Exception as exc:
                    error = exc
                    _LOGGER.warning("J-Paean stop write failed", exc_info=True)
                except asyncio.CancelledError:
                    await self._fail()
                    raise
            if not await self._disconnect():
                raise ControlError("Stop could not close the connection; switch off the device physically")
            if error is not None:
                raise ControlError("Stop write failed; the Bluetooth connection was closed. Check the device physically.") from error

    async def close(self) -> None:
        """On shutdown or unload, cancel future control and try to stop."""
        self._closed = True
        await self.stop_all()
