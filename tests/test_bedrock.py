"""The Bedrock bridge, against a pretend game.

The pretend game answers the way Bedrock 1.26.71 did when tried by hand on
Dec 23, 2026. A later version may not.

The Android app has the same bridge in Java. Where a JDK is found, the tests
that go through the `bridge` fixture are run against that one as well.
"""
import asyncio
import base64
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import threading
import time

import pytest

from pyncraft import bedrock, block, entity
from pyncraft.connection import RequestError
from pyncraft.minecraft import Minecraft


class Client:
    """A websocket client, which must mask what it sends."""

    @classmethod
    async def open(cls, port):
        self = cls()
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        key = base64.b64encode(os.urandom(16)).decode()
        self.writer.write(("GET / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % key).encode())
        assert b"101" in await self.reader.readuntil(b"\r\n\r\n")
        return self

    def send(self, text, split=False):
        data = text.encode()
        parts = [(1, data[:5], False), (0, data[5:], True)] if split else [(1, data, True)]
        for kind, part, last in parts:
            mask = os.urandom(4)
            n = len(part)
            size = bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n)
            self.writer.write(bytes([(0x80 if last else 0) | kind]) + size + mask
                              + bytes(b ^ mask[i % 4] for i, b in enumerate(part)))

    async def receive(self):
        _, size = await self.reader.readexactly(2)
        if size == 126:
            size, = struct.unpack(">H", await self.reader.readexactly(2))
        return (await self.reader.readexactly(size)).decode()


class Creature:
    made = 0

    def __init__(self, kind, place, *tags, name=None, yaw=0.0, pitch=0.0):
        Creature.made += 1
        self.kind, self.place, self.tags, self.yaw, self.pitch = kind, list(map(float, place)), set(tags), yaw, pitch
        self.name = name or kind.removesuffix("_v2").replace("_", " ").title()
        self.own = str(-4294967295 * Creature.made)
        self.worn = {}


class PretendGame:
    """Tried by hand again on Dec 27, 2026, with more of its commands."""
    version = 17104896

    def __init__(self):
        self.blocks, self.commands, self.subscribed = {}, [], False
        self.states = {}            # place => what was written in the brackets
        self.health, self.healed_at = 20, 0
        self.food, self.full_at = 20, 0
        self.me = Creature("player", (1.5, 64, -3.5), name="Steve the 2nd", yaw=-90.0)
        self.creatures = []
        self.chest = {}
        self.floor = -1000          # what a careful /tp will not go below

    def selected(self, selector):
        if selector.startswith('"'):
            selector = "@a[name=%s]" % selector
        who, _, wants = selector.rstrip("]").partition("[")
        want = [w.partition("=")[::2] for w in wants.split(",") if w]
        given = dict(want)
        middle = [float(given.get(axis, at)) for axis, at in zip("xyz", self.me.place)]
        wide = [float(given["d" + axis]) if "d" + axis in given else None for axis in "xyz"]

        def away(c):
            return sum((a - b) ** 2 for a, b in zip(c.place, middle)) ** .5

        def fits(c):
            for key, value in want:
                no, value = value.startswith("!"), value.lstrip("!").strip('"')
                if key == "type" and (c.kind == value) == no or key == "tag" and (value in c.tags) == no:
                    return False
                if key == "name" and c.name != value or key == "r" and away(c) > float(value):
                    return False
                if key == "rx" and c.pitch > float(value) or key == "rxm" and c.pitch < float(value):
                    return False
            return all(d is None or m <= p <= m + d + 1 for p, m, d in zip(c.place, middle, wide))
        found = [c for c in ([self.me] if who in ("@s", "@a") else [self.me] + self.creatures) if fits(c)]
        return sorted(found, key=away)[:int(given["c"])] if "c" in given else found

    async def play(self, port):
        self.ws = await Client.open(port)
        while True:
            text = await self.ws.receive()
            message = json.loads(text)
            if message["header"]["messagePurpose"] != "commandRequest":
                self.subscribed = True
                continue
            line = message["body"]["commandLine"]
            self.commands.append(line)
            if line == "closewebsocket":
                self.ws.writer.close()
                return
            assert message["body"]["version"] in (1, self.version), "a real one would hang"
            code, body = self.run(re.findall(r'(?:\[[^]]*\]|"[^"]*"|\S)+', line), message["body"]["version"])
            self.ws.send(json.dumps({"header": {"requestId": message["header"]["requestId"], "version": self.version,
                                                "messagePurpose": "commandResponse"},
                                     "body": {"statusCode": code, **body}}), split=True)

    def run(self, w, version):
        none = -2147352576, {"statusMessage": "No targets matched selector"}
        if w[0] == "setblock":
            if w[4] == "stoen":
                return -1, {"statusMessage": 'Syntax error: Unexpected "stoen"'}
            state = "weirdo" if w[4].endswith("stairs") else '"facing_direction' if w[4] == "ladder" else "bit"
            if len(w) > 5 and state not in w[5]:
                return -1, {"statusMessage": "Syntax error: Unexpected state"}
            where = tuple(map(int, w[1:4]))
            if self.blocks.get(where, "air") == w[4] and self.states.get(where) == "".join(w[5:]) or where[1] > 319:
                return -2147352576, {"statusMessage": "The block couldn't be placed"}
            self.blocks[where] = w[4]
            # The oldest grammar does not know them, and says nothing.
            self.states[where] = "".join(w[5:]) if version > 1 else ""
        if w[0] == "testforblock":
            where = tuple(map(int, w[1:4]))
            if where[1] > 319:
                return -1, {"statusMessage": "Cannot test for block outside of the world"}
            here = self.blocks.get(where, "air")
            if here != w[4]:
                shown = "Block of Gold" if here == "gold_block" else here.replace("_", " ").title()
                return -2147352576, {"statusMessage": "The block at 1,2,3 is %s (expected: Air)." % shown}
            for state in w[5].strip("[]").split(",") if len(w) > 5 else ():
                if state.split("=")[0] not in ('"weirdo_direction"', '"upside_down_bit"') or not here.endswith("stairs"):
                    return -2147352576, {"statusMessage": "Block State: %s is invalid on Block: '%s'." % (state, here)}
                if state not in self.states[where] and state != '"upside_down_bit"=false':
                    return -2147352576, {"statusMessage": "The block at 1,2,3 did not match the expected block state."}
        # Healing goes on for a while, and undoes whatever happens meanwhile.
        if w[0] == "effect" and w[2] == "instant_health":
            self.health, self.healed_at = 20, time.monotonic() + 1
        if w[0] == "effect" and w[2] == "saturation":
            self.food, self.full_at = 20, time.monotonic() + 1
        if w[0] == "effect" and w[2] == "hunger" and time.monotonic() > self.full_at:
            assert int(w[4]) <= 255
            self.food = max(0, self.food - int((int(w[4]) + 1) * int(w[3]) / 40))
        if w[0] == "damage" and w[1] == "@s" and time.monotonic() > self.healed_at:
            self.health -= int(w[2])
        if w[0] == "summon":
            self.creatures.append(Creature(w[1], [int(w[2]) + .5, int(w[3]), int(w[4]) + .5]))
            return 0, {"uId": self.creatures[-1].own, "wasSpawned": True}
        if w[0] in ("tag", "kill", "testfor", "querytarget"):
            found = self.selected(w[1])
            if not found:
                return none
            if w[0] == "kill":
                self.creatures = [c for c in self.creatures if c not in found]
            if w[0] == "querytarget":
                return 0, {"details": json.dumps([
                    {"dimension": 0, "position": dict(zip("xyz", (c.place[0], c.place[1] + (1.62 if c is self.me else 0), c.place[2]))),
                     "uniqueId": c.own, "yRot": c.yaw} for c in found])}
            for c in found if w[0] == "tag" else ():
                (c.tags.add if w[2] == "add" else c.tags.discard)(w[3])
            return 0, {"victim": [c.name for c in found]}
        base = self.me
        if w[0] == "execute":
            if version == 1:
                return -2147483648, {"statusMessage": "Syntax error: Unexpected"}
            assert w[1] == "as" and w[3:6] == ["at", "@s", "run"]
            found = self.selected(w[2])
            if not found:
                return none
            base, w = found[0], w[6:]
        if w[0] == "tp":
            moved = [base] if w[1] == "@s" else self.selected(w[1])
            if not moved:
                return none
            to = [p + float(v[1:] or 0) if v[0] == "~" else float(v) for p, v in zip(base.place, w[2:5])]
            if w[-1] == "true" and to[1] < self.floor:
                return -2147352576, {"statusMessage": "Unable to teleport because the area wasn't clear of blocks."}
            moved[0].place = to
            if len(w) == 7:
                moved[0].yaw, moved[0].pitch = [p if v == "~" else float(v) for p, v in zip((moved[0].yaw, moved[0].pitch), w[5:7])]
        if w[0] == "replaceitem" and w[1] == "entity":
            found, keep = self.selected(w[2]), w[5] == "keep"
            if not found:
                return none
            item = w[6 if keep else 5]
            if item == "unicorn":
                return -2147483648, {"statusMessage": 'Syntax error: Unexpected "unicorn": at "ad 0 >>unicorn<< 1 0"'}
            for c in found:
                if keep and w[3] in c.worn:
                    return -2147352576, {"statusMessage": "Could not replace none slot 0 with 1 * Helmet"}
                c.worn[w[3]] = item
            return 0, {}
        if w[0] == "replaceitem":
            where, slot, keep = tuple(map(int, w[2:5])), int(w[6]), w[7] == "keep"
            item, amount, data = w[8 if keep else 7:]
            if item == "unicorn":
                return -2147483648, {"statusMessage": 'Syntax error: Unexpected "unicorn": at "er 9 >>unicorn<< 1 0"'}
            if self.blocks.get(where) != "chest":
                return -2147352576, {"statusMessage": "Block at Pos(1,2,3) is not a container"}
            if slot > 26:
                return -2147352576, {"statusMessage": "Could not replace slot %d, must be a value between 0 and 26." % slot}
            if keep and slot in self.chest:
                return -2147352576, {"statusMessage": "Could not replace none slot %d with 1 * Bread" % slot}
            self.chest[slot] = item, int(amount), int(data)
        if w[0] == "getlocalplayername":
            return 0, {"localplayername": "Steve the 2nd"}
        if w[0] == "list":
            return 0, {"players": "alex, Steve the 2nd"}
        if w[0] == "gettopsolidblock":
            return 0, {"position": {"x": 0, "y": 63, "z": 0}}
        return 0, {}

    def say(self, who, text, kind="chat"):
        self.ws.send(json.dumps({"header": {"messagePurpose": "event", "eventName": "PlayerMessage"},
                                 "body": {"sender": who, "message": text, "type": kind}}))


@pytest.fixture(scope="session")
def java_bridge(tmp_path_factory):
    """The command that starts the app's bridge, compiled."""
    home = os.environ.get("JAVA_HOME")
    javac, java = (shutil.which(name, path=os.path.join(home, "bin") if home else None) for name in ("javac", "java"))
    if not (javac and java):
        pytest.skip("no JDK")
    android = pathlib.Path(__file__).parent.parent / "android"
    source = android / "app/src/main/java/io/github/jdeast/fruitjuice"
    files = [source / (name + ".java") for name in ("Json", "WebSocket", "Game", "Blocks", "Session", "Bridge")]
    out = tmp_path_factory.mktemp("classes")
    subprocess.run([javac, "--release", "11", "-encoding", "UTF-8", "-d", str(out), *map(str, files),
                    str(android / "desktop/BridgeMain.java")], check=True)
    (out / "blocks.json").write_text(json.dumps(bedrock.tables()), encoding="utf-8")
    return [java, "-cp", str(out), "io.github.jdeast.fruitjuice.BridgeMain", str(out / "blocks.json")]


@pytest.fixture(params=["python", "java"])
def bridge(request):
    program = None
    if request.param == "java":
        program = subprocess.Popen(request.getfixturevalue("java_bridge"), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        ports = [int(p) for p in program.stdout.readline().split()]
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()

    def on_loop(coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, loop).result(15)

    async def start():
        pretend = PretendGame()
        if program is None:
            game, servers = await bedrock.run("127.0.0.1", 0, 0, 0)
            pretend.ports = [s.sockets[0].getsockname()[1] for s in servers]
        else:
            servers, pretend.ports = [], ports
        task = asyncio.ensure_future(pretend.play(pretend.ports[0]))
        while not pretend.subscribed:
            await asyncio.sleep(0.01)
        return pretend, servers, task

    pretend, servers, task = on_loop(start())
    pretend.on_loop = on_loop
    yield pretend

    async def stop():
        task.cancel()
        for s in servers:
            s.close()
        await asyncio.sleep(0.1)
    on_loop(stop())
    if program is not None:
        program.communicate(timeout=10)
    loop.call_soon_threadsafe(loop.stop)


def connect(bridge, player=""):
    return Minecraft.create("127.0.0.1", bridge.ports[2], player)


def test_pyncraft_works_as_it_is(bridge):
    mc = connect(bridge)
    pos = mc.player.getPos()
    assert (pos.x, pos.y, pos.z) == (1.5, 64.0, -3.5)
    assert float(mc.player.getRotation()) == 270
    mc.setBlock(1, 2, 3, "GOLD_BLOCK")
    assert mc.getBlock(1, 2, 3) == "GOLD_BLOCK"
    assert mc.getBlock(9, 9, 9) == "AIR"
    mc.postToChat('Hello, "you"')
    assert mc.getHeight(0, 0) == 63
    assert 'tellraw @a {"rawtext": [{"text": "Hello, \\"you\\""}]}' in bridge.commands


def test_the_newest_game_wins(bridge, capsys):
    """Minecraft can drop its connection without a word. The next /connect was
    then turned away, because the bridge believed it still had the first."""
    async def again():
        newer = PretendGame()
        newer.task = asyncio.ensure_future(newer.play(bridge.ports[0]))
        for _ in range(200):
            if newer.subscribed or newer.task.done():
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)            # for the first to have been hung up on
        return newer

    newer = bridge.on_loop(again())
    mc = connect(bridge)
    before = len(bridge.commands)
    mc.setBlock(1, 2, 3, "GOLD_BLOCK")
    assert mc.getBlock(1, 2, 3) == "GOLD_BLOCK"
    assert "setblock 1 2 3 gold_block" in newer.commands
    assert len(bridge.commands) == before
    assert "Fail" not in capsys.readouterr().err
    bridge.on_loop(asyncio.sleep(0, newer.task.cancel()))


def test_blocks_face_the_way_they_are_told(bridge, capsys):
    mc = connect(bridge)
    mc.setBlock(1, 2, 3, "OAK_STAIRS", "NORTH")
    mc.setBlock(2, 2, 3, "OAK_STAIRS[half=top;facing=east]")
    mc.setBlock(3, 2, 3, "LADDER", "WEST")
    mc.getHeight(0, 0)
    mc.setBlock(4, 2, 3, "LADDER", "EAST")
    mc.getHeight(0, 0)
    placed = [c for c in bridge.commands if c.startswith("setblock")]
    assert 'setblock 1 2 3 oak_stairs ["weirdo_direction"=3]' in placed
    assert 'setblock 2 2 3 oak_stairs ["upside_down_bit"=true,"weirdo_direction"=0]' in placed
    # The first ladder has to find out how ladders are written; the next knows.
    assert placed[-2:] == ['setblock 3 2 3 ladder ["facing_direction"=4]', 'setblock 4 2 3 ladder ["facing_direction"=5]']
    assert capsys.readouterr().err.count("Fail") == 0
    mc.setBlock(8, 2, 3, "OAK_STAIRS", "UP")
    mc.getHeight(0, 0)
    assert "oak_stairs cannot face UP" in capsys.readouterr().err
    mc.setBlock(5, 2, 3, "STONE", "NORTH")
    mc.setBlock(6, 2, 3, "STONE", "SIDEWAYS")
    mc.setBlock(7, 2, 3, "STONE[lit=true]")
    mc.getHeight(0, 0)
    err = capsys.readouterr().err
    assert "cannot face that way" in err and "not SIDEWAYS" in err and "lit=true does not work" in err


def test_moving_somebody_waits_for_who_it_is(bridge):
    mc = connect(bridge)
    mc.player.setPlayer("alex")
    mc.player.setPos(1, 2, 3)
    mc.getHeight(0, 0)
    assert 'tp "alex" 1.000 2.000 3.000' in bridge.commands


def test_health_is_healing_and_then_hurting(bridge, capsys):
    mc = connect(bridge)
    for health, left in ((5, 5), (99, 20), (12.5, 13), (0, 0)):
        mc.player.setHealth(health)
        mc.getHeight(0, 0)
        assert bridge.health == left
    assert "damage @s 15 magic" in bridge.commands
    assert "Fail" not in capsys.readouterr().err


def test_only_the_last_health_counts(bridge, capsys):
    mc = connect(bridge)
    for health in (5, 3, 8):
        mc.player.setHealth(health)
    mc.getHeight(0, 0)
    assert bridge.health == 8
    assert [c for c in bridge.commands if c.startswith("damage")] == ["damage @s 12 magic"]
    assert "Fail" not in capsys.readouterr().err


def test_food(bridge, capsys):
    """Bedrock can only fill it, and make them hungry."""
    mc = connect(bridge)
    for food in (20, 13, 0):
        mc.player.setFoodLevel(food)
        mc.getHeight(0, 0)
        assert bridge.food == food
    mc.player.setFoodLevel(2)
    mc.player.setFoodLevel(15)              # and not 15 less than 2 was
    mc.getHeight(0, 0)
    assert bridge.food == 15
    assert "Fail" not in capsys.readouterr().err


def test_creatures_by_number_and_by_name(bridge):
    mc = connect(bridge)
    for kind, name in [(entity.ENDER_DRAGON, "ender_dragon"), (63, "ender_dragon"), ("ENDER_DRAGON", "ender_dragon"),
                       (57, "zombie_pigman"), ("villager_v2", "villager_v2"), (120, "villager"), (27, "zombie_villager"), ("warden", "warden")]:
        mc.spawnEntity(1, 70, -3, kind)
        assert "summon %s 1 70 -3" % name in bridge.commands
    for kind, why in [(999, "no creature number 999"), (entity.GIANT, "Bedrock cannot spawn GIANT"), (26, "cannot spawn DRAGON_FIREBALL"), ("a pig", "no creature called a pig")]:
        with pytest.raises(RequestError, match=why):
            mc.spawnEntity(1, 70, -3, kind)


def test_removing_what_was_spawned_and_nothing_else(bridge):
    mc = connect(bridge)
    pet = Creature("wolf", (1.5, 70, -2.5), "pet")
    bridge.creatures = [pet]
    mc.spawnEntity(1, 70, -3, "WOLF")
    mc.spawnEntity(1, 70, -3, "WOLF")
    assert pet.tags == {"pet"}
    assert ["pyncraft_by_Steve_the_2nd" in c.tags for c in bridge.creatures] == [False, True, True]
    mc.removeSpawned()
    assert bridge.creatures == [pet]
    mc.removeSpawned()                      # nothing left is not a failure


def test_removing_a_kind_nearby(bridge):
    mc = connect(bridge)
    bridge.creatures = [Creature("cow", (0, 70, 0)), Creature("cow", (30, 70, 0)), Creature("pig", (0, 70, 0)),
                        Creature("villager_v2", (0, 70, 0)), Creature("item", (0, 70, 0))]
    mc.removeEntities(0.5, 70, 0.5, 20, entity.COW)
    mc.removeEntities(0, 70, 0, 20, "villager")
    mc.removeEntities(0, 70, 0, 20, "ITEM")         # /summon cannot make one
    mc.removeEntities(0, 70, 0, 20, "CREEPER")
    assert [(c.kind, c.place[0]) for c in bridge.creatures] == [("cow", 30), ("pig", 0)]
    with pytest.raises(ValueError):
        mc.removeEntities(0, 70, 0, 20, "player")
    for kind, why in [("PLAYER", "players cannot be removed"), ("a pig", "no creature called"), (999, "no creature number")]:
        with pytest.raises(RequestError, match=why):
            mc.conn.sendReceive(b"world.removeEntities", 0, 70, 0, 20, kind)
    assert not any("type=player" in c for c in bridge.commands)


def test_a_creature_by_its_number(bridge, capsys):
    mc = connect(bridge)
    bridge.creatures = [Creature("cow", (1.5, 70, -2.5), "pet")]
    i = mc.spawnEntity(1, 70, -3, entity.COW)
    assert mc.entity.getName(i) == "Cow"
    mc.entity.setPos(i, 5, 71, 6.5)
    assert list(mc.entity.getPos(i)) == [5, 71, 6.5] and list(mc.entity.getTilePos(i)) == [5, 71, 6]
    mc.entity.setRotation(i, 90)
    mc.entity.setPitch(i, -30)
    assert mc.entity.getRotation(i) == 90 and abs(mc.entity.getPitch(i) + 30) < .1
    assert list(mc.entity.getPos(i)) == [5, 71, 6.5]        # turning is not moving to whoever connected
    mc.entity.setDirection(i, 1, 0, 0)
    assert mc.entity.getDirection(i).x > .99
    assert mc.entity.remove(i) == i
    assert [c.tags for c in bridge.creatures] == [{"pet"}]
    with pytest.raises(RequestError):
        mc.entity.getPos(i)
    with pytest.raises(RequestError, match="no entity 5"):
        mc.entity.getPos(5)
    with pytest.raises(RequestError, match="cannot be removed"):
        mc.entity.remove(mc.getPlayerEntityId("Steve the 2nd"))
    assert "Fail" not in capsys.readouterr().err


def test_what_a_creature_wears(bridge, capsys):
    mc = connect(bridge)
    far = Creature("armor_stand", (9.5, 64, -3.5))
    bridge.creatures = [far]
    i = mc.spawnEntity(3, 64, -4, "ARMOR_STAND")
    mc.entity.setItem(i, "HEAD", "DIAMOND_HELMET")
    mc.entity.setItem(i, "off_hand", "SHIELD")
    mc.getHeight(0, 0)
    stand = bridge.creatures[1]
    assert stand.worn == {"slot.armor.head": "diamond_helmet", "slot.weapon.offhand": "shield"} and not far.worn
    assert "Fail" not in capsys.readouterr().err
    mc.entity.setItem(i, "NOSE", "SHIELD")
    mc.entity.setItem(i, "HEAD", "UNICORN")
    mc.getHeight(0, 0)
    said = capsys.readouterr().err
    assert "HEAD, CHEST, LEGS or FEET, not NOSE" in said and "no item called UNICORN" in said
    # A player's own things are not lost.
    me = mc.getPlayerEntityId("Steve the 2nd")
    mc.entity.setItem(me, "FEET", "IRON_BOOTS")
    mc.entity.setItem(me, "FEET", "DIAMOND_BOOTS")
    mc.getHeight(0, 0)
    assert bridge.me.worn == {"slot.armor.feet": "iron_boots"}
    assert "has something there already" in capsys.readouterr().err

    near = lambda kind, item: mc.conn.sendReceive(b"world.setNearestItem", 1.5, 64, -3.5, 50, kind, "CHEST", item)
    assert near("30", "IRON_CHESTPLATE") == "" and stand.worn["slot.armor.chest"] == "iron_chestplate" and not far.worn
    bridge.creatures.append(Creature("zombie_villager_v2", (3, 64, 3)))
    assert near("ZOMBIE_VILLAGER", "ELYTRA") == "" and bridge.creatures[-1].worn
    with pytest.raises(RequestError, match="no ZOMBIE that close"):
        near("54", "ELYTRA")
    with pytest.raises(RequestError, match="no item called UNICORN"):
        near("30", "UNICORN")


def test_what_is_there(bridge):
    mc = connect(bridge)
    here = [Creature("cow", (2, 64, 2)), Creature("cow", (2.1, 64, 2)), Creature("villager_v2", (3, 64, 3)),
            Creature("item", (4, 64, 4), name="Diamond"), Creature("evocation_illager", (5, 64, 5), name="Bob"),
            Creature("cow", (9.5, 64, 2)), Creature("pig", (2, 90, 2))]
    bridge.creatures = here
    found = mc.getEntities(0, 60, -5, 8, 70, 8)
    assert [kind for _, kind, _ in found] == ["PLAYER", "COW", "COW", "VILLAGER", "ITEM", "EVOKER"]
    assert found[0][0] == mc.getPlayerEntityId("Steve the 2nd") and found[0][2].y == 64
    assert len({i for i, _, _ in found}) == 6
    assert [f[0] for f in mc.getEntities(0, 60, -5, 8, 70, 8, "COW")] == [found[1][0], found[2][0]]
    mc.entity.remove(found[2][0])               # the one of the two that is meant
    assert here[1] not in bridge.creatures and here[0] in bridge.creatures
    assert mc.getEntities(100, 60, 100, 101, 61, 101) == []
    with pytest.raises(RequestError, match="in parts"):
        mc.getEntities(0, 0, 0, 200, 0, 0)


def test_launching(bridge):
    mc = connect(bridge)
    bridge.floor, bridge.me.place = 64, [0.5, 64, 0.5]
    mc.player.addForce(.5, .5, 0)
    mc.getHeight(0, 0)
    highest = 0
    for _ in range(60):
        highest = max(highest, bridge.me.place[1])
        time.sleep(.03)
    assert highest > 65 and bridge.me.place[0] > 3 and bridge.me.place[1] < 65
    assert len(bridge.commands) < 60            # it has landed


def test_how_a_block_is_turned(bridge):
    mc = connect(bridge)
    mc.setBlock(1, 2, 3, "OAK_STAIRS[half=top]", "EAST")
    mc.setBlock(1, 2, 4, "GOLD_BLOCK")
    assert mc.getBlockData(1, 2, 3) == {"x": 1, "y": 2, "z": 3, "material": "OAK_STAIRS", "facing": "east", "half": "top"}
    assert mc.getBlocksData(1, 2, 3, 1, 2, 4) == [[["OAK_STAIRS[facing=east;half=top]", "GOLD_BLOCK"]]]


def test_items(bridge, capsys):
    mc = connect(bridge)
    mc.setBlock(1, 2, 3, "CHEST")
    mc.setContainerItem(1, 2, 3, 0, "BREAD", 5)
    mc.setContainerItem(1, 2, 3, 2, "RED_BED")
    assert mc.getHeight(0, 0) == 63
    assert bridge.chest == {0: ("bread", 5, 0), 2: ("bed", 1, 14)}
    add = lambda item: mc.conn.sendReceive(b"world.addContainerItem", 1, 2, 3, item, 1)
    assert [add("diamond"), add("diamond")] == ["1", "3"]
    with pytest.raises(RequestError, match="no item called UNICORN"):
        add("UNICORN")
    bridge.chest = dict.fromkeys(range(27))
    with pytest.raises(RequestError, match="no room left"):
        add("diamond")
    with pytest.raises(RequestError, match="not a container"):
        mc.conn.sendReceive(b"world.addContainerItem", 1, 2, 9, "BREAD", 1)
    mc.setContainerItem(1, 2, 3, 0, "UNICORN")
    mc.getHeight(0, 0)
    assert "no item called UNICORN" in capsys.readouterr().err


def test_explosions(bridge, capsys):
    mc = connect(bridge)
    mc.createExplosion(1, 2, 3)
    mc.createExplosion(1, 2, 3, 6)
    mc.createExplosion(1, 2, 3, 100)
    mc.getHeight(0, 0)
    assert "summon tnt_minecart 1 2 3 ~ ~ minecraft:on_instant_prime" in bridge.commands
    assert "summon ender_crystal 1 2 3" in bridge.commands
    assert "too big" in capsys.readouterr().err


def test_the_world_is_the_one_the_player_is_in(bridge):
    mc = connect(bridge)
    assert mc.getCurrentWorld() == mc.player.getWorld() == "overworld"
    assert mc.setWorld("world") == "overworld"
    with pytest.raises(RequestError, match="go to nether first"):
        mc.setWorld("world_nether")


def test_lists(bridge):
    mc = connect(bridge)
    assert {"STONE", "OAK_STAIRS"} <= set(mc.getBlockTypes())
    kinds = mc.getEntityTypes()
    assert (92, "COW") in kinds and ("ALLAY", "ALLAY") in kinds and (34, "EVOKER") in kinds


def test_removing_on_a_fruitjuice_server():
    class Server:
        def __init__(self):
            self.removed = []

        def sendReceive(self, name, *args):
            name = name.decode()
            if name == "world.spawnEntity":
                return "7"
            if name == "world.getEntities":
                assert args == (-20, 50, -20, 20, 90, 20, "92")
                return "1,COW,0.0,70.0,0.0|2,COW,19.0,70.0,19.0"
            if name == "entity.remove":
                if args[0] == 7 and 7 in self.removed:
                    raise RequestError("Fail,no such entity")
                self.removed.append(args[0])
                return str(args[0])
            raise RequestError("Fail,%s is not supported." % name)

    server = Server()
    mc = Minecraft(server, [])
    mc.removeEntities(0, 70, 0, 20, entity.COW)
    assert server.removed == [1]            # the other is in the corner of the box
    mc.spawnEntity(0, 70, 0, "PIG")
    mc.spawnEntity(0, 70, 0, "PIG")
    mc.removeSpawned()
    assert server.removed == [1, 7]


def test_blocks_against_geysers_table():
    """tests/bedrock_blocks.json: how Geyser (MIT license) translates each block's default state,
    and what changes in it with each facing. Java 26.3, Bedrock 1.26.70."""
    table = json.loads((pathlib.Path(__file__).parent / "bedrock_blocks.json").read_text(encoding="utf-8"))
    wrong = []
    for java, (name, *turned) in table.items():
        if bedrock.JAVA_TO_BEDROCK.get(java) == "":
            continue                # refused, since the game would not have it
        if bedrock.block_name(java) != name:
            wrong.append((java, bedrock.block_name(java), name))
        for facing, states in (turned[0] if turned else {}).items():
            if not states:
                continue
            ways = [dict(re.findall(r'"([^"]+)"="?([^",\]]+)', way)) for way in bedrock.bedrock_block(java, facing)[1]]
            right = {k: str(v) for k, v in states.items()}
            # Those before the right one have to be about states that this block does not have.
            first = next((way for way in ways if set(way) & set(right)), None)
            if first is None or not first.items() <= right.items():
                wrong.append((java, facing, first, right))
    assert not wrong


def test_the_old_data_value_is_ignored(bridge, capsys):
    mc = connect(bridge)
    mc.setBlock(1, 70, 1, block.STONE_SLAB)
    mc.setBlocks(1, 71, 1, 2, 71, 2, block.GOLD_BLOCK)
    mc.setBlock(1, 72, 1, 35)
    mc.setBlock(1, 73, 1, "BLUE_BED")
    mc.setBlock(1, 74, 1, "RED_BED", "EAST")
    assert mc.getHeight(0, 0) == 63
    assert "setblock 1 70 1 normal_stone_slab" in bridge.commands
    assert "fill 1 71 1 2 71 2 gold_block" in bridge.commands
    said = capsys.readouterr().err
    assert "not by number: 35" in said and "BLUE_BED cannot be placed" in said
    assert 'setblock 1 74 1 bed ["direction"=3]' in bridge.commands


def test_every_numbered_creature_is_known():
    ours = {e.id for e in vars(entity).values() if isinstance(e, entity.Entity)}
    assert ours <= set(bedrock.NUMBERED)


def test_looking_along_a_vector(bridge):
    mc = connect(bridge)
    mc.player.setDirection(-1, 0, 0)
    mc.player.setDirection(0, 1, 1)
    mc.getHeight(0, 0)
    assert "tp @s ~ ~ ~ 90.00 -0.00" in bridge.commands or "tp @s ~ ~ ~ 90.00 0.00" in bridge.commands
    assert any(re.fullmatch(r"tp @s ~ ~ ~ -?0\.00 -45\.00", c) for c in bridge.commands)


def test_a_named_player(bridge):
    mc = connect(bridge, "Steve the 2nd")
    mc.player.setPos(1, 2, 3)
    mc.player.getPos()
    assert 'tp "Steve the 2nd" 1.000 2.000 3.000' in bridge.commands


def test_a_failed_setter_is_not_the_next_answer(bridge, capsys):
    mc = connect(bridge)
    mc.setBlock(1, 2, 3, "STOEN")
    assert mc.getHeight(0, 0) == 63
    assert "stoen" in capsys.readouterr().err


def test_what_bedrock_cannot_do_is_refused(bridge):
    with pytest.raises(RequestError, match="not supported in Bedrock: it has no command that looks inside a chest"):
        connect(bridge).getContainer(1, 2, 3)


def test_many_blocks_arrive_in_order(bridge):
    mc = connect(bridge)
    for i in range(500):
        mc.setBlock(i, 0, 0, "STONE")
    mc.getHeight(0, 0)
    sent = [c for c in bridge.commands if c.startswith("setblock")]
    assert sent == ["setblock %d 0 0 stone" % i for i in range(500)]


def test_a_big_fill_is_cut_up_and_covers_everything_once():
    pieces = list(bedrock.boxes(10, 0, -5, -60, 40, 5))
    sizes = [(b[3] - b[0] + 1) * (b[4] - b[1] + 1) * (b[5] - b[2] + 1) for b in pieces]
    assert sum(sizes) == 71 * 41 * 11
    assert max(sizes) <= bedrock.MAX_FILL
    with pytest.raises(bedrock.Refused):
        list(bedrock.boxes(0, 0, 0, 1000, 1000, 1000))


def test_chat_reaches_scratch(bridge):
    async def scratch():
        ws = await Client.open(bridge.ports[1])
        ws.send("player.getPos()\n")
        first = await ws.receive()
        bridge.say("alex", "castle, please")
        bridge.say("alex", "an echo", "tell")
        await asyncio.sleep(0.1)
        ws.send("events.chat.posts()\n")
        return first, await ws.receive()

    first, chat = bridge.on_loop(scratch())
    assert re.fullmatch(r"1\.5,64\.0,-3\.5\n", first)
    assert chat == "1,castle, please\n"


def test_no_game_says_what_to_type():
    async def go():
        answers = []

        async def reply(line):
            answers.append(line)
        await bedrock.Session(bedrock.Game(), reply).line("player.getPos()")
        return answers
    answer, = asyncio.run(go())
    assert answer.startswith("Fail,player.getPos: no game is connected") and "/connect" in answer


def test_an_encrypted_connection_is_turned_away_at_once(bridge):
    async def go():
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.ports[1])
        writer.write(b"\x16\x03\x01\x02\x00")
        return await asyncio.wait_for(reader.read(), 2)
    assert bridge.on_loop(go()) == b""


def test_a_block_that_is_there_already_is_not_a_failure(bridge, capsys):
    mc = connect(bridge)
    mc.setBlock(1, 2, 3, "GOLD_BLOCK")
    mc.setBlock(1, 2, 3, "GOLD_BLOCK")
    mc.getHeight(0, 0)
    assert capsys.readouterr().err.count("Fail") == 0
    mc.setBlock(1, 500, 3, "GOLD_BLOCK")
    mc.getHeight(0, 0)
    assert "couldn't be placed" in capsys.readouterr().err


def test_reading_an_area_is_indexed_like_fruitjuice(bridge):
    mc = connect(bridge)
    mc.setBlock(1, 0, 2, "GOLD_BLOCK")
    assert mc.getBlocks(0, 0, 0, 1, 1, 2) == [
        [["AIR"] * 3, ["AIR", "AIR", "GOLD_BLOCK"]], [["AIR"] * 3, ["AIR"] * 3]]
    with pytest.raises(RequestError, match="at once"):
        mc.getBlocks(0, 0, 0, 99, 99, 99)


@pytest.mark.parametrize("shown, name", [
    ("Block of Raw Gold", "RAW_GOLD_BLOCK"), ("Jack o'Lantern", "JACK_O_LANTERN"),
    ("Monster Spawner", "SPAWNER"), ("Oak Stairs", "OAK_STAIRS")])
def test_names_as_the_game_shows_them(shown, name):
    assert bedrock.shown_name(shown) == name
