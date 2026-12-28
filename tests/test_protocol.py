"""The wire protocol, exercised against a fake socket.

These assert the exact bytes pyncraft puts on the wire, which is the contract
with FruitJuice, and the bytes it accepts back.
"""
import pytest

from pyncraft.connection import Connection, ConnectionClosed, RequestError
from pyncraft.minecraft import CmdEntity, Minecraft
from pyncraft.vec3 import Vec3


class FakeSocket:
    """Just enough socket for Connection: records sends, replays replies."""

    def __init__(self, replies=()):
        self.sent = []
        self._to_read = [(r + "\n").encode("utf-8") for r in replies]
        self.closed = False

    # Connection.__init__
    def connect(self, addr):
        pass

    def sendall(self, data):
        self.sent.append(data)

    # One reply per call, then b"", which is how a socket reports a hang-up.
    def recv(self, n):
        return self._to_read.pop(0) if self._to_read else b""

    def close(self):
        self.closed = True


@pytest.fixture
def conn(monkeypatch):
    def build(replies=()):
        sock = FakeSocket(replies)
        monkeypatch.setattr("socket.socket", lambda *a, **k: sock)
        # select never reports readable, so drain() is a no-op
        monkeypatch.setattr("select.select", lambda *a, **k: ([], [], []))
        c = Connection("localhost", 4711)
        c._fake = sock
        return c
    return build


def last_sent(c):
    return c._fake.sent[-1].decode("utf-8").strip()


# ── framing ──────────────────────────────────────────────────────────────────

def test_send_frames_as_name_of_comma_separated_args(conn):
    c = conn()
    c.send(b"world.setBlock", 1, 2, 3, "STONE")
    assert last_sent(c) == "world.setBlock(1,2,3,STONE)"


def test_send_flattens_nested_arguments(conn):
    # CmdPlayer relies on this: an empty playerId list must vanish entirely
    c = conn()
    c.send(b"player.getPos", [])
    assert last_sent(c) == "player.getPos()"
    c.send(b"player.setPos", [], 1, 2, 3)
    assert last_sent(c) == "player.setPos(1,2,3)"


def test_receive_raises_on_a_fail_reply(conn):
    c = conn(["Fail,no such thing"])
    with pytest.raises(RequestError):
        c.receive()


def test_receive_raises_when_the_server_hangs_up(conn):
    # this used to return "" and look like an ordinary answer
    c = conn([])
    with pytest.raises(ConnectionClosed):
        c.receive()


def test_two_replies_in_one_segment_are_both_kept(conn):
    # a fresh makefile() per call buffered both replies and threw one away
    c = conn(["first\nsecond"])
    assert c.receive() == "first"
    assert c.receive() == "second"


# ── the commands FruitJuice actually implements ──────────────────────────────

@pytest.fixture
def mc(conn):
    def build(replies=()):
        c = conn(replies)
        m = Minecraft(c, [])
        m._fake = c._fake
        return m
    return build


def test_setblock_omits_the_facing_unless_asked(mc):
    # defaulting to WEST and always sending it made every stair face west
    m = mc()
    m.setBlock(1, 2, 3, "OAK_STAIRS")
    assert m._fake.sent[-1].decode().strip() == "world.setBlock(1,2,3,OAK_STAIRS)"


def test_setblock_sends_the_facing_when_given(mc):
    m = mc()
    m.setBlock(1, 2, 3, "OAK_STAIRS", "EAST")
    assert m._fake.sent[-1].decode().strip() == "world.setBlock(1,2,3,OAK_STAIRS,EAST)"


def test_getblockdata_parses_the_state_into_a_dict(mc):
    m = mc(["minecraft:oak_stairs[facing=east,half=bottom,shape=straight]"])
    got = m.getBlockData(0, 64, 0)
    assert got["material"] == "OAK_STAIRS"
    assert got["facing"] == "east"
    assert got["half"] == "bottom"
    assert (got["x"], got["y"], got["z"]) == (0, 64, 0)


def test_getblockdata_handles_a_block_with_no_state(mc):
    m = mc(["minecraft:stone"])
    assert m.getBlockData(0, 64, 0)["material"] == "STONE"


def test_getblockdata_unparsed_keeps_the_state_as_one_string(mc):
    # the value contains commas inside its brackets, so it must not be split
    m = mc(["minecraft:red_bed[facing=south,part=foot]"])
    got = m.getBlockData(0, 64, 0, parse=False)
    assert got["state"] == "facing=south,part=foot"


def test_getblockdata_accepts_a_vec3(mc):
    m = mc(["minecraft:stone"])
    got = m.getBlockData(Vec3(1, 2, 3))
    assert (got["x"], got["y"], got["z"]) == (1, 2, 3)


def test_player_commands_send_the_id_when_one_was_given(mc):
    m = Minecraft(mc()._fake and mc().conn, 42)
    m.player.setPos(10, 64, 20)
    assert m.conn._fake.sent[-1].decode().strip() == "player.setPos(42,10,64,20)"


def test_player_commands_send_no_id_by_default(mc):
    m = mc()
    m.player.setPos(10, 64, 20)
    assert m._fake.sent[-1].decode().strip() == "player.setPos(10,64,20)"


# ── worlds ───────────────────────────────────────────────────────────────────

def test_getworlds_splits_the_names(mc):
    m = mc(["world|world_nether|world_the_end"])
    assert m.getWorlds() == ["world", "world_nether", "world_the_end"]
    assert m._fake.sent[-1].decode().strip() == "world.getWorlds()"


def test_setworld_sends_the_name_and_returns_the_reply(mc):
    m = mc(["world_nether"])
    assert m.setWorld("world_nether") == "world_nether"
    assert m._fake.sent[-1].decode().strip() == "world.setWorld(world_nether)"


def test_setworld_raises_on_an_unknown_world(mc):
    m = mc(["Fail,No world called nowhere. Use world.getWorlds() to see the names."])
    with pytest.raises(RequestError):
        m.setWorld("nowhere")


def test_getcurrentworld(mc):
    m = mc(["world_the_end"])
    assert m.getCurrentWorld() == "world_the_end"
    assert m._fake.sent[-1].decode().strip() == "world.getCurrentWorld()"


def test_player_getworld_sends_the_id_when_one_was_given(conn):
    c = conn(["world_nether"])
    m = Minecraft(c, 42)
    assert m.player.getWorld() == "world_nether"
    assert c._fake.sent[-1].decode().strip() == "player.getWorld(42)"


def test_player_getworld_sends_no_id_by_default(mc):
    m = mc(["world"])
    assert m.player.getWorld() == "world"
    assert m._fake.sent[-1].decode().strip() == "player.getWorld()"


# ── types the server can place and spawn ─────────────────────────────────────

def test_getblocktypes_splits_the_names(mc):
    m = mc(["STONE,OAK_STAIRS,RED_BED"])
    assert m.getBlockTypes() == ["STONE", "OAK_STAIRS", "RED_BED"]


def test_getentitytypes_keeps_names_for_types_with_no_number(mc):
    # warden and friends have no pre-1.13 id, so the server sends the name twice
    m = mc(["90,PIG|WARDEN,WARDEN|"])
    assert m.getEntityTypes() == [(90, "PIG"), ("WARDEN", "WARDEN")]


# ── forces and removing entities ─────────────────────────────────────────────

def test_entity_addforce_sends_floats(mc):
    m = mc()
    m.entity.addForce(7, 0, 0.5, 0)
    assert m._fake.sent[-1].decode().strip() == "entity.addForce(7,0,0.5,0)"


def test_player_addforce_sends_the_id_when_one_was_given(conn):
    c = conn()
    m = Minecraft(c, 42)
    m.player.addForce(0, 0.5, 0)
    assert c._fake.sent[-1].decode().strip() == "player.addForce(42,0,0.5,0)"


def test_entity_remove_returns_the_id(mc):
    m = mc(["7"])
    assert m.entity.remove(7) == 7
    assert m._fake.sent[-1].decode().strip() == "entity.remove(7)"


def test_entity_remove_raises_for_a_player(mc):
    m = mc(["Fail,Cannot remove a player. Entity 42 is a player."])
    with pytest.raises(RequestError):
        m.entity.remove(42)


# ── absolute positions and attaching to a player ─────────────────────────────

def test_getabspos_reads_x_y_z(mc):
    m = mc(["10.5,64.0,-20.5"])
    assert m.player.getAbsPos() == Vec3(10.5, 64.0, -20.5)
    assert m._fake.sent[-1].decode().strip() == "player.getAbsPos()"


def test_getabspos_reads_the_location_tostring_of_older_servers(mc):
    # FruitJuice up to 0.5.4 sent Location.toString() instead of x,y,z
    m = mc(["Location{world=CraftWorld{key=minecraft:overworld},x=10.5,y=64.0,z=-20.5,pitch=45.0,yaw=90.0}"])
    assert m.player.getAbsPos() == Vec3(10.5, 64.0, -20.5)


def test_setabspos_sends_the_id_when_one_was_given(conn):
    c = conn()
    m = Minecraft(c, 42)
    m.player.setAbsPos(1.5, 70, -3)
    assert c._fake.sent[-1].decode().strip() == "player.setAbsPos(42,1.5,70,-3)"


def test_setplayer_sends_only_the_name(conn):
    # setPlayer takes a name, never the id prefix the other player commands get
    c = conn()
    m = Minecraft(c, 42)
    m.player.setPlayer("steve")
    assert c._fake.sent[-1].decode().strip() == "player.setPlayer(steve)"


def test_setplayer_makes_later_commands_follow_the_attached_player(conn):
    # an id from create() would override the attachment on every command
    c = conn()
    m = Minecraft(c, 42)
    m.player.setPlayer("steve")
    m.player.setPos(1, 2, 3)
    assert c._fake.sent[-1].decode().strip() == "player.setPos(1,2,3)"


# ── chat ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("reply, expected", [
    ("", []),
    ("5,hello", [(5, "hello")]),
    ("5,yes|no", [(5, "yes|no")]),
    ("5,a, b|c|6,d", [(5, "a, b|c"), (6, "d")]),
])
def test_a_pipe_typed_in_chat_is_part_of_the_message(mc, reply, expected):
    posts = mc([reply]).events.pollChatPosts()
    assert [(p.entityId, p.message) for p in posts] == expected


# ── containers and books ─────────────────────────────────────────────────────

def world_with(conn, replies=()):
    mc = Minecraft.__new__(Minecraft)
    mc.conn = conn(replies)
    mc._spawned = []
    return mc


def test_set_container_item(conn):
    mc = world_with(conn)
    mc.setContainerItem(1, 2, 3, 4, "BREAD", 12)
    assert last_sent(mc.conn) == "world.setContainerItem(1,2,3,4,BREAD,12)"


def test_get_container_leaves_out_empty_slots(conn):
    mc = world_with(conn, ["27|0,BREAD,12|26,COMPASS,1", "27"])
    assert mc.getContainer(1, 2, 3) == {0: ("BREAD", 12), 26: ("COMPASS", 1)}
    assert mc.getContainer(1, 2, 3) == {}


def test_book_text_survives_the_comma_and_line_splitting(conn):
    from urllib.parse import unquote
    mc = world_with(conn)
    pages = ["One, two\nthree", "100% (sure) + é"]
    mc.setBook(1, 2, 3, 0, "Tides, mostly", "Me", pages)
    line = last_sent(mc.conn)
    args = line[len("world.setBook("):-1].split(",")
    assert args[:4] == ["1", "2", "3", "0"]
    assert [unquote(a) for a in args[4:]] == ["Tides, mostly", "Me"] + pages
    assert "\n" not in line


def test_a_book_of_one_page_may_be_given_as_a_string(conn):
    mc = world_with(conn)
    mc.setBook(1, 2, 3, 0, "T", "Me", "all of it")
    assert last_sent(mc.conn) == "world.setBook(1,2,3,0,T,Me,all of it)"


# ── pictures ─────────────────────────────────────────────────────────────────

def pictures(conn):
    """what was sent: (x, y, z, facing) -> the bytes of that map"""
    from base64 import b64decode
    out = {}
    for line in conn.lines:
        x, y, z, facing, data, locked = line[len("world.setPicture("):-1].split(",")
        out[int(x), int(y), int(z), facing] = b64decode(data)
    return out


class Recorder:
    def __init__(self):
        self.lines = []

    def send(self, f, *data):
        self.lines.append(f.decode() + "(" + ",".join(map(str, data)) + ")")


@pytest.mark.parametrize("facing, second", [("NORTH", (4, 70, 5)), ("SOUTH", (6, 70, 5)), ("EAST", (5, 70, 4)), ("WEST", (5, 70, 6))])
def test_a_wide_picture_reads_from_left_to_right(conn, facing, second):
    mc = world_with(conn)
    mc.conn = Recorder()
    red, blue = (255, 0, 0), (0, 0, 255)
    mc.setPicture(5, 70, 5, facing, [[red] * 128 + [blue] * 128] * 128, 2)
    sent = pictures(mc.conn)
    assert sent[(5, 70, 5, facing)] == bytes(red) * 128 * 128
    assert sent[second + (facing,)] == bytes(blue) * 128 * 128


def test_a_picture_is_locked_unless_asked_otherwise(conn):
    mc = world_with(conn)
    mc.conn = Recorder()
    dots = [[(0, 0, 0)] * 128] * 128
    mc.setPicture(0, 70, 0, "NORTH", dots)
    mc.setPicture(0, 70, 0, "NORTH", dots, locked=False)
    assert [line[:-1].split(",")[-1] for line in mc.conn.lines] == ["true", "false"]


def test_a_high_picture_goes_down_from_the_top(conn):
    mc = world_with(conn)
    mc.conn = Recorder()
    mc.setPicture(5, 70, 5, "south", [[(1, 2, 3)] * 128] * 128 + [[(4, 5, 6)] * 128] * 128, 1, 2)
    sent = pictures(mc.conn)
    assert sent[(5, 70, 5, "SOUTH")][:3] == bytes((1, 2, 3))
    assert sent[(5, 69, 5, "SOUTH")][:3] == bytes((4, 5, 6))


def test_a_picture_that_does_not_fit_is_refused(conn):
    mc = world_with(conn)
    with pytest.raises(ValueError, match="128 rows of 256"):
        mc.setPicture(0, 0, 0, "NORTH", [[(0, 0, 0)] * 128] * 128, 2)
    with pytest.raises(ValueError, match="facing"):
        mc.setPicture(0, 0, 0, "LEFT", [])
    with pytest.raises(ValueError, match="floor"):
        mc.setPicture(0, 0, 0, "UP", [], 2)


def test_an_image_file_is_stretched_to_fit_and_see_through_parts_are_white(conn, tmp_path):
    image = pytest.importorskip("PIL.Image")
    file = tmp_path / "dot.png"
    image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(file)
    mc = world_with(conn)
    mc.conn = Recorder()
    mc.setPicture(0, 70, 0, "NORTH", file)
    assert pictures(mc.conn)[(0, 70, 0, "NORTH")] == b"\xff" * 49152


# ── creatures, frames, books, places, mood ───────────────────────────────────

def test_a_creature_can_be_named_and_told_to_stay(conn):
    mc = world_with(conn, ["41"])
    mc.entity = CmdEntity(mc.conn)
    sent = []
    send = mc.conn.send
    mc.conn.send = lambda f, *data: (sent.append((f, data)), send(f, *data))
    assert mc.spawnEntity(1.5, 64, 2.5, "COD", name="Gill, the cod", stay=True) == 41
    assert sent[-2:] == [(b"entity.setName", (41, "Gill%2C the cod")), (b"entity.setStay", (41, "true"))]


def test_the_old_way_to_spawn_sends_one_command(conn):
    mc = world_with(conn, ["7"])
    mc.spawnEntity(1, 2, 3, "PIG")
    assert last_sent(mc.conn) == "world.spawnEntity(1,2,3,PIG)"


def test_frames(conn):
    mc = world_with(conn, ["5,1,70,-3,SOUTH,FILLED_MAP,true|6,2,70,-3,SOUTH,AIR,false", ""])
    full, empty = mc.getFrames(0, 60, -5, 5, 80, 5)
    assert full[:4] == (5, "FILLED_MAP", "SOUTH", True) and (full[4].x, full[4].z) == (1, -3)
    assert empty[1] == "AIR" and empty[3] is False
    assert mc.getFrames(0, 60, -5, 5, 80, 5) == []


def test_a_book_comes_back_as_it_was_written(conn):
    mc = world_with(conn, ["Tides%2C mostly,Me,One%0A100%25,"])
    assert mc.getBook(1, 2, 3) == ("Tides, mostly", "Me", ["One\n100%", ""])
    assert last_sent(mc.conn) == "world.getBook(1,2,3,0)"


def test_keeping_one_place_awake_needs_one_corner(conn):
    mc = world_with(conn)
    mc.keepAwake(100, -20)
    assert last_sent(mc.conn) == "world.keepAwake(100,-20,100,-20)"


def test_time_weather_sound_and_particles(conn):
    mc = world_with(conn)
    mc.setTime("night")
    assert last_sent(mc.conn) == "world.setTime(night)"
    mc.setWeather("rain", 30)
    assert last_sent(mc.conn) == "world.setWeather(rain,30)"
    mc.playSound(1.5, 2, 3, "block.bell.use", pitch=0.5)
    assert last_sent(mc.conn) == "world.playSound(1.5,2,3,block.bell.use,1,0.5)"
    mc.spawnParticle(1, 2, 3, "HEART")
    assert last_sent(mc.conn) == "world.spawnParticle(1,2,3,HEART,20,0.5)"


# ── reading back what is there ───────────────────────────────────────────────

def test_a_comma_on_a_sign_stays_in_its_line(conn):
    mc = world_with(conn)
    mc.setSign(1, 2, 3, "OAK_SIGN", "NORTH", "Sit, please", "100% wool", "50%25", "a\nb")
    assert last_sent(mc.conn) == "world.setSign(1,2,3,OAK_SIGN,NORTH,Sit%2C please,100% wool,50%2525,a b)"
    mc.setWallSign(1, 2, 3, "OAK_WALL_SIGN", "EAST", "x, y")
    assert last_sent(mc.conn) == "world.setWallSign(1,2,3,OAK_WALL_SIGN,EAST,x%2C y,,,)"


def test_get_sign_keeps_blank_lines(conn):
    mc = world_with(conn, [",Sit%2C please,100%25,"])
    assert mc.getSign(1, 2, 3) == ["", "Sit, please", "100%", ""]


def test_get_blocks_data_is_indexed_like_get_blocks(conn):
    mc = world_with(conn, ["AIR|OAK_STAIRS[facing=east;half=top]/0,0,0,1,0,0"])
    blocks = mc.getBlocksData(0, 0, 0, 1, 0, 2)
    assert blocks == [[["AIR"] * 3, ["OAK_STAIRS[facing=east;half=top]", "AIR", "AIR"]]]


def test_get_entities(conn):
    mc = world_with(conn, ["7,PIG,-0.5,64.0,3.5|8,COW,1.0,64.0,2.0", ""])
    found = mc.getEntities(-5, 60, 0, 5, 70, 9)
    assert [(i, t) for i, t, _ in found] == [(7, "PIG"), (8, "COW")]
    assert (found[0][2].x, found[0][2].y, found[0][2].z) == (-0.5, 64.0, 3.5)
    assert mc.getEntities(0, 0, 0, 1, 1, 1, "PIG") == []
    assert last_sent(mc.conn) == "world.getEntities(0,0,0,1,1,1,PIG)"
