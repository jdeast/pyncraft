try:
    from collections.abc import Iterable
except ImportError:
    from collections import Iterable

def flatten(l):
    for e in l:
        if isinstance(e, Iterable) and not isinstance(e, str):
            for ee in flatten(e): yield ee
        else: yield e

def flatten_parameters_to_bytestring(l):
    return b",".join(map(_misc_to_bytes, flatten(l)))

def _misc_to_bytes(m):
    """
    Convert an arbitrary object into a string encoded as a UTF8 series of bytes.

    See `Connection.send` for more details.

    A command is one line, so a line break inside an argument becomes a space.
    Left in, postToChat("hi\\nthere") was two broken commands.
    """
    return str(m).replace("\r\n", " ").replace("\n", " ").replace("\r", " ").encode("utf8")
