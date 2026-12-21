"""Replies arrive as text; the methods that promise a number must return one.

getHeight, getFoodLevel and getHealth returned the raw reply, so
mc.getHeight(x, z) + 1 raised TypeError ("can only concatenate str").
"""
from pyncraft.minecraft import Minecraft


class FakeConnection:
    def __init__(self, reply):
        self.reply = reply
        self.sent = []

    def sendReceive(self, *data):
        self.sent.append(data)
        return self.reply

    def send(self, *data):
        self.sent.append(data)


def make(reply):
    return Minecraft(FakeConnection(reply), playerId=1)


def test_get_height_is_an_int():
    h = make("-61").getHeight(0, 0)
    assert h == -61 and isinstance(h, int)
    assert h + 1 == -60


def test_food_level_is_an_int():
    f = make("20").player.getFoodLevel()
    assert f == 20 and isinstance(f, int)


def test_health_is_a_float():
    h = make("19.5").player.getHealth()
    assert h == 19.5 and isinstance(h, float)


def test_get_block_is_still_a_name():
    assert make("OAK_STAIRS").getBlock(0, 0, 0) == "OAK_STAIRS"
