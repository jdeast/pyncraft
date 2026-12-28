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


class PretendGame:
    def __init__(self):
        self.blocks, self.commands, self.subscribed = {}, [], False
        self.health, self.healed_at = 20, 0
        self.creatures = []         # (kind, place, tags)

    def selected(self, selector):
        want = [w.partition("=")[::2] for w in re.fullmatch(r"@e\[(.*)\]", selector).group(1).split(",")]
        middle = [int(dict(want).get(axis, 0)) for axis in "xyz"]

        def fits(creature):
            kind, place, tags = creature
            for key, value in want:
                no, value = value.startswith("!"), value.lstrip("!")
                if key == "type" and (kind == value) == no or key == "tag" and (value in tags) == no:
                    return False
                if key == "r" and sum((a - b) ** 2 for a, b in zip(place, middle)) > int(value) ** 2:
                    return False
            return True
        return [c for c in self.creatures if fits(c)]

    async def play(self, port):
        self.ws = await Client.open(port)
        while True:
            message = json.loads(await self.ws.receive())
            if message["header"]["messagePurpose"] != "commandRequest":
                self.subscribed = True
                continue
            line = message["body"]["commandLine"]
            self.commands.append(line)
            code, body = self.run(line.split(" "))
            self.ws.send(json.dumps({"header": {"requestId": message["header"]["requestId"],
                                                "messagePurpose": "commandResponse"},
                                     "body": {"statusCode": code, **body}}), split=True)

    def run(self, w):
        if w[0] == "setblock":
            if w[4] == "stoen":
                return -1, {"statusMessage": 'Syntax error: Unexpected "stoen"'}
            state = "weirdo" if w[4].endswith("stairs") else '"facing_direction' if w[4] == "ladder" else "bit"
            if len(w) > 5 and state not in w[5]:
                return -1, {"statusMessage": "Syntax error: Unexpected state"}
            where = tuple(map(int, w[1:4]))
            if self.blocks.get(where, "air") == w[4] or where[1] > 319:
                return -2147352576, {"statusMessage": "The block couldn't be placed"}
            self.blocks[where] = w[4]
        if w[0] == "testforblock":
            if int(w[2]) > 319:
                return -1, {"statusMessage": "Cannot test for block outside of the world"}
            if self.blocks.get(tuple(map(int, w[1:4])), "air") != w[4]:
                return -2147352576, {"statusMessage": "The block at 1,2,3 is Block of Gold (expected: Air)."}
        # Healing goes on for a while, and undoes whatever happens meanwhile.
        if w[0] == "effect" and w[2] == "instant_health":
            self.health, self.healed_at = 20, time.monotonic() + 1
        if w[0] == "damage" and time.monotonic() > self.healed_at:
            self.health -= int(w[2])
        if w[0] == "summon":
            self.creatures.append((w[1], tuple(map(int, w[2:5])), set()))
        if w[0] in ("tag", "kill"):
            found = self.selected(w[1])
            if not found:
                return -2147352576, {"statusMessage": "No targets matched selector"}
            if w[0] == "kill":
                self.creatures = [c for c in self.creatures if not any(c is f for f in found)]
            for _, _, tags in found if w[0] == "tag" else ():
                (tags.add if w[2] == "add" else tags.discard)(w[3])
        if w[0] == "getlocalplayername":
            return 0, {"localplayername": "Steve the 2nd"}
        if w[0] == "querytarget":
            return 0, {"details": json.dumps([{"position": {"x": 1.5, "y": 65.62, "z": -3.5}, "yRot": -90.0}])}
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


def test_food_can_only_be_filled(bridge, capsys):
    mc = connect(bridge)
    mc.player.setFoodLevel(20)
    mc.getHeight(0, 0)
    assert "effect @s saturation 1 20 true" in bridge.commands
    assert "Fail" not in capsys.readouterr().err
    mc.player.setFoodLevel(3)
    mc.getHeight(0, 0)
    assert "can only fill food" in capsys.readouterr().err
    assert len([c for c in bridge.commands if c.startswith("effect")]) == 1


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
    bridge.creatures = [("wolf", (1, 70, -3), {"pet"}), ("player", (1, 70, -3), {"me"})]
    mc.spawnEntity(1, 70, -3, "WOLF")
    mc.spawnEntity(1, 70, -3, "WOLF")
    mine = "pyncraft_by_Steve_the_2nd"
    assert [t for _, _, t in bridge.creatures] == [{"pet"}, {"me"}, {mine}, {mine}]
    mc.removeSpawned()
    assert [t for _, _, t in bridge.creatures] == [{"pet"}, {"me"}]
    mc.removeSpawned()                      # nothing left is not a failure


def test_removing_a_kind_nearby(bridge):
    mc = connect(bridge)
    bridge.creatures = [("cow", (0, 70, 0), set()), ("cow", (30, 70, 0), set()), ("pig", (0, 70, 0), set()),
                        ("villager_v2", (0, 70, 0), set()), ("item", (0, 70, 0), set())]
    mc.removeEntities(0.5, 70, 0.5, 20, entity.COW)
    mc.removeEntities(0, 70, 0, 20, "villager")
    mc.removeEntities(0, 70, 0, 20, "ITEM")         # /summon cannot make one
    mc.removeEntities(0, 70, 0, 20, "CREEPER")
    assert [(k, x) for k, (x, _, _), _ in bridge.creatures] == [("cow", 30), ("pig", 0)]
    with pytest.raises(ValueError):
        mc.removeEntities(0, 70, 0, 20, "player")
    for kind, why in [("PLAYER", "players cannot be removed"), ("a pig", "no creature called"), (999, "no creature number")]:
        with pytest.raises(RequestError, match=why):
            mc.conn.sendReceive(b"world.removeEntities", 0, 70, 0, 20, kind)
    assert not any("type=player" in c for c in bridge.commands)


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
    mc.setBlock(1, 73, 1, "RED_BED")
    assert mc.getHeight(0, 0) == 63
    assert "setblock 1 70 1 normal_stone_slab" in bridge.commands
    assert "fill 1 71 1 2 71 2 gold_block" in bridge.commands
    said = capsys.readouterr().err
    assert "not by number: 35" in said and "RED_BED cannot be placed" in said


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
    with pytest.raises(RequestError, match="not supported in Bedrock"):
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
