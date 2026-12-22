import socket
import select
import sys
import time
from .util import flatten_parameters_to_bytestring

""" @author: Aron Nieminen, Mojang AB"""

class RequestError(Exception):
    pass

class ConnectionClosed(Exception):
    """The server closed the TCP connection.

    Deliberately not named ConnectionError: that has been a Python builtin
    since 3.3, and shadowing it here would mean any except ConnectionError
    in this module silently stops catching real socket errors.
    """
    pass

class Connection:
    """Connection to a Minecraft Pi game"""
    RequestFailed = "Fail"

    def __init__(self, address, port):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.connect((address, port))
        # The one place received bytes live. receive() used to read through a
        # file object with a buffer of its own while drain() read the socket
        # directly, so drain() could neither see a reply that was already
        # buffered nor avoid eating the front half of one still arriving.
        self._buffer = bytearray()
        self.lastSent = b""
        # Commands that answer nothing on success but "Fail,..." on failure have
        # been sent since the last reply we could place. See sendReceive().
        self._unconfirmed = False
        self._syncs = 0

    def _fill(self):
        """Read whatever the socket has into the buffer, waiting if it has nothing."""
        data = self.socket.recv(65536)
        if len(data) == 0:
            raise ConnectionClosed(
                "%s failed! Cause: connection closed" % self.lastSent.strip())
        self._buffer += data

    def _take_line(self):
        """The next complete line in the buffer, or None if there is not one yet."""
        end = self._buffer.find(b"\n")
        if end < 0:
            return None
        line = bytes(self._buffer[:end]).rstrip(b"\r").decode("utf-8", "replace")
        del self._buffer[:end + 1]
        return line

    def _is_sync(self, line):
        return line.startswith("Fail,pyncraft.sync")

    def _report(self, line):
        """Say on stderr that nobody was waiting for this line."""
        if not self._is_sync(line):
            sys.stderr.write("pyncraft: an earlier command was refused, or was not "
                             "waited for: <%s>\n" % line)

    def drain(self):
        """Discard replies nobody is waiting for, reporting them on stderr.

        Whole lines only. The tail of a line still on its way stays in the
        buffer, so its other half cannot be mistaken for the next answer.
        """
        while select.select([self.socket], [], [], 0.0)[0]:
            self._fill()
        while True:
            line = self._take_line()
            if line is None:
                break
            self._report(line)

    def send(self, f, *data):
        """
        Sends data. Note that a trailing newline '\n' is added here

        The protocol is UTF-8. FruitJuice reads and writes the socket with an
        explicit "utf-8" InputStreamReader/OutputStreamWriter, and
        util._misc_to_bytes encodes UTF-8 on the way out. (Minecraft Pi used
        CP437; this fork does not.)
        """

        s = b"".join([f, b"(", flatten_parameters_to_bytestring(data), b")", b"\n"])
        self._send(s)

    def sendBatch(self, messages, chunk=512):
        """Send many already-built commands with as few writes as possible.

        One sendall per command is fine at human speed and hopeless at a
        hundred thousand: the per-call overhead, not the network, is what makes
        a large build slow. Joining them into a few big writes is most of the
        speed-up, and it costs nothing in protocol terms because the server
        splits on newlines anyway.

        Only for commands that send no reply. Anything that answers must go
        through sendReceive one at a time, or replies stop lining up with the
        requests that asked for them.

        `chunk` bounds how much is joined at once. Handing the socket one
        enormous buffer just moves the wait, and a bounded chunk keeps the
        server's queue from being flooded faster than a tick can drain it.
        """
        buf = []
        count = 0
        for m in messages:
            buf.append(m)
            count += 1
            if len(buf) >= chunk:
                self._send(b"".join(buf))
                buf = []
        if buf:
            self._send(b"".join(buf))
        return count

    def build(self, f, *data):
        """Build the bytes send() would transmit, without sending them."""
        return b"".join([f, b"(", flatten_parameters_to_bytestring(data), b")", b"\n"])

    def _send(self, s):
        """
        The actual socket interaction from self.send, extracted for easier mocking
        and testing
        """
        self.drain()
        self.lastSent = s
        self._unconfirmed = True
        self.socket.sendall(s)

    def _read_line(self):
        """The next line from the server, waiting for it if necessary."""
        while True:
            line = self._take_line()
            if line is None:
                self._fill()
            elif not self._is_sync(line):   # a late answer to an old _resync()
                return line

    def _is_failure(self, line):
        return line.split(",", 1)[0] == Connection.RequestFailed

    def _error(self, line):
        # Everything after "Fail,", which may itself contain commas. Taking the
        # last comma-separated piece turned "No room above 1,319,3 for ..." into
        # "3 for ...".
        return RequestError("%s failed! Cause: %s"
                            % (self.lastSent.strip(), line.partition(",")[2]))

    def receive(self):
        """Receives data. Note that the trailing newline '\n' is trimmed"""
        line = self._read_line()
        if self._is_failure(line):
            raise self._error(line)
        return line

    SYNC_TIMEOUT = 5.0

    def _resync(self):
        """Every line the server had still to send us, in order.

        Asks for something no server supports, under a name used only once. The
        refusal quotes the name, so it is recognisable, and replies come back in
        the order they were asked for, so once it arrives nothing else is on its
        way. A server that does not quote the name costs one timeout.
        """
        self._syncs += 1
        name = "pyncraft.sync%d" % self._syncs
        self.socket.sendall(name.encode() + b"()\n")
        lines = []
        deadline = time.monotonic() + self.SYNC_TIMEOUT
        while True:
            line = self._take_line()
            if line is None:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([self.socket], [], [], left)[0]:
                    return lines
                self._fill()
            elif line.startswith("Fail,%s " % name):
                return lines
            elif not self._is_sync(line):
                lines.append(line)

    def sendReceive(self, *data):
        """Send a command and return its reply.

        Replies carry nothing to say which command they answer, and a command
        like setBlock answers only when it fails. So a "Fail," arriving here may
        belong to a setBlock sent earlier, with the real answer still to come.
        Raising it straight away blamed the wrong command, and left that answer
        to be returned by the NEXT call: getHeight(20, 0) quietly gave the
        height of (10, 0).

        When that is possible, collect everything still owed. Ours was the last
        command sent, so ours is the last line; the rest are older failures.
        """
        unconfirmed = self._unconfirmed
        self.send(*data)
        line = self._read_line()
        if unconfirmed and self._is_failure(line):
            lines = [line] + self._resync()
            for earlier in lines[:-1]:
                self._report(earlier)
            line = lines[-1]
        self._unconfirmed = False
        if self._is_failure(line):
            raise self._error(line)
        return line
