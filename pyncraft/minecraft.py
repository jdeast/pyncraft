from base64 import b64encode
from urllib.parse import quote, unquote
from .connection import Connection, RequestError
from .vec3 import Vec3
from .event import BlockEvent, ChatEvent, ArrowHitEvent
#from .entity import Entity
#from .block import Block
from .util import flatten
from warnings import warn
from .logger import *
import math
import re
import sys
import time

""" Minecraft PI low level api v0.1_1

    Note: many methods have the parameter *arg. This solution makes it
    simple to allow different types, and variable number of arguments.
    The actual magic is a mix of flatten_parameters() and __iter__. Example:
    A Cube class could implement __iter__ to work in Minecraft.setBlocks(c, id).

    (Because of this, it's possible to "erase" arguments. CmdPlayer removes
     entityId, by injecting [] that flattens to nothing)

    @author: Aron Nieminen, Mojang AB"""


def intFloor(*args):
    return [int(x) for x in flatten(args)]

class CmdPositioner:
    """Methods for setting and getting positions"""
    def __init__(self, connection, packagePrefix):
        self.conn = connection
        self.pkg = packagePrefix

    def getPos(self, ID) -> Vec3:
        """Get entity position (entityId:int) => Vec3"""
        s = self.conn.sendReceive(self.pkg + b".getPos", ID)
        return Vec3(*list(map(float, s.split(","))))

    def setPos(self, ID, x:float, y:float, z:float) -> None:
        """Set entity position (entityId:int, x,y,z)"""
        self.conn.send(self.pkg + b".setPos", ID, x, y, z)

    def getTilePos(self, ID) -> Vec3:
        """Get entity tile position (entityId:int) => Vec3"""
        s = self.conn.sendReceive(self.pkg + b".getTile", ID)
        return Vec3(*list(map(int, s.split(","))))

    def setTilePos(self, ID, x:int, y:int, z:int) -> None:
        """Set entity tile position (entityId:int) => Vec3"""
        self.conn.send(self.pkg + b".setTile", ID, x, y, z)
        
    def getDirection(self, ID) -> Vec3:
        """Get direction of the entity"""
        s = self.conn.sendReceive(self.pkg + b".getDirection", ID)
        return Vec3(*list(s.split(",")))
        
    def setDirection(self, ID, x:float, y:float, z:float) -> None:
        """Set direction of the entity"""
        self.conn.send(self.pkg + b".setDirection", ID, x, y, z)
        
    def getRotation(self, ID) -> float:
        """Get rotation if the entity"""
        s = self.conn.sendReceive(self.pkg + b".getRotation", ID)
        return float(s)
    
    def setRotation(self, ID, yaw) -> float:
        """Set rotation if the entity"""
        self.conn.send(self.pkg + b".setRotation", ID, yaw)
        
    def getPitch(self, ID) -> float:
        """Get pitch if the entity"""
        s = self.conn.sendReceive(self.pkg + b".getPitch", ID)
        return float(s)
    
    def setPitch(self, ID, pitch) -> None:
        """Set pitch if the entity"""
        self.conn.send(self.pkg + b".setPitch", ID, pitch)

    def addForce(self, ID, x:float, y:float, z:float) -> None:
        """Add to the entity's velocity (entityId:int, x,y,z)

        Values are small: 1 is roughly 20 blocks a second, so 0.5 is already a
        decent jump. Floats, not ints -- integers only give "still" or "launched".
        """
        self.conn.send(self.pkg + b".addForce", ID, x, y, z)

    def setting(self, setting, status) -> None:
        """Set a player setting (setting, status). keys: autojump"""
        self.conn.send(self.pkg + b".setting", setting, 1 if bool(status) else 0)

class CmdEntity(CmdPositioner):
    """Methods for entities"""
    def __init__(self, connection):
        CmdPositioner.__init__(self, connection, b"entity")
        
    def getName(self, ID):
        """Get the list name of the player with entity id => [name:str]
        
        Also can be used to find name of entity if entity is not a player."""
        return self.conn.sendReceive(b"entity.getName", ID)

    def remove(self, ID) -> int:
        """Remove an entity, undoing a spawnEntity (entityId:int) => id:int

        Without this anything spawned was permanent, so a script that spawned
        in a loop left the world full of animals. The server refuses to remove
        a player, and says so, which raises RequestError here.
        """
        return int(self.conn.sendReceive(b"entity.remove", ID))

    def setName(self, ID, name:str) -> None:
        """Put a name above a creature (id,name). An empty name takes it away."""
        self.conn.send(b"entity.setName", ID, encode_line(name))

    def setStay(self, ID, stay:bool=True) -> None:
        """Keep a creature from vanishing when nobody is near, as fish and monsters do"""
        self.conn.send(b"entity.setStay", ID, "true" if stay else "false")

    def setStill(self, ID, still:bool=True) -> None:
        """Make a creature stand where it is, like a statue"""
        self.conn.send(b"entity.setStill", ID, "true" if still else "false")

    def setBaby(self, ID, baby:bool=True) -> None:
        """Make an animal or villager young, or with False grown up"""
        self.conn.send(b"entity.setBaby", ID, "true" if baby else "false")

    def setProfession(self, ID, profession:str, level:int=2) -> None:
        """Give a villager a job (id,"FARMER",[level 1 to 5])"""
        self.conn.send(b"entity.setProfession", ID, profession, level)

    def setItem(self, ID, where:str, item:str, amount:int=1) -> None:
        """Give a creature or player something to hold or wear (id,where,item)

        where is HAND, OFF_HAND, HEAD, CHEST, LEGS or FEET, for example
        setItem(id, "HEAD", "DIAMOND_HELMET"). A player keeps what was there
        before. With the id of an item frame it fills the frame.
        """
        self.conn.send(b"entity.setItem", ID, where, item, amount)


class CmdPlayer(CmdPositioner):
    """Methods for the host player"""
    def __init__(self, connection, playerId):
        CmdPositioner.__init__(self, connection,  b"player")
        self.conn = connection
        self.playerId=playerId

    def getPos(self) -> Vec3:
        return CmdPositioner.getPos(self, self.playerId)
    def setPos(self, x:float, y:float, z:float) -> None:
        return CmdPositioner.setPos(self, self.playerId, x, y, z)
    def getTilePos(self) -> Vec3:
        return CmdPositioner.getTilePos(self, self.playerId)
    def setTilePos(self, x:int, y:int, z:int) -> None:
        return CmdPositioner.setTilePos(self, self.playerId, x, y, z)

    def getAbsPos(self) -> Vec3:
        """Player position in real world coordinates => Vec3

        Unlike getPos, this ignores the server's `location` setting, so it is
        the position F3 shows even on a server whose coordinates are RELATIVE
        to the spawn point.

        FruitJuice 0.5.4 and older answer with Java's Location.toString(),
        "Location{world=...,x=1.5,y=64.0,z=2.5,pitch=...,yaw=...}", rather
        than x,y,z. Both shapes are read here, so this works either way.
        """
        s = self.conn.sendReceive(self.pkg + b".getAbsPos", self.playerId)
        if s.startswith("Location{"):
            found = dict(re.findall(r"\b([xyz])=(-?[0-9.]+(?:[eE]-?[0-9]+)?)", s))
            return Vec3(float(found["x"]), float(found["y"]), float(found["z"]))
        return Vec3(*list(map(float, s.split(","))))

    def setAbsPos(self, x:float, y:float, z:float) -> None:
        """Move the player to real world coordinates (x,y,z)

        The counterpart of getAbsPos: ignores the `location` setting, and keeps
        the way the player is facing.
        """
        self.conn.send(self.pkg + b".setAbsPos", self.playerId, x, y, z)

    def getDirection(self) -> Vec3:
        return CmdPositioner.getDirection(self, self.playerId)
    def setDirection(self, x:float, y:float, z:float) -> None:
        return CmdPositioner.setDirection(self, self.playerId, x, y, z)
    def getRotation(self) -> float:
        return CmdPositioner.getRotation(self, self.playerId)
    def setRotation(self, yaw) -> None:
        return CmdPositioner.setRotation(self, self.playerId, yaw)
    def getPitch(self) -> float:
        return CmdPositioner.getPitch(self, self.playerId)
    def setPitch(self, pitch) -> None:
        return CmdPositioner.setPitch(self, self.playerId, pitch)
    def addForce(self, x:float, y:float, z:float) -> None:
        return CmdPositioner.addForce(self, self.playerId, x, y, z)

    def getWorld(self) -> str:
        """The name of the world the player is in => str

        Not necessarily the world this session builds in: setWorld moves the
        session, not the player, so a player who walked through a portal is in
        world_nether while blocks still land in world until the script follows:

            mc.setWorld(mc.player.getWorld())
        """
        return self.conn.sendReceive(self.pkg + b".getWorld", self.playerId)

    def setPlayer(self, name:str) -> None:
        """Attach this session to the named player (name:str)

        After this, player commands act on that player. It is the other way of
        choosing a player, beside Minecraft.create(playerName=...), which sends
        the player's entity id with every command instead. The two would fight,
        so this also forgets any id given to create(): from here on mc.player
        follows whoever the session is attached to.

        The server answers nothing when it works, and keeps the current player
        when nobody has that name. With nobody online at all it replies Fail,
        which surfaces as a RequestError on the next command that reads a reply.
        """
        self.conn.send(self.pkg + b".setPlayer", name)
        self.playerId = []

    def getFoodLevel(self) -> int:
        return int(self.conn.sendReceive(self.pkg + b".getFoodLevel", self.playerId))
    
    def setFoodLevel(self, foodLevel:int) -> None:
        self.conn.send(self.pkg + b".setFoodLevel", self.playerId, foodLevel)
        
    def getHealth(self) -> float:
        return float(self.conn.sendReceive(self.pkg + b".getHealth", self.playerId))
    
    def setHealth(self, health:float) -> None:
        self.conn.send(self.pkg + b".setHealth", self.playerId, health)
    
    def sendTitle(self, title:str, subTitle:str="", fadeIn:int=10, stay:int=70, fadeOut:int=20) -> None:
        self.conn.send(self.pkg + b".sendTitle", self.playerId, encode_line(title), encode_line(subTitle), fadeIn, stay, fadeOut)
 
class CmdPlayerEntity(CmdPlayer):
    """ use entity to build a player """
    def __init__(self, connection,playerId):
        CmdPositioner.__init__(self, connection,  b"entity")
        self.conn = connection
        self.playerId=playerId
        
    def getPos(self):
            return CmdPositioner.getPos(self, self.playerId)

class CmdCamera:
    def __init__(self, connection):
        self.conn = connection

    def setNormal(self, *args) -> None:
        """Set camera mode to normal Minecraft view ([entityId])"""
        self.conn.send(b"camera.mode.setNormal", args)

    def setFixed(self) -> None:
        """Set camera mode to fixed view"""
        self.conn.send(b"camera.mode.setFixed")

    def setFollow(self, *args) -> None:
        """Set camera mode to follow an entity ([entityId])"""
        self.conn.send(b"camera.mode.setFollow", args)

    def setPos(self, x:float, y:float, z:float) -> None:
        """Set camera entity position (x,y,z)"""
        self.conn.send(b"camera.setPos", x, y, z)


class CmdEvents:
    """Events"""
    def __init__(self, connection):
        self.conn = connection

    def clearAll(self):
        """Clear all old events"""
        self.conn.send(b"events.clear")

    def pollBlockHits(self):
        """Only triggered by sword => [BlockEvent]"""
        s = self.conn.sendReceive(b"events.block.hits")
        events = [e for e in s.split("|") if e]
        return [BlockEvent.Hit(*list(map(int, e.split(",")))) for e in events]

    def pollArrowHits(self):
        """Only triggered by sword => [BlockEvent]"""
        s = self.conn.sendReceive(b"events.arrow.hits")
        events = [e for e in s.split("|") if e]
        return [ArrowHitEvent.Hit(*list(map(int, e.split(",")))) for e in events]
    
    def pollChatPosts(self):
        """Triggered by posts to chat => [ChatEvent]"""
        s = self.conn.sendReceive(b"events.chat.posts")
        # Posts are separated by "|", which people also type. Only one followed
        # by "<entity id>," starts a new post; splitting on every one made
        # "yes|no" raise ValueError in whatever script was listening.
        events = [e for e in re.split(r"\|(?=\d+,)", s) if e]
        return [ChatEvent.Post(int(e[:e.find(",")]), e[e.find(",") + 1:]) for e in events]


def encode_line(text) -> str:
    """One line of a sign or title, with only what would break it escaped.

    The protocol splits on commas, so "Sit, please" used to arrive as two lines
    and push the last one off the sign. A % is escaped only where the server
    would take it for an escape, so ordinary text goes out as it always did.
    """
    s = re.sub(r"%(?=[0-9A-Fa-f]{2})", "%25", str(text))
    return s.replace(",", "%2C").replace("\r", "").replace("\n", " ")


def reshape_blocks(names, xs, ys, zs):
    """The server's flat block list into [y][x][z], which is the order it uses.

    Kept out of the Minecraft class so it can be tested without a server: the
    whole bug was in the arithmetic, and the arithmetic needs no socket.
    """
    if len(names) != xs * ys * zs:
        # `warn` here is this package's logger, not warnings.warn: the
        # `from .logger import *` above shadows it. That is worth knowing
        # before writing a test that waits for a warning which never arrives.
        warn("getBlocks: expected %d blocks, got %d" % (xs * ys * zs, len(names)))
    out, k = [], 0
    for _ in range(ys):
        slab = []
        for _ in range(xs):
            slab.append(names[k:k + zs])
            k += zs
        out.append(slab)
    return out



class Minecraft:
    """The main class to interact with a running instance of Minecraft Pi."""
    def __init__(self, connection, playerId):
        self.conn = connection
        self._spawned = []

        self.camera = CmdCamera(connection)
        self.entity = CmdEntity(connection)
        self.cmdplayer = CmdPlayer(connection,playerId)

        # not sure why mcpi_e did this, but it doesn't work with empty playerIds
        #self.player = CmdPlayerEntity(connection,playerId)
        self.player = CmdPlayer(connection,playerId)

        self.events = CmdEvents(connection)
        self.playerId = playerId
        self.settings = settings

    def getBlock(self, x:int, y:int, z:int) -> str:
        """Get block (x,y,z) => material name such as OAK_STAIRS"""
        return self.conn.sendReceive(b"world.getBlock", x, y, z)

    def getBlockData(self, x, y=None, z=None, parse: bool = True) -> dict:
        """Get a block's material and state (x,y,z) => dict

        Takes either three coordinates or one Vec3/Coord. Returns a dict with
        the coordinates, the material, and whatever state applies to that block
        type. For an east-facing oak stair:

            {"x": 0, "y": 64, "z": 0, "material": "OAK_STAIRS",
             "facing": "east", "half": "bottom", "shape": "straight"}

        With parse=False the state is left as one string under "state".

        Needs FruitJuice 0.4.0 or newer; older servers reply that
        world.getBlockData is not supported, which raises RequestError.
        """
        if y is None and z is None:
            x, y, z = (x.x, x.y, x.z) if hasattr(x, "x") else tuple(x)

        data = {"x": x, "y": y, "z": z}
        raw = self.conn.sendReceive(b"world.getBlockData", x, y, z).strip()
        if not raw:
            return data

        # The server sends BlockData.getAsString(), e.g.
        #   minecraft:oak_stairs[facing=east,half=bottom,shape=straight]
        # Note the commas live inside the brackets, so this cannot be split on
        # commas the way getBlocks() is.
        attrs = ""
        if raw.endswith("]") and "[" in raw:
            raw, _, rest = raw.partition("[")
            attrs = rest[:-1]

        data["material"] = raw.split(":")[-1].upper()

        if parse:
            for pair in filter(None, attrs.split(",")):
                key, _, value = pair.partition("=")
                data[key] = value
        else:
            data["state"] = attrs

        return data

    def getBlocks(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int) -> list:
        """A cuboid of blocks, as nested lists indexed [y][x][z].

        The order is the server's, and it is not the obvious one: FruitJuice
        walks the cuboid with Y outermost, then X, then Z. So the flat reply is
        a stack of horizontal slabs, each slab a set of rows running east, each
        row running south.

        This used to reshape into slabs of xSize * ySize, which is the right
        SIZE only when the cuboid happens to be as tall as it is deep. Any
        other shape silently came back scrambled -- every block was a real
        block from somewhere in the box, just not from where you thought, so
        nothing looked wrong until the answer was checked against a place
        somebody could actually stand.
        """
        blocks = self.conn.sendReceive(b"world.getBlocks", x1, y1, z1, x2, y2, z2)
        return reshape_blocks(blocks.split(","),
                              abs(x1 - x2) + 1, abs(y1 - y2) + 1, abs(z1 - z2) + 1)

    def getBlocksData(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int) -> list:
        """A cuboid of blocks with their states, as nested lists indexed [y][x][z].

        Like getBlocks, but "OAK_STAIRS[facing=east;half=top;...]" rather than
        "OAK_STAIRS". That is how setBlock and setBlocks take them, so a build
        can be read here and put down again somewhere else, facing the right
        way. Needs FruitJuice 0.5.8.
        """
        reply = self.conn.sendReceive(b"world.getBlocksData", x1, y1, z1, x2, y2, z2)
        kinds, _, which = reply.partition("/")
        kinds = kinds.split("|")
        return reshape_blocks([kinds[int(i)] for i in which.split(",")],
                              abs(x1 - x2) + 1, abs(y1 - y2) + 1, abs(z1 - z2) + 1)

    # DIRECTION: NORTH SOUTH EAST WEST
    # FACE: FLOOR, CEILING, WALL
    def setBlock(self, x:int, y:int, z:int, block:str,
                 direction:str=None, face:str=None) -> None:
        """Set a block (x,y,z,block,[direction],[face])

        direction is a facing such as "NORTH"; leave it out to let minecraft
        pick, which is almost always what you want. This used to default to
        "WEST", which forced every stair, furnace and chest to face west.

        Beds, doors and tall plants fill both of the blocks they occupy; the
        server handles that, so only give the position of the lower or foot half.
        """
        args = [x, y, z, block]
        if direction is not None:
            args.append(direction)
            if face is not None:
                args.append(face)
        self.conn.send(b"world.setBlock", *args)

    def setBlocks(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int, block) -> None: 
        """Set a cuboid of blocks (x1,y1,z1,x2,y2,z2,id,[data])"""
        self.conn.send(b"world.setBlocks", x1, y1, z1, x2, y2, z2, block)

    def buildVoxels(self, voxels, block=None, palette=None, origin=None,
                    chunk:int=512, blocks_per_second:int=25000) -> int:
        """Place a lot of blocks at once. Returns the number of commands sent.

        This is the front door for every "real data -> blocks" example: a
        heightmap, a voxelised STL, a crystal lattice, a protein. All of them
        end up with a few hundred thousand coordinates, and sending one
        setBlock each is slow enough to be the whole experience.

        Instead the shape is split into maximal boxes and each box is filled
        with one world.setBlocks. Real data is mostly large uniform regions, so
        this usually turns hundreds of thousands of commands into thousands.

        `voxels` may be:

          - a 3D numpy array, where 0 is empty and any other value is a block.
            With `block=` given, every non-zero cell is that block. With
            `palette=` given, cell value i means palette[i - 1].
          - an iterable of (x, y, z), all placed as `block`.
          - an iterable of (x, y, z, material), each placed as its own material.

        `origin` is where the lowest corner lands, defaulting to the player's
        position, so a build appears where you are standing rather than at
        0,0,0. Coordinates are relative to it.

        Nothing here reads a reply: setBlock and setBlocks answer nothing, so
        the whole build is one-way and there is no round trip per block.

        `blocks_per_second` paces the send so the server can keep up. The
        server places blocks on its main thread -- the one running the game --
        and a build sent faster than it can absorb stalls that thread until
        Paper's watchdog concludes it has hung and stops the server.

        The default is deliberately modest, because the limit in practice is
        not the block writes but the CHUNK LOADING they force. Building into
        terrain the server has never generated makes the main thread block on
        generation, and a Raspberry Pi generating several hundred fresh chunks
        while also placing blocks is what the watchdog notices. Raise it freely
        on better hardware, or when building somewhere already explored; pass 0
        to send as fast as the socket allows.

        Two things help more than raising it: build where the world already
        exists, and build a big shape in pieces rather than all at once.
        """
        import numpy as np
        from . import voxel

        if isinstance(voxels, np.ndarray):
            array = voxels
            if array.ndim != 3:
                raise ValueError("a voxel array must be 3D (x, y, z), got %dD"
                                 % array.ndim)
            if palette is None:
                # Every non-zero cell is the same block, so flatten to labels of
                # 1 and let the single material stand in for the palette.
                array = (array != 0).astype(np.int32)
                pal = [None]
            else:
                array = array.astype(np.int32)
                pal = list(palette)
            offset = (0, 0, 0)
        else:
            array, pal, offset = voxel.to_array(voxels)

        if array.size == 0:
            return 0

        if origin is None:
            p = self.player.getTilePos()
            origin = (p.x, p.y, p.z)
        ox, oy, oz = (int(origin[0]) + offset[0],
                      int(origin[1]) + offset[1],
                      int(origin[2]) + offset[2])

        # Paced by BLOCKS, not by commands.
        #
        # The server does this work on its main thread, the one that also runs
        # the game. One world.setBlocks filling a 10,000-block cuboid costs it
        # far more than one filling ten, so counting commands measures the
        # wrong thing entirely.
        #
        # Sending 768,000 blocks as fast as the socket would take them -- 1.2
        # seconds -- stalled the main thread long enough for Paper's watchdog
        # to decide the server had hung, and it killed it. Not a hypothetical:
        # that is how this limit came to be here.
        #
        # blocks_per_second=0 removes the limit, for a server that can take it.
        budget = blocks_per_second
        sent = 0
        placed = 0
        batch = []
        batch_blocks = 0
        started = time.time()

        for name, args in voxel.commands_for(array, pal, (ox, oy, oz), block):
            batch.append(self.conn.build(name, *args))
            if name == b"world.setBlocks":
                x1, y1, z1, x2, y2, z2 = args[:6]
                blocks = (abs(x2 - x1) + 1) * (abs(y2 - y1) + 1) * (abs(z2 - z1) + 1)
            else:
                blocks = 1
            placed += blocks
            batch_blocks += blocks

            # Also stop at a second's worth of blocks: a few hundred commands
            # can be a few hundred MILLION blocks, all landing in one tick.
            if len(batch) >= chunk or (budget and batch_blocks >= budget):
                self.conn.sendBatch(batch, chunk=chunk)
                sent += len(batch)
                batch = []
                batch_blocks = 0
                if budget:
                    # How far ahead of the budget we are, and wait it out.
                    ahead = placed / float(budget) - (time.time() - started)
                    if ahead > 0:
                        time.sleep(ahead)

        if batch:
            self.conn.sendBatch(batch, chunk=chunk)
            sent += len(batch)

        return sent

    def getBlockTypes(self) -> list:
        """Every material this server can place => [name:str]

        Read from the server, so it is right for its Minecraft version and
        leaves out items that are not blocks. Prefer it to a hardcoded list.
        """
        return [b for b in self.conn.sendReceive(b"world.getBlockTypes").split(",") if b]

    def getEntityTypes(self) -> list:
        """Spawnable entity types => [(id, name)]

        id is the old numeric id where the type has one, and otherwise its name:
        anything added since 1.13 (warden, allay, camel) has no number. Either
        is accepted by spawnEntity.
        """
        types = []
        for pair in self.conn.sendReceive(b"world.getEntityTypes").split("|"):
            if pair:
                id_, _, name = pair.partition(",")
                types.append((int(id_) if id_.lstrip("-").isdigit() else id_, name))
        return types

    def getWorlds(self) -> list:
        """The names of every world on the server => [name:str]

        For example ["world", "world_nether", "world_the_end"]. The names come
        from the server's folders, so they are not always those three.
        """
        return [w for w in self.conn.sendReceive(b"world.getWorlds").split("|") if w]

    def getCurrentWorld(self) -> str:
        """The name of the world this session is building in => str"""
        return self.conn.sendReceive(b"world.getCurrentWorld")

    def setWorld(self, name:str) -> str:
        """Build in another world from now on (name:str) => name:str

        Every session starts in the server's first world. This moves only the
        session, not any player: every later coordinate is read in the new
        world, while people carry on playing wherever they are. An unknown name
        raises RequestError; getWorlds() lists the real ones.
        """
        return self.conn.sendReceive(b"world.setWorld", name)

    def getHeight(self, x:int, z:int) -> int:
        """Get the height of the world (x,z) => int

        The y of the highest block in that column. This used to return the
        reply as a string ("64"), so getHeight(x, z) + 1 raised TypeError.
        """
        return int(self.conn.sendReceive(b"world.getHeight", x, z))

    def getPlayerEntityIds(self) -> list:
        """Get the entity ids of the connected players => [id:int]"""
        ids = self.conn.sendReceive(b"world.getPlayerIds")
        return list(map(int, ids.split("|")))

    def postToChat(self, *msg) -> None:
        """Post a message to the game chat"""
        self.conn.send(b"chat.post", msg)
        
    # TODO：Modify into a py file to process sign
    def setSign(self, x:int, y:int, z:int, signType:str, signDir:int, line1:str="", line2:str="", line3:str="", line4:str="") -> None:
        minecraftSignsType = ["SPRUCE_SIGN","ACACIA_SIGN","BIRCH_SIGN","DARK_OAK_SIGN","JUNGLE_SIGN","OAK_SIGN"]
        
        # ["SPRUCE_WALL_SIGN","ACACIA_WALL_SIGN","BIRCH_WALL_SIGN","DARK_OAK_WALL_SIGN","JUNGLE_WALL_SIGN","OAK_WALL_SIGN"]
        minecraftSignsDir = {0:'SOUTH',
                             1:'SOUTH_SOUTH_WEST',
                             2:'SOUTH_WEST',
                             3:'WEST_SOUTH_WEST',
                             4:'WEST',
                             5:'WEST_NORTH_WEST',
                             6:'NORTH_WEST',
                             7:'NORTH_NORTH_WEST',
                             8:'NORTH',
                             9:'NORTH_NORTH_EAST',
                             10:'NORTH_EAST',
                             11:'EAST_NORTH_EAST',
                             12:'EAST',
                             13:'EAST_SOUTH_EAST',
                             14:'SOUTH_EAST',
                             15:'SOUTH_SOUTH_EAST'
                             }
        
        if type(signDir) == int:
            if 0 <= signDir < 16:
                signDir = minecraftSignsDir.get(signDir)
        elif type(signDir) == str:
            for k,v in minecraftSignsDir.items():
                if signDir == v:
                    break
            else:
                signDir = minecraftSignsDir.get(0)
            
        signType = signType.upper()
        if signType not in minecraftSignsType: raise Exception("Sign name error")
        self.conn.send(b"world.setSign", x, y, z , signType, signDir,
                       *map(encode_line, (line1, line2, line3, line4)))
    
    def setWallSign(self, x:int, y:int, z:int, signType:str, signDir:int, line1="",line2="",line3="",line4="") -> None:
        minecraftSignsType = ["SPRUCE_WALL_SIGN","ACACIA_WALL_SIGN","BIRCH_WALL_SIGN","DARK_OAK_WALL_SIGN","JUNGLE_WALL_SIGN","OAK_WALL_SIGN"]
        
        minecraftSignsDir = {0:'SOUTH',
                             1:'WEST',
                             2:'NORTH',
                             3:'EAST'}
        
        if type(signDir) == int:
            if 0 <= signDir < 4:
                signDir = minecraftSignsDir.get(signDir)
        elif type(signDir) == str:
            for k,v in minecraftSignsDir.items():
                if signDir == v:
                    break
            else:
                signDir = minecraftSignsDir.get(0)
            
        signType = signType.upper()
        if signType not in minecraftSignsType: raise Exception("Sign name error")
        self.conn.send(b"world.setWallSign", x, y, z , signType, signDir,
                       *map(encode_line, (line1, line2, line3, line4)))
        
    def getSign(self, x:int, y:int, z:int) -> list:
        """The four lines on the front of a sign (x,y,z) => [str, str, str, str]

        Raises RequestError if the block is not a sign. Needs FruitJuice 0.5.8.
        """
        return [unquote(line) for line in self.conn.sendReceive(b"world.getSign", x, y, z).split(",")]

    def setContainerItem(self, x:int, y:int, z:int, slot:int, item:str, amount:int=1) -> None:
        """Put an item in one slot of a chest, barrel, furnace, shelf... (x,y,z,slot,item,[amount])

        Slots count from 0, left to right and top to bottom. "AIR" empties one.
        Each half of a double chest has its own 0 to 26. Needs FruitJuice 0.5.7.
        """
        self.conn.send(b"world.setContainerItem", x, y, z, slot, item, amount)

    def getContainer(self, x:int, y:int, z:int) -> dict:
        """What is in a chest, barrel, shelf... (x,y,z) => {slot: (item, amount)}

        Slots that are empty are left out. Needs FruitJuice 0.5.7.
        """
        contents = {}
        for entry in self.conn.sendReceive(b"world.getContainer", x, y, z).split("|")[1:]:
            slot, item, amount = entry.split(",")
            contents[int(slot)] = (item, int(amount))
        return contents

    def setBook(self, x:int, y:int, z:int, slot:int, title:str, author:str, pages) -> None:
        """Put a written book in a container (x,y,z,slot,title,author,[page, page...])

        On a lectern the slot is 0. Pages may hold commas and line breaks. The
        game allows 32 characters of title, 100 pages and 1023 characters a
        page, but a page shows only about 14 short lines: read it in the game
        before trusting that the end is visible. Needs FruitJuice 0.5.7.
        """
        if isinstance(pages, str):
            pages = [pages]
        # Percent-encoded, because the protocol splits on commas and line breaks.
        text = [quote(str(s), safe=" ") for s in (title, author, *pages)]
        self.conn.send(b"world.setBook", x, y, z, slot, text)

    def setPicture(self, x:int, y:int, z:int, facing:str, picture, wide:int=1, high:int=1,
                   locked:bool=True) -> None:
        """Hang a picture on a wall (x,y,z,facing,picture,[wide,high,locked])

        For example, on a wall whose front you see looking north:
            mc.setPicture(0, 70, 0, "SOUTH", "cat.png", 3, 2)

        x,y,z is where its top left corner hangs, in the empty space in front
        of the wall. facing is the way the picture looks: away from the wall.
        It covers wide by high blocks, and is stretched to fit. There must be a
        solid block behind every part. Hanging another picture in the same
        place replaces the first.

        Nobody can knock the picture down, unless locked is False. To take one
        down, hang it again with locked=False and break it.

        picture is the name of an image file, or a Pillow image; both need the
        Pillow package. Without it, picture can be a list of rows, each a list
        of (red, green, blue) from 0 to 255: 128 dots for each block. The game
        shows the nearest of the few colours a map has. Needs FruitJuice 0.5.9.
        """
        facing = str(facing).upper()
        # The way to go, along the wall, from the left of the picture to the right.
        right = {"NORTH": (-1, 0), "SOUTH": (1, 0), "EAST": (0, -1), "WEST": (0, 1), "UP": (0, 0), "DOWN": (0, 0)}
        if facing not in right:
            raise ValueError("facing must be NORTH, SOUTH, EAST, WEST, UP or DOWN, not " + facing)
        if wide < 1 or high < 1:
            raise ValueError("a picture is at least 1 block wide and high")
        if facing in ("UP", "DOWN") and (wide, high) != (1, 1):
            raise ValueError("a picture on a floor or ceiling is one block")
        w, h = 128 * wide, 128 * high
        if isinstance(picture, (str, bytes)) or hasattr(picture, "__fspath__"):
            try:
                from PIL import Image
            except ImportError:
                raise ImportError("showing an image file needs Pillow: pip install pillow") from None
            with Image.open(picture) as opened:
                picture = opened.convert("RGBA")
        if hasattr(picture, "convert") and hasattr(picture, "tobytes"):
            if picture.mode != "RGB":
                # See-through parts become white rather than whatever colour hides there.
                picture = picture.convert("RGBA")
                white = picture.copy()
                white.paste((255, 255, 255, 255), (0, 0) + picture.size)
                white.alpha_composite(picture)
                picture = white.convert("RGB")
            if picture.size != (w, h):
                picture = picture.resize((w, h))
            data = picture.tobytes()
        else:
            rows = [bytes(int(c) for dot in row for c in dot) for row in picture]
            if len(rows) != h or any(len(row) != 3 * w for row in rows):
                raise ValueError("the picture must be " + str(h) + " rows of " + str(w) + " dots of (red, green, blue)")
            data = b"".join(rows)
        dx, dz = right[facing]
        for j in range(high):
            for i in range(wide):
                tile = b"".join(data[3 * (w * (128 * j + r) + 128 * i):][:384] for r in range(128))
                self.conn.send(b"world.setPicture", x + i * dx, y - j, z + i * dz, facing, b64encode(tile).decode(),
                               "true" if locked else "false")

    def getEntities(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int, entityType:str="") -> list:
        """Everything alive or lying about in a region => [(id, type, Vec3)]

        For example getEntities(0, 60, 0, 50, 90, 50, "VILLAGER"). Without a type
        it is all of them, including players, item frames and dropped items. The
        most is 128 by 128 blocks at a time.

        The ids work with mc.entity until this connection closes. The server
        holds up to 64 chunks for that, so when searching a large place, deal
        with each part before moving to the next. Needs FruitJuice 0.5.8.
        """
        args = [x1, y1, z1, x2, y2, z2] + ([entityType] if entityType else [])
        found = []
        for entry in self.conn.sendReceive(b"world.getEntities", *args).split("|"):
            if entry:
                id_, type_, x, y, z = entry.split(",")
                found.append((int(id_), type_, Vec3(float(x), float(y), float(z))))
        return found

    def spawnEntity(self, x:float, y:float, z:float, entityID, name:str="", stay:bool=False) -> int:
        """Make a creature or thing appear (x,y,z,"PIG",[name,stay]) => id:int

        With whole numbers it appears at the corner of the block, and with a
        fraction exactly there: 10.5, 64, 10.5 is the middle (FruitJuice 0.5.10).
        name floats above it. stay=True keeps it from vanishing when nobody is
        near. More can be set with the id: see mc.entity.setItem, setProfession,
        setBaby and setStill.
        """
        ID = int(self.conn.sendReceive(b"world.spawnEntity", x, y, z, entityID))
        if ID > 0:                  # Bedrock may give no number, and says -1
            self._spawned.append(ID)
        if name:
            self.entity.setName(ID, name)
        if stay:
            self.entity.setStay(ID)
        return ID

    def getFrames(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int) -> list:
        """The item frames in a region => [(id, item, facing, locked, Vec3)]

        item is "AIR" for an empty frame. mc.entity.setItem fills one. Needs
        FruitJuice 0.5.10.
        """
        found = []
        for entry in self.conn.sendReceive(b"world.getFrames", x1, y1, z1, x2, y2, z2).split("|"):
            if entry:
                ID, x, y, z, facing, item, locked = entry.split(",")
                found.append((int(ID), item, facing, locked == "true", Vec3(int(x), int(y), int(z))))
        return found

    def getBook(self, x:int, y:int, z:int, slot:int=0) -> tuple:
        """Read a book in a container or on a lectern (x,y,z,[slot]) => (title, author, [page, page...])

        Needs FruitJuice 0.5.10.
        """
        text = [unquote(t) for t in self.conn.sendReceive(b"world.getBook", x, y, z, slot).split(",")]
        return text[0], text[1], text[2:]

    def keepAwake(self, x1:int, z1:int, x2:int=None, z2:int=None) -> None:
        """Keep a place running with no player near (x1,z1,[x2,z2])

        Redstone, hoppers, carts and creatures normally stop when everybody has
        left. This keeps the ground between two corners going until the program
        ends or calls letSleep(). At most 128 by 128 blocks. Needs FruitJuice
        0.5.10.
        """
        self.conn.send(b"world.keepAwake", x1, z1, x1 if x2 is None else x2, z1 if z2 is None else z2)

    def letSleep(self) -> None:
        """End keepAwake"""
        self.conn.send(b"world.letSleep")

    def settle(self, x1:int, y1:int, z1:int, x2:int, y2:int, z2:int) -> int:
        """Let a region settle as if it had been built by hand => blocks touched

        setBlock does not tell the blocks around it. After this, fences and
        panes join, stairs turn corners, and water and sand move. Whatever
        cannot stay, such as a torch with nothing behind it, falls off. Water
        and sand move only where a player is near or keepAwake is on. At most
        131072 blocks at a time. Needs FruitJuice 0.5.10.
        """
        return int(self.conn.sendReceive(b"world.settle", x1, y1, z1, x2, y2, z2))

    def setTime(self, time) -> None:
        """Set the time of day: "sunrise", "morning", "day", "noon", "sunset", "night", "midnight" or 0 to 24000

        Needs FruitJuice 0.5.10.
        """
        self.conn.send(b"world.setTime", time)

    def getTime(self) -> int:
        """The time of day => 0 (morning) to 23999"""
        return int(self.conn.sendReceive(b"world.getTime"))

    def setWeather(self, kind:str, seconds:float=600) -> None:
        """Set the weather ("clear", "rain" or "thunder", [seconds]). Needs FruitJuice 0.5.10."""
        self.conn.send(b"world.setWeather", kind, seconds)

    def playSound(self, x:float, y:float, z:float, sound:str, volume:float=1, pitch:float=1) -> None:
        """Play a sound somewhere (x,y,z,sound,[volume,pitch])

        For example "block.bell.use" or "entity.cat.ambient": the names are
        those of the game's own /playsound. pitch is 0.5 (low) to 2 (high).
        Needs FruitJuice 0.5.10.
        """
        self.conn.send(b"world.playSound", x, y, z, sound, volume, pitch)

    def spawnParticle(self, x:float, y:float, z:float, particle:str, count:int=20, spread:float=0.5) -> None:
        """Show particles (x,y,z,"HEART",[count,spread in blocks]): HEART, FLAME, NOTE, CLOUD...

        Needs FruitJuice 0.5.10.
        """
        self.conn.send(b"world.spawnParticle", x, y, z, particle, count, spread)

    def _onBedrock(self, *command) -> bool:
        """Bedrock removes by description, and has no way to list what is there.
        FruitJuice lists, and removes by number. => False when it is FruitJuice"""
        try:
            self.conn.sendReceive(*command)
            return True
        except RequestError as e:
            if "is not supported" not in str(e) or "in Bedrock" in str(e):
                raise
            return False

    def _removeAll(self, ids) -> None:
        for i in ids:
            try:
                self.entity.remove(i)
            except RequestError:
                pass                # gone already

    def removeEntities(self, x:float, y:float, z:float, distance:float, entityType) -> None:
        """Remove everything of one type within a distance, up to 50 blocks

        For example removeEntities(*mc.player.getPos(), 20, "COW"). That is all of
        them, including anybody's pets, but never players. In Bedrock they are
        killed, so they may leave things behind. Needs FruitJuice 0.5.8, or the
        Pyncraft app 0.7.2.
        """
        kind = str(getattr(entityType, "id", entityType)).strip()
        if not 0 <= distance <= 50:
            raise ValueError("the distance has to be from 0 to 50 blocks")
        if kind.lower() in ("", "player", "minecraft:player"):
            raise ValueError("say what to remove, which cannot be players")
        if self._onBedrock(b"world.removeEntities", x, y, z, distance, kind):
            return
        here = (x, y, z)
        low, high = [math.floor(v - distance) for v in here], [math.floor(v + distance) for v in here]
        self._removeAll([i for i, _, at in self.getEntities(*low, *high, kind)
                         if math.dist((at.x, at.y, at.z), here) <= distance])

    def removeSpawned(self) -> None:
        """Remove everything that spawnEntity made

        On a FruitJuice server that is since this script connected. In Bedrock it
        is also what you spawned before, wherever the world is loaded.
        """
        if not self._onBedrock(b"world.removeSpawned"):
            ids, self._spawned = self._spawned, []
            self._removeAll(ids)
    
    def createExplosion(self, x:int, y:int, z:int, power:int=4) -> None:
        self.conn.send(b"world.createExplosion", x, y, z, power)

    def getPlayerEntityId(self, name:str) -> int:
        """Get the entity id of the named player => [id:int]"""
        return int(self.conn.sendReceive(b"world.getPlayerId", name))

    def setting(self, setting, status):
        """Set a world setting (setting, status). keys: world_immutable, nametags_visible"""
        self.conn.send(b"world.setting", setting, 1 if bool(status) else 0)

    @staticmethod
    def create(address = "localhost", port = 4711, playerName = ""):
        #return Minecraft(Connection(address, port))


        log("Running Python version:"+sys.version)
        conn=Connection(address, port)
        playerId = []
        if playerName != "":
           playerId = int(conn.sendReceive(b"world.getPlayerId", playerName))
           log("get {} playerid={}".format(playerName, playerId))

        return Minecraft(conn,playerId)

if __name__ == "__main__":
    mc = Minecraft.create()
    mc.postToChat("Hello, Minecraft!")
