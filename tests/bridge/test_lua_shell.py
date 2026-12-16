from __future__ import annotations

import socket
import threading

import pytest

from sensi_player.bridge.lua_shell import MAX_LINE_BYTES, LuaShell, LuaShellError


class ScriptedSocket:
    """Returns canned chunks from recv and records what was sent."""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = list(chunks)
        self.sent: list[bytes] = []
        self.closed = False

    def sendall(self, data: bytes, /) -> None:
        self.sent.append(data)

    def recv(self, bufsize: int, /) -> bytes:
        return self.chunks.pop(0) if self.chunks else b""

    def close(self) -> None:
        self.closed = True


def test_handshake_reads_versions_across_split_chunks() -> None:
    sock = ScriptedSocket([b"FS-UAE 3.1.66 Lu", b"a 5.2\r\n", b"> "])
    shell = LuaShell(sock)
    version = shell.handshake()
    assert (version.fs_uae, version.lua) == ("3.1.66", "5.2")


def test_handshake_rejects_other_servers() -> None:
    with pytest.raises(LuaShellError, match="unexpected greeting"):
        LuaShell(ScriptedSocket([b"SSH-2.0-OpenSSH\r\n> "])).handshake()


def test_execute_splits_lines_and_strips_cr() -> None:
    sock = ScriptedSocket([b"a\r\nb", b"\r\n> "])
    assert LuaShell(sock).execute("print('a'); print('b')") == ["a", "b"]
    assert sock.sent == [b"print('a'); print('b')\n"]


def test_execute_with_no_output() -> None:
    assert LuaShell(ScriptedSocket([b"> "])).execute("x = 1") == []


def test_error_line_raises() -> None:
    sock = ScriptedSocket([b"ERROR: shell:1: boom\r\n> "])
    with pytest.raises(LuaShellError, match="boom"):
        LuaShell(sock).execute("error('boom')")


def test_closed_connection_raises() -> None:
    with pytest.raises(LuaShellError, match="closed"):
        LuaShell(ScriptedSocket([b"partial"])).execute("x")


def test_rejects_multiline_and_overlong_commands() -> None:
    shell = LuaShell(ScriptedSocket([]))
    with pytest.raises(ValueError, match="one line"):
        shell.execute("a\nb")
    with pytest.raises(ValueError, match="bytes"):
        shell.execute("x" * (MAX_LINE_BYTES + 1))


def test_eval_prefixes_equals() -> None:
    sock = ScriptedSocket([b"5\r\n> "])
    assert LuaShell(sock).eval("2+3") == "5"
    assert sock.sent == [b"=2+3\n"]


def test_connect_over_tcp() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    received: list[bytes] = []

    def serve() -> None:
        conn, _ = server.accept()
        conn.sendall(b"FS-UAE 3.1.66 Lua 5.2\r\n> ")
        received.append(conn.recv(100))
        conn.sendall(b"42\r\n> ")
        received.append(conn.recv(100))
        conn.close()

    thread = threading.Thread(target=serve)
    thread.start()
    with LuaShell.connect("127.0.0.1", port, timeout_s=2) as shell:
        assert shell.eval("answer") == "42"
    thread.join(timeout=2)
    server.close()
    assert received == [b"=answer\n", b"quit()\n"]


def test_connect_refused_is_a_shell_error() -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with pytest.raises(LuaShellError, match="cannot connect"):
        LuaShell.connect("127.0.0.1", port, timeout_s=0.5)


def test_against_fake_lua_shell(lua_shell: LuaShell) -> None:
    assert lua_shell.version is not None
    assert lua_shell.eval("1 + 2") == "3"
    with pytest.raises(LuaShellError):
        lua_shell.execute("error('nope')")
    assert lua_shell.eval("'still alive'") == "still alive"
