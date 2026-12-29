"""Program a Bedrock world with no server and no plugin. PROTOTYPE.

    python -m pyncraft.bedrock

Then, in a Bedrock world with cheats on, type  /connect localhost:14712

Bedrock can take commands from another program: /connect makes the GAME call out
to it over a websocket. This is that program. To everything else it looks like a
FruitJuice server, so pyncraft (port 4711) and the Scratch page (port 14711)
talk to it as they are:

    Bedrock  --/connect, 14712-->  this  <--4711---  pyncraft
                                         <--14711--  Scratch

A FruitJuice command comes in, one or more Bedrock commands go out, and the
answer is translated back. What Bedrock has no command for is refused in words.

Only the port for the game is open to the network, because the game may be on a
tablet. The other two answer this computer only: whoever can reach them can run
commands in the world.
"""
import argparse
import asyncio
import base64
import hashlib
import json
import math
import re
import struct
import uuid

from .bedrock_names import BLOCKS, ITEMS, SUMMONED

GAME_PORT, SCRATCH_PORT, PYTHON_PORT = 14712, 14711, 4711

# "localhost" is either of these, and which one is tried first is up to Windows.
THIS_COMPUTER = ("127.0.0.1", "::1")

# Bedrock refuses more than 100 commands waiting at once.
MAX_WAITING = 60
# The most blocks one Bedrock /fill may write, and FruitJuice's own limit.
MAX_FILL = 32768
MAX_BLOCKS = 1_000_000
# Reading is one question per block, a few hundred a second.
MAX_READ = 10_000
TIMEOUT = 10
# Ten hearts, or ten drumsticks.
FULL = 20
# Healing starts a moment after /effect, and may go on for a second. Damage done
# before it ends is healed again.
HEALING = 1.2
# /querytarget gives the height of a player's eyes, not of their feet.
EYE_HEIGHT = 1.62
# Commands are in the grammar of a version of Minecraft, and sent with it. The
# oldest always works, but it does not know how to write block states, and drops
# them without a word. So use the version that the game says it is. Never make
# one up: that hung Minecraft 1.26.71.
OLDEST = 1
A_TICK = 0.05
MAX_EXPLOSION = 20
DIMENSIONS = ["overworld", "nether", "the_end"]
# FruitJuice searches for creatures in at most 128 by 128 blocks.
MAX_SEARCH = 128

# What Bedrock has no command for, and why, since that is the first question.
IMPOSSIBLE = {
    "world.setSign": "it has no command that writes on a sign",
    "world.setWallSign": "it has no command that writes on a sign",
    "world.getSign": "it has no command that reads a sign",
    "world.setBook": "it has no command that writes a book",
    "world.getContainer": "it has no command that looks inside a chest",
    "world.setPicture": "it has no command that draws a map",
    "player.getHealth": "it does not tell anybody a player's health",
    "player.getFoodLevel": "it does not tell anybody how hungry a player is",
    "events.block.hits": "it says that a player hit something, but not where",
    "events.arrow.hits": "it does not say where arrows land",
}

# The names that differ, for blocks a name alone can place. They were worked out
# from Geyser's table for Java 26.3 and Bedrock 1.26.70. Bedrock says so when it
# does not know a name, and that reaches the script.
JAVA_TO_BEDROCK = {
    "BRICKS": "brick_block", "SNOW": "snow_layer", "SNOW_BLOCK": "snow",
    "COBWEB": "web", "TERRACOTTA": "hardened_clay", "MELON": "melon_block",
    "LILY_PAD": "waterlily", "SPAWNER": "mob_spawner", "NOTE_BLOCK": "noteblock",
    "POWERED_RAIL": "golden_rail", "NETHER_BRICKS": "nether_brick",
    "END_STONE_BRICKS": "end_bricks", "MAGMA_BLOCK": "magma",
    "SLIME_BLOCK": "slime", "SUGAR_CANE": "reeds", "JACK_O_LANTERN": "lit_pumpkin",
    "DIRT_PATH": "grass_path", "CAVE_AIR": "air", "VOID_AIR": "air",
    "OAK_DOOR": "wooden_door", "REPEATER": "unpowered_repeater",
    "COMPARATOR": "unpowered_comparator",
    "ACACIA_SIGN": "acacia_standing_sign", "ACACIA_WALL_HANGING_SIGN": "acacia_hanging_sign",
    "ATTACHED_MELON_STEM": "melon_stem", "ATTACHED_PUMPKIN_STEM": "pumpkin_stem",
    "BAMBOO_SIGN": "bamboo_standing_sign", "BAMBOO_WALL_HANGING_SIGN": "bamboo_hanging_sign",
    "BEETROOTS": "beetroot", "BIG_DRIPLEAF_STEM": "big_dripleaf", "BIRCH_SIGN": "birch_standing_sign",
    "BIRCH_WALL_HANGING_SIGN": "birch_hanging_sign", "CAVE_VINES_PLANT": "cave_vines", "CHAIN": "iron_chain",
    "CHERRY_SIGN": "cherry_standing_sign", "CHERRY_WALL_HANGING_SIGN": "cherry_hanging_sign",
    "COBBLESTONE_STAIRS": "stone_stairs", "COPPER_WALL_TORCH": "copper_torch",
    "CREEPER_WALL_HEAD": "creeper_head", "CRIMSON_SIGN": "crimson_standing_sign",
    "CRIMSON_WALL_HANGING_SIGN": "crimson_hanging_sign", "DARK_OAK_SIGN": "darkoak_standing_sign",
    "DARK_OAK_WALL_HANGING_SIGN": "dark_oak_hanging_sign", "DARK_OAK_WALL_SIGN": "darkoak_wall_sign",
    "DEAD_BUSH": "deadbush", "DRAGON_WALL_HEAD": "dragon_head", "END_STONE_BRICK_STAIRS": "end_brick_stairs",
    "FLOWERING_AZALEA_LEAVES": "azalea_leaves_flowered", "FROGSPAWN": "frog_spawn", "GRASS": "short_grass",
    "JUNGLE_SIGN": "jungle_standing_sign", "JUNGLE_WALL_HANGING_SIGN": "jungle_hanging_sign",
    "KELP_PLANT": "kelp", "LIGHT": "light_block_15",
    "LIGHT_GRAY_GLAZED_TERRACOTTA": "silver_glazed_terracotta", "MANGROVE_SIGN": "mangrove_standing_sign",
    "MANGROVE_WALL_HANGING_SIGN": "mangrove_hanging_sign", "NETHER_PORTAL": "portal",
    "NETHER_QUARTZ_ORE": "quartz_ore", "OAK_BUTTON": "wooden_button", "OAK_FENCE_GATE": "fence_gate",
    "OAK_PRESSURE_PLATE": "wooden_pressure_plate", "OAK_SIGN": "standing_sign", "OAK_TRAPDOOR": "trapdoor",
    "OAK_WALL_HANGING_SIGN": "oak_hanging_sign", "OAK_WALL_SIGN": "wall_sign",
    "PALE_OAK_SIGN": "pale_oak_standing_sign", "PALE_OAK_WALL_HANGING_SIGN": "pale_oak_hanging_sign",
    "PIGLIN_WALL_HEAD": "piglin_head", "PLAYER_WALL_HEAD": "player_head",
    "POPLAR_SIGN": "poplar_standing_sign", "POPLAR_WALL_HANGING_SIGN": "poplar_hanging_sign",
    "PRISMARINE_BRICK_STAIRS": "prismarine_bricks_stairs", "REDSTONE_WALL_TORCH": "redstone_torch",
    "RED_NETHER_BRICKS": "red_nether_brick", "ROOTED_DIRT": "dirt_with_roots",
    "SHULKER_BOX": "undyed_shulker_box", "SKELETON_WALL_SKULL": "skeleton_skull",
    "SMALL_DRIPLEAF": "small_dripleaf_block", "SOUL_WALL_TORCH": "soul_torch",
    "SPRUCE_SIGN": "spruce_standing_sign", "SPRUCE_WALL_HANGING_SIGN": "spruce_hanging_sign",
    "STONECUTTER": "stonecutter_block", "STONE_SLAB": "normal_stone_slab",
    "STONE_STAIRS": "normal_stone_stairs", "TALL_SEAGRASS": "seagrass", "TRIPWIRE": "trip_wire",
    "TWISTING_VINES_PLANT": "twisting_vines", "WALL_TORCH": "torch", "WARPED_SIGN": "warped_standing_sign",
    "WARPED_WALL_HANGING_SIGN": "warped_hanging_sign", "WAXED_COPPER_BLOCK": "waxed_copper",
    "WEEPING_VINES_PLANT": "weeping_vines", "WITHER_SKELETON_WALL_SKULL": "wither_skeleton_skull",
    "ZOMBIE_WALL_HEAD": "zombie_head",
}
# All one block in Bedrock, whose color a command cannot choose.
JAVA_TO_BEDROCK.update({color + kind: "" for kind in ("_BED", "_BANNER", "_WALL_BANNER") for color in (
    "WHITE", "ORANGE", "MAGENTA", "LIGHT_BLUE", "YELLOW", "LIME", "PINK", "GRAY",
    "LIGHT_GRAY", "CYAN", "PURPLE", "BLUE", "BROWN", "GREEN", "RED", "BLACK")})

# It makes the whole bed, and always a red one.
JAVA_TO_BEDROCK["RED_BED"] = "bed"

# Bedrock has no block for these, or will not put one down alone. All of the rest
# in Java's list were tried in Minecraft 1.26.71.
JAVA_TO_BEDROCK.update(dict.fromkeys((
    "BUBBLE_COLUMN", "END_GATEWAY", "MOVING_PISTON", "PISTON_HEAD", "POWDER_SNOW_CAULDRON", "SOUL_FIRE",
    "TEST_BLOCK", "TEST_INSTANCE_BLOCK", "WATER_CAULDRON", *("POTTED_" + plant for plant in (
        "ACACIA_SAPLING", "ALLIUM", "AZALEA_BUSH", "AZURE_BLUET", "BAMBOO", "BIRCH_SAPLING", "BLUE_ORCHID",
        "BROWN_MUSHROOM", "CACTUS", "CHERRY_SAPLING", "CLOSED_EYEBLOSSOM", "CORNFLOWER", "CRIMSON_FUNGUS",
        "CRIMSON_ROOTS", "DANDELION", "DARK_OAK_SAPLING", "DEAD_BUSH", "FERN", "FLOWERING_AZALEA_BUSH",
        "GOLDEN_DANDELION", "JUNGLE_SAPLING", "LILY_OF_THE_VALLEY", "MANGROVE_PROPAGULE", "OAK_SAPLING",
        "OPEN_EYEBLOSSOM", "ORANGE_TULIP", "OXEYE_DAISY", "PALE_OAK_SAPLING", "PINK_TULIP", "POPLAR_SAPLING",
        "POPPY", "RED_MUSHROOM", "RED_TULIP", "SPRUCE_SAPLING", "TORCHFLOWER", "WARPED_FUNGUS", "WARPED_ROOTS",
        "WHITE_TULIP", "WITHER_ROSE"))), ""))

# Bedrock tells us what a block is by the name on its tooltip, in the game's
# language. In English most are the Java names with spaces; "Block of Gold" and
# these are not.
SHOWN_AS = {
    "MONSTER_SPAWNER": "SPAWNER", "REDSTONE_DUST": "REDSTONE_WIRE", "HAY_BALE": "HAY_BLOCK", "VINES": "VINE",
    "LAPIS_LAZULI_BLOCK": "LAPIS_BLOCK", "LAPIS_LAZULI_ORE": "LAPIS_ORE", "CHAIN": "IRON_CHAIN", "CROPS": "WHEAT",
    "DEEPSLATE_LAPIS_LAZULI_ORE": "DEEPSLATE_LAPIS_ORE", "WAXED_BLOCK_OF_COPPER": "WAXED_COPPER_BLOCK",
    "SMOOTH_QUARTZ_BLOCK": "SMOOTH_QUARTZ", "SMOOTH_STONE_BRICKS": "STONE_BRICKS", "PORTAL": "NETHER_PORTAL",
    "CAKE_WITH_CANDLE": "CANDLE_CAKE", "BEETROOT": "BEETROOTS",
    "INFESTED_CHISELED_STONE_BRICK": "INFESTED_CHISELED_STONE_BRICKS",
    "INFESTED_CRACKED_STONE_BRICK": "INFESTED_CRACKED_STONE_BRICKS",
    "INFESTED_MOSSY_STONE_BRICK": "INFESTED_MOSSY_STONE_BRICKS",
    "LIT_FURNACE": "FURNACE", "LIT_BLAST_FURNACE": "BLAST_FURNACE", "LIT_SMOKER": "SMOKER",
    "LIT_REDSTONE_LAMP": "REDSTONE_LAMP", "LIT_REDSTONE_ORE": "REDSTONE_ORE",
    "LIT_DEEPSLATE_REDSTONE_ORE": "DEEPSLATE_REDSTONE_ORE", "DAYLIGHT_DETECTOR_INVERTED": "DAYLIGHT_DETECTOR",
    "POWERED_REPEATER": "REPEATER", "UNPOWERED_REPEATER": "REPEATER", "POWERED_COMPARATOR": "COMPARATOR",
    "UNPOWERED_COMPARATOR": "COMPARATOR", "WOODEN_DOOR": "OAK_DOOR", "SIGN": "OAK_SIGN", "WALL_SIGN": "OAK_WALL_SIGN",
    "JIGSAW_BLOCK": "JIGSAW",
}


class Refused(Exception):
    """Reported to the script as a Fail line."""


def log(text):
    print(text, flush=True)


# ── websockets, the little of them that is needed ────────────────────────────

class WebSocket:
    """The server's end of one websocket. Standard library only, so that a
    beginner has nothing more to install."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    @classmethod
    async def accept(cls, reader, writer):
        """Answer the handshake, or return None for something that is not one."""
        try:
            # Scratch tries an encrypted connection first, which begins with this
            # byte. Turn it away at once, or it waits before trying a plain one.
            head = await asyncio.wait_for(reader.readexactly(1), TIMEOUT)
            if head == b"\x16":
                return None
            head += await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), TIMEOUT)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                asyncio.TimeoutError, ConnectionError):
            return None
        headers = {}
        for line in head.decode("latin-1").split("\r\n")[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        key = headers.get("sec-websocket-key")
        if key is None:
            return None
        digest = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        reply = ["HTTP/1.1 101 Switching Protocols", "Upgrade: websocket", "Connection: Upgrade",
                 "Sec-WebSocket-Accept: " + base64.b64encode(digest).decode()]
        writer.write(("\r\n".join(reply) + "\r\n\r\n").encode())
        await writer.drain()
        return cls(reader, writer)

    async def receive(self):
        """The next whole message as text, or None once it is closed."""
        message = b""
        while True:
            try:
                first, second = await self.reader.readexactly(2)
                size = second & 0x7F
                if size == 126:
                    size, = struct.unpack(">H", await self.reader.readexactly(2))
                elif size == 127:
                    size, = struct.unpack(">Q", await self.reader.readexactly(8))
                if size > 16_000_000:
                    return None
                mask = await self.reader.readexactly(4) if second & 0x80 else None
                data = await self.reader.readexactly(size)
            except (asyncio.IncompleteReadError, ConnectionError):
                return None
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            kind = first & 0x0F
            if kind == 8:
                self._frame(8, data[:2])
                return None
            if kind == 9:
                self._frame(10, data)
            elif kind in (0, 1, 2):
                message += data
                if first & 0x80:
                    return message.decode("utf-8", "replace")

    def _frame(self, kind, data):
        n = len(data)
        head = bytes([0x80 | kind])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += b"\x7e" + struct.pack(">H", n)
        else:
            head += b"\x7f" + struct.pack(">Q", n)
        self.writer.write(head + data)

    def close(self):
        """Say goodbye first, as anybody should."""
        self._frame(8, struct.pack(">H", 1000))
        self.writer.close()

    async def send(self, text):
        self._frame(1, text.encode("utf-8"))
        await self.writer.drain()


# ── the game ─────────────────────────────────────────────────────────────────

class Game:
    """Whichever Bedrock game is connected, if one is."""

    def __init__(self, logfile=None):
        self.ws = None
        self.waiting = {}
        self.room = asyncio.Semaphore(MAX_WAITING)
        self.sessions = set()
        self.ways = {}          # block => which of its facings() worked
        self.healths = {}       # player => the last call that set their health
        self.forget()
        self.chests = asyncio.Lock()        # two may not look for a free slot at once
        self.logfile = logfile

    def note(self, way, text):
        if self.logfile:
            self.logfile.write(way + " " + text + "\n")
            self.logfile.flush()

    async def _send(self, purpose, body, request):
        text = json.dumps({"header": {"version": 1, "requestId": request,
                                      "messagePurpose": purpose, "messageType": "commandRequest"},
                           "body": body})
        self.note(">", text)
        await self.ws.send(text)

    async def command(self, line):
        """Run one command => the body of the reply. Raises Refused."""
        if self.ws is not None and not self.known.is_set():
            await self.known.wait()         # everybody waits, or they get out of order
        return await self._command(line)

    async def _learn(self):
        """Any answer says the version."""
        known = self.known
        try:
            await self._command("list")
        except Refused:
            pass
        finally:
            self.version = self.version or OLDEST
            known.set()

    async def _command(self, line):
        async with self.room:
            if self.ws is None:
                raise Refused("no game is connected. In Minecraft, type /connect localhost:%d" % GAME_PORT)
            request = str(uuid.uuid4())
            reply = self.waiting[request] = asyncio.get_running_loop().create_future()
            try:
                await self._send("commandRequest", {"version": self.version or OLDEST, "commandLine": line,
                                                    "origin": {"type": "player"}}, request)
                body = await asyncio.wait_for(reply, TIMEOUT)
            except asyncio.TimeoutError:
                raise Refused("Minecraft did not answer /" + line) from None
            except ConnectionError:
                raise Refused("the game has disconnected") from None
            finally:
                self.waiting.pop(request, None)
        if body.get("statusCode", 0) != 0:
            raise Refused(str(body.get("statusMessage") or "Minecraft refused /" + line))
        return body

    async def serve(self, reader, writer):
        ws = await WebSocket.accept(reader, writer)
        if ws is None:
            writer.close()
            return
        if self.ws is not None:
            # One at a time, and the newest: Minecraft can drop a connection
            # without a word, and whoever typed /connect meant it.
            log("Minecraft has connected again; the last connection is closed.")
            self._drop()
        self.ws = ws
        log("Minecraft is connected. Say  test  in the game's chat to try it.")
        try:
            await self._send("subscribe", {"eventName": "PlayerMessage"}, str(uuid.uuid4()))
            self.learning = asyncio.ensure_future(self._learn())
            while (text := await ws.receive()) is not None:
                self.note("<", text)
                try:
                    self._received(json.loads(text))
                except (ValueError, AttributeError) as e:
                    log("Could not read a message from the game: %s" % e)
        except ConnectionError:
            pass
        finally:
            if self.ws is ws:
                self._drop()
                log("Minecraft has disconnected.")

    def forget(self):
        """What is only true of the world that was connected."""
        self.tag = None         # what marks the creatures spawned from here
        self.version = None     # what the game calls itself
        self.known = asyncio.Event()
        self.creatures = {}     # number => [Bedrock's own number, kind, tag or None]
        self.numbers = {}       # and Bedrock's own number => number
        self.flights = {}       # who => their speed, while they are in the air
        self.having = {}        # block => which of its readable() states it has

    def number(self, own, kind):
        """The number a script knows a creature by. Players have the low ones."""
        if own not in self.numbers:
            self.numbers[own] = 1001 + len(self.numbers)
            self.creatures[self.numbers[own]] = [own, kind, None]
        return self.numbers[own]

    async def hang_up(self):
        """Have the game do it. When the bridge does, Minecraft 1.26.71 may
        cut off the next /connect as soon as it is there."""
        ws = self.ws
        if ws is None:
            return
        await self._send("commandRequest", {"version": OLDEST, "commandLine": "closewebsocket",
                                            "origin": {"type": "player"}}, str(uuid.uuid4()))
        for _ in range(20):
            if self.ws is not ws:
                return
            await asyncio.sleep(0.1)
        self._drop()

    def _drop(self):
        """Hang up on the game, and tell whoever is waiting for it."""
        self.ws.close()
        self.ws = None
        self.known.set()        # and whoever waits for that is told that it has gone
        self.forget()
        for reply in self.waiting.values():
            if not reply.done():
                reply.set_exception(ConnectionResetError())

    def _received(self, message):
        header, body = message.get("header", {}), message.get("body", {})
        if self.version is None and isinstance(header.get("version"), int) and header["version"] > OLDEST and self.ws is not None:
            self.version = header["version"]
        reply = self.waiting.get(header.get("requestId"))
        if reply is not None:
            if not reply.done():
                reply.set_result(body)
            return
        # The name and the fields have both moved between versions.
        if (header.get("eventName") or body.get("eventName")) != "PlayerMessage":
            return
        old = body.get("properties", {})
        said = body.get("message", old.get("Message"))
        who = body.get("sender", old.get("Sender"))
        kind = body.get("type", old.get("MessageType", "chat"))
        if said is None or kind != "chat":
            return                          # our own /tellraw may come back as one
        if said.strip().lower() == "test":
            self.testing = asyncio.ensure_future(self_test(self))
        for session in self.sessions:
            session.chats.append((who, said))

    async def details(self, target):
        """Where these are, and which way they face"""
        details = (await self.command("querytarget " + target)).get("details") or []
        return json.loads(details) if isinstance(details, str) else details

    async def found(self, target):
        """The same, when there may be none"""
        try:
            return await self.details(target)
        except Refused as e:
            if re.search("No targets|Syntax", str(e)):      # or no such kind, in this version
                return []
            raise

    async def where(self, who="@s"):
        """(x, y of the feet, z, yaw)"""
        details = await self.details(who)
        if not details:
            raise Refused("Minecraft did not say where the player is")
        place = details[0]["position"]
        eyes = 0 if who.startswith("@e") else EYE_HEIGHT
        return place["x"], place["y"] - eyes, place["z"], details[0].get("yRot", 0.0) % 360

    async def pitch(self, who):
        """It is not in /querytarget. But selectors can ask for a range of it,
        so ask about all of them, and then about tenths of the one that fits."""
        low, step = -90.0, 10.0
        for _ in range(3):
            tries = [low + step * i for i in range(18 if step == 10 else 10)]
            found = await asyncio.gather(*[self.command("testfor " + selected(who, "rxm=%.2f,rx=%.2f" % (t, t + step)))
                                           for t in tries], return_exceptions=True)
            hit = [t for t, f in zip(tries, found) if not isinstance(f, Exception)]
            if not hit:
                raise Refused("Minecraft did not say where they are looking")
            low, step = hit[0], step / 10
        return round(low + step * 5, 2)

    async def turn(self, who, yaw, pitch):
        await self.move(who, "~ ~ ~ %s %s" % (yaw, pitch))

    async def move(self, who, where):
        """Teleport from where they are. In a plain /tp, ~ is whoever typed /connect."""
        if who == "@s":
            await self.command("tp @s " + where)
        else:
            await self.command("execute as %s at @s run tp @s %s" % (selected(who), where))

    def push(self, who, x, y, z):
        """Bedrock cannot throw anybody, so carry them along the way they would
        have gone. Another push in the air adds to the first."""
        if who in self.flights:
            speed = self.flights[who]
            speed[:] = [a + b for a, b in zip(speed, (x, y, z))]
        else:
            self.flights[who] = [x, y, z]
            self.flying = asyncio.ensure_future(self._fly(who, self.flights[who]))

    async def _fly(self, who, speed):
        async def step(x, y, z):
            try:
                await self.move(who, "~%.3f ~%.3f ~%.3f true" % (x, y, z))
                return True
            except Refused:
                return False
        clock = asyncio.get_running_loop()
        due = clock.time()
        try:
            for _ in range(400):
                x, y, z = speed
                if not await step(x, y, z):
                    # Up along a wall, or on along a ceiling, or landed.
                    if (x or z) and await step(0, y, 0):
                        speed[0] = speed[2] = 0
                    elif y > 0 and await step(x, 0, z):
                        speed[1] = 0
                    else:
                        return
                speed[:] = speed[0] * .91, (speed[1] - .08) * .98, speed[2] * .91
                due += A_TICK
                await asyncio.sleep(max(0, due - clock.time()))
        finally:
            if self.flights.get(who) is speed:
                del self.flights[who]


# ── FruitJuice's commands, in Bedrock's ──────────────────────────────────────

def block_name(name):
    """STONE => stone, BRICKS => brick_block"""
    name = name.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]+", name):
        raise Refused("there is no block called " + name)
    if name.isdigit():
        raise Refused("blocks go by name, like STONE, and not by number: " + name)
    found = JAVA_TO_BEDROCK.get(name, name.lower())
    if not found:
        raise Refused(name + " cannot be placed in Bedrock by a program")
    return found


def new_tag():
    return "pyncraft_" + uuid.uuid4().hex[:12]


DIRECTIONS = ("NORTH", "SOUTH", "EAST", "WEST", "UP", "DOWN")


def _ways(text, *names):
    """The text for each direction, with what Bedrock calls it put in."""
    return {d: text % n for d, n in zip(DIRECTIONS, names)}


# The ways Bedrock might write a facing, likeliest first, for the first pattern
# found in the block's name. It has a different one for each family of blocks,
# and has moved blocks from one to another between versions. The wrong one is
# refused, so they can be tried in turn.
FACINGS = [
    ("stairs$", [_ways('"weirdo_direction"=%d', 3, 2, 0, 1)]),
    ("trapdoor$", [_ways('"direction"=%d', 3, 2, 0, 1)]),
    # Bedrock's own way round for these.
    ("(^|_)door$", [_ways('"minecraft:cardinal_direction"="%s"', "east", "west", "south", "north")]),
    ("^small_dripleaf_block$", [_ways('"minecraft:cardinal_direction"="%s"', "west", "east", "north", "south")]),
    ("(^|_)piston$|^end_rod$", [_ways('"facing_direction"=%d', 3, 2, 4, 5, 1, 0)]),
    ("^bell$|^decorated_pot$", [_ways('"direction"=%d', 0, 2, 1, 3)]),
    ("^bed$", [_ways('"direction"=%d', 2, 0, 3, 1)]),
    # The side it hangs on.
    ("(^|_)torch$", [_ways('"torch_facing_direction"="%s"', "south", "north", "west", "east")]),
    ("^lever$", [_ways('"lever_direction"="%s"', "north", "south", "east", "west")]),
    ("coral_wall_fan$", [_ways('"coral_direction"=%d', 2, 3, 1, 0)]),
    ("^amethyst_cluster$|_amethyst_bud$", [_ways('"minecraft:block_face"="%s"', "north", "south", "east", "west", "up", "down")]),
    # These take up and down without a word, and then face any way they like.
    ("^(blast_)?furnace$|^smoker$|^stonecutter_block$|^ladder$|^(ender_|trapped_)?chest$",
     [_ways('"minecraft:cardinal_direction"="%s"', "north", "south", "east", "west"),
      _ways('"facing_direction"=%d', 2, 3, 5, 4)]),
    # Not in the block's states.
    ("shulker_box$", []),
    ("", [_ways('"minecraft:cardinal_direction"="%s"', "north", "south", "east", "west"),
          _ways('"facing_direction"=%d', 2, 3, 5, 4, 1, 0),
          _ways('"minecraft:facing_direction"="%s"', "north", "south", "east", "west", "up", "down"),
          _ways('"direction"=%d', 2, 0, 3, 1),
          _ways('"pillar_axis"="%s"', "z", "z", "x", "x", "y", "y")]),
]


# Creatures by the old numbers, which Scratch's list and pyncraft.entity still
# send, and by Java's names where Bedrock has another. "" is for what Bedrock
# does not have, or does not let /summon make, by the list in Geyser for 1.26.70.
# Its villager_v2 is what the game makes itself; /summon takes only villager.
NUMBERED = {
    1: "ITEM", 2: "EXPERIENCE_ORB", 3: "AREA_EFFECT_CLOUD", 4: "ELDER_GUARDIAN", 5: "WITHER_SKELETON", 6: "STRAY",
    7: "EGG", 8: "LEASH_KNOT", 9: "PAINTING", 10: "ARROW", 11: "SNOWBALL", 12: "FIREBALL", 13: "SMALL_FIREBALL",
    14: "ENDER_PEARL", 15: "EYE_OF_ENDER", 16: "SPLASH_POTION", 17: "EXPERIENCE_BOTTLE", 18: "ITEM_FRAME",
    19: "WITHER_SKULL", 20: "TNT", 21: "FALLING_BLOCK", 22: "FIREWORK_ROCKET", 23: "HUSK", 24: "SPECTRAL_ARROW",
    25: "SHULKER_BULLET", 26: "DRAGON_FIREBALL", 27: "ZOMBIE_VILLAGER", 28: "SKELETON_HORSE", 29: "ZOMBIE_HORSE",
    30: "ARMOR_STAND", 31: "DONKEY", 32: "MULE", 33: "EVOKER_FANGS", 34: "EVOKER", 35: "VEX", 36: "VINDICATOR",
    37: "ILLUSIONER", 40: "COMMAND_BLOCK_MINECART", 41: "BOAT", 42: "MINECART", 43: "CHEST_MINECART",
    44: "FURNACE_MINECART", 45: "TNT_MINECART", 46: "HOPPER_MINECART", 47: "SPAWNER_MINECART", 50: "CREEPER",
    51: "SKELETON", 52: "SPIDER", 53: "GIANT", 54: "ZOMBIE", 55: "SLIME", 56: "GHAST", 57: "ZOMBIFIED_PIGLIN",
    58: "ENDERMAN", 59: "CAVE_SPIDER", 60: "SILVERFISH", 61: "BLAZE", 62: "MAGMA_CUBE", 63: "ENDER_DRAGON",
    64: "WITHER", 65: "BAT", 66: "WITCH", 67: "ENDERMITE", 68: "GUARDIAN", 69: "SHULKER", 90: "PIG", 91: "SHEEP",
    92: "COW", 93: "CHICKEN", 94: "SQUID", 95: "WOLF", 96: "MOOSHROOM", 97: "SNOW_GOLEM", 98: "OCELOT",
    99: "IRON_GOLEM", 100: "HORSE", 101: "RABBIT", 102: "POLAR_BEAR", 103: "LLAMA", 104: "LLAMA_SPIT",
    105: "PARROT", 120: "VILLAGER", 200: "END_CRYSTAL",
}
CREATURES = {
    "EXPERIENCE_ORB": "xp_orb", "EXPERIENCE_BOTTLE": "xp_bottle", "THROWN_EXP_BOTTLE": "xp_bottle",
    "LEASH_HITCH": "leash_knot",
    "PRIMED_TNT": "tnt", "FIREWORK_ROCKET": "fireworks_rocket", "FIREWORK": "fireworks_rocket",
    "EVOKER_FANGS": "evocation_fang",
    "EVOKER": "evocation_illager", "MINECART_COMMAND": "command_block_minecart", "MINECART_CHEST": "chest_minecart",
    "MINECART_TNT": "tnt_minecart", "MINECART_HOPPER": "hopper_minecart",
    "PIG_ZOMBIE": "zombie_pigman", "ZOMBIFIED_PIGLIN": "zombie_pigman", "MUSHROOM_COW": "mooshroom",
    "SNOWMAN": "snow_golem", "END_CRYSTAL": "ender_crystal", "TROPICAL_FISH": "tropicalfish",
    "GIANT": "", "ILLUSIONER": "", "SPECTRAL_ARROW": "", "ITEM_FRAME": "", "SPAWNER_MINECART": "",
    "MINECART_MOB_SPAWNER": "", "FURNACE_MINECART": "", "MINECART_FURNACE": "", "ITEM": "", "AREA_EFFECT_CLOUD": "",
    "PAINTING": "", "FIREBALL": "", "SMALL_FIREBALL": "", "DRAGON_FIREBALL": "", "ENDER_PEARL": "", "EYE_OF_ENDER": "",
    "ENDER_SIGNAL": "", "WITHER_SKULL": "", "FALLING_BLOCK": "", "SHULKER_BULLET": "", "LLAMA_SPIT": "",
}


def creature(kind):
    """63, ENDER_DRAGON or ender_dragon => ender_dragon"""
    name = kind.strip().upper()
    if name.isdigit():
        if int(name) not in NUMBERED:
            raise Refused("there is no creature number " + name)
        name = NUMBERED[int(name)]
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
        raise Refused("there is no creature called " + kind.strip())
    found = CREATURES.get(name, name.lower())
    if not found:
        raise Refused("Bedrock cannot spawn " + name)
    return found


def java_creature(kind):
    """evocation_illager => EVOKER"""
    kind = kind[:-3] if kind.endswith("_v2") else kind
    return next((java for java, bedrock in CREATURES.items() if bedrock == kind and java in NUMBERED.values()), kind.upper())


def item_name(item):
    """RED_BED => (bed, 14)"""
    name = item.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]+", name):
        raise Refused("there is no item called " + item.strip())
    name, _, data = ITEMS.get(name, name.lower()).partition(" ")
    return name, int(data or 0)


# Where a creature holds or wears something, in Bedrock's words.
WORN = {"HAND": "slot.weapon.mainhand", "OFF_HAND": "slot.weapon.offhand", "HEAD": "slot.armor.head",
        "CHEST": "slot.armor.chest", "LEGS": "slot.armor.legs", "FEET": "slot.armor.feet"}


def removable(kind):
    """What to look for to remove these: also what /summon cannot make, but
    never players. The villagers that the game makes are its villager_v2."""
    try:
        name = creature(kind)
    except Refused:
        name = kind.strip().lower()
        name = NUMBERED.get(int(name), "").lower() if name.isdigit() else name
        if name.upper() not in CREATURES:
            raise
    if name == "player":
        raise Refused("players cannot be removed")
    return [name, name + "_v2"] if name in ("villager", "zombie_villager") else [name]


def tables():
    """What the Android app's bridge has to know about Bedrock. It gets these
    from here, so that they are written down once."""
    return {"names": JAVA_TO_BEDROCK, "shown": SHOWN_AS, "facings": FACINGS,
            "numbered": {str(n): name for n, name in NUMBERED.items()}, "creatures": CREATURES,
            "blocks": BLOCKS, "items": ITEMS, "summoned": SUMMONED, "states": STATES, "impossible": IMPOSSIBLE}


def facings(name, facing):
    facing = facing.strip().upper()
    if facing.isdigit():
        return [""]             # block.STONE sends an old data value, which FruitJuice ignores as well
    if facing not in DIRECTIONS:
        raise Refused("a block can face NORTH, SOUTH, EAST, WEST, UP or DOWN, not " + facing)
    ways = next(ways for pattern, ways in FACINGS if re.search(pattern, name))
    found = [w[facing] for w in ways if facing in w]
    if not found:
        raise Refused("%s cannot face %s" % (name, facing))
    return found


def bedrock_block(block, facing=None):
    """OAK_STAIRS[half=top], NORTH => (oak_stairs, the states to try in turn)"""
    m = re.fullmatch(r"\s*(\w+)\s*(?:\[(.*)\])?\s*", block)
    if m is None:
        raise Refused("there is no block called " + block.strip())
    name, fixed = block_name(m.group(1)), []
    for state in filter(None, (m.group(2) or "").split(";")):
        key, _, value = (w.strip().lower() for w in state.partition("="))
        if key == "facing":
            facing = value
        elif key == "axis" and value in ("x", "y", "z"):
            fixed.append('"pillar_axis"="%s"' % value)
        elif key == "half" and value in ("top", "bottom") and not name.endswith("_slab"):
            fixed.append('"upside_down_bit"=%s' % ("true" if value == "top" else "false"))
        elif key == "type" and value in ("top", "bottom") and name.endswith("_slab"):
            fixed.append('"minecraft:vertical_half"="%s"' % value)
        elif key in ("open", "persistent") and value in ("true", "false"):
            fixed.append('"%s_bit"=%s' % (key, value))
        else:
            raise Refused("the state %s does not work in Bedrock" % state)
    ways = [[w] if w else [] for w in facings(name, facing)] if facing else [[]]
    return name, ["[%s]" % ",".join(fixed + w) if fixed + w else "" for w in ways]


# What setBlock can take back, as FruitJuice writes it, and as Bedrock does.
STATES = [
    ["half", {"top": '"upside_down_bit"=true', "bottom": '"upside_down_bit"=false'}],
    ["type", {"top": '"minecraft:vertical_half"="top"', "bottom": '"minecraft:vertical_half"="bottom"'}],
    ["open", {"true": '"open_bit"=true', "false": '"open_bit"=false'}],
    ["axis", {a: '"pillar_axis"="%s"' % a for a in "xyz"}],
]


def readable(name):
    """The states that a block of this name may have, as in STATES"""
    if name == "air":
        return []
    ways = next(ways for pattern, ways in FACINGS if re.search(pattern, name))
    return [["facing", {d.lower(): text for d, text in way.items()}] for way in ways
            if not any("pillar_axis" in text for text in way.values())] + STATES


def selected(who, more=""):
    """@s, "Steve" or @e[tag=x], and what else has to be true => one selector"""
    if who.startswith('"'):
        who = "@a[name=%s]" % who
    if not more:
        return who
    return who[:-1] + "," + more + "]" if who.endswith("]") else who + "[" + more + "]"


def quoted(text):
    """A player's name for a command line. Names cannot hold a quote."""
    return '"' + str(text).replace('"', "").replace("\n", " ") + '"'


def rawtext(text):
    return json.dumps({"rawtext": [{"text": text}]}, ensure_ascii=False)


def decode_line(text):
    """FruitJuice 0.5.8's %2C for a comma, leaving any other percent sign alone."""
    return text.replace("%2C", ",").replace("%25", "%")


def at(x, y, z):
    return tuple(math.floor(float(v)) for v in (x, y, z))


def boxes(x1, y1, z1, x2, y2, z2):
    """Cut a cuboid into pieces that /fill will take."""
    lo = [min(a, b) for a, b in ((x1, x2), (y1, y2), (z1, z2))]
    hi = [max(a, b) for a, b in ((x1, x2), (y1, y2), (z1, z2))]
    volume = math.prod(h - l + 1 for l, h in zip(lo, hi))
    if volume > MAX_BLOCKS:
        raise Refused("that fill is %d blocks; the most is %d" % (volume, MAX_BLOCKS))
    for x in range(lo[0], hi[0] + 1, 32):
        for y in range(lo[1], hi[1] + 1, 32):
            for z in range(lo[2], hi[2] + 1, 32):
                yield (x, y, z, min(x + 31, hi[0]), min(y + 31, hi[1]), min(z + 31, hi[2]))


SHOWN_AS.update({"CAKE_WITH_%s_CANDLE" % color: color + "_CANDLE_CAKE" for color in (
    "WHITE", "ORANGE", "MAGENTA", "LIGHT_BLUE", "YELLOW", "LIME", "PINK", "GRAY",
    "LIGHT_GRAY", "CYAN", "PURPLE", "BLUE", "BROWN", "GREEN", "RED", "BLACK")})


def shown_name(text):
    """Block of Gold => GOLD_BLOCK, Jack o'Lantern => JACK_O_LANTERN"""
    name = re.sub(r"[^\w]+", "_", text.strip().upper()).strip("_")
    if name.startswith("BLOCK_OF_"):
        name = name[len("BLOCK_OF_"):] + "_BLOCK"
    return SHOWN_AS.get(name, name)


def whole(number):
    """To the nearest, with halves going up, as in Java."""
    return math.floor(float(number) + 0.5)


class Session:
    """One connected script. do_ commands say nothing unless they fail, as in
    FruitJuice; get_ commands always answer."""

    def __init__(self, game, reply):
        self.game, self.reply = game, reply
        self.chats = []
        self.names = {}         # id => player name; Bedrock has no numbers for them
        self.player = "@s"      # whoever typed /connect
        self.setters = []       # still on their way

    async def line(self, line):
        """Run one FruitJuice command and send back its answer, if it has one."""
        if not line.strip():
            return
        m = re.fullmatch(r"\s*([\w.]+)\((.*)\)\s*", line, re.S)
        if m is None:
            await self.settle()
            await self.reply("Fail,Malformed command. Expected name(arguments), got: " + line.strip())
            return
        name, args = m.group(1), m.group(2).split(",") if m.group(2) else []
        method = name.replace(".", "_")
        setter = getattr(self, "do_" + method, None)
        if name == "player.setPlayer":
            # What follows is about this player, so it has to wait.
            await self.settle()
            failure = await self._answer(name, setter, args, False)
            if failure is not None:
                await self.reply(failure)
            return
        getter = getattr(self, "get_" + method, None)
        if setter is not None:
            # Not waited for: one at a time, a wall would take minutes. The game
            # runs them in the order they were sent.
            self.setters.append(asyncio.ensure_future(self._answer(name, setter, args, False)))
            if len(self.setters) >= 2 * MAX_WAITING:
                await self.settle()
            return
        # Clients expect the failures of earlier setters before this answer.
        await self.settle()
        if getter is None:
            why = IMPOSSIBLE.get(name)
            await self.reply("Fail,%s is not supported in Bedrock%s." % (name, ": " + why if why else ""))
            return
        await self.reply(await self._answer(name, getter, args, True))

    async def settle(self):
        """Wait for everything sent so far, and report what failed."""
        tasks, self.setters = self.setters, []
        for failure in await asyncio.gather(*tasks):
            if failure is not None:
                await self.reply(failure)

    async def _answer(self, name, method, args, wanted):
        try:
            answer = await method(*args)
            return str(answer) if wanted else None
        except (Refused, TypeError, ValueError, KeyError, IndexError) as e:
            return "Fail,%s: %s" % (name, " ".join(str(e).split()))

    # blocks

    async def do_world_setBlock(self, x, y, z, block, facing=None, face=None):
        if face:
            raise Refused("choosing which face to attach to does not work in Bedrock")
        await self.place("setblock %d %d %d" % at(x, y, z), at(x, y, z), *bedrock_block(block, facing))

    async def do_world_setBlocks(self, x1, y1, z1, x2, y2, z2, block, data=None):
        name, ways = bedrock_block(block)
        await asyncio.gather(*[self.place("fill %d %d %d %d %d %d" % b, b[:3], name, ways)
                               for b in boxes(*at(x1, y1, z1), *at(x2, y2, z2))])

    async def place(self, command, where, name, ways):
        """Bedrock calls it a failure when the block is there already. That is
        what the script wanted, so look before passing the failure on."""
        known = self.game.ways.get(name, 0) if len(ways) > 1 else 0
        order = [known] + [i for i in range(len(ways)) if i != known] if known < len(ways) else range(len(ways))
        for i in order:
            block = " ".join(filter(None, (name, ways[i])))
            try:
                await self.game.command("%s %s" % (command, block))
            except Refused as e:
                # Anything but these two is about how the block was written.
                if len(ways) > 1 and not re.search("placed|outside", str(e)):
                    refusal = e
                    continue
                try:
                    await self.game.command("testforblock %d %d %d %s" % (*where, block))
                except Refused:
                    raise e from None
            self.game.ways[name] = i
            return
        raise Refused("%s cannot face that way in Bedrock, or is not a block: %s" % (name, refusal))

    async def get_world_getBlock(self, x, y, z):
        """Bedrock only answers "is it this?", but when it is not, it says what
        it is."""
        try:
            await self.game.command("testforblock %d %d %d air" % at(x, y, z))
            return "AIR"
        except Refused as e:
            m = re.search(r"\bis (.+?) \(", str(e))
            if m is None:
                raise
            return shown_name(m.group(1))

    async def get_world_getBlocks(self, x1, y1, z1, x2, y2, z2):
        a, b = at(x1, y1, z1), at(x2, y2, z2)
        spans = [range(min(p, q), max(p, q) + 1) for p, q in zip(a, b)]
        volume = math.prod(map(len, spans))
        if volume > MAX_READ:
            raise Refused("that region is %d blocks; the most Bedrock can read at once is %d" % (volume, MAX_READ))
        xs, ys, zs = spans
        return ",".join(await asyncio.gather(*[self.get_world_getBlock(x, y, z)
                                               for y in ys for x in xs for z in zs]))

    async def states(self, x, y, z):
        """OAK_STAIRS[facing=east;half=top], as setBlock takes it"""
        java = await self.get_world_getBlock(x, y, z)
        try:
            name = block_name(java)
        except Refused:
            return java
        kinds, look = readable(name), "testforblock %d %d %d %s" % (*at(x, y, z), name)

        async def answers(texts):
            return await asyncio.gather(*[self.game.command("%s [%s]" % (look, text)) for text in texts],
                                        return_exceptions=True)
        if name not in self.game.having:
            # Whether it knows the state, and not whether it has this value.
            known = await answers([next(iter(texts.values())) for _, texts in kinds])
            self.game.having[name] = [kind for kind, e in zip(kinds, known)
                                      if not re.search("nvalid|Syntax", str(e) if isinstance(e, Exception) else "")]
        found = {}
        for key, texts in self.game.having[name]:
            for value, answer in zip(texts, await answers(texts.values())):
                if not isinstance(answer, Exception):
                    found.setdefault(key, value)
        return java + ("[%s]" % ";".join("%s=%s" % f for f in found.items()) if found else "")

    async def get_world_getBlockData(self, x, y, z):
        return "minecraft:" + (await self.states(x, y, z)).lower().replace(";", ",")

    async def get_world_getBlocksData(self, x1, y1, z1, x2, y2, z2):
        a, b = at(x1, y1, z1), at(x2, y2, z2)
        xs, ys, zs = [range(min(p, q), max(p, q) + 1) for p, q in zip(a, b)]
        volume = len(xs) * len(ys) * len(zs)
        if volume > MAX_READ // 5:
            raise Refused("that region is %d blocks; the most Bedrock can read at once with their states is %d"
                          % (volume, MAX_READ // 5))
        found = [await self.states(x, y, z) for y in ys for x in xs for z in zs]
        kinds = list(dict.fromkeys(found))
        return "|".join(kinds) + "/" + ",".join(str(kinds.index(f)) for f in found)

    async def get_world_getBlockTypes(self):
        return ",".join(BLOCKS)

    async def do_world_setContainerItem(self, x, y, z, slot, item, amount=1):
        await self.fill_slot(at(x, y, z), "%d" % int(slot), item, amount)

    async def fill_slot(self, where, slot, item, amount):
        await self.replace("block %d %d %d slot.container %s" % (*where, slot), item, amount)

    async def replace(self, where, item, amount):
        name, data = item_name(item)
        amount = 1 if name == "air" else whole(amount)
        try:
            await self.game.command("replaceitem %s %s %d %d" % (where, name, amount, data))
        except Refused as e:
            if 'Unexpected "%s"' % name in str(e):
                raise Refused("there is no item called " + item.strip()) from None
            raise

    async def get_world_addContainerItem(self, x, y, z, item, amount=1):
        """In the first empty slot => its number. Bedrock does not say what is in
        a chest, but it can be told not to replace anything."""
        async with self.game.chests:
            for slot in range(54):
                try:
                    await self.fill_slot(at(x, y, z), "%d keep" % slot, item, amount)
                    return slot
                except Refused as e:
                    if "must be a value" in str(e):
                        break
                    if "replace none slot" not in str(e):
                        raise
        raise Refused("there is no room left in the chest at %d,%d,%d" % at(x, y, z))

    async def do_world_createExplosion(self, x, y, z, power=4):
        """Bedrock's explosions come from things that explode. TNT waits four
        seconds, so it is a minecart with TNT, or an End crystal for a big one."""
        power, where = float(power), at(x, y, z)
        if not power >= 0:
            raise Refused("explosion power must be a positive number, got %s" % power)
        if power > MAX_EXPLOSION:
            raise Refused("explosion power %s is too big; the most is %d (TNT is 4)" % (power, MAX_EXPLOSION))
        if power < 5:
            await self.game.command("summon tnt_minecart %d %d %d ~ ~ minecraft:on_instant_prime" % where)
        else:
            await asyncio.gather(self.game.command("summon ender_crystal %d %d %d" % where),
                                 self.game.command("damage @e[type=ender_crystal,x=%d,y=%d,z=%d,r=2,c=1] 1" % where))

    # The world is always the one the player is in, since the rest is not loaded.

    async def get_world_getWorlds(self):
        return "|".join(DIMENSIONS)

    async def get_world_getCurrentWorld(self):
        return await self.get_player_getWorld()

    async def get_world_setWorld(self, name):
        wanted = name.strip().lower()
        wanted = {"world": "overworld", "world_nether": "nether", "world_the_end": "the_end"}.get(wanted, wanted)
        if wanted not in DIMENSIONS:
            raise Refused("there is no world called %s. There are %s" % (name.strip(), ", ".join(DIMENSIONS)))
        if wanted != await self.get_world_getCurrentWorld():
            raise Refused("Bedrock only builds where the player is, so go to %s first" % wanted)
        return wanted

    async def get_world_getHeight(self, x, z):
        x, _, z = at(x, 0, z)
        body = await self.game.command("gettopsolidblock %d 319 %d" % (x, z))
        return body["position"]["y"]

    # people

    async def players(self):
        body = await self.game.command("list")
        names = [n.strip() for n in str(body.get("players", "")).split(",") if n.strip()]
        for name in names:
            if name not in self.names.values():
                self.names[len(self.names) + 1] = name
        return [i for i, n in self.names.items() if n in names]

    async def get_world_getPlayerIds(self):
        return "|".join(map(str, await self.players()))

    async def get_world_getPlayerId(self, name):
        await self.players()
        for i, n in self.names.items():
            if n == name:
                return i
        raise Refused("That player is not in the game.")

    async def do_player_setPlayer(self, name):
        await self.get_world_getPlayerId(name)
        self.player = quoted(name)

    def who(self, args, count):
        """pyncraft may put a player's id in front. => (target, the rest)"""
        if len(args) == count + 1 and args[0].strip().isdigit():
            return quoted(self.names[int(args[0])]), args[1:]
        if len(args) != count:
            raise Refused("expected %d arguments, got %d" % (count, len(args)))
        return self.player, args

    async def get_player_getPos(self, *args):
        x, y, z, _ = await self.game.where(self.who(args, 0)[0])
        return "%s,%s,%s" % (x, round(y, 3), z)

    async def get_player_getTile(self, *args):
        x, y, z, _ = await self.game.where(self.who(args, 0)[0])
        return "%d,%d,%d" % at(x, y + 0.01, z)

    async def get_player_getRotation(self, *args):
        return (await self.game.where(self.who(args, 0)[0]))[3]

    async def do_player_setPos(self, *args):
        who, (x, y, z) = self.who(args, 3)
        await self.game.command("tp %s %.3f %.3f %.3f" % (who, float(x), float(y), float(z)))

    async def do_player_setTile(self, *args):
        who, (x, y, z) = self.who(args, 3)
        await self.game.command("tp %s %d %d %d" % (who, *at(x, y, z)))

    async def do_player_setDirection(self, *args):
        await self.set_direction(*self.who(args, 3))

    async def set_direction(self, who, along):
        x, y, z = map(float, along)
        await self.game.turn(who, "%.2f" % math.degrees(math.atan2(-x, z)),
                             "%.2f" % math.degrees(-math.atan2(y, math.hypot(x, z))))

    async def get_player_getDirection(self, *args):
        return await self.direction(self.who(args, 0)[0])

    async def direction(self, who):
        (*_, yaw), pitch = await asyncio.gather(self.game.where(who), self.game.pitch(who))
        yaw, pitch = math.radians(yaw), math.radians(pitch)
        return "%.4f,%.4f,%.4f" % (-math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch))

    async def do_player_setRotation(self, *args):
        who, (yaw,) = self.who(args, 1)
        await self.game.turn(who, "%.2f" % float(yaw), "~")

    async def do_player_setPitch(self, *args):
        who, (pitch,) = self.who(args, 1)
        await self.game.turn(who, "~", "%.2f" % float(pitch))

    async def get_player_getPitch(self, *args):
        return await self.game.pitch(self.who(args, 0)[0])

    async def do_player_addForce(self, *args):
        who, push = self.who(args, 3)
        self.game.push(who, *map(float, push))

    get_player_getAbsPos, do_player_setAbsPos = get_player_getPos, do_player_setPos

    async def get_player_getWorld(self, *args):
        details = await self.game.details(self.who(args, 0)[0])
        if not details:
            raise Refused("Minecraft did not say where the player is")
        return DIMENSIONS[details[0].get("dimension", 0)]

    async def do_player_setHealth(self, *args):
        """Bedrock can neither set nor read it, only heal and hurt. So heal all
        the way, and then take off the rest. Magic goes through armor."""
        who, (health,) = self.who(args, 1)
        hurt = FULL - min(FULL, max(0, whole(health)))
        latest = self.game.healths[who] = object()
        await self.game.command("effect %s instant_health 1 10 true" % who)
        if hurt:
            await asyncio.sleep(HEALING)
            # Unless it has been set again since: hurting twice could kill.
            if self.game.healths[who] is latest:
                await self.game.command("damage %s %d magic" % (who, hurt))

    async def do_player_setFoodLevel(self, *args):
        """Bedrock can only fill it, and make them hungry. So fill it, and then
        take off the rest: a second of hunger costs 1/40 for each level of it."""
        who, (food,) = self.who(args, 1)
        less = FULL - min(FULL, max(0, whole(food)))
        latest = self.game.healths[who + " food"] = object()
        await self.game.command("effect %s saturation 1 20 true" % who)
        if less:
            await asyncio.sleep(HEALING)
            if self.game.healths[who + " food"] is latest:
                seconds = math.ceil(less * 40 / 250)
                await self.game.command("effect %s hunger %d %d true" % (who, seconds, math.ceil(less * 40 / seconds)))

    async def do_player_sendTitle(self, *args):
        who, (title, sub, fade_in, stay, fade_out) = self.who(args, 5)
        await self.game.command("titleraw %s times %d %d %d" % (who, int(fade_in), int(stay), int(fade_out)))
        if sub:
            await self.game.command("titleraw %s subtitle %s" % (who, rawtext(decode_line(sub))))
        await self.game.command("titleraw %s title %s" % (who, rawtext(decode_line(title))))

    # talk and creatures

    async def do_chat_post(self, *args):
        await self.game.command("tellraw @a " + rawtext(",".join(args)))

    async def get_events_chat_posts(self, *_):
        chats, self.chats = self.chats, []
        if chats:
            await self.players()
        ids = {n: i for i, n in self.names.items()}
        return "|".join("%d,%s" % (ids.get(who, 0), " ".join(said.split())) for who, said in chats)

    async def do_events_clear(self, *_):
        self.chats = []

    async def get_entity_getName(self, i):
        if int(i) in self.names:
            return self.names[int(i)]
        return (await self.game.command("testfor " + await self.creature(i)))["victim"][0]

    async def creature(self, i):
        """A number from spawnEntity, getEntities or getPlayerIds => who that is,
        for a command. Bedrock has no selector for its own numbers, so a creature
        that is asked about gets a tag."""
        i = int(i)
        if i in self.names:
            return quoted(self.names[i])
        if i not in self.game.creatures:
            raise Refused("there is no entity %d" % i)
        own, kind, tag = self.game.creatures[i]
        if tag is not None:
            return "@e[tag=%s]" % tag
        tag = new_tag()
        for _ in range(5):
            here = [d["position"] for d in await self.game.found("@e[type=%s]" % kind) if d["uniqueId"] == own]
            if not here:
                break
            p = here[0]
            await self.quietly("tag @e[type=%s,x=%.3f,y=%.3f,z=%.3f,r=1,c=1] add %s" % (kind, p["x"], p["y"], p["z"], tag))
            if [d["uniqueId"] for d in await self.game.found("@e[tag=%s]" % tag)] == [own]:
                self.game.creatures[i][2] = tag
                return "@e[tag=%s]" % tag
            await self.quietly("tag @e[tag=%s] remove %s" % (tag, tag))     # another one was closer
        raise Refused("entity %d is gone, or too far away" % i)

    async def quietly(self, command):
        """For when there may be nothing to do it to."""
        try:
            await self.game.command(command)
        except Refused as e:
            if "No targets" not in str(e):
                raise

    async def get_entity_getPos(self, i):
        x, y, z, _ = await self.game.where(await self.creature(i))
        return "%s,%s,%s" % (x, round(y, 3), z)

    async def get_entity_getTile(self, i):
        x, y, z, _ = await self.game.where(await self.creature(i))
        return "%d,%d,%d" % at(x, y + 0.01, z)

    async def get_entity_getRotation(self, i):
        return (await self.game.where(await self.creature(i)))[3]

    async def get_entity_getPitch(self, i):
        return await self.game.pitch(await self.creature(i))

    async def get_entity_getDirection(self, i):
        return await self.direction(await self.creature(i))

    async def do_entity_setPos(self, i, x, y, z):
        await self.game.command("tp %s %.3f %.3f %.3f" % (await self.creature(i), float(x), float(y), float(z)))

    async def do_entity_setTile(self, i, x, y, z):
        await self.game.command("tp %s %d %d %d" % (await self.creature(i), *at(x, y, z)))

    async def do_entity_setDirection(self, i, x, y, z):
        await self.set_direction(await self.creature(i), (x, y, z))

    async def do_entity_setRotation(self, i, yaw):
        await self.game.turn(await self.creature(i), "%.2f" % float(yaw), "~")

    async def do_entity_setPitch(self, i, pitch):
        await self.game.turn(await self.creature(i), "~", "%.2f" % float(pitch))

    async def do_entity_addForce(self, i, x, y, z):
        self.game.push(await self.creature(i), float(x), float(y), float(z))

    async def do_entity_setItem(self, i, where, item, amount=1):
        # A command cannot move what a player has there, so it is not replaced.
        who, player = await self.creature(i), int(i) in self.names
        try:
            await self.wear(who, where, item, amount, " keep" if player else "")
        except Refused as e:
            if "replace none slot" not in str(e):
                raise
            raise Refused("%s has something there already" % self.names[int(i)]) from None

    async def wear(self, who, where, item, amount, keep=""):
        slot = WORN.get(where.strip().upper())
        if slot is None:
            raise Refused("an item goes on HAND, OFF_HAND, HEAD, CHEST, LEGS or FEET, not " + where.strip())
        await self.replace("entity %s %s 0%s" % (who, slot, keep), item, amount)

    async def get_world_setNearestItem(self, x, y, z, distance, kind, where, item):
        """For the Scratch page, which goes by what is close and not by numbers."""
        near = "x=%.2f,y=%.2f,z=%.2f,r=%.2f,c=1" % tuple(map(float, (x, y, z, distance)))
        for name in removable(kind):
            try:
                await self.wear("@e[type=%s,%s]" % (name, near), where, item, 1)
                return ""
            except Refused as e:
                if "No targets" not in str(e):
                    raise
        raise Refused("there is no %s that close" % java_creature(name))

    async def get_entity_remove(self, i):
        if int(i) in self.names:
            raise Refused("a player cannot be removed, and %s is %s" % (i, self.names[int(i)]))
        await self.game.command("kill " + await self.creature(i))
        return i

    async def get_world_getEntityTypes(self):
        old = {creature(str(n)): n for n, name in NUMBERED.items() if CREATURES.get(name, name)}
        return "|".join("%s,%s" % (old.get(kind, java_creature(kind)), java_creature(kind)) for kind in SUMMONED)

    async def get_world_getEntities(self, x1, y1, z1, x2, y2, z2, kind=""):
        """Bedrock says where things are, but not what they are. So go by what
        they are called, and make sure by asking for only that kind."""
        a, b = at(x1, y1, z1), at(x2, y2, z2)
        low, high = [min(p, q) for p, q in zip(a, b)], [max(p, q) for p, q in zip(a, b)]
        if high[0] - low[0] >= MAX_SEARCH or high[2] - low[2] >= MAX_SEARCH:
            raise Refused("the most that can be searched is %d by %d blocks. Search it in parts" % (MAX_SEARCH, MAX_SEARCH))
        # A block more all around, and then cut to size by where they stand.
        box = "x=%d,y=%d,z=%d,dx=%d,dy=%d,dz=%d" % (*[v - 1 for v in low], *[h - l + 2 for l, h in zip(low, high)])
        kinds, found = {}, []
        if kind.strip():
            for one in ["player"] if kind.strip().upper() == "PLAYER" else removable(kind):
                some = await self.game.found("@e[type=%s,%s]" % (one, box))
                kinds.update((d["uniqueId"], one) for d in some)
                found += some
        else:
            found = await self.game.found("@e[%s]" % box)
            unknown = {d["uniqueId"] for d in found}
            called = (await self.game.command("testfor @e[%s]" % box)).get("victim", []) if found else []
            guesses = {re.sub(r"\W+", "_", str(n).strip().lower()) for n in called}
            likely = [k for k in SUMMONED if k in guesses] + ["player", "item", "villager_v2", "zombie_villager_v2"]
            for some in likely, [k for k in SUMMONED + ["painting", "falling_block"] if k not in likely]:
                if unknown:
                    asked = await asyncio.gather(*[self.game.found("@e[type=%s,%s]" % (k, box)) for k in some])
                    for one, those in zip(some, asked):
                        kinds.update((d["uniqueId"], one) for d in those)
                        unknown -= {d["uniqueId"] for d in those}
        if "player" in kinds.values():
            await self.players()
        said = []
        for d in found:
            one, p = kinds.get(d["uniqueId"]), d["position"]
            if one is None:             # it has gone since
                continue
            x, y, z = p["x"], round(p["y"] - (EYE_HEIGHT if one == "player" else 0), 3), p["z"]
            if not all(l <= v <= h for l, v, h in zip(low, at(x, y + .01, z), high)):
                continue
            if one == "player":
                called = (await self.game.command("testfor @a[x=%.3f,y=%.3f,z=%.3f,r=2,c=1]" % (x, y, z)))["victim"][0]
                i = next((i for i, n in self.names.items() if n == called), 0)
            else:
                i = self.game.number(d["uniqueId"], one)
            said.append("%d,%s,%s,%s,%s" % (i, java_creature(one), x, y, z))
        return "|".join(said)

    async def get_world_spawnEntity(self, x, y, z, kind):
        """Bedrock says its own number for the one it made, but no command takes
        that. So tag it, and with whose it is, for removeSpawned. It is the one
        that was not there just before: a pet may be standing in the same place.
        These go out together, so nothing has time to walk in."""
        what, where, mine, tag = creature(kind), at(x, y, z), await self.mark(), new_tag()
        near = "tag @e[type=!player,x=%d,y=%d,z=%d,r=%%d%%s] add %%s" % where
        _, made, *_ = await asyncio.gather(
            self.game.command(near % (4, "", "pyncraft_before")),
            self.game.command("summon %s %d %d %d" % (what, *where)),
            self.game.command(near % (2, ",tag=!pyncraft_before", tag)),
            self.game.command("tag @e[tag=%s] add %s" % (tag, mine)),
            self.game.command("tag @e[tag=pyncraft_before] remove pyncraft_before"), return_exceptions=True)
        if isinstance(made, Exception):
            raise made
        i = self.game.number(str(made.get("uId", tag)), what)
        self.game.creatures[i][2] = tag
        return i

    async def mark(self):
        """A tag for each player, since two may be programming in one world."""
        if self.game.tag is None:
            try:
                name = (await self.game.command("getlocalplayername")).get("localplayername", "")
            except Refused:
                name = ""
            self.game.tag = "pyncraft_by_" + re.sub(r"\W", "_", name, flags=re.ASCII)
        return self.game.tag

    async def get_world_removeEntities(self, x, y, z, distance, kind):
        where = "x=%.2f,y=%.2f,z=%.2f,r=%.2f" % tuple(map(float, (x, y, z, distance)))
        for name in removable(kind):
            await self.quietly("kill @e[type=%s,%s]" % (name, where))
        return ""

    async def get_world_removeSpawned(self):
        await self.quietly("kill @e[type=!player,tag=%s]" % await self.mark())
        return ""


async def self_test(game):
    """What the prototype has to prove, run by saying "test" in chat."""
    answers = []

    async def reply(line):
        answers.append(line)

    session = Session(game, reply)

    async def ask(line):
        answers.clear()
        await session.line(line)
        await session.settle()
        said = " / ".join(answers) or "ok"
        log(line.partition("(")[0].ljust(22) + said)
        return said

    log("--- test ---")
    place = await ask("player.getPos()")
    if place.startswith("Fail"):
        await ask("chat.post(pyncraft can talk to you but cannot see where you are.)")
        return
    x, y, z = at(*place.split(","))
    y += 4                      # over their head, where there is usually nothing
    if await ask("world.getBlock(%d,%d,%d)" % (x, y, z)) != "AIR":
        await ask("chat.post(There is something above you. Stand in the open and say test again.)")
        return
    for line in ("player.getRotation()", "world.getPlayerIds()", "world.getHeight(%d,%d)" % (x, z),
                 "world.setBlock(%d,%d,%d,GOLD_BLOCK)" % (x, y, z), "world.getBlock(%d,%d,%d)" % (x, y, z),
                 "world.setBlock(%d,%d,%d,STOEN)" % (x, y, z), "player.sendTitle(It works%2C so far,,10,60,10)",
                 "chat.post(Is there a gold block over your head? It goes away in 10 seconds.)"):
        await ask(line)
    await asyncio.sleep(10)
    await ask("world.setBlock(%d,%d,%d,AIR)" % (x, y, z))
    log("--- done ---")


# ── the scripts' two ways in ─────────────────────────────────────────────────

async def serve_python(game, reader, writer):
    async def reply(line):
        writer.write((line + "\n").encode("utf-8"))
        await writer.drain()

    session = Session(game, reply)
    game.sessions.add(session)
    try:
        while line := await reader.readline():
            await session.line(line.decode("utf-8", "replace").rstrip("\r\n"))
        await session.settle()
    except ConnectionError:
        pass
    finally:
        game.sessions.discard(session)
        writer.close()


async def serve_scratch(game, reader, writer):
    ws = await WebSocket.accept(reader, writer)
    if ws is None:
        writer.close()
        return

    async def reply(line):
        await ws.send(line + "\n")

    session = Session(game, reply)
    game.sessions.add(session)
    try:
        while (text := await ws.receive()) is not None:
            for line in text.split("\n"):
                await session.line(line)
        await session.settle()
    except ConnectionError:
        pass
    finally:
        game.sessions.discard(session)
        writer.close()


async def run(game_host=None, game_port=GAME_PORT, scratch_port=SCRATCH_PORT,
              python_port=PYTHON_PORT, logfile=None):
    """Start listening => (game, [servers])"""
    game = Game(logfile)
    return game, [
        await asyncio.start_server(game.serve, game_host, game_port),
        await asyncio.start_server(lambda r, w: serve_scratch(game, r, w), "127.0.0.1", scratch_port),
        await asyncio.start_server(lambda r, w: serve_python(game, r, w), "127.0.0.1", python_port,
                                   limit=1 << 20),
    ]


async def main():
    parser = argparse.ArgumentParser(prog="python -m pyncraft.bedrock",
                                     description="Program a Bedrock world with no server. Prototype.")
    parser.add_argument("--this-computer-only", action="store_true",
                        help="do not let a game on another device connect")
    parser.add_argument("--log", help="write everything said to and by the game to this file")
    options = parser.parse_args()
    logfile = open(options.log, "a", encoding="utf-8") if options.log else None
    game, servers = await run(THIS_COMPUTER if options.this_computer_only else None, logfile=logfile)
    log("Ready. In a Bedrock world with cheats on, type:\n\n    /connect localhost:%d\n" % GAME_PORT)
    try:
        await asyncio.gather(*[s.serve_forever() for s in servers])
    finally:
        await game.hang_up()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
