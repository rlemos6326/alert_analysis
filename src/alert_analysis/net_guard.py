"""Disable all network access for the running process (section 20.1).

The one opt-in exception is the local web UI (section 21): `install(allow_loopback=True)` lets the process resolve and
connect to this machine only (127.0.0.1, ::1 and localhost, plus Unix-domain sockets). Every other address still raises.
"""

import socket

MESSAGE = "Network access is disabled by design."
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})

# Captured at import time, before install() replaces them, so loopback mode can delegate to the real functions.
_REAL_CONNECT = socket.socket.connect
_REAL_CONNECT_EX = socket.socket.connect_ex
_REAL_CREATE_CONNECTION = socket.create_connection
_REAL_GETADDRINFO = socket.getaddrinfo


def _blocked(*args: object, **kwargs: object) -> None:
    raise RuntimeError(MESSAGE)


def is_loopback(host: object) -> bool:
    """True for the host names and addresses that only ever reach this machine."""
    return isinstance(host, str) and host in LOOPBACK


def _local(address: object) -> object:
    """Turn the name `localhost` into the literal address so a hosts-file entry cannot redirect it."""
    if isinstance(address, tuple) and address and address[0] == "localhost":
        return ("127.0.0.1", *address[1:])
    return address


def _address_ok(sock: socket.socket, address: object) -> bool:
    if sock.family == socket.AF_UNIX:
        return True
    return isinstance(address, tuple) and bool(address) and is_loopback(address[0])


def _loopback_only() -> None:
    def connect(self: socket.socket, address: object) -> object:
        if not _address_ok(self, address):
            raise RuntimeError(MESSAGE)
        return _REAL_CONNECT(self, _local(address))

    def connect_ex(self: socket.socket, address: object) -> object:
        if not _address_ok(self, address):
            raise RuntimeError(MESSAGE)
        return _REAL_CONNECT_EX(self, _local(address))

    def create_connection(address: tuple, *args: object, **kwargs: object) -> socket.socket:
        if not (isinstance(address, tuple) and address and is_loopback(address[0])):
            raise RuntimeError(MESSAGE)
        return _REAL_CREATE_CONNECTION(_local(address), *args, **kwargs)

    def getaddrinfo(host: object, *args: object, **kwargs: object) -> object:
        if not is_loopback(host):
            raise RuntimeError(MESSAGE)
        return _REAL_GETADDRINFO("127.0.0.1" if host == "localhost" else host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.create_connection = create_connection
    socket.getaddrinfo = getaddrinfo


def install(allow_loopback: bool = False) -> None:
    """Replace socket connect, resolve and create functions with ones that raise.

    With `allow_loopback=True` the replacements still raise for every address except this machine.
    """
    if allow_loopback:
        _loopback_only()
        return
    socket.socket.connect = _blocked
    socket.socket.connect_ex = _blocked
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
