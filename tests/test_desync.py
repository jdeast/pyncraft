"""Replies must reach the command that asked for them.

There are no request ids on the wire, and commands like setBlock answer only
when they fail, so a failure can arrive while a later command is waiting for its
answer. These use a real socket, because the bugs were in how bytes were
buffered and a fake that hands over tidy lines cannot show them.
"""
import socket
import threading
import time

import pytest

from pyncraft.connection import Connection, ConnectionClosed, RequestError
from pyncraft.minecraft import Minecraft


class Server:
    """Enough FruitJuice: getHeight(x,z) answers x, blocks answer only on failure.

    hold=True sits on a failure until the next command that answers, and sends
    the two together, which is what a server ticking 20 times a second does.
    """

    def __init__(self, hold=False, quotes_names=True):
        self.hold, self.quotes_names = hold, quotes_names
        self.held = b""
        self.seen = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        sock, _ = self.listener.accept()
        for line in sock.makefile("r", encoding="utf-8"):
            line = line.strip()
            self.seen.append(line)
            name, args = line[:-1].split("(", 1)
            reply = None
            if name == "world.setBlock":
                if "STOEN" in args:
                    failure = b"Fail,no block, sorry, called STOEN\n"
                    if self.hold:
                        self.held += failure
                    else:
                        sock.sendall(failure)
            elif name == "world.getHeight":
                x = args.split(",")[0]
                reply = "Fail,no height at 666" if x == "666" else x
            elif self.quotes_names:
                reply = "Fail,%s is not supported." % name
            else:
                reply = "Fail"
            if reply is not None:
                sock.sendall(self.held + reply.encode() + b"\n")
                self.held = b""


@pytest.fixture
def connect():
    opened = []

    def build(**kwargs):
        server = Server(**kwargs)
        mc = Minecraft(Connection("127.0.0.1", server.port), [])
        opened.append((server, mc))
        return server, mc
    yield build
    for server, mc in opened:
        mc.conn.socket.close()
        server.listener.close()


def test_a_failed_setblock_does_not_shift_later_answers(connect, capsys):
    _, mc = connect(hold=True)
    mc.setBlock(0, 0, 0, "STOEN")
    # Used to raise for 10, then return 10 for 20.
    assert [mc.getHeight(x, 0) for x in (10, 20, 30)] == [10, 20, 30]
    assert "called STOEN" in capsys.readouterr().err


def test_many_failures_at_once(connect):
    _, mc = connect(hold=True)
    for _ in range(50):
        mc.setBlock(0, 0, 0, "STOEN")
    assert [mc.getHeight(x, 0) for x in (10, 20)] == [10, 20]


def test_our_own_failure_is_raised_even_behind_someone_elses(connect):
    _, mc = connect(hold=True)
    mc.setBlock(0, 0, 0, "STOEN")
    with pytest.raises(RequestError, match="no height at 666"):
        mc.getHeight(666, 0)
    assert mc.getHeight(20, 0) == 20


def test_no_extra_command_when_the_failure_can_only_be_ours(connect):
    server, mc = connect()
    mc.getHeight(1, 0)
    with pytest.raises(RequestError):
        mc.getHeight(666, 0)
    assert not [s for s in server.seen if s.startswith("pyncraft.")]


def test_a_server_that_does_not_quote_the_name_still_works(connect, monkeypatch):
    monkeypatch.setattr(Connection, "SYNC_TIMEOUT", 0.3)
    _, mc = connect(quotes_names=False)
    mc.setBlock(0, 0, 0, "STONE")
    with pytest.raises(RequestError):
        mc.getHeight(666, 0)


def test_the_whole_failure_message_survives(connect):
    _, mc = connect()
    mc.conn.send(b"world.setBlock", 0, 0, 0, "STOEN")
    with pytest.raises(RequestError, match="no block, sorry, called STOEN"):
        mc.conn.receive()


def pair():
    a, b = socket.socketpair()
    c = Connection.__new__(Connection)
    c.socket, c._buffer, c.lastSent, c._unconfirmed, c._syncs = a, bytearray(), b"", False, 0
    return c, b


def test_drain_keeps_the_first_half_of_a_line():
    c, server = pair()
    server.sendall(b"Fail,old\nFail,no bl")
    time.sleep(0.05)
    c.drain()
    server.sendall(b"ock\n42\n")
    with pytest.raises(RequestError, match="no block"):
        c.receive()
    assert c.receive() == "42"


def test_draining_before_the_first_command():
    # lastSent started as a str, so reporting on it raised AttributeError
    c, server = pair()
    server.sendall(b"You've been banned from this server!\n")
    time.sleep(0.05)
    c.drain()
    server.close()
    with pytest.raises(ConnectionClosed):
        c.receive()


@pytest.mark.parametrize("text", ["hi\nthere", "hi\r\nthere", "hi\rthere"])
def test_a_line_break_cannot_split_a_command(text):
    c = Connection.__new__(Connection)
    assert c.build(b"chat.post", text) == b"chat.post(hi there)\n"
