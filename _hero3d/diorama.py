"""Cut-section diorama for the interactive hero (three.js), with baked lighting.

A 34 x 34 x 24 m block of the world. Surface: city with a crossing (back-left), forest
(front-left), snowy forest (front-right) and an industrial site whose haul road leads into the mine
(back-right). One cut face per underground world: the mine decline and drift (right face), a natural
cave (front face) and a subway station with the stairs back up to the city (left face); the back face
shows the utilities under the industrial site (gallery, shaft, oil well down to a reservoir pocket).

Look (after aakapatel.com): photo textures (Poly Haven, CC0) blended by noisy splat maps so the
environments fade into each other, wavy rock strata on the cut faces, and all lighting baked by
Cycles into texture atlases. The browser then draws unlit textured meshes; only Spot is lit live.

  blender -b --factory-startup --python diorama.py -- OUT_DIR [--poster] [--samples N] [--size PX]

Writes OUT_DIR/world.glb, spot.glb, scene.json (route, objects, areas, environments,
keyframes, lights) and assets.js (same assets, inlined for file:// previews).
"""
import itertools
import json
import math
import os
import random
import re
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bake  # noqa: E402
import kit  # noqa: E402
import ind  # noqa: E402
import look  # noqa: E402
import spot  # noqa: E402
import terrain as T  # noqa: E402
import world as W  # noqa: E402
from kit import box, cyl, ico  # noqa: E402
from terrain import B, BZ, natural_w, snow_w, terrain_h  # noqa: E402

KENNEY = os.path.join(HERE, "kenney")
BAKED = os.path.join(HERE, "_baked")      # the atlases (kept for inspection; also packed into world.glb)
Z_AREA, Z_ENV, Z_WORLD = 7.0, 10.5, 14.0
SCALE = {"nature-kit": 3.2, "furniture-kit": 1.9, "car-kit": 1.25, "survival-kit": 3.0,
         "city-kit-roads": 7.0, "city-kit-commercial": 6.0, "train-kit": 1.9}
T0 = time.time()


def say(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


# ------------------------------------------------------------------ Kenney library
_LIB, _MAT = {}, {}


def _canon_mat(kitname, m):
    key = (kitname, re.sub(r"\.\d+$", "", m.name))
    if key not in _MAT:
        _MAT[key] = m
        m.name = f"{kitname}:{key[1]}"
    return _MAT[key]


def _load(kitname, name):
    k = (kitname, name)
    if k in _LIB:
        return _LIB[k]
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(KENNEY, kitname, name + ".glb"))
    new = [o for o in bpy.data.objects if o not in before]
    new_names = [o.name for o in new]
    meshes = [o for o in new if o.type == "MESH"]
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if len(meshes) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    for nm in new_names:
        o = bpy.data.objects.get(nm)
        if o is not None and o != ob:
            bpy.data.objects.remove(o)
    for i, slot in enumerate(ob.material_slots):
        if slot.material:
            ob.material_slots[i].material = _canon_mat(kitname, slot.material)
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    _LIB[k] = ob
    return ob


def K(kitname, name, x, y, z=None, rot=0.0, s=1.0):
    """Place a Kenney model; z defaults to the terrain height."""
    src = _load(kitname, name)
    ob = bpy.data.objects.new(name, src.data)
    CW.objects.link(ob)
    ob.location = (x, y, ground_z(x, y) if z is None else z)
    ob.rotation_euler = (0, 0, rot)
    ob.scale = (SCALE[kitname] * s,) * 3
    return ob


OCC = []   # (x, y, r) footprints used to keep scattered props apart


def free(x, y, r):
    return all(math.hypot(x - a, y - b) > r + c for a, b, c in OCC)


def claim(x, y, r):
    OCC.append((x, y, r))


# ------------------------------------------------------------------ procedural props
def lathe(name, prof, loc, material, segs=9, seed=0, jitter=0.0, rot=None, cap=True):
    """Surface of revolution from (radius, z) pairs, bottom to top; radius 0 closes a cap."""
    rnd = random.Random(seed)
    bm = bmesh.new()
    rings = []
    for r, z in prof:
        if r <= 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
            continue
        ring = []
        for k in range(segs):
            a = 2 * math.pi * k / segs
            rr = r * (1 + rnd.uniform(-jitter, jitter))
            ring.append(bm.verts.new((rr * math.cos(a), rr * math.sin(a), z + rnd.uniform(-jitter, jitter) * r * 0.3)))
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        if len(a) == 1 and len(b) > 1:
            for k in range(segs):
                bm.faces.new((a[0], b[(k + 1) % segs], b[k]))
        elif len(b) == 1 and len(a) > 1:
            for k in range(segs):
                bm.faces.new((a[k], a[(k + 1) % segs], b[0]))
        elif len(a) > 1 and len(b) > 1:
            for k in range(segs):
                bm.faces.new((a[k], a[(k + 1) % segs], b[(k + 1) % segs], b[k]))
    if cap and len(rings[0]) > 1:
        bm.faces.new(list(reversed(rings[0])))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = kit._obj(name, bm, material, CW, loc)
    if rot is not None:
        ob.rotation_euler = rot
    return ob


def pine(x, y, h, seed, z=None, snowy=None):
    """Narrow spruce: stacked tiers whose gentle upper slopes catch snow and steep skirts don't. In the
    snowy forest (`snowy`, by default from the snow mask at the trunk) every pine carries snow, whatever
    the ground snow map says under its branches."""
    rnd = random.Random(seed)
    z0 = ground_z(x, y, 0.35) if z is None else z
    obs = [cyl("pine_trunk", 0.07 * h / 3, h * 0.3, (x, y, z0 - 0.1), MAT["bark"], CW, segs=6)]
    tiers = 4 if h < 4.2 else 5
    for i in range(tiers):
        t = i / tiers
        r = (1.0 - t * 0.78) * h * 0.24 * rnd.uniform(0.9, 1.1)
        r = min(r, (B - 0.08 - max(abs(x), abs(y))) / 1.1)          # stay inside the cube
        hh = h * 0.34 * (1 - t * 0.4)
        base = z0 + h * (0.16 + t * 0.66)
        obs.append(lathe("pine_tier", [(r * 0.5, 0.0), (r, 0.1 * hh), (r * 0.9, 0.34 * hh), (0.0, hh)],
              (x, y, base), MAT["needles"], segs=9, seed=seed * 7 + i, jitter=0.08, cap=False,
              rot=(rnd.uniform(-0.04, 0.04), rnd.uniform(-0.04, 0.04), rnd.uniform(0, 6.28))))
    if snow_w(x, y) > 0.5 if snowy is None else snowy:
        for o in obs[1:]:
            at = o.data.attributes.new("snow", "FLOAT", "POINT")
            at.data.foreach_set("value", np.full(len(o.data.vertices), 1.0, np.float32))
    return obs


def boulder(x, y, z, r, seed, material, flat=0.65, sink=0.25):
    """Angular rock: convex hull of jittered points on a squashed sphere."""
    rnd = random.Random(seed)
    pts = []
    for _ in range(13):
        v = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).normalized()
        v *= r * rnd.uniform(0.75, 1.15)
        v.z *= flat
        pts.append(v)
    ob = hull("boulder", pts, CW, material)
    ob.location = (x, y, z + r * flat * (1 - sink) - r * flat * 0.5)
    ob.rotation_euler = (rnd.uniform(-0.3, 0.3), rnd.uniform(-0.3, 0.3), rnd.uniform(0, 6.28))
    return ob


def hull(name, pts, C, material=None):
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in pts]
    bmesh.ops.convex_hull(bm, input=vs)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if material:
        me.materials.append(material)
    ob = bpy.data.objects.new(name, me)
    C.objects.link(ob)
    return ob


# ------------------------------------------------------------------ block (one solid, tunnels cut out)
RES = 0.34
HEADING = -15.0     # end of the mine drift: blasted face on the right, broken through into the cave on the left
METRO_Z = -12.0     # station floor (left face)
TRACK_X = -12.3     # track centre line (station + running tunnel)
# cave chambers along the front face: (centre x, half length, half depth, half height, y offset)
CHAMBERS = [(13.2, 2.4, 2.6, 2.4, 0.0), (9.5, 2.8, 3.0, 2.8, -0.2), (5.6, 2.3, 2.4, 2.0, 0.3),
            (1.8, 3.2, 3.2, 3.0, -0.1), (-2.4, 2.6, 2.5, 2.2, 0.3), (-6.2, 3.0, 3.0, 2.8, -0.2),
            (-9.4, 2.3, 2.5, 2.2, 0.1)]
CAVE_Y = -15.5
SKYLIGHT = (2.6, -7.2)      # roof collapse: a shaft from a chamber of its own up into the snowy forest, reached
SKY_ROOM = (3.1, 2.6, 2.6, -8.4)   # by a side passage back from the big chamber: half x, half y, half z, floor
SKY = {}                    # where the moonlight comes down it (for the browser's light shaft and snowfall)
LHD = (12.0, -4.9, -5.96)   # LHD parked in the bay (bucket toward -y), drives LHD_TRAVEL to the muck pile
LHD_TRAVEL = 2.3
TRAIN = (TRACK_X, -7.4)     # train centre when stopped at the platform
TRAIN_FAR = 31.0            # how far north the train starts / ends (past the back face)
PORTAL_Y, DECLINE_H = 6.6, 3.1   # decline: open cut down to the portal at PORTAL_Y, then a rectangular tunnel this high
HAUL_X, HAUL_Z, HAUL_W = 15.4, -12.0, 3.6   # rail haulage drift under the mine drift (right face): centre x, floor, width
ORE_X = 15.0                # its track centre line
CHUTE_Y = LHD[1] - 4.85     # ore chute under the ore pass the LHD tips into (same y as the grizzly)
ORE_P, ORE_N, ORE_FAR = 2.35, 4, 21.0       # ore car pitch, number of cars, run-in / run-out distance


def build_block(m_ground, m_strata, m_tunnel):
    n = int(round(2 * B / RES))
    xs = np.linspace(-B, B, n + 1)
    X, Y = np.meshgrid(xs, xs, indexing="ij")
    Z = terrain_h(X, Y)
    bm = bmesh.new()
    top = [[bm.verts.new((xs[a], xs[b], Z[a, b])) for b in range(n + 1)] for a in range(n + 1)]
    for a in range(n):
        for b in range(n):
            f = bm.faces.new((top[a][b], top[a + 1][b], top[a + 1][b + 1], top[a][b + 1]))
            f.material_index = 0
    ring = ([top[a][0] for a in range(n)] + [top[n][b] for b in range(n)] +
            [top[a][n] for a in range(n, 0, -1)] + [top[0][b] for b in range(n, 0, -1)])
    K_ = 44
    ts = [(k / K_) ** 1.7 for k in range(K_ + 1)]
    cols = []
    for v in ring:
        x, y, zt = v.co
        cols.append([v] + [bm.verts.new((x, y, zt + (-BZ - zt) * t)) for t in ts[1:]])
    for i in range(len(ring)):
        A, Bc = cols[i], cols[(i + 1) % len(ring)]
        for k in range(K_):
            f = bm.faces.new((A[k], A[k + 1], Bc[k + 1], Bc[k]))
            f.material_index = 1
    f = bm.faces.new([c[K_] for c in reversed(cols)])
    f.material_index = 1
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("block")
    bm.to_mesh(me)
    bm.free()
    for mm in (m_ground, m_strata):
        me.materials.append(mm)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    at = me.attributes.new("d", "FLOAT", "POINT")
    at.data.foreach_set("value", T.strata_d(co[:, 0], co[:, 1], co[:, 2]).astype(np.float32))
    block = bpy.data.objects.new("block", me)
    CW.objects.link(block)

    Cc = kit.col("cutters")
    # right face: mine decline + drift
    # right face: open cut from the haul road down to a rectangular portal, then the decline as a tunnel
    fp = fz_ramp(PORTAL_Y)
    hull("c_cut", [(x, y, z) for x in (13.3, 17.7) for y, f in ((13.9, 0.0), (PORTAL_Y, fp)) for z in (f - 0.02, 1.5)],
         Cc, m_tunnel)
    hull("c_decline", [(x, y, z) for x in (13.3, 17.7) for y, f in ((PORTAL_Y + 0.05, fp + 0.03), (0.6, -6.0))
                       for z in (f - 0.02, f + DECLINE_H)], Cc, m_tunnel)
    tunnel("c_drift", (15.5, 1.2, -6.0), (15.5, HEADING, -6.0), 4.4, 2.4, Cc, m_tunnel, 0.08)
    # after the ramp the drift widens into a deep loading bay (LHD + refuge chamber)
    bx0, by0, by1 = T.BAY
    tunnel("c_bay", ((bx0 + 17.6) / 2, by1, -6.0), ((bx0 + 17.6) / 2, by0, -6.0), 17.6 - bx0, 2.3, Cc, m_tunnel,
           0.08, rise=1.4)
    # back face, industrial site: utility gallery under the tank farm with its access shaft, an oil well bore
    # down to a reservoir pocket, and the flowline from the well into the gallery (all open on the face)
    gx0, gx1, gy, gz0, gz1 = T.GALLERY
    sx0, sx1, sy = T.SHAFT
    wx, wy, wz = T.WELL
    for name, xs_, y0, zs in (("c_gallery", (gx0, gx1), gy, (gz0 - 0.1, gz1)),
                              ("c_shaft", (sx0, sx1), sy, (gz1 - 0.3, 1.0)),
                              ("c_bore", (wx - 0.28, wx + 0.28), wy - 0.32, (wz, 1.0)),
                              ("c_flow", (gx1 - 0.3, wx), 16.3, (-2.25, -1.55))):
        hull(name, [(x, y, z) for x in xs_ for y in (y0, B + 0.8) for z in zs], Cc, m_tunnel)
    rx, rhx, rhz = T.RESERVOIR
    cave_chamber("c_reservoir", rx, B - 0.4, rhx, 2.0, rhz, 77, Cc, m_tunnel, cz=wz, amp=0.35)
    # right face, under the drift: the rail haulage level
    tunnel("c_haul", (HAUL_X, B + 0.8, HAUL_Z), (HAUL_X, -B - 0.8, HAUL_Z), HAUL_W, 2.1, Cc, m_tunnel, 0.06, rise=1.1)
    # front face: natural cave, a chain of irregular chambers
    for i, (cx, hx, hy, hz, dy) in enumerate(CHAMBERS):
        cave_chamber(f"c_cave{i}", cx, CAVE_Y + dy, hx, hy, cave_hz(cx, hz), 50 + i, Cc, m_tunnel)
    # the side passage back from the big chamber, rising gently to the collapsed chamber under the skylight:
    # a wide, irregular gallery (overlapping chambers sharing one floor), not a bored tunnel
    sx, sy = SKYLIGHT
    rx_, ry_, rz_, rf_ = SKY_ROOM
    ye = sy - ry_ * 0.5                                  # where the passage floor levels out into the room

    def side_floor(x, y):
        """Follows the cave floor (and its slope across x) at the floor mesh's edge, rises to the room, and
        dips under the floor mesh on the cave side so the two never fight."""
        z0 = cave_floor_z(x, -11.2) - 0.03
        if y < -11.2:
            return z0 + (rf_ - z0) * (y + 11.2) / (ye + 11.2) - 0.6 * float(T.smooth(-11.2, -12.2, y))
        t = min(1.0, (y + 11.2) / (ye + 11.2))
        return z0 + (rf_ - z0) * t
    for i, (dx, cy, hx, hy, hz) in enumerate(((-0.2, -12.3, 3.2, 1.9, 2.9), (0.4, -10.4, 2.9, 2.0, 2.7),
                                              (-0.3, -8.8, 3.0, 1.6, 2.6))):
        cave_chamber(f"c_side{i}", sx + dx, cy, hx, hy, hz, 90 + i, Cc, m_tunnel,
                     cz=side_floor(sx + dx, cy) + hz * 0.72, amp=0.42, floor=side_floor)
    cave_chamber("c_skyroom", sx, sy, rx_, ry_, rz_, 88, Cc, m_tunnel, cz=rf_ + rz_ * 0.8, amp=0.38,
                 floor=side_floor)
    skylight_cutter(Cc, m_tunnel)
    # left face: subway station, then the stairs up to the city
    hull("c_metro", [(x, y, z) for x in (-B - 0.8, -10.8) for y in (-B - 0.8, -2.4)
                     for z in (METRO_Z - 0.9, METRO_Z + 5.0)], Cc, m_tunnel)
    # the running tunnel carries on north under the concourse and out through the back face
    tunnel("c_track", (TRACK_X, -3.0, METRO_Z - 0.9), (TRACK_X, B + 0.8, METRO_Z - 0.9), 3.0, 3.2, Cc, m_tunnel,
           0.0, cuts=4)
    # lower flight up the left face, shopping concourse in the back-left corner, upper flight up the back face
    hull("c_stairs_low", [(x, y, z) for x in (-B - 0.8, -14.0) for y in (STAIRS_LO[0] - 0.4, STAIRS_LO[1] + 0.4)
                          for z in (fz_low(y) - 0.4, fz_low(y) + 4.0)], Cc, m_tunnel)
    hull("c_mall", [(x, y, z) for x in (-B - 0.8, MALL[1]) for y in (MALL[2], B + 0.8)
                    for z in (MALL_Z - 0.9, MALL_Z + 4.0)], Cc, m_tunnel)
    for sa, sb, *_ in SHOPS:                      # shop recesses behind the concourse's inner wall
        hull("c_shop", [(x, y, z) for x in (MALL[1] - 0.3, MALL[1] + SHOP_D) for y in (sa + 0.12, sb - 0.12)
                        for z in (MALL_Z - 0.9, MALL_Z + SHOP_H + 0.1)], Cc, m_tunnel)
    hull("c_stairs_up", [(x, y, z) for x in (STAIRS_UP[0] - 0.6, STAIRS_UP[1] + 0.6) for y in (14.4, B + 0.8)
                         for z in (fz_up(x) - 0.35, fz_up(x) + 4.2)], Cc, m_tunnel)
    mod = block.modifiers.new("cut", "BOOLEAN")
    mod.operation, mod.operand_type, mod.collection, mod.solver = "DIFFERENCE", "COLLECTION", Cc, "EXACT"
    mod.material_mode = "TRANSFER"
    bpy.context.view_layer.objects.active = block
    bpy.ops.object.modifier_apply(modifier="cut")
    for o in list(Cc.objects):
        bpy.data.objects.remove(o)
    # the boolean doesn't interpolate `d` onto the vertices it creates round each opening (wrong rock bands
    # in the quads next to the hole), and d is just a function of position: recompute it
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    me.attributes["d"].data.foreach_set("value", T.strata_d(co[:, 0], co[:, 1], co[:, 2]).astype(np.float32))
    # split by material into the three baked terrain groups; drop the hidden bottom
    bake.delete_faces(block, lambda f: not (f.normal.z < -0.9 and f.calc_center_median().z < -BZ + 0.01))
    bpy.ops.object.select_all(action="DESELECT")
    block.select_set(True)
    bpy.context.view_layer.objects.active = block
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="MATERIAL")
    bpy.ops.object.mode_set(mode="OBJECT")
    out = {}
    for o in [o for o in CW.objects if o.name.startswith("block")]:
        used = {o.data.materials[p.material_index].name for p in o.data.polygons}
        name = {"ground": "terrain_top", "strata": "terrain_face", "tunnel": "terrain_cut"}[used.pop()]
        o.name = o.data.name = name
        out[name] = o
    return out


def skylight_cutter(C, material):
    """The collapse: a noisy bell-shaped shaft, wide where the roof gave way, narrowing up through the rock
    and opening out again at the surface where the soil slumped in."""
    sx, sy = SKYLIGHT
    seg = 20
    rings = [(-5.7, 1.5), (-4.6, 1.4), (-3.6, 1.25), (-2.6, 1.12), (-1.6, 1.02), (-0.7, 1.05), (-0.1, 1.22),
             (0.5, 1.5), (1.8, 1.7)]
    bm = bmesh.new()
    V = []
    for z, r in rings:
        ring = []
        for i in range(seg):
            a = 2 * math.pi * i / seg
            nz = (float(T.fbm(math.cos(a) * 1.4 + 5.0, math.sin(a) * 1.4 + z * 0.45, 61)) - 0.5) * 2
            rr = r * (1 + (0.3 if z < -0.5 else 0.42) * nz)
            ring.append(bm.verts.new((sx + rr * math.cos(a), sy + 0.85 * rr * math.sin(a), z)))
        V.append(ring)
    for k in range(len(V) - 1):
        for i in range(seg):
            bm.faces.new((V[k][i], V[k][(i + 1) % seg], V[k + 1][(i + 1) % seg], V[k + 1][i]))
    bm.faces.new(V[0][::-1])
    bm.faces.new(V[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("c_skylight")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material)
    ob = bpy.data.objects.new("c_skylight", me)
    C.objects.link(ob)
    return ob


def cave_hz(cx, hz):
    """Chamber half height: 45 % taller than drawn in CHAMBERS, but the roof (floor + 1.45 hz, plus up to
    ~0.8 of noise) keeps at least ~2 m of rock under the surface."""
    return min(hz * 1.45, (-2.8 - fz_cave(cx)) / 1.45)


def cave_chamber(name, cx, cy, hx, hy, hz, seed, C, material, cz=None, amp=0.6, floor=None):
    """Natural-looking chamber: a noisy blob, its bottom flattened just under the cave floor
    (or, given its centre height cz, a free-floating pocket; floor(x, y) then flattens its bottom)."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1.0)
    bm.normal_update()
    free_ = cz is not None
    cz = fz_cave(cx) + hz * 0.45 if cz is None else cz
    for v in bm.verts:
        n = v.normal.copy()
        p = Vector((cx + v.co.x * hx, cy + v.co.y * hy, cz + v.co.z * hz))
        d = (float(T.fbm(p.x * 0.45 + p.y * 0.2, p.z * 0.55, seed)) - 0.5) * 2.0
        d += (float(T.fbm(p.x * 1.3, p.z * 1.3 + p.y, seed + 7)) - 0.5) * 0.6
        p += Vector((n.x * hx, n.y * hy, n.z * hz)).normalized() * d * amp
        if not free_:
            p.z = max(p.z, fz_cave(p.x) - 0.45)
        elif floor is not None:
            p.z = max(p.z, floor(p.x, p.y))
        v.co = p
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material)
    ob = bpy.data.objects.new(name, me)
    C.objects.link(ob)
    return ob


def arch_profile(w, wall, segs=10, rise=None):
    rise = w / 2 * 0.75 if rise is None else rise
    pts = [(-w / 2, 0.0), (w / 2, 0.0), (w / 2, wall), (-w / 2, wall)]
    for k in range(1, segs):
        a = math.pi * k / segs
        pts.append((w / 2 * math.cos(a), wall + math.sin(a) * rise))
    return pts


def tunnel(name, c_from, c_to, w, wall, C, material, rough, rise=None, cuts=9):
    pts = []
    for (cx, cy, cz) in (c_from, c_to):
        for u, v in arch_profile(w, wall, rise=rise):
            pts.append((cx + u, cy, cz + v))
    ob = hull(name, pts, C, material)
    if rough > 0:
        roughen(ob, rough, sum(map(ord, name)) % 97, floor_amount=0.0, cuts=cuts)
    return ob


def roughen(ob, amount, seed, floor_amount=0.0, cuts=7):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    rnd = random.Random(seed)
    bm.normal_update()
    for v in bm.verts:
        a = floor_amount if v.normal.z < -0.5 else amount
        n = (float(T.fbm(v.co.x * 0.7, v.co.z * 0.9 + v.co.y * 0.3, seed)) - 0.5) * 2 + rnd.uniform(-0.15, 0.15)
        v.co += v.normal * a * n
    bm.to_mesh(ob.data)
    bm.free()


# floors along the underground route
def fz_ramp(y):     # right face, y 13.9 -> 1.0 : z 0 -> -6
    return max(-6.0, min(0.0, -6.0 + (y - 1.0) / 12.9 * 6.0))


def fz_cave(x):     # front face, x 15.6 -> -11.0 : z -6 -> -12
    return max(METRO_Z, min(-6.0, METRO_Z + (x + 11.0) / 26.6 * 6.0))


STAIRS_LO = (-3.0, 6.4)              # lower flight along the left face: platform (-12) -> concourse (-6)
MALL_Z = -6.0
MALL = (-B, -10.8, 6.0, B)            # shopping concourse x0, x1, y0, y1
STAIRS_UP = (-13.0, -2.4)             # upper flight along the back face: concourse -> sidewalk


def fz_low(y):      # unclamped, so the cutter can run a little past the ends
    return METRO_Z + (y - STAIRS_LO[0]) / (STAIRS_LO[1] - STAIRS_LO[0]) * (MALL_Z - METRO_Z)


def fz_up(x):
    return MALL_Z + (x - STAIRS_UP[0]) / (STAIRS_UP[1] - STAIRS_UP[0]) * -MALL_Z


def cave_relief(x, y):
    """Uneven cave floor: bumps and hollows, gentler along Spot's path, rising toward the back wall."""
    x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    r = (T.fbm(x * 0.45, y * 0.45, 301) - 0.5) * 0.8 + (T.fbm(x * 1.7, y * 1.7, 302) - 0.5) * 0.2
    r = r * (0.2 + 0.8 * T.smooth(0.5, 1.4, np.abs(y + 15.3)))
    j = T.smooth(-13.8, -12.6, y) * T.smooth(8.5, 10.0, x)            # level with the mine floor where they meet
    r = r * (1 - j) + j * (-5.95 - np.clip(METRO_Z + (x + 11.0) / 26.6 * 6.0, METRO_Z, -6.0))
    return r


def cave_floor_z(x, y):
    return float(np.vectorize(fz_cave)(x) + cave_relief(x, y)) if np.ndim(x) == 0 else \
        np.vectorize(fz_cave)(x) + cave_relief(x, y)


# ------------------------------------------------------------------ route
ROUTE = [
    (STAIRS_UP[1], 15.6, 0.0, "city"), (-1.2, 14.2, 0.0, "city"), (-1.2, 8.0, 0.0, "city"),
    (-1.6, 1.0, 0.0, "city"),
    (-4.5, -1.8, 0.0, "forest"), (-8.5, -4.5, 0.0, "forest"), (-10.0, -8.5, 0.0, "forest"),
    (-7.5, -12.0, 0.0, "forest"), (-1.5, -12.6, 0.0, "forest"),
    (3.0, -11.5, 0.0, "snow"), (9.5, -9.5, 0.0, "snow"), (10.0, -4.0, 0.0, "snow"), (6.5, -1.0, 0.0, "snow"),
    (5.6, 0.6, 0.0, "industry"), (5.6, 7.4, 0.0, "industry"), (6.0, 12.4, 0.0, "industry"),
    (6.4, 14.0, 0.0, "industry"), (10.0, 14.2, 0.0, "industry"), (12.2, 15.6, 0.0, "industry"),
    (14.6, 15.6, 0.0, "mine"), (14.6, 13.6, 0.0, "mine"), (14.6, 1.0, -6.0, "mine"),
    (14.6, -12.2, -6.0, "cave"), (13.6, -15.3, None, "cave"), (-10.0, -15.3, None, "cave"),
    (-11.6, -15.3, METRO_Z, "metro"), (-15.5, -15.3, METRO_Z, "metro"), (-15.5, STAIRS_LO[0], METRO_Z, "metro"),
    (-15.5, STAIRS_LO[1], MALL_Z, "mall"), (-15.4, 10.0, MALL_Z, "mall"), (-14.2, 13.6, MALL_Z, "mall"),
    (STAIRS_UP[0], 15.6, MALL_Z, "mall"),
    (STAIRS_UP[1], 15.6, 0.0, "city"),
]
ROUTE = [(x, y, fz_cave(x) if z is None else z, t) for x, y, z, t in ROUTE]
SURFACE = {"city", "forest", "snow", "industry"}


def route_samples(step=0.1, corner=1.2):
    P = [Vector(w[:3]) for w in ROUTE[:-1]]
    tags = [w[3] for w in ROUTE[:-1]]
    n = len(P)
    r = [min(corner, (P[i] - P[i - 1]).length * 0.45, (P[(i + 1) % n] - P[i]).length * 0.45) for i in range(n)]
    pts, tg = [], []
    for i in range(n):
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        din, dout = (b - a).normalized(), (c - b).normalized()
        p0, p1 = b - din * r[i], b + dout * r[i]
        for k in range(8):
            t = k / 8
            pts.append((1 - t) ** 2 * p0 + 2 * (1 - t) * t * b + t * t * p1)
            tg.append(tags[i])
        q1 = c - dout * r[(i + 1) % n]
        m = max(1, int((q1 - p1).length / 0.25))
        for k in range(m):
            pts.append(p1.lerp(q1, k / m))
            tg.append(tags[i])
    pts.append(pts[0])
    tg.append(tg[0])
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + (pts[i] - pts[i - 1]).length)
    total = cum[-1]
    res, rtag, j, sv = [], [], 0, 0.0
    while sv < total - 1e-6:
        while cum[j + 1] < sv:
            j += 1
        t = (sv - cum[j]) / max(1e-9, cum[j + 1] - cum[j])
        p = pts[j].lerp(pts[j + 1], t)
        if tg[j] in SURFACE and p.z > -0.05:         # walk on the terrain
            p.z = terrain_h(p.x, p.y)
        elif tg[j] == "cave" and p.y < -12.6:       # and on the uneven cave floor
            p.z = cave_floor_z(p.x, p.y)
        res.append(p)
        rtag.append(tg[j])
        sv += step
    return res, rtag, total


def near_route(x, y, z, r):
    return any(abs(p.z - z) < 2.0 and math.hypot(x - p.x, y - p.y) < r for p in SAMPLES[::3])


def route_dist(x, y):
    return min(math.hypot(x - q.x, y - q.y) for q in ROUTE_PTS if q.z > -1.0)


# ------------------------------------------------------------------ places
DETS, LIGHTS = [], []    # LIGHTS: (pos, colour, watts, soft radius)
# animated parts, baked into their own atlas and exported as a node tree the browser moves:
# (node name, objects, pivot, parent node name)
MOVERS, TRAVEL = [], {}
FIRES = []   # (mover node, base position, kind): flames the browser flickers, with embers and smoke
DUCKS = []    # duck groups: mover nodes (leader first), their loop on the lake, speed, spacing
SNOWMAN = {}  # the waving arm's axis (the snowman's heading) and the route position where Spot passes him
DRIPS = []   # (icicle tip, crystal tip): water drops the browser lets fall in the cave
BATS = []    # bats' flight corridor through the cave (points along it)
ORE_LAMPS = []     # ore train headlights (two) and beacon, where it is baked: the browser adds beams / glow
METRO_LAMPS = []   # subway train headlights, likewise


def mover(name, pivot, parent=None, obs=()):
    MOVERS.append((name, list(obs), Vector(pivot), parent))


def lhd_movers(obs):
    """Split the LHD into body, wheels, boom, bucket and the load in the bucket."""
    cx, cy, z0 = LHD
    axles = [(sx * 0.66, ly) for ly in (-1.55, 1.75) for sx in (-1, 1)]
    part = {k: [] for k in ["body", "boom", "bucket", "load"] + [f"wheel{i}" for i in range(4)]}
    for o in obs:
        n = o.name.split(".")[0]
        if n in ("lhd_tyre", "lhd_lug", "lhd_rim"):
            lx, ly = o.location.x - cx, o.location.y - cy
            if n != "lhd_lug":
                lx += 0.22                     # tyre / rim cylinders start at the inner face
            i = min(range(4), key=lambda k: math.hypot(lx - axles[k][0], ly - axles[k][1]))
            part[f"wheel{i}"].append(o)
        elif n in ("lhd_boom", "lhd_tilt"):
            part["boom"].append(o)
        elif n.startswith("lhd_bucket") or n in ("lhd_edge", "lhd_tooth"):
            part["bucket"].append(o)
        elif n == "boulder":
            part["load"].append(o)
        else:
            part["body"].append(o)
    mover("lhd", (cx, cy, z0))
    mover("lhd_body", (cx, cy, z0), "lhd", part["body"])
    for i, (ax, ay) in enumerate(axles):
        mover(f"lhd_wheel{i}", (cx + ax, cy + ay, z0 + 0.56), "lhd", part[f"wheel{i}"])
    mover("lhd_boom", (cx, cy - 0.7, z0 + 1.0), "lhd", part["boom"])
    mover("lhd_bucket", (cx, cy - 2.75, z0 + 0.57), "lhd_boom", part["bucket"])
    mover("lhd_load", (cx, cy - 2.75, z0 + 0.57), "lhd_bucket", part["load"])


def det(label, area, *obs):
    DETS.append((label, list(obs), area))
    for o in obs:
        claim(o.location.x, o.location.y, 1.0)


NO_SPOT = set()   # baked-only lamps (underground beside the yard: they must not light Spot from below)


def lamp(p, col, watts, radius=0.12, spot=True):
    LIGHTS.append((tuple(p), tuple(col), watts, radius))
    if not spot:
        NO_SPOT.add(tuple(p))


WARM, COOL, ICE = T.hexlin("#ffc98a"), T.hexlin("#e6efff"), T.hexlin("#9fd4ff")
LED = T.hexlin("#ffd6a0")      # LED street / yard lights


# ------------------------------------------------------------------ city props: cars, cafe furniture, text
def place(obs, x, y, z, yaw):
    """Move objects built in local coordinates (origin on the ground, +x forward) to (x, y, z), turned by yaw."""
    from mathutils import Matrix
    M = Matrix.Translation((x, y, z)) @ Matrix.Rotation(yaw, 4, "Z")
    for o in obs:
        o.matrix_basis = M @ o.matrix_basis
    return obs


def text_mesh(name, body, size, material, loc, normal="-x", depth=0.012):
    """Lettering (Blender's built-in font) converted to a mesh, standing upright and facing `normal`."""
    from mathutils import Matrix
    cu = bpy.data.curves.new(name, "FONT")
    cu.body, cu.size, cu.extrude = body, size, depth
    cu.align_x, cu.align_y = "CENTER", "CENTER"
    tmp = bpy.data.objects.new(name + "_tmp", cu)
    CW.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    bpy.data.curves.remove(cu)
    me.materials.clear()
    me.materials.append(material)
    ob = bpy.data.objects.new(name, me)
    CW.objects.link(ob)
    # text runs along local +x with +y up and faces +z: map those to (right, up, normal) of the viewer
    right = {"-x": (0, -1, 0), "+x": (0, 1, 0), "-y": (1, 0, 0), "+y": (-1, 0, 0)}[normal]
    nrm = {"-x": (-1, 0, 0), "+x": (1, 0, 0), "-y": (0, -1, 0), "+y": (0, 1, 0)}[normal]
    R = Matrix((right, (0, 0, 1), nrm)).transposed().to_4x4()
    ob.matrix_basis = Matrix.Translation(loc) @ R
    return ob


CAR_L, CAR_W = 3.7, 1.62


def car(name, x, y, yaw, paint, taxi=False):
    """Four-door saloon, modelled: one lofted body (rounded plan, sloping bonnet and boot, glasshouse with
    tumblehome; per-face paint / glass / trim), wheel arches cut out by a boolean, alloy wheels with
    tyres, light clusters, grille, bumpers, door shut-lines and handles, mirrors, number plates;
    the taxi adds a lit roof sign and a chequered band. Built at the origin (+x forward), then placed."""
    from mathutils import Matrix
    from mathutils.bvhtree import BVHTree
    L2, W2 = CAR_L / 2, CAR_W / 2
    WB, WR, ZW = 1.2, 0.3, 0.3                       # half wheelbase, wheel radius, axle height
    glass, trim = MAT["car_glass"], MAT["car_trim"]

    def half_w(x_):                                  # plan: straight sides, rounded corners, flat ends
        rc = 0.42 if x_ > 0 else 0.36
        e = abs(x_) - (L2 - rc)
        return W2 if e <= 0 else W2 - rc + math.sqrt(max(rc * rc - e * e, 0.0))

    def zb(x_):
        return float(np.interp(x_, (-L2, -1.5, 1.5, L2), (0.38, 0.25, 0.25, 0.36)))
    zbelt = lambda x_: float(np.interp(x_, (-L2, -1.75, -1.5, -1.12, 0.6, 1.0, 1.4, 1.7, L2),
                                       (0.84, 0.91, 0.94, 0.95, 0.93, 0.87, 0.8, 0.73, 0.66)))
    cab = (-1.15, -0.9, -0.62, -0.3, 0.0, 0.1, 0.35, 0.62)
    roof = (0.0, 0.25, 0.4, 0.45, 0.44, 0.42, 0.22, 0.0)
    H = lambda x_: float(np.interp(x_, cab, roof)) if cab[0] < x_ < cab[-1] else 0.0
    Hmax = max(roof)

    xs = sorted(set([round(L2 * math.sin(math.pi / 2 * t), 4) for t in np.linspace(-1, 1, 61)] +
                    [-0.27, -0.2, 0.1, 0.12, -0.62, -0.6, 0.58, -1.12]))

    def section(x_):
        w, z0, zt, h = half_w(x_), zb(x_), zbelt(x_), H(x_)
        wg = w * (0.9 - 0.16 * h / Hmax)             # tumblehome: the glasshouse leans in
        right = [(w * 0.86, z0), (w * 0.98, z0 + 0.07), (w, z0 + 0.32 * (zt - z0)), (w * 0.995, zt - 0.12),
                 (w * 0.955, zt), (w * 0.91, zt + 0.03), ((w * 0.91 + wg) / 2, zt + 0.03 + 0.45 * h),
                 (wg, zt + 0.03 + 0.9 * h), (wg * 0.9, zt + 0.045 + h), (wg * 0.5, zt + 0.065 + h)]
        ring = [(0.0, z0)] + right + [(0.0, zt + 0.07 + h)] + [(-u, v) for u, v in reversed(right)]
        return [Vector((x_, u, v)) for u, v in ring]

    bm = bmesh.new()
    rings = [[bm.verts.new(p) for p in section(x_)] for x_ in xs]
    n = len(rings[0])
    for i in range(len(xs) - 1):
        xm = (xs[i] + xs[i + 1]) / 2
        h = H(xm)
        ramp = (0.1 < xm < 0.62) or (-1.15 < xm < -0.6)
        for j in range(n):
            f = bm.faces.new((rings[i][j], rings[i + 1][j], rings[i + 1][(j + 1) % n], rings[i][(j + 1) % n]))
            k = min(j, n - 1 - j)                      # band index counted from the bottom centre, 0..
            if k <= 1:
                mi = 2                                 # sills / underside
            elif k in (6, 7) and h > 0.16 and not (-0.27 < xm < -0.2):
                mi = 1                                 # side windows (B pillar left in paint)
            elif k >= 9 and ramp and h > 0.05:
                mi = 1                                 # windscreen / rear window
            else:
                mi = 0
            f.material_index = mi
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bvh = BVHTree.FromBMesh(bm)
    me = bpy.data.meshes.new(name + "_body")
    bm.to_mesh(me)
    bm.free()
    for mt in (paint, glass, trim):
        me.materials.append(mt)
    body = bpy.data.objects.new(name + "_body", me)
    CW.objects.link(body)
    # wheel arches: boolean the arch cylinders out; their faces carry the trim material (dark liners)
    cutters = []
    for xw in (-WB, WB):
        cb = bmesh.new()
        bmesh.ops.create_cone(cb, cap_ends=True, segments=40, radius1=WR + 0.075, radius2=WR + 0.075, depth=2.4,
                              matrix=Matrix.Translation((xw, 0, ZW)) @ Matrix.Rotation(math.pi / 2, 4, "X"))
        cm = bpy.data.meshes.new("arch")
        cb.to_mesh(cm)
        cb.free()
        cm.materials.append(trim)
        co = bpy.data.objects.new("arch", cm)
        CW.objects.link(co)
        cutters.append(co)
    for co in cutters:
        mod = body.modifiers.new("arch", "BOOLEAN")
        mod.operation, mod.object, mod.solver, mod.material_mode = "DIFFERENCE", co, "EXACT", "TRANSFER"
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = body
    for md in [md.name for md in body.modifiers]:
        bpy.ops.object.modifier_apply(modifier=md)
    for co in cutters:
        bpy.data.objects.remove(co)
    obs = [ind.finish(body, 32.0)]

    def side(x_, z_, s=1):                         # point on the body side (s=+1 left / -1 right)
        hit = bvh.ray_cast(Vector((x_, s * 2.0, z_)), Vector((0, -s, 0)))
        return hit[0] if hit[0] is not None else Vector((x_, s * half_w(x_), z_))

    def end(y_, z_, s=1):                          # point on the nose (s=+1) / tail (s=-1)
        hit = bvh.ray_cast(Vector((s * 3.0, y_, z_)), Vector((-s, 0, 0)))
        return hit[0] if hit[0] is not None else Vector((s * L2, y_, z_))

    def outline(z_, e, a0, a1, k, back=0.7, out=0.006):   # plan outline round one end, by rays from inside
        c = Vector((e * (L2 - back), 0, z_))
        pts = []
        for a in np.linspace(math.radians(a0), math.radians(a1), k):
            d = Vector((e * math.cos(a), math.sin(a), 0))
            hit = bvh.ray_cast(c, d)
            if hit[0] is not None:
                pts.append(hit[0] + d * out)
        return pts

    def strip(nm, pts, hw, hh, mt):                # flat strip swept along pts, half buried in the body
        obs.append(ind.sweep(nm, pts, [(-hw, -hh), (-hw, hh), (hw, hh), (hw, -hh)], mt, CW))

    def line(nm, pts, r, mt):
        obs.append(ind.tube(nm, pts, r, mt, CW, segs=6))
    # wheels: tyre (rounded shoulders), five-spoke alloy, hub
    for xw in (-WB, WB):
        for s in (-1, 1):
            yw = s * (W2 - 0.14)
            rot = (-s * math.pi / 2, 0, 0)
            tyre = lathe("car_tyre", [(0.19, -0.1), (0.26, -0.105), (WR - 0.012, -0.09), (WR, -0.05), (WR, 0.05),
                                      (WR - 0.012, 0.09), (0.26, 0.105), (0.19, 0.1)], (xw, yw, ZW), MAT["tyre"],
                         segs=28, rot=rot, cap=False)
            obs.append(ind.finish(tyre, 50))
            rim_c = Vector((xw, yw + s * 0.085, ZW))
            obs.append(ind.scyl("car_rim", 0.195, 0.03, rim_c - Vector((0, s * 0.03, 0)), MAT["alloy"], CW, segs=24,
                                axis=(0, s, 0)))
            obs.append(ind.scyl("car_rim_well", 0.15, 0.01, rim_c + Vector((0, s * 0.0, 0)), trim, CW, segs=20,
                                axis=(0, s, 0)))
            for k in range(5):
                a = 2 * math.pi * k / 5 + 0.3
                sp = box("car_spoke", (0.03, 0.02, 0.15), rim_c + Vector((0.075 * math.cos(a), s * 0.006,
                                                                          0.075 * math.sin(a))), MAT["alloy"], CW)
                sp.rotation_euler = (0, -(a - math.pi / 2), 0)
                obs.append(sp)
            obs.append(ind.scyl("car_hub", 0.035, 0.025, rim_c, MAT["alloy"], CW, segs=12, axis=(0, s, 0)))
    for s in (-1, 1):
        # shut-lines: front door, B pillar split, rear door, fuel flap; handles; belt moulding
        for xd in (0.55, -0.235, -0.8):
            zt_ = zbelt(xd)
            line("car_seam", [side(xd, z_, s) + Vector((0, s * 0.003, 0)) for z_ in np.linspace(zb(xd) + 0.09,
                                                                                                    zt_ - 0.01, 6)],
                 0.006, trim)
        line("car_seam", [side(x_, zb(x_) + 0.1, s) + Vector((0, s * 0.003, 0)) for x_ in np.linspace(-0.8, 0.55, 8)],
             0.006, trim)
        line("car_belt", [side(x_, zbelt(x_) + 0.005, s) + Vector((0, s * 0.004, 0))
                          for x_ in np.linspace(-1.12, 0.58, 12)], 0.012, MAT["car_chrome"])
        for xh in (0.28, -0.5):
            p = side(xh, zbelt(xh) - 0.09, s)
            obs.append(ind.finish(box("car_handle", (0.15, 0.025, 0.035), p + Vector((0, s * 0.012, 0)),
                                      MAT["car_chrome"], CW, bevel=0.01)))
        p = side(-1.35, zbelt(-1.35) - 0.12, s)
        obs.append(ind.scyl("car_fuel", 0.07, 0.006, p, trim, CW, segs=12, axis=(0, s, 0)))
        # mirror on a stalk at the base of the A pillar
        p = side(0.5, zbelt(0.5) + 0.06, s)
        obs.append(box("car_mirror_arm", (0.06, 0.08, 0.03), p + Vector((0, s * 0.04, 0)), trim, CW))
        obs.append(ind.finish(box("car_mirror", (0.1, 0.12, 0.1), p + Vector((-0.02, s * 0.13, 0.03)), paint, CW,
                                  bevel=0.025)))
        obs.append(box("car_mirror_glass", (0.01, 0.1, 0.075), p + Vector((-0.072, s * 0.13, 0.03)), glass, CW))
        # side repeater, rear quarter reflector
        p = side(1.3, zbelt(1.3) - 0.17, s)
        obs.append(box("car_repeater", (0.06, 0.01, 0.025), p + Vector((0, s * 0.004, 0)), MAT["car_amber"], CW))
        # light clusters: headlights wrap round the front corners, tail lights round the rear ones
        strip("car_headlight", outline(0.62, 1, s * 22, s * 60, 9), 0.012, 0.045, MAT["car_head"])
        strip("car_tail", outline(0.79, -1, s * 22, s * 62, 9), 0.012, 0.05, MAT["tail_light"])
        # fog lamp / reflector in the bumpers
        obs.append(box("car_fog", (0.02, 0.12, 0.04), end(s * 0.6, 0.36, 1) + Vector((0.01, 0, 0)), MAT["car_head"], CW))
        obs.append(box("car_reflector", (0.02, 0.12, 0.03), end(s * 0.62, 0.42, -1) + Vector((-0.01, 0, 0)),
                       MAT["tail_light"], CW))
    # bumpers: a rubbing strip that wraps round each end, grille and intake, number plates
    for e_, zc in ((1, 0.43), (-1, 0.5)):
        strip("car_bumper", outline(zc, e_, -100, 100, 31, back=0.8, out=0.01), 0.016, 0.04, trim)
        obs.append(box("car_plate", (0.012, 0.36, 0.1), end(0, zc - 0.075 if e_ > 0 else zc + 0.12, e_) +
                       Vector((e_ * 0.02, 0, 0)), MAT["car_plate"], CW))
    gz = 0.555
    grille = [end(y_, gz, 1) + Vector((0.004, 0, 0)) for y_ in np.linspace(-0.34, 0.34, 7)]
    strip("car_grille", grille, 0.012, 0.05, trim)
    for k in range(3):
        strip("car_grille_bar", [p + Vector((0.012, 0, 0.03 * (k - 1))) for p in grille], 0.005, 0.005,
              MAT["car_chrome"])
    obs.append(box("car_intake", (0.02, 0.9, 0.06), end(0, 0.32, 1) + Vector((0.005, 0, 0)), trim, CW))
    obs.append(box("car_badge", (0.012, 0.08, 0.05), end(0, 0.69, 1) + Vector((0.0, 0, 0)), MAT["car_chrome"], CW))
    obs.append(box("car_tail_bar", (0.012, 0.62, 0.03), end(0, 0.82, -1) + Vector((-0.004, 0, 0)), MAT["tail_light"],
                   CW))
    obs.append(box("car_exhaust", (0.12, 0.07, 0.07), (-L2 + 0.02, 0.45, 0.27), MAT["steel_dark"], CW))
    # wipers, aerial, third brake light
    for y_ in (-0.25, 0.25):
        obs.append(box("car_wiper", (0.03, 0.38, 0.012), (0.56, y_ + 0.08, zbelt(0.56) + 0.06), trim, CW,
                       rot_z=0.25))
    if taxi:
        zr = zbelt(-0.3) + 0.07 + H(-0.3)
        obs.append(ind.finish(box("taxi_sign_base", (0.32, 0.55, 0.04), (-0.3, 0, zr + 0.02), trim, CW, bevel=0.01)))
        obs.append(ind.finish(box("taxi_sign", (0.26, 0.5, 0.15), (-0.3, 0, zr + 0.11), MAT["taxi_sign"], CW,
                                  bevel=0.03)))
        for s in (-1, 1):
            obs.append(text_mesh("taxi_txt", "TAXI", 0.09, trim, (-0.3, s * 0.252, zr + 0.11),
                                 normal="+y" if s > 0 else "-y", depth=0.004))
            # chequered band along the doors
            for k in range(13):
                x_ = -1.05 + k * 0.13
                for r_ in (0, 1):
                    if (k + r_) % 2:
                        continue
                    p = side(x_, zbelt(x_) - 0.2 - r_ * 0.06, s)
                    obs.append(box("taxi_check", (0.13, 0.008, 0.06), p + Vector((0, s * 0.004, 0)), trim, CW))
    else:                                          # shark-fin aerial
        obs.append(hull("car_aerial", [(-0.85 + dx, dy, zbelt(-0.85) + 0.06 + H(-0.85) + dz)
                                       for dx, dz in ((0, 0), (0.16, 0), (0.03, 0.06), (0.0, 0.06)) for dy in (-0.02, 0.02)],
                        CW, trim))
    return place(obs, x, y, terrain_h(x, y), yaw)


def bench(x, y, z, yaw, length=1.5):
    """Park bench: cast-iron end frames with armrests, slatted timber seat and raked back.
    Built facing +x (sitter looks along +x), then turned by yaw."""
    frame, wood = MAT["chair_frame"], MAT["kiosk_wood"]
    obs = []
    for ly in (-length / 2 + 0.1, length / 2 - 0.1):
        obs.append(box("bench_leg", (0.05, 0.05, 0.43), (0.19, ly, 0.215), frame, CW))
        back = box("bench_post", (0.05, 0.05, 0.86), (-0.22, ly, 0.42), frame, CW)
        back.rotation_euler = (0, -0.17, 0)
        obs.append(back)
        obs.append(box("bench_rail", (0.46, 0.05, 0.04), (0.0, ly, 0.42), frame, CW))
        obs.append(ind.finish(box("bench_arm", (0.44, 0.06, 0.035), (0.02, ly, 0.66), frame, CW, bevel=0.012)))
        obs.append(box("bench_arm_post", (0.035, 0.04, 0.22), (0.19, ly, 0.54), frame, CW))
        obs.append(box("bench_foot", (0.5, 0.07, 0.02), (-0.02, ly, 0.01), frame, CW))
    for k in range(4):
        obs.append(ind.finish(box("bench_slat", (0.09, length, 0.032), (0.165 - k * 0.11, 0, 0.455), wood, CW,
                                  bevel=0.008)))
    for k, zz in enumerate((0.58, 0.7, 0.82)):
        sl = ind.finish(box("bench_back", (0.028, length, 0.085), (-0.25 - 0.17 * (zz - 0.42), 0, zz), wood, CW,
                            bevel=0.008))
        sl.rotation_euler = (0, -0.17, 0)
        obs.append(sl)
    return place(obs, x, y, z, yaw)


def bistro(cx, cy, z, n=2, a0=0.0, top=None):
    """Round cafe table on a pedestal with n bistro chairs round it, every chair facing the table."""
    wood, frame = MAT["kiosk_wood"], MAT["chair_frame"]
    obs = [ind.scyl("bistro_top", 0.36, 0.035, (cx, cy, z + 0.725), top or MAT["marble"], CW, segs=28),
           ind.scyl("bistro_edge", 0.365, 0.012, (cx, cy, z + 0.72), frame, CW, segs=28),
           ind.scyl("bistro_column", 0.03, 0.7, (cx, cy, z + 0.02), frame, CW, segs=10),
           ind.scyl("bistro_foot", 0.22, 0.025, (cx, cy, z), frame, CW, segs=20, r2=0.18)]
    chairs = []
    for k in range(n):
        a = a0 + 2 * math.pi * k / n
        c = []                                     # chair at the origin facing +x (the table), back at -x
        c.append(ind.finish(box("chair_seat", (0.4, 0.4, 0.035), (0, 0, 0.46), wood, CW, bevel=0.012)))
        for lx in (-0.17, 0.17):
            for ly in (-0.17, 0.17):
                leg = ind.scyl("chair_leg", 0.013, 0.46, (lx, ly, 0), frame, CW, segs=8)
                leg.rotation_euler = (math.copysign(0.05, ly), -math.copysign(0.05, lx), 0)
                c.append(leg)
        for d in ((0.17, 0, 0.34, 0.012), (-0.17, 0, 0.34, 0.012), (0, 0.17, 0.012, 0.34), (0, -0.17, 0.012, 0.34)):
            c.append(box("chair_rung", (d[2], d[3], 0.012), (d[0], d[1], 0.18), frame, CW))
        for ly in (-0.17, 0.17):                   # back posts lean back a little
            post = ind.scyl("chair_post", 0.013, 0.46, (-0.18, ly, 0.46), frame, CW, segs=8)
            post.rotation_euler = (0, -0.12, 0)
            c.append(post)
        for k2, zz in enumerate((0.66, 0.82)):
            c.append(ind.finish(box("chair_slat", (0.025, 0.38, 0.07 if k2 else 0.05), (-0.18 - 0.12 * (zz - 0.46), 0, zz),
                                    wood, CW, bevel=0.008)))
        r = 0.56
        place(c, cx + r * math.cos(a), cy + r * math.sin(a), z, a + math.pi)
        chairs += c
    return obs, chairs


SHOPS = [(6.6, 10.1, "#f2b24a", "CAFE"), (10.5, 14.0, "#5fc4d9", "MARKET")]   # y0, y1, sign colour, name
SHOP_D, SHOP_H = 2.4, 3.0           # depth of the shop recesses behind the concourse wall, ceiling height
GOODS = []                          # packaging colours (filled in materials())


def shop_shell(sa, sb, z, x1, floor_mat, wall_mat, sign_col, name, m):
    """Recess cut into the rock behind the concourse wall: floor, walls, ceiling, then the shopfront
    (piers, fascia with lit lettering, transom, mullions, door frame, kick plate)."""
    ya, yb, xb, ym = sa + 0.12, sb - 0.12, x1 + SHOP_D, (sa + sb) / 2
    box("shop_floor", (SHOP_D + 0.1, yb - ya, 0.9), (x1 + SHOP_D / 2, ym, z - 0.45), floor_mat, CW)
    box("shop_back", (0.12, yb - ya, SHOP_H + 0.2), (xb - 0.06, ym, z + SHOP_H / 2), wall_mat, CW)
    for yy, sg in ((ya, 1), (yb, -1)):
        box("shop_side", (SHOP_D, 0.12, SHOP_H + 0.2), (x1 + SHOP_D / 2, yy + sg * 0.06, z + SHOP_H / 2), wall_mat, CW)
        box("shop_skirt", (SHOP_D, 0.02, 0.1), (x1 + SHOP_D / 2, yy + sg * 0.125, z + 0.05), m["dark"], CW)
    box("shop_skirt", (0.02, yb - ya, 0.1), (xb - 0.125, ym, z + 0.05), m["dark"], CW)
    box("shop_ceiling", (SHOP_D + 0.2, yb - ya, 0.12), (x1 + SHOP_D / 2, ym, z + SHOP_H + 0.04), MAT["column_white"], CW)
    front = []
    for yy in (sa, sb):
        front.append(box("shop_pier", (0.24, 0.26, 4.0), (x1 - 0.1, yy, z + 2.0), MAT["column_white"], CW))
    fascia = box("shop_fascia", (0.16, sb - sa - 0.24, 0.95), (x1 - 0.1, ym, z + SHOP_H + 0.5), MAT["fascia"], CW)
    front.append(fascia)
    lit = W.emission_mat("shop_sign_" + sign_col[1:], T.hexlin(sign_col), 5.0)
    front.append(text_mesh("shop_letters", name, 0.46, lit, (x1 - 0.185, ym, z + SHOP_H + 0.52), "-x", depth=0.02))
    box("shop_fascia_led", (0.03, sb - sa - 0.3, 0.025), (x1 - 0.19, ym, z + SHOP_H + 0.06), lit, CW)
    # glazing frame: transom, kick plate, mullions (the door bay in the middle stays open)
    frame = MAT["shop_frame"]
    w = sb - sa - 0.26
    front.append(box("shop_transom", (0.07, w, 0.07), (x1 - 0.04, ym, z + 2.45), frame, CW))
    box("shop_head", (0.07, w, 0.07), (x1 - 0.04, ym, z + SHOP_H - 0.04), frame, CW)
    box("shop_kick", (0.07, w, 0.14), (x1 - 0.04, ym, z + 0.07), frame, CW)
    k = 4
    for i in range(1, k):
        yy = sa + 0.13 + i * w / k
        if i == k // 2:
            continue
        box("shop_mullion", (0.06, 0.05, SHOP_H), (x1 - 0.04, yy, z + SHOP_H / 2), frame, CW)
    for yy in (ym - 0.5, ym + 0.5):                                 # door frame and an open glass leaf
        box("shop_jamb", (0.08, 0.07, 2.45), (x1 - 0.04, yy, z + 1.225), frame, CW)
    leaf = [box("door_stile", (0.04, 0.05, 2.2), (0.45, 0, 1.12), frame, CW),
            box("door_stile", (0.04, 0.05, 2.2), (0.02, 0, 1.12), frame, CW),
            box("door_rail", (0.47, 0.05, 0.05), (0.235, 0, 2.2), frame, CW),
            box("door_rail", (0.47, 0.05, 0.12), (0.235, 0, 0.08), frame, CW),
            box("door_pull", (0.03, 0.04, 0.5), (0.4, -0.05, 1.05), MAT["car_chrome"], CW)]
    place(leaf, x1 - 0.02, ym + 0.47, z, math.radians(-20))       # hinged on the jamb, swung in
    lamp((x1 + SHOP_D / 2, ym, z + SHOP_H - 0.35), T.hexlin("#ffe7c4"), 45, 0.4)
    return front


def goods_row(x, y0, y1, z, depth, hmax, seed, face=-1):
    """Packets, tins and bottles on one shelf, front edge at x (shoppers on the `face` side)."""
    rnd = random.Random(seed)
    y = y0
    while y < y1 - 0.06:
        kind = rnd.random()
        w = rnd.uniform(0.07, 0.16)
        if y + w > y1:
            break
        mt = rnd.choice(GOODS)
        nfront = 2 if depth > 0.25 else 1
        for f in range(nfront):
            xx = x - face * (0.06 + f * 0.13)
            if kind < 0.55:                                          # boxes / packets
                h = rnd.uniform(0.12, hmax)
                box("goods", (0.11, w - 0.01, h), (xx, y + w / 2, z + h / 2), mt, CW)
            elif kind < 0.8:                                         # tins
                h = rnd.uniform(0.08, 0.14)
                for t in range(max(1, int(w / 0.07))):
                    ind.scyl("tin", 0.03, h, (xx, y + 0.035 + t * 0.07, z), mt, CW, segs=10)
            else:                                                    # bottles
                for t in range(max(1, int(w / 0.06))):
                    lathe("bottle", [(0.025, 0.0), (0.026, 0.16), (0.01, 0.21), (0.01, 0.25), (0.0, 0.25)],
                          (xx, y + 0.03 + t * 0.06, z), mt, segs=8)
        y += w + 0.01


def shelving(x, y0, y1, z, levels, face, seed, depth=0.4, h=1.8):
    """Gondola run along y: back panel at x, shelves reaching toward the shoppers on the `face` side (+1 / -1 in x)."""
    obs = []
    xc = x + face * depth / 2
    obs.append(box("gondola_back", (0.04, y1 - y0, h), (x, (y0 + y1) / 2, z + h / 2), MAT["gondola"], CW))
    obs.append(box("gondola_base", (depth, y1 - y0, 0.14), (xc, (y0 + y1) / 2, z + 0.07), MAT["gondola"], CW))
    for yy in (y0, y1):
        obs.append(box("gondola_end", (depth, 0.03, h), (xc, yy, z + h / 2), MAT["gondola"], CW))
    for i in range(levels):
        zs = z + 0.14 + i * (h - 0.3) / (levels - 1) if levels > 1 else z + 0.14
        obs.append(box("shelf", (depth, y1 - y0, 0.025), (xc, (y0 + y1) / 2, zs), MAT["gondola"], CW))
        box("shelf_tag", (0.01, y1 - y0, 0.035), (x + face * depth, (y0 + y1) / 2, zs - 0.005), MAT["shelf_tag"], CW)
        if i < levels - 1 or levels == 1:
            goods_row(x + face * depth, y0 + 0.03, y1 - 0.03, zs + 0.013, depth, (h - 0.3) / (levels - 1) - 0.06,
                      seed + i, face=face)
    return obs


def build_cafe(sa, sb, z, x1, m):
    ya, yb, xb, ym = sa + 0.12, sb - 0.12, x1 + SHOP_D, (sa + sb) / 2
    front = shop_shell(sa, sb, z, x1, MAT["kiosk_wood"], MAT["cafe_wall"], SHOPS[0][2], SHOPS[0][3], m)
    wood, top = MAT["kiosk_wood"], MAT["counter_top"]
    # striped awning over the front, with a scalloped valance
    n = 9
    for i in range(n):
        y0_ = sa + 0.15 + i * (sb - sa - 0.3) / n
        y1_ = y0_ + (sb - sa - 0.3) / n
        mt = MAT["awning_a"] if i % 2 == 0 else MAT["awning_b"]
        hull("awning", [(x, y, zz + dz) for x, zz in ((x1 - 0.2, z + SHOP_H - 0.05), (x1 - 1.05, z + SHOP_H - 0.45))
                        for y in (y0_, y1_) for dz in (0, 0.025)], CW, mt)
        box("valance", (0.02, y1_ - y0_, 0.18), (x1 - 1.06, (y0_ + y1_) / 2, z + SHOP_H - 0.53), mt, CW)
    for yy in (sa + 0.2, sb - 0.2):
        ind.tube("awning_arm", [(x1 - 0.15, yy, z + SHOP_H - 0.55), (x1 - 1.0, yy, z + SHOP_H - 0.45)], 0.015,
                 MAT["shop_frame"], CW, segs=6)
    # counter parallel to the back wall, with the espresso machine, grinder, pastry case and till
    xc = xb - 1.05
    cy_ = ym + 0.1
    box("counter", (0.55, 2.2, 1.0), (xc, cy_, z + 0.5), wood, CW)
    box("counter_top", (0.62, 2.3, 0.05), (xc - 0.02, cy_, z + 1.025), top, CW)
    box("counter_kick", (0.02, 2.2, 0.1), (xc - 0.285, cy_, z + 0.05), m["dark"], CW)
    for k in range(5):
        box("counter_slat", (0.02, 0.04, 0.9), (xc - 0.285, cy_ - 1.0 + k * 0.5, z + 0.5), MAT["timber_dark"], CW)
    ez = z + 1.05
    ey = ym - 0.55
    ind.finish(box("espresso", (0.42, 0.62, 0.42), (xc + 0.05, ey, ez + 0.21), MAT["car_chrome"], CW, bevel=0.03))
    box("espresso_panel", (0.02, 0.5, 0.12), (xc - 0.165, ey, ez + 0.33), MAT["red_paint"], CW)
    box("espresso_tray", (0.2, 0.55, 0.03), (xc - 0.24, ey, ez + 0.02), m["dark"], CW)
    for dy in (-0.16, 0.16):
        ind.scyl("group_head", 0.04, 0.07, (xc - 0.22, ey + dy, ez + 0.15), MAT["steel_dark"], CW, segs=10)
        box("portafilter", (0.14, 0.025, 0.025), (xc - 0.3, ey + dy, ez + 0.14), m["dark"], CW)
        ind.scyl("cup", 0.03, 0.06, (xc - 0.22, ey + dy, ez + 0.035), m["white"], CW, segs=10)
    for k in range(6):
        ind.scyl("cup", 0.035, 0.07, (xc + 0.05 - 0.09 * (k % 3), ey - 0.2 + 0.12 * (k // 3) + 0.1, ez + 0.42),
                 m["white"], CW, segs=10)
    gy = ym - 0.12
    ind.scyl("grinder", 0.07, 0.25, (xc + 0.05, gy, ez), m["dark"], CW, segs=12)
    lathe("hopper", [(0.04, 0.0), (0.1, 0.18), (0.1, 0.2), (0.0, 0.2)], (xc + 0.05, gy, ez + 0.25), MAT["beans"],
          segs=12)
    # pastry case: lit back, two shelves of cakes and pastries, glass top
    py = ym + 0.45
    box("case_base", (0.45, 0.8, 0.06), (xc - 0.02, py, ez + 0.03), MAT["shop_frame"], CW)
    box("case_back", (0.03, 0.8, 0.42), (xc + 0.19, py, ez + 0.27), MAT["shop_window"], CW)
    box("case_top", (0.45, 0.82, 0.02), (xc - 0.02, py, ez + 0.48), MAT["escalator_glass"], CW)
    for e in (-0.4, 0.4):
        box("case_end", (0.45, 0.02, 0.46), (xc - 0.02, py + e, ez + 0.25), MAT["shop_frame"], CW)
    box("case_shelf", (0.3, 0.76, 0.015), (xc + 0.02, py, ez + 0.27), MAT["escalator_glass"], CW)
    rnd = random.Random(5)
    for zz in (ez + 0.06, ez + 0.28):
        for k in range(4):
            yy = py - 0.28 + k * 0.19
            mt = rnd.choice(GOODS) if rnd.random() < 0.4 else MAT["pastry"]
            if rnd.random() < 0.5:
                lathe("cake", [(0.07, 0.0), (0.07, 0.07), (0.06, 0.085), (0.0, 0.09)], (xc - 0.03, yy, zz), mt, segs=14)
            else:
                ico("bun", 0.045, (xc - 0.03, yy, zz + 0.03), MAT["pastry"], CW, subdiv=1, squash=(1.2, 1, 0.6),
                    smooth=True)
    till_y = ym + 1.0
    ind.finish(box("till", (0.25, 0.3, 0.08), (xc - 0.05, till_y, ez + 0.04), m["dark"], CW, bevel=0.01))
    screen = box("till_screen", (0.02, 0.26, 0.18), (xc - 0.02, till_y, ez + 0.2), m["screen"], CW)
    screen.rotation_euler = (0, -0.3, 0)
    # back bar: shelves of jars, bottles and cup stacks; three lit menu boards above
    for zs in (z + 1.45, z + 1.85):
        box("backbar_shelf", (0.26, yb - ya - 0.5, 0.03), (xb - 0.25, ym, zs), MAT["timber_dark"], CW)
        rnd = random.Random(int(zs * 10))
        y = ya + 0.35
        while y < yb - 0.35:
            r = rnd.random()
            if r < 0.4:
                ind.scyl("jar", 0.05, 0.16, (xb - 0.25, y, zs + 0.015), MAT["escalator_glass"], CW, segs=10)
                ind.scyl("jar_lid", 0.052, 0.025, (xb - 0.25, y, zs + 0.175), MAT["beans"], CW, segs=10)
            elif r < 0.75:
                lathe("syrup", [(0.03, 0.0), (0.03, 0.2), (0.012, 0.26), (0.012, 0.3), (0.0, 0.3)],
                      (xb - 0.25, y, zs + 0.015), rnd.choice(GOODS), segs=8)
            else:
                for c_ in range(4):
                    ind.scyl("cup_stack", 0.04, 0.06, (xb - 0.25, y, zs + 0.015 + c_ * 0.045), m["white"], CW,
                             segs=10, r2=0.034)
            y += rnd.uniform(0.11, 0.17)
    lines = (("COFFEE", "espresso  2.5", "latte  3.4", "flat white  3.6"),
             ("TEA", "green  2.8", "chai  3.2", "matcha  3.9"),
             ("BAKERY", "croissant  2.9", "muffin  2.6", "cake  4.5"))
    for i, ls in enumerate(lines):
        yy = ym + (i - 1) * 0.95
        box("menu_board", (0.03, 0.85, 0.62), (xb - 0.135, yy, z + 2.45), MAT["chalkboard"], CW)
        box("menu_frame", (0.035, 0.9, 0.67), (xb - 0.13, yy, z + 2.45), MAT["timber_dark"], CW)
        text_mesh("menu_title", ls[0], 0.11, MAT["menu_chalk"], (xb - 0.155, yy, z + 2.66), "-x", depth=0.004)
        for j, t in enumerate(ls[1:]):
            text_mesh("menu_line", t, 0.065, MAT["menu_ink"], (xb - 0.155, yy, z + 2.5 - j * 0.11), "-x", depth=0.003)
    # pendant lamps over the counter
    for k in range(3):
        yy = ym - 0.55 + k * 0.75
        px = xc - 0.05
        ind.scyl("pendant_cord", 0.006, 0.75, (px, yy, z + SHOP_H - 0.75), m["dark"], CW, segs=6)
        lathe("pendant", [(0.16, 0.0), (0.15, 0.03), (0.06, 0.2), (0.025, 0.24), (0.0, 0.25)],
              (px, yy, z + SHOP_H - 1.0), MAT["copper"], segs=18, cap=False)
        ico("pendant_bulb", 0.05, (px, yy, z + SHOP_H - 0.98), MAT["flame_core"], CW, subdiv=2, smooth=True)
        lamp((px, yy, z + SHOP_H - 1.05), T.hexlin("#ffb469"), 28, 0.1, spot=False)
    # inside: a bar ledge along the side wall with stools, a plant
    box("ledge", (1.1, 0.3, 0.04), (x1 + 0.65, ya + 0.27, z + 1.05), MAT["counter_top"], CW)
    for k in range(2):
        box("ledge_bracket", (0.03, 0.25, 0.2), (x1 + 0.25 + k * 0.8, ya + 0.245, z + 0.93), MAT["chair_frame"], CW)
        sx = x1 + 0.4 + k * 0.5
        ind.scyl("stool_leg", 0.02, 0.72, (sx, ya + 0.62, z), MAT["chair_frame"], CW, segs=8)
        ind.scyl("stool_foot", 0.14, 0.02, (sx, ya + 0.62, z), MAT["chair_frame"], CW, segs=14)
        ind.scyl("stool_seat", 0.16, 0.05, (sx, ya + 0.62, z + 0.72), MAT["kiosk_wood"], CW, segs=16)
    K("furniture-kit", "pottedPlant", xb - 0.45, yb - 0.4, z, s=1.2)
    # outside: two tables for two and a chalk A-board
    tables = []
    for (tx, ty) in ((x1 - 1.35, ym - 0.95), (x1 - 1.35, ym + 0.95)):
        t_, ch = bistro(tx, ty, z, 2, a0=math.pi / 2)
        tables += t_ + ch
    aboard = [hull("aboard", [(x1 - 0.55 + dx, ym + 1.65 + dy, z + dz) for dx, dz in ((-0.22, 0), (-0.02, 0.85),
                                                                                       (0.18, 0), (-0.02, 0.85))
                              for dy in (-0.25, 0.25)], CW, MAT["chalkboard"])]
    text_mesh("aboard_txt", "OPEN", 0.12, MAT["menu_chalk"], (x1 - 0.69, ym + 1.65, z + 0.5), "-x", depth=0.004)
    return front, tables


def build_market(sa, sb, z, x1, m):
    ya, yb, xb, ym = sa + 0.12, sb - 0.12, x1 + SHOP_D, (sa + sb) / 2
    front = shop_shell(sa, sb, z, x1, MAT["mall_floor"], MAT["shop_wall"], SHOPS[1][2], SHOPS[1][3], m)
    # chiller cabinets along the back wall: lit interiors with drinks, glass door frames and handles
    nd = 4
    dw = (yb - ya - 0.24) / nd
    for i in range(nd):
        yc = ya + 0.12 + (i + 0.5) * dw
        box("chiller", (0.6, dw, 2.15), (xb - 0.42, yc, z + 1.075), MAT["gondola"], CW)
        box("chiller_glow", (0.02, dw - 0.1, 1.75), (xb - 0.73, yc, z + 1.12), MAT["fridge_glow"], CW)
        for k in range(5):
            zs = z + 0.3 + k * 0.36
            box("chiller_shelf", (0.03, dw - 0.1, 0.02), (xb - 0.745, yc, zs), MAT["gondola"], CW)
            rnd = random.Random(i * 10 + k)
            for b in range(int((dw - 0.14) / 0.075)):
                mt = rnd.choice(GOODS)
                lathe("drink", [(0.028, 0.0), (0.028, 0.2), (0.012, 0.26), (0.0, 0.27)] if rnd.random() < 0.6 else
                      [(0.032, 0.0), (0.032, 0.13), (0.0, 0.13)],
                      (xb - 0.77, yc - dw / 2 + 0.09 + b * 0.075, zs + 0.01), mt, segs=8)
        box("chiller_frame", (0.03, 0.05, 1.9), (xb - 0.79, yc - dw / 2 + 0.025, z + 1.12), MAT["shop_frame"], CW)
        box("chiller_handle", (0.03, 0.02, 0.5), (xb - 0.81, yc + dw / 2 - 0.1, z + 1.2), MAT["car_chrome"], CW)
        box("chiller_kick", (0.04, dw, 0.15), (xb - 0.73, yc, z + 0.075), m["dark"], CW)
        box("chiller_header", (0.04, dw, 0.22), (xb - 0.73, yc, z + 2.1), MAT["fascia"], CW)
    text_mesh("chiller_txt", "COLD DRINKS", 0.12, MAT["fridge_glow"], (xb - 0.76, ym, z + 2.1), "-x", depth=0.004)
    # wall shelving along the far side wall (open toward -y), an island gondola, a fruit and veg stand
    sy_ = yb - 0.14                                                  # back panel of the wall run
    x0_, x1_ = x1 + 0.3, xb - 0.95
    box("gondola_back", (x1_ - x0_, 0.04, 1.8), ((x0_ + x1_) / 2, sy_, z + 0.9), MAT["gondola"], CW)
    for i in range(4):
        zs = z + 0.14 + i * 0.47
        box("shelf", (x1_ - x0_, 0.36, 0.025), ((x0_ + x1_) / 2, sy_ - 0.2, zs), MAT["gondola"], CW)
        box("shelf_tag", (x1_ - x0_, 0.01, 0.035), ((x0_ + x1_) / 2, sy_ - 0.38, zs - 0.005), MAT["shelf_tag"], CW)
        if i < 3:                                    # goods_row runs along y: build at the origin, turn it
            before = set(CW.objects)
            goods_row(0.0, 0.03, x1_ - x0_ - 0.03, 0.0, 0.36, 0.38, 70 + i, face=1)
            place([o for o in CW.objects if o not in before], x0_, sy_ - 0.38, zs + 0.013, -math.pi / 2)
    for sg in (1, -1):                               # island gondola, stocked on both sides
        shelving(x1 + 0.95, ym - 0.6, ym + 0.65, z, 4, sg, 90 + sg, depth=0.32, h=1.35)
    # checkout by the door
    co_y = ya + 0.45
    box("checkout", (0.9, 0.5, 0.9), (x1 + 0.75, co_y, z + 0.45), MAT["shop_wall"], CW)
    box("checkout_top", (0.95, 0.55, 0.04), (x1 + 0.75, co_y, z + 0.92), MAT["counter_top"], CW)
    box("checkout_belt", (0.6, 0.35, 0.02), (x1 + 0.6, co_y, z + 0.95), m["dark"], CW)
    ind.finish(box("register", (0.25, 0.3, 0.1), (x1 + 1.0, co_y, z + 0.99), m["dark"], CW, bevel=0.01))
    scr = box("register_screen", (0.02, 0.26, 0.18), (x1 + 1.0, co_y, z + 1.17), m["screen"], CW)
    scr.rotation_euler = (0, 0.3, 0)
    box("sale_poster", (0.6, 0.02, 0.85), (x1 + 0.8, ya + 0.135, z + 1.9), MAT["poster"], CW)
    text_mesh("sale_txt", "SALE", 0.18, m["white"], (x1 + 0.8, ya + 0.15, z + 2.1), "+y", depth=0.004)
    text_mesh("sale_txt2", "-30%", 0.14, MAT["fridge_glow"], (x1 + 0.8, ya + 0.15, z + 1.8), "+y", depth=0.004)
    for xx in (x1 + 0.7, x1 + 1.7):
        box("ceiling_panel", (0.5, yb - ya - 0.6, 0.03), (xx, ym, z + SHOP_H - 0.03), m["cool_light"], CW)
        lamp((xx, ym, z + SHOP_H - 0.4), T.hexlin("#eef4ff"), 40, 0.3, spot=False)
    # fruit stand outside the window: two tiers of tilted crates
    stand = []
    sx, sy = x1 - 0.45, ya + 0.3
    stand.append(box("stand_frame", (0.6, 0.84, 0.5), (sx, sy, z + 0.25), MAT["kiosk_wood"], CW))
    stand.append(box("stand_riser", (0.3, 0.84, 0.22), (sx + 0.15, sy, z + 0.61), MAT["kiosk_wood"], CW))
    fruits = (("orange", 0.045), ("apple", 0.042), ("lime", 0.035), ("aubergine", 0.05))
    for k, (fruit, r) in enumerate(fruits):
        tier = k // 2
        cxr, cyr, czr = sx - 0.15 + 0.3 * tier, sy - 0.2 + 0.4 * (k % 2), z + 0.56 + 0.22 * tier
        crate = box("crate", (0.3, 0.38, 0.1), (cxr, cyr, czr), MAT["crate"], CW)
        crate.rotation_euler = (0, 0.2, 0)
        stand.append(crate)
        rnd = random.Random(k)
        for i in range(3):
            for j in range(4):
                u, v = -0.09 + i * 0.09, -0.135 + j * 0.09
                ico("fruit", r, (cxr + u * math.cos(0.2), cyr + v, czr + 0.05 + r * 0.6 - u * math.sin(0.2) +
                                 rnd.uniform(0, 0.012)),
                    MAT["fruit_" + fruit], CW, subdiv=1, squash=(1, 1, 1.25 if fruit == "aubergine" else 0.95),
                    smooth=True)
    return front, stand


def build_city(m):
    x0, x1, y0, y1 = T.STREET
    for yy in (y0 - 0.1, y1 + 0.1):
        box("curb", (x1 - x0, 0.2, 0.14), ((x0 + x1) / 2, yy, 0.07), MAT["curb"], CW)
    for o in (K("city-kit-commercial", "building-skyscraper-a", -10.2, 4.8, 0, s=0.72),
              K("city-kit-commercial", "building-c", -5.4, 5.0, 0, s=0.92),
              K("city-kit-commercial", "building-h", -14.6, 3.6, 0, s=0.74)):
        claim(o.location.x, o.location.y, 3.2)
    # both cars parked along the kerb on the building side, nose to tail
    det("car", "city street", *car("sedan", -9.6, 9.75, 0.0, MAT["car_red"]))
    det("taxi", "city street", *car("taxi", -5.3, 9.75, 0.0, MAT["taxi_yellow"], taxi=True))
    det("traffic light", "city street", K("city-kit-roads", "traffic-light", -2.8, 12.8, 0, rot=math.pi, s=0.85))
    det("traffic cone", "city street", K("car-kit", "cone", -12.4, 8.4, 0, s=0.9))
    # light-square's arm points +y at rot 0: turn each one so it hangs over the street
    street_pole("street_light", -10.0, 12.95, -math.pi / 2, "street light", "sidewalk")
    det("bench", "sidewalk", *bench(-7.3, 13.75, ground_z(-7.3, 13.75, 0.8), -math.pi / 2))
    # dumpster (front = -x at rot 0) with its back against the back edge, front toward the street
    det("dumpster", "sidewalk", K("city-kit-roads", "dumpster", -12.4, B - 0.95, 0, rot=math.pi / 2, s=0.85))
    K("nature-kit", "tree_default", -15.4, 15.0, 0, s=0.9)
    K("nature-kit", "tree_default", -15.4, 11.0, 0, s=0.8)
    street_pole("street_light", -2.9, 7.35, math.pi / 2)
    K("nature-kit", "tree_small", -2.8, 1.6, 0)
    metro_entrance(m)


def ground_z(x, y, r=0.5):
    """Lowest terrain point under a footprint, so props never float on slopes."""
    pts = [(x, y)] + [(x + r * math.cos(a), y + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 8, False)]
    return min(terrain_h(px, py) for px, py in pts) - 0.03


def scatter(fn, n, area, rmin, ok, seed, avoid=2.2):
    rnd = random.Random(seed)
    placed, tries = 0, 0
    (xa, xb), (ya, yb) = area
    xa, xb, ya, yb = max(xa, -B + rmin + 0.3), min(xb, B - rmin - 0.3), max(ya, -B + rmin + 0.3), min(yb, B - rmin - 0.3)
    while placed < n and tries < n * 80:
        tries += 1
        x, y = rnd.uniform(xa, xb), rnd.uniform(ya, yb)
        if not ok(x, y) or route_dist(x, y) < avoid or not free(x, y, rmin):
            continue
        fn(x, y, rnd)
        claim(x, y, rmin)
        placed += 1


def kenney_fn(models, scale=(0.85, 1.15)):
    return lambda x, y, rnd: K("nature-kit", rnd.choice(models), x, y, rot=rnd.uniform(0, 6.28),
                               s=rnd.uniform(*scale))


def campfire(x, y):
    """Kenney logs, flame tongues (animated in the browser, see FIRES), a bed of embers and its lamp."""
    logs = K("nature-kit", "campfire_logs", x, y)
    cz = terrain_h(x, y) + 0.06
    tongues = [lathe("flame", [(0.1, 0.0), (0.12, 0.12), (0.07, 0.35), (0.0, 0.62 - 0.08 * k)],
                     (x + 0.1 * math.cos(2.1 * k), y + 0.1 * math.sin(2.1 * k), cz), MAT["fire"], segs=9,
                     seed=40 + k, jitter=0.15) for k in range(3)]
    tongues.append(lathe("flame_core", [(0.09, 0.0), (0.08, 0.15), (0.0, 0.38)], (x, y, cz),
                         MAT["flame_core"], segs=8, seed=44, jitter=0.1))
    disk("embers_bed", 0.2, (x, y, cz - 0.02), MAT["fire"], segs=12)
    mover("fire_camp", (x, y, cz), None, tongues)
    FIRES.append(("fire_camp", (x, y, cz), "camp"))
    lamp((x, y, cz + 0.55), T.hexlin("#ff9a40"), 80, 0.25)
    return logs


def gazebo(cx, cy, face):
    """Octagonal timber gazebo: deck, eight posts, balustrade (open on the side facing `face`, radians),
    ring beam, shingled roof with a finial, a table and a hanging lantern."""
    z0 = ground_z(cx, cy, 1.9)
    wood, R = MAT["kiosk_wood"], 1.5
    rot = (0, 0, math.pi / 8)
    obs = [ind.finish(lathe("gazebo_deck", [(R + 0.25, 0.0), (R + 0.25, 0.32), (0.0, 0.32)], (cx, cy, z0), wood,
                            segs=8, rot=rot))]
    zd = z0 + 0.32
    angs = [face + (k + 0.5) * math.pi / 4 for k in range(8)]            # posts either side of the entrance
    P = [(cx + R * math.cos(a), cy + R * math.sin(a)) for a in angs]
    for x, y in P:
        obs.append(ind.scyl("gazebo_post", 0.075, 2.25, (x, y, zd), wood, CW, segs=8))
    for k in range(7):                                             # balustrade on every side but the entrance
        (xa, ya), (xb, yb) = P[k], P[k + 1]
        ind.railing("gazebo_rail", [(xa, ya, zd), (xb, yb, zd)], wood, CW, h=0.85, post=0.22, r=0.03)
    zr = zd + 2.25
    obs.append(ind.finish(lathe("gazebo_beam", [(R + 0.12, 0.0), (R + 0.12, 0.2), (R - 0.12, 0.2), (R - 0.12, 0.0)],
                                (cx, cy, zr - 0.1), wood, segs=8, rot=rot)))
    obs.append(ind.finish(lathe("gazebo_roof", [(R + 0.5, 0.0), (R + 0.5, 0.1), (0.0, 1.35)], (cx, cy, zr + 0.08),
                                MAT["shingle"], segs=8, rot=rot)))
    ind.scyl("gazebo_finial", 0.06, 0.35, (cx, cy, zr + 1.35), wood, CW, segs=8)
    ico("gazebo_finial_ball", 0.09, (cx, cy, zr + 1.72), wood, CW, subdiv=1)
    for k in range(2):                                             # entrance steps
        d = R + 0.45 + k * 0.3
        box("gazebo_step", (0.32, 1.1, 0.12), (cx + d * math.cos(face), cy + d * math.sin(face), z0 + 0.22 - k * 0.11),
            wood, CW, rot_z=face)
    obs.append(ind.scyl("gazebo_table", 0.55, 0.06, (cx, cy, zd + 0.72), wood, CW, segs=16))
    ind.scyl("gazebo_table_leg", 0.07, 0.72, (cx, cy, zd), wood, CW, segs=8)
    ind.tube("gazebo_chain", [(cx, cy, zr + 0.6), (cx, cy, zr - 0.45)], 0.012, MAT["steel_dark"], CW, segs=6)
    box("gazebo_lantern", (0.18, 0.18, 0.26), (cx, cy, zr - 0.6), MAT["warm_window"], CW)
    lamp((cx, cy, zr - 0.75), WARM, 45, 0.2)
    claim(cx, cy, 2.4)
    return obs


def build_forest(m):
    """Front-left: summer pine forest with a campsite by the trail, a gazebo in the clearing and the lake."""
    # campsite west of the trail: tent facing the fire, a log to sit on
    fx, fy = -12.4, -4.7
    det("tent", "forest campsite", K("nature-kit", "tent_detailedOpen", -13.8, -6.0, rot=2.32))
    det("campfire", "forest campsite", campfire(fx, fy))
    det("log", "forest campsite", K("nature-kit", "log", -11.3, -5.7, rot=0.3))
    claim(-12.8, -5.2, 2.2)
    # clearing inside the bend of the trail: the gazebo, an old stump, a fallen log and a rock
    det("gazebo", "forest clearing", *gazebo(-5.6, -7.4, math.pi))
    det("stump", "forest clearing", K("nature-kit", "stump_oldTall", -3.4, -4.4))
    det("log", "forest clearing", K("nature-kit", "log_large", -3.6, -10.2, rot=1.2, s=0.8))
    det("rock", "forest clearing", boulder(-2.6, -7.6, ground_z(-2.6, -7.6, 0.7), 0.75, 11, MAT["boulder"]))
    build_lake(m)
    det("mushrooms", "lakeshore", K("nature-kit", "mushroom_redGroup", -6.6, -15.5, s=1.2))
    K("nature-kit", "plant_bushLarge", -15.6, -6.4)
    dry = lambda x, y: T.lake_d(x, y) > T.LAKE[2] + 1.3
    forest = lambda x, y: natural_w(x, y) > 0.9 and snow_w(x, y) < 0.3 and dry(x, y)
    edge = lambda x, y: 0.15 < natural_w(x, y) < 0.95 and snow_w(x, y) < 0.5 and x < -0.5
    area = ((-16.4, -0.8), (-16.4, -1.0))
    scatter(lambda x, y, r: pine(x, y, r.uniform(3.4, 6.0), r.randrange(9999), snowy=False), 26, area, 1.2,
            forest, 21)
    scatter(lambda x, y, r: pine(x, y, r.uniform(1.6, 2.6), r.randrange(9999), snowy=False), 8, area, 0.8,
            forest, 26, avoid=1.6)
    scatter(kenney_fn(["grass_large", "flower_yellowA", "plant_bushSmall"], (0.8, 1.2)), 22, area, 0.4, forest,
            22, avoid=1.1)
    scatter(lambda x, y, r: boulder(x, y, ground_z(x, y, 0.3), r.uniform(0.2, 0.45), r.randrange(9999),
                                    MAT["boulder"]), 10, area, 0.5, forest, 24, avoid=1.1)
    # soft edge toward the city paving: a few shrubs, no hedge
    scatter(kenney_fn(["plant_bushSmall", "plant_bush", "grass_large"], (0.7, 1.0)), 12,
            ((-16.4, -0.5), (-2.0, 2.5)), 0.7, edge, 25, avoid=1.4)


def disk(name, r, loc, material, segs=32, seed=0, jitter=0.0):
    """Flat disk facing up (lake surface, lily pads)."""
    rnd = random.Random(seed)
    bm = bmesh.new()
    c = bm.verts.new((0, 0, 0))
    ring = [bm.verts.new((r * (1 + rnd.uniform(-jitter, jitter)) * math.cos(2 * math.pi * k / segs),
                          r * (1 + rnd.uniform(-jitter, jitter)) * math.sin(2 * math.pi * k / segs), 0))
            for k in range(segs)]
    for k in range(segs):
        bm.faces.new((c, ring[k], ring[(k + 1) % segs]))
    return kit._obj(name, bm, material, CW, loc)


def rowboat(x, y, z, yaw):
    """Clinker-built rowboat, built at the origin (+x = bow) and placed: a lofted hull shell with a
    transom stern, round bilge, rocker and sheer (antifouling below, white topsides with a stripe, varnished
    inside), lap lines, rubbing strakes, keel and stem, ribs, floorboards, three thwarts, oarlocks, and the
    oars shipped with their blades resting on the water."""
    L2, B0, D, TH = 1.55, 0.62, 0.5, 0.03
    NS = 10

    def stn(u):                                       # half beam, keel and sheer height at u (-1 stern .. 1 bow)
        b = B0 * (1 - abs(u) ** 2.4) if u >= 0 else B0 * (1 - 0.24 * u * u)
        return max(b, 0.02), 0.16 * max(0.0, u) ** 3 + 0.05 * max(0.0, -u) ** 2, D + 0.05 * u * u + 0.1 * max(0.0, u) ** 3

    def prof(u, inner=False):                         # half profile from the keel (s=0) to the sheer (s=1)
        b, zb, zt = stn(u)
        if inner:
            b, zb = max(b - TH, 0.005), zb + TH
        return [(b * math.sin(s * math.pi / 2) ** 0.7, zb + (zt - zb) * (1 - math.cos(s * math.pi / 2)) ** 0.85, s)
                for s in np.linspace(0, 1, NS)]
    us = [math.sin(math.pi / 2 * t) for t in np.linspace(-1, 1, 30)]
    bm = bmesh.new()
    rings, tags = [], []
    for u in us:
        o, i_ = prof(u), prof(u, True)
        pts = [(-yy, zz, s, "o") for yy, zz, s in reversed(o)] + [(yy, zz, s, "o") for yy, zz, s in o[1:]] + \
              [(yy, zz, s, "i") for yy, zz, s in reversed(i_)] + [(-yy, zz, s, "i") for yy, zz, s in i_[1:]]
        rings.append([bm.verts.new((u * L2, yy, zz)) for yy, zz, _, _ in pts])
        tags = [(s, k) for _, _, s, k in pts]
    n = len(rings[0])
    for a, b in zip(rings, rings[1:]):
        for j in range(n):
            f = bm.faces.new((a[j], b[j], b[(j + 1) % n], a[(j + 1) % n]))
            (s0, k0), (s1, k1) = tags[j], tags[(j + 1) % n]
            if k0 != k1 or k0 == "i":
                f.material_index = 3                               # inside and the capping: varnished wood
            else:
                s_ = (s0 + s1) / 2
                f.material_index = 2 if s_ < 0.42 else (1 if s_ > 0.86 else 0)
    bm.faces.new(list(reversed(rings[0]))).material_index = 3   # transom
    bm.faces.new(rings[-1]).material_index = 0
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("rowboat")
    bm.to_mesh(me)
    bm.free()
    for mt in (MAT["boat_white"], MAT["boat_stripe"], MAT["boat_bottom"], MAT["boat_wood"]):
        me.materials.append(mt)
    hull_ob = bpy.data.objects.new("rowboat", me)
    CW.objects.link(hull_ob)
    obs = [ind.finish(hull_ob, 35)]
    wood, dark = MAT["boat_wood"], MAT["timber_dark"]

    def along(s, side, inner=False, off=0.0):           # a line along the hull at profile parameter s
        out = []
        for u in us[1:-1]:
            yy, zz, _ = prof(u, inner)[int(round(s * (NS - 1)))]
            out.append(Vector((u * L2, side * (yy + off), zz)))
        return out
    for side in (-1, 1):
        for s in (3 / 9, 5 / 9, 7 / 9):                    # lap lines of the strakes
            obs.append(ind.tube("boat_lap", along(s, side, off=0.006), 0.007, MAT["boat_lap"], CW, segs=5))
        obs.append(ind.tube("boat_rubrail", along(1.0, side, off=0.02), 0.024, dark, CW, segs=8))
        obs.append(ind.tube("boat_inwale", along(1.0, side, True, off=-0.02), 0.016, wood, CW, segs=6))
    obs.append(ind.tube("boat_keel", [Vector((u * L2, 0, stn(u)[1] - 0.025)) for u in us[1:-1]], 0.03, dark, CW,
                        segs=6))
    b_, zb_, zt_ = stn(1.0)
    obs.append(ind.tube("boat_stem", [Vector((L2 + 0.02, 0, zb_ - 0.02)), Vector((L2 + 0.03, 0, zt_ + 0.04))], 0.03,
                        dark, CW, segs=6))
    for u in np.linspace(-0.8, 0.8, 9):                     # ribs
        pr = prof(u, True)
        pts = [Vector((u * L2, -yy, zz + 0.012)) for yy, zz, _ in reversed(pr)] + \
              [Vector((u * L2, yy, zz + 0.012)) for yy, zz, _ in pr[1:]]
        obs.append(ind.tube("boat_rib", pts, 0.012, dark, CW, segs=5))
    for dy in (-0.14, 0.0, 0.14):                           # floorboards
        obs.append(box("boat_floor", (2.0, 0.11, 0.02), (-0.15, dy, 0.07), wood, CW))
    for u in (-0.72, 0.02, 0.58):                           # thwarts
        b, zb, zt = stn(u)
        zs = zt - 0.17
        w = 2 * max(yy for yy, zz, _ in prof(u, True) if zz <= zs + 0.02)
        obs.append(ind.finish(box("boat_thwart", (0.22, w, 0.035), (u * L2, 0, zs), wood, CW, bevel=0.008)))
    ol = 0.02 * L2              # one oar shipped in its oarlock with the blade on the water, one stowed inside
    for side in (-1, 1):
        b, zb, zt = stn(0.02)
        lock = Vector((ol + 0.28, side * (b + 0.02), zt + 0.05))
        obs.append(box("boat_oarlock", (0.05, 0.05, 0.1), lock - Vector((0, 0, 0.04)), MAT["steel_dark"], CW))
        if side > 0:
            handle, tipp = Vector((0.95, 0.16, 0.41)), Vector((-1.25, 0.24, 0.41))
            d = (tipp - handle).normalized()
            obs.append(ind.tube("boat_oar", [handle, tipp - d * 0.5], 0.022, wood, CW, segs=8))
            blade = [tipp - d * k + Vector((0, w_, t_)) for k, w_ in ((0.55, 0.03), (0.4, 0.075), (0.0, 0.08))
                     for w_ in (w_, -w_) for t_ in (-0.012, 0.012)]
            obs.append(hull("boat_blade", blade, CW, wood))
            continue
        tipp = Vector((ol - 1.05, side * (b + 1.35), 0.17))
        d = (tipp - lock).normalized()
        handle = lock - d * 0.75
        obs.append(ind.tube("boat_oar", [handle, tipp - d * 0.5], 0.022, wood, CW, segs=8))
        perp = Vector((-d.y, d.x, 0)).normalized()
        blade = [tipp - d * k + perp * w_ + Vector((0, 0, t_)) for k, w_ in ((0.55, 0.03), (0.4, 0.075), (0.0, 0.08))
                 for w_ in (w_, -w_) for t_ in (-0.012, 0.012)]
        obs.append(hull("boat_blade", blade, CW, wood))
    return place(obs, x, y, z, yaw)


def duck(name, x, y, z, kind):
    """Mallard drake / hen or a duckling, at the origin facing +x, then moved to (x, y, z) (the waterline)."""
    s = 1.0 if kind in ("drake", "hen") else 0.45
    body = {"drake": MAT["duck_grey"], "hen": MAT["duck_brown"], "duckling": MAT["duck_yellow"]}[kind]
    head = {"drake": MAT["duck_green"], "hen": MAT["duck_brown"], "duckling": MAT["duck_yellow"]}[kind]
    wing = {"drake": MAT["duck_brown"], "hen": MAT["duck_dark"], "duckling": MAT["duck_down"]}[kind]
    obs = [ico(name, 0.2 * s, (0, 0, 0.055 * s), body, CW, subdiv=2, squash=(1.15, 0.72, 0.55), smooth=True)]
    if kind == "drake":
        obs.append(ico(name, 0.11 * s, (0.13 * s, 0, 0.09 * s), MAT["duck_chest"], CW, subdiv=2, squash=(0.9, 1.1, 0.9),
                       smooth=True))
    tail = cyl(name, 0.07 * s, 0.14 * s, (-0.17 * s, 0, 0.08 * s), MAT["duck_dark"] if kind != "duckling" else wing, CW,
               segs=8, r2=0.0)
    tail.rotation_euler = (0, -math.pi / 2 - 0.45, 0)
    tail.scale = (1, 0.6, 1)
    obs.append(tail)
    for sd in (-1, 1):
        obs.append(ico(name, 0.14 * s, (-0.03 * s, sd * 0.085 * s, 0.1 * s), wing, CW, subdiv=2,
                       squash=(1.3, 0.38, 0.45), smooth=True))
    nk = cyl(name, 0.055 * s, 0.14 * s, (0.15 * s, 0, 0.1 * s), head, CW, segs=10)
    nk.rotation_euler = (0, 0.25, 0)
    obs.append(nk)
    if kind == "drake":
        obs.append(cyl(name, 0.058 * s, 0.018 * s, (0.17 * s, 0, 0.19 * s), MAT["duck_white"], CW, segs=10))
    obs.append(ico(name, 0.085 * s, (0.2 * s, 0, 0.27 * s), head, CW, subdiv=2, squash=(1.2, 0.85, 0.92), smooth=True))
    bk = cyl(name, 0.034 * s, 0.1 * s, (0.26 * s, 0, 0.25 * s), MAT["duck_beak"], CW, segs=8, r2=0.022 * s)
    bk.rotation_euler = (0, math.pi / 2 + 0.15, 0)
    bk.scale = (0.55, 1, 1)
    obs.append(bk)
    for sd in (-1, 1):
        obs.append(ico(name, 0.014 * s, (0.25 * s, sd * 0.062 * s, 0.29 * s), MAT["coal"], CW, subdiv=1))
    return place(obs, x, y, z, 0.0)


def build_lake(m):
    """Lake filling the front-left corner of the forest, cut open by the two faces (the water shows in
    section on them): jetty, moored rowboat, ducks (animated in the browser), reeds and lily pads."""
    cx, cy, r, wz = T.LAKE                                          # centre = the corner itself
    rnd = random.Random(17)
    # water surface: the terrain grid's cells round the corner that dip below the water level
    n = int(round(2 * B / RES))
    xs = np.linspace(-B, B, n + 1)
    k_ = int(np.searchsorted(xs, -B + r + 2.0))
    gx = xs[:k_ + 1]
    H_ = T.terrain_h(*np.meshgrid(gx, gx, indexing="ij"))
    bm = bmesh.new()
    vs = {}

    def V_(i, j):
        if (i, j) not in vs:
            vs[(i, j)] = bm.verts.new((gx[i], gx[j], wz))
        return vs[(i, j)]
    for i in range(k_):
        for j in range(k_):
            if min(H_[i, j], H_[i + 1, j], H_[i, j + 1], H_[i + 1, j + 1]) < wz + 0.05 and \
                    T.lake_d((gx[i] + gx[i + 1]) / 2, (gx[j] + gx[j + 1]) / 2) < r + 0.9:
                bm.faces.new((V_(i, j), V_(i + 1, j), V_(i + 1, j + 1), V_(i, j + 1)))
    water = kit._obj("lake", bm, MAT["lake"], CW)
    det("lake", "lakeshore", water)
    # the water in section on the two cut faces: from the lake bed (the face's top edge) up to the surface
    bm = bmesh.new()
    for axis in (0, 1):
        prev = None
        for t in gx:
            p = (-B, t) if axis == 0 else (t, -B)
            hb = float(T.terrain_h(*p))
            cur = (bm.verts.new((*p, min(hb, wz))), bm.verts.new((*p, wz))) if hb < wz else None
            if prev and cur:                                       # facing out of the cube
                q = (prev[0], cur[0], cur[1], prev[1])
                bm.faces.new(q[::-1] if axis == 0 else q)
            prev = cur
    kit._obj("lake_section", bm, MAT["lake_section"], CW)
    # wooden jetty from the inner shore toward the corner, on posts down to the lake bed
    a = math.radians(48)
    ux, uy = math.cos(a), math.sin(a)
    jetty = []
    for k in range(11):
        d = r + 0.9 - k * 0.32
        o = box("jetty_plank", (0.28, 1.1, 0.06), (cx + ux * d, cy + uy * d, wz + 0.28), MAT["kiosk_wood"], CW)
        o.rotation_euler.z = a
        jetty.append(o)
    for d in (r + 0.8, r - 0.6, r - 2.2):
        for sgn in (-1, 1):
            px_, py_ = cx + ux * d - uy * 0.5 * sgn, cy + uy * d + ux * 0.5 * sgn
            zb = float(T.terrain_h(px_, py_)) - 0.1
            cyl("jetty_post", 0.06, wz + 0.4 - zb, (px_, py_, zb), MAT["timber_dark"], CW, segs=8)
    for sgn in (-1, 1):                                             # stringers under the planks
        o = box("jetty_beam", (3.5, 0.08, 0.1), (cx + ux * (r - 0.7) - uy * 0.45 * sgn,
                                                 cy + uy * (r - 0.7) + ux * 0.45 * sgn, wz + 0.2), MAT["timber_dark"], CW)
        o.rotation_euler.z = a
    det("jetty", "lakeshore", *jetty)
    # rowboat moored along the jetty's north side, painter tied to the end post
    d0 = r - 2.0
    bx, by = cx + ux * d0 - uy * 1.4, cy + uy * d0 + ux * 1.4
    boat = rowboat(bx, by, wz - 0.16, a + math.pi + 0.08)
    end_post = Vector((cx + ux * (r - 2.2) - uy * 0.5, cy + uy * (r - 2.2) + ux * 0.5, wz + 0.32))
    bow = Vector((bx - ux * 1.58, by - uy * 1.58, wz + 0.5))
    mid = (bow + end_post) / 2 - Vector((0, 0, 0.18))
    ind.tube("painter", [bow, mid, end_post], 0.012, MAT["rope"], CW, segs=5)
    det("rowboat", "lakeshore", *boat)
    # ducks: a hen with three ducklings on one loop, a pair on another (they swim in the browser)
    DUCKS.clear()
    for (ccx, ccy, rx, ry, seed, kinds, speed, gap) in (
            (2.6, 1.85, 1.35, 0.8, 3, ("hen", "duckling", "duckling", "duckling"), 0.16, 0.42),
            (5.2, 1.5, 0.75, 0.5, 4, ("drake", "hen"), 0.12, 0.6)):
        rr = random.Random(seed)
        ph = [rr.uniform(0, 6.28) for _ in range(3)]
        path = []
        for k in range(36):
            t = 2 * math.pi * k / 36
            wob = 1 + 0.12 * math.sin(2 * t + ph[0]) + 0.07 * math.sin(3 * t + ph[1])
            path.append((cx + ccx + rx * wob * math.cos(t), cy + ccy + ry * wob * math.sin(t), wz))
        nodes = []
        for i, kind in enumerate(kinds):
            p0 = path[(len(path) - 1 - i * 2) % len(path)]
            name = f"duck{len(DUCKS)}_{i}"
            mover(name, p0, None, duck(name, p0[0], p0[1], p0[2], kind))
            nodes.append(name)
        DUCKS.append(dict(nodes=nodes, path=path, speed=speed, gap=gap))
    # lily pads (some with a flower) on the inner side, reeds and stones round the shore
    pads = []
    for i in range(9):
        ang, d = rnd.uniform(math.radians(74), math.radians(87)), rnd.uniform(2.5, r - 1.6)
        p = (cx + d * math.cos(ang), cy + d * math.sin(ang), wz + 0.015)
        pads.append(disk("lily_pad", rnd.uniform(0.14, 0.24), p, MAT["lily"], segs=10, seed=i))
        if i % 3 == 0:
            ico("lily_flower", 0.05, (p[0], p[1], p[2] + 0.03), MAT["lily_flower"], CW, subdiv=1, squash=(1, 1, 0.6))
    det("lily pads", "lakeshore", *pads)
    placed = 0
    for i in range(600):
        if placed >= 30:
            break
        ang = rnd.uniform(0.05, math.pi / 2 - 0.05)
        d = rnd.uniform(r - 0.2, r + 1.0)
        x, y = cx + d * math.cos(ang), cy + d * math.sin(ang)
        ld = float(T.lake_d(x, y))
        if not (r + 0.1 < ld < r + 0.9) or abs(ang - a) < 0.2 or x < -B + 0.4 or y < -B + 0.4:
            continue
        if rnd.random() < 0.7:
            K("nature-kit", "grass_large", x, y, rot=rnd.uniform(0, 6.28), s=rnd.uniform(0.8, 1.3))
        else:
            boulder(x, y, ground_z(x, y, 0.3), rnd.uniform(0.15, 0.32), 700 + i, MAT["boulder"])
        placed += 1
    claim(cx, cy, r + 1.0)


def snowman(x, y, face):
    """Three snowballs, coal eyes and buttons, carrot nose, stick arms, hat and scarf; `face` = heading."""
    z = ground_z(x, y, 0.5)
    fx, fy = math.cos(face), math.sin(face)
    px, py = -fy, fx
    obs = [ico("snowman", r, (x, y, z + h), MAT["snowman"], CW, subdiv=2) for r, h in
           ((0.55, 0.45), (0.4, 1.18), (0.28, 1.72))]
    for sgn in (-1, 1):                                            # eyes
        ico("coal", 0.04, (x + fx * 0.24 + px * 0.09 * sgn, y + fy * 0.24 + py * 0.09 * sgn, z + 1.79),
            MAT["coal"], CW, subdiv=1)
    for k in range(3):                                             # buttons
        ico("coal", 0.045, (x + fx * (0.38 - 0.02 * abs(k - 1)), y + fy * (0.38 - 0.02 * abs(k - 1)),
                            z + 1.04 + k * 0.15), MAT["coal"], CW, subdiv=1)
    cyl("carrot", 0.05, 0.3, (x + fx * 0.25, y + fy * 0.25, z + 1.71), MAT["carrot"], CW, segs=8, r2=0.0,
        rot=(math.pi / 2, 0, face + math.pi / 2))
    for sgn in (-1, 1):                                            # stick arms, raised a little
        d = Vector((px * sgn * 0.85, py * sgn * 0.85, 0.5)).normalized()
        sh = (x + px * sgn * 0.33, y + py * sgn * 0.33, z + 1.25)
        a = cyl("arm", 0.025, 0.75, sh, MAT["bark"], CW, segs=5)
        a.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
        if sgn > 0:                                                # this one waves at Spot (browser, see SNOWMAN)
            twigs = [a]
            for k, (t_, ang) in enumerate(((0.55, 0.7), (0.75, -0.6))):   # two twig fingers near the end
                b = Vector(sh) + d * 0.75 * t_
                e = (d + Vector((0, 0, 0.9 if ang > 0 else -0.2)) + Vector((px, py, 0)) * 0.4 * sgn).normalized()
                tw = cyl("twig", 0.012, 0.2, b, MAT["bark"], CW, segs=4)
                tw.rotation_euler = e.to_track_quat("Z", "Y").to_euler()
                twigs.append(tw)
            mover("snowman_arm", sh, None, twigs)
            SNOWMAN["axis"] = (fx, fy, 0.0)
    cyl("scarf", 0.27, 0.1, (x, y, z + 1.47), MAT["red_paint"], CW, segs=14)
    cyl("hat_brim", 0.27, 0.03, (x, y, z + 1.95), MAT["coal"], CW, segs=14)
    obs.append(cyl("hat", 0.18, 0.28, (x, y, z + 1.96), MAT["coal"], CW, segs=14))
    claim(x, y, 1.2)
    return obs


def snow_blocks(name, cells, mat):
    """One mesh of separate snow blocks: each cell is a function (u, v, w) -> point over the unit cube
    (u, v across the block face, w through the wall), sampled with 2 x 2 segments so the blocks curve."""
    bm = bmesh.new()
    for f in cells:
        V = {}
        for i in range(3):
            for j in range(3):
                for k in (0, 1):
                    V[i, j, k] = bm.verts.new(f(i / 2, j / 2, k))
        for i in range(2):
            for j in range(2):
                bm.faces.new((V[i, j, 1], V[i + 1, j, 1], V[i + 1, j + 1, 1], V[i, j + 1, 1]))   # outside
                bm.faces.new((V[i, j, 0], V[i, j + 1, 0], V[i + 1, j + 1, 0], V[i + 1, j, 0]))   # inside
        for i in range(2):
            for (a, b) in (((i, 0), (i + 1, 0)), ((2, i), (2, i + 1)), ((i + 1, 2), (i, 2)), ((0, i + 1), (0, i))):
                bm.faces.new((V[a[0], a[1], 0], V[b[0], b[1], 0], V[b[0], b[1], 1], V[a[0], a[1], 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return ind.finish(kit._obj(name, bm, mat, CW), 35.0)


def igloo(cx, cy, face):
    """Snow-block igloo: courses of blocks in a dome (offset like brickwork, narrowing to a cap), an
    entrance tunnel vaulted with blocks toward `face`, and a lamp inside glowing out of the door."""
    z0 = ground_z(cx, cy, 1.6) - 0.12
    R, th, kz, rows = 1.55, 0.24, 1.08, 7
    gap = 0.018
    cells = []
    for i in range(rows):
        p0, p1 = (math.pi / 2) * 0.86 * i / rows, (math.pi / 2) * 0.86 * (i + 1) / rows
        n = max(5, round(2 * math.pi * R * math.cos((p0 + p1) / 2) / 0.56))
        off = (i % 2) * 0.5 / n * 2 * math.pi
        for j in range(n):
            t0, t1 = off + 2 * math.pi * j / n, off + 2 * math.pi * (j + 1) / n
            tm = (t0 + t1) / 2
            dd = abs((tm - face + math.pi) % (2 * math.pi) - math.pi)
            if i < 2 and dd < 0.42:
                continue                                           # the doorway
            ga = gap / max(0.3, R * math.cos(p1))

            def f(u, v, w, t0=t0 + ga, t1=t1 - ga, p0=p0 + gap / R, p1=p1 - gap / R):
                t, ph, r = t0 + (t1 - t0) * u, p0 + (p1 - p0) * v, R - th + th * w
                return (cx + r * math.cos(ph) * math.cos(t), cy + r * math.cos(ph) * math.sin(t),
                        z0 + kz * r * math.sin(ph))
            cells.append(f)
    obs = [snow_blocks("igloo_dome", cells, MAT["snow_block"])]
    ptop = (math.pi / 2) * 0.86
    obs.append(lathe("igloo_cap", [(R * math.cos(ptop) + 0.02, 0.0), (R * math.cos(ptop) * 0.7, 0.12), (0.0, 0.17)],
                     (cx, cy, z0 + kz * R * math.sin(ptop) - 0.05), MAT["snow_block"], segs=12))
    # entrance tunnel: half rings of blocks along the face direction
    fx, fy = math.cos(face), math.sin(face)
    px, py = -fy, fx
    rv, L, nrings, nb = 0.74, 1.05, 3, 5
    cells = []
    for k in range(nrings):
        a0, a1 = R - 0.35 + L * k / nrings, R - 0.35 + L * (k + 1) / nrings
        for j in range(nb):
            s0, s1 = math.pi * j / nb, math.pi * (j + 1) / nb

            def f(u, v, w, s0=s0 + 0.03, s1=s1 - 0.03, a0=a0 + gap, a1=a1 - gap):
                sa, a, r = s0 + (s1 - s0) * u, a0 + (a1 - a0) * v, rv - 0.2 + 0.2 * w
                return (cx + fx * a + px * r * math.cos(sa), cy + fy * a + py * r * math.cos(sa),
                        z0 + 0.92 * r * math.sin(sa))
            cells.append(f)
    obs.append(snow_blocks("igloo_tunnel", cells, MAT["snow_block"]))
    # inside: a packed floor, a fur, a lantern; the lamp lights the walls and spills out of the door
    obs.append(disk("igloo_floor", R - th + 0.02, (cx, cy, z0 + 0.06), MAT["snow_block"], segs=24))
    box("igloo_fur", (1.0, 0.7, 0.04), (cx - fx * 0.4, cy - fy * 0.4, z0 + 0.09), MAT["fur"], CW,
        rot_z=face)
    obs.append(ind.scyl("igloo_lantern", 0.06, 0.16, (cx + fx * 0.3, cy + fy * 0.3, z0 + 0.08), MAT["flame_core"],
                        CW, segs=10))
    lamp((cx + fx * 0.2, cy + fy * 0.2, z0 + 0.7), T.hexlin("#ffb469"), 70, 0.25)
    claim(cx, cy, 2.6)
    claim(cx + fx * (R + 0.9), cy + fy * (R + 0.9), 1.0)
    return obs


def sled(x, y, yaw):
    """Wooden sled: two upturned runners, slats, a lashed bundle."""
    c, s_ = math.cos(yaw), math.sin(yaw)
    P = lambda a, b, h: (x + c * a - s_ * b, y + s_ * a + c * b, ground_z(x, y, 0.9) + h)
    obs = []
    for b in (-0.3, 0.3):
        obs.append(ind.tube("sled_runner", [P(-0.8, b, 0.04), P(0.6, b, 0.04), P(0.85, b, 0.16), P(0.85, b, 0.32)],
                            0.022, MAT["steel_dark"], CW, bend=0.16, segs=8))
        for a in (-0.6, 0.0, 0.5):
            obs.append(ind.tube("sled_post", [P(a, b, 0.04), P(a, b, 0.24)], 0.02, MAT["timber_dark"], CW, segs=6))
    for k in range(7):
        a = -0.75 + k * 0.22
        obs.append(box("sled_slat", (0.16, 0.74, 0.03), P(a, 0, 0.26), MAT["timber_dark"], CW, rot_z=yaw))
    obs.append(box("sled_bundle", (0.7, 0.5, 0.3), P(-0.25, 0, 0.42), MAT["canvas"], CW, rot_z=yaw, bevel=0.05))
    for a in (-0.45, -0.05):
        obs.append(box("sled_strap", (0.04, 0.54, 0.32), P(a, 0, 0.43), MAT["coal"], CW, rot_z=yaw))
    return obs


def build_snow(m):
    """Front-right: snowy spruce forest with a campsite."""
    pine(12.6, -6.6, 5.4, 3)
    det("rock", "snowy trail", boulder(12.4, -2.4, ground_z(12.4, -2.4, 0.8), 0.9, 12, MAT["boulder"]))
    det("signpost", "snowy trail", K("survival-kit", "signpost", 11.4, -1.6, rot=-0.6))
    sx, sy = 12.5, -9.7
    q = min((p for p in SAMPLES if p.z > -1.0), key=lambda p: math.hypot(p.x - sx, p.y - sy))
    det("snowman", "snowy trail", *snowman(sx, sy, math.atan2(q.y - sy, q.x - sx)))
    SNOWMAN["s"] = SAMPLES.index(q) * 0.1
    ix, iy = 7.0, -14.0                                 # igloo camp on the flattest snow, south of the trail
    q = min((p for p in SAMPLES if p.z > -1.0), key=lambda p: math.hypot(p.x - ix, p.y - iy))
    face = math.atan2(q.y - iy, q.x - ix) - 0.8         # door toward the trail, turned to the front-right view
    det("igloo", "snowy campsite", *igloo(ix, iy, face))
    sx_, sy_ = ix + 2.3 * math.cos(face - 1.1), iy + 2.3 * math.sin(face - 1.1)
    det("sled", "snowy campsite", *sled(sx_, sy_, face + 0.4))
    claim(sx_, sy_, 1.0)
    snowy = lambda x, y: natural_w(x, y) > 0.85 and snow_w(x, y) > 0.55
    area = ((0.6, 16.4), (-16.4, -0.8))
    scatter(lambda x, y, r: pine(x, y, r.uniform(3.4, 5.8), r.randrange(9999)), 30, area, 1.15, snowy, 33)
    scatter(lambda x, y, r: boulder(x, y, ground_z(x, y, 0.4), r.uniform(0.25, 0.6), r.randrange(9999),
                                    MAT["boulder"]), 12, area, 0.5, snowy, 34, avoid=1.2)


def IM():
    """Materials for the industrial kit (ind.py)."""
    return dict(pole=MAT["pole_grey"], head=MAT["lum_head"], lens=MAT["led"], valve=MAT["red_paint"],
                steel=MAT["steel_dark"], wheel=MAT["lhd_yellow"], flange=MAT["steel_dark"])


def street_pole(name, x, y, yaw, label=None, area=None, watts=160, h=5.2, arm=1.3, double=False):
    """LED pole (ind.pole) with its lamp(s) registered for the bake and for Spot."""
    obs, lamps = ind.pole(name, x, y, ground_z(x, y, 0.2), yaw, IM(), CW, h=h, arm=arm, double=double)
    for p in lamps:
        lamp(p, LED, watts, 0.25)
    if label:
        det(label, area, *obs)
    claim(x, y, 0.6)
    return obs


def arcs_without(gaps, n_per_rad=8):
    """Arcs (a0, a1) covering the full circle except the given (centre, half width) gaps, in radians."""
    gaps = sorted(((c - w) % (2 * math.pi), w) for c, w in gaps)
    out = []
    for i, (s, w) in enumerate(gaps):
        e = s + 2 * w
        ns = gaps[(i + 1) % len(gaps)][0] + (2 * math.pi if i == len(gaps) - 1 else 0.0)
        out.append((e, ns))
    return out


def build_industry(m):
    """Back-right: depot hall with robot charging pads, a tank farm with roof railings, catwalk and a
    spiral stair, a flare stack with platform and caged ladder, a steel pipe rack carrying bent, flanged
    pipes down to valves, containers, a substation and the mine office, lit by LED poles and flood lights
    (after the industrial site on aakapatel.com). The haul road leads to the mine decline."""
    x0, x1, y0, y1 = T.WORKSHOP
    h, t, door = 3.2, 0.14, (4.6, 6.6)
    clad, conc, steel, yel = MAT["cladding"], MAT["concrete_tex"], MAT["steel_dark"], m["yellow"]
    galv = MAT["galv"]
    box("hall_floor", (x1 - x0, y1 - y0, 0.08), ((x0 + x1) / 2, (y0 + y1) / 2, 0.04), MAT["slab"], CW)
    # cutaway hall: tall walls on the south and west, low ones on the north and east so you can see in
    for (ya, hh) in ((y0, h), (y1, 1.1)):
        for xa, xb in ((x0, door[0]), (door[1], x1)):
            box("hall_plinth", (xb - xa, t + 0.04, 0.5), ((xa + xb) / 2, ya, 0.25), conc, CW)
            box("hall_wall", (xb - xa, t, hh - 0.5), ((xa + xb) / 2, ya, 0.5 + (hh - 0.5) / 2), clad, CW)
        for xd in door:
            box("door_post", (0.16, 0.2, hh), (xd, ya, hh / 2), yel, CW)
        if hh > 2:
            box("door_head", (door[1] - door[0] + 0.16, 0.2, 0.3), (sum(door) / 2, ya, h - 0.15), yel, CW)
            box("door_roll", (door[1] - door[0], 0.3, 0.35), (sum(door) / 2, ya + 0.15, h - 0.5), steel, CW)
    for (xa, hh) in ((x0, h), (x1, 1.1)):
        box("hall_plinth", (t + 0.04, y1 - y0, 0.5), (xa, (y0 + y1) / 2, 0.25), conc, CW)
        box("hall_wall", (t, y1 - y0, hh - 0.5), (xa, (y0 + y1) / 2, 0.5 + (hh - 0.5) / 2), clad, CW)
    box("hall_windows", (0.05, y1 - y0 - 1.2, 0.5), (x0 + 0.09, (y0 + y1) / 2, 2.4), m["window"], CW)
    for xb in (x0 + 0.1, x0 + 3.5, x1 - 0.1):                     # roof trusses (the roof itself is cut away)
        ind.hbeam("truss", (xb, y0, h + 0.05), (xb, y1, h + 0.05), 0.22, steel, CW)
    ind.hbeam("crane_beam", (x0, (y0 + y1) / 2 + 1.2, h - 0.2), (x1, (y0 + y1) / 2 + 1.2, h - 0.2), 0.32, yel, CW)
    ind.finish(box("crane_hoist", (0.4, 0.45, 0.45), (3.2, (y0 + y1) / 2 + 1.2, h - 0.6), steel, CW, bevel=0.04))
    ind.tube("crane_rope", [(3.2, (y0 + y1) / 2 + 1.2, h - 0.8), (3.2, (y0 + y1) / 2 + 1.2, 1.6)], 0.015,
             m["dark"], CW, segs=6)
    for k in range(4):                                             # strip lights under the trusses
        box("hall_light", (0.12, 1.4, 0.05), (x0 + 1.6 + k * 1.75, (y0 + y1) / 2 - 0.6, h - 0.3), MAT["led"], CW)
    pads = []
    for py in (3.2, 6.0):                                          # robot charging pads
        pads.append(ind.scyl("pad_ring", 0.75, 0.03, (3.0, py, 0.08), MAT["pad_glow"], CW, segs=40))
        pads.append(ind.scyl("pad", 0.64, 0.04, (3.0, py, 0.08), MAT["steel_dark"], CW, segs=40))
        ind.finish(box("pad_post", (0.12, 0.12, 0.9), (2.1, py, 0.53), steel, CW, bevel=0.02))
        box("pad_screen", (0.02, 0.09, 0.07), (2.17, py, 0.85), MAT["pad_glow"], CW)
    det("charging pad", "workshop", *pads[:2])
    det("charging pad", "workshop", *pads[2:])
    det("workbench", "workshop", K("survival-kit", "workbench", 7.8, 3.0, 0.08, rot=-math.pi / 2))
    rack = [box("rack_post", (0.06, 0.06, 2.1), (8.15, y, 1.13), yel, CW) for y in (4.2, 5.4, 6.6)]
    for z in (0.5, 1.2, 1.9):
        rack.append(box("rack_shelf", (0.6, 2.5, 0.05), (8.05, 5.4, z), steel, CW))
    for i, (y, z) in enumerate(((4.6, 0.53), (5.6, 0.53), (4.9, 1.23), (6.1, 1.93))):
        rack.append(K("survival-kit", "box" if i % 2 else "box-open", 8.05, y, z, rot=i, s=0.55))
    det("shelf", "workshop", *rack)
    det("tool cabinet", "workshop", ind.finish(box("tool_cabinet", (0.5, 1.0, 1.2), (8.2, 7.0 - 0.1, 0.68),
                                                   MAT["red_paint"], CW, bevel=0.03)))
    det("barrels", "workshop", K("survival-kit", "barrel", 2.2, 7.0, 0.08), K("survival-kit", "barrel", 2.9, 7.1, 0.08))
    lamp((5.2, 4.7, 2.7), LED, 140, 0.8)
    claim(5.1, 4.7, 4.4)
    for fx in (x0 + 1.0, x1 - 1.0):                                # flood lights over the south doors
        _, lp = ind.floodlight("flood", (fx, y0 - 0.14, h - 0.15), -math.pi / 2, 0.65, IM(), CW)
        lamp(lp, LED, 110, 0.2)

    # ---- tank farm: two tanks, a catwalk between their roofs, roof railings, a spiral stair on the east one
    TY = 15.8
    tanks = []
    for tx in (1.8, 4.2):
        parts = [ind.finish(lathe("tank", [(1.0, 0.0), (1.0, 3.0), (0.85, 3.3), (0.0, 3.45)], (tx, TY, 0.0),
                                  MAT["tank_white"], segs=40))]
        for z in (1.0, 2.0):
            parts.append(ind.scyl("tank_band", 1.012, 0.06, (tx, TY, z), m["dark"], CW, segs=40))
        ind.scyl("tank_plinth", 1.15, 0.14, (tx, TY, -0.02), conc, CW, segs=40)
        parts.append(ind.scyl("tank_vent", 0.09, 0.35, (tx + 0.35, TY + 0.2, 3.2), galv, CW, segs=12))
        parts.append(ind.scyl("tank_vent_cap", 0.16, 0.06, (tx + 0.35, TY + 0.2, 3.55), galv, CW, segs=16))
        ico("tank_beacon", 0.06, (tx + 0.35, TY + 0.2, 3.66), MAT["beacon_red"], CW, subdiv=1)
        parts.append(ind.scyl("tank_manway", 0.26, 0.12, (tx, TY - 0.96, 0.45), steel, CW, segs=20,
                              axis=(0, -1, 0)))
        tanks.append(parts)
        claim(tx, TY, 1.6)
    det("storage tank", "industrial yard", *tanks[0])
    det("storage tank", "industrial yard", *tanks[1])
    stair_top = math.radians(20)
    for tx, gaps in ((1.8, [(0.0, 0.22)]), (4.2, [(math.pi, 0.22), (stair_top, 0.24)])):
        for a0, a1 in arcs_without(gaps):
            ind.railing("tank_rail", ind.ring_pts((tx, TY), 0.9, 3.24, a0, a1, n=max(6, int((a1 - a0) * 9))),
                        yel, CW, h=1.0, post=1.0, kick=yel)
    box("catwalk", (0.8, 0.62, 0.05), (3.0, TY, 3.06), MAT["grating"], CW)
    for sy in (-0.31, 0.31):
        ind.railing("catwalk_rail", [(2.72, TY + sy, 3.08), (3.28, TY + sy, 3.08)], yel, CW, h=1.0, mid=True)
    n_t, sx = 14, 4.2
    th = lambda k: stair_top - math.radians(120) * (1 - k / (n_t - 1))       # bottom (k=0) -> top
    for k in range(n_t):
        a = th(k)
        box("tread", (0.56, 0.24, 0.04), (sx + 1.31 * math.cos(a), TY + 1.31 * math.sin(a), 0.22 * (k + 1)),
            MAT["grating"], CW, rot_z=a)
    hel = lambda r, dz: [(sx + r * math.cos(th(k)), TY + r * math.sin(th(k)), 0.22 * (k + 1) + dz)
                         for k in np.linspace(0, n_t - 1, 36)]
    for r in (1.03, 1.6):
        ind.tube("stair_stringer", hel(r, -0.07), 0.035, yel, CW, segs=10)
    ind.tube("stair_rail", hel(1.6, 0.95), 0.026, yel, CW, segs=10)
    ind.tube("stair_midrail", hel(1.6, 0.5), 0.02, yel, CW, segs=8)
    for k in range(0, n_t, 3):
        a = th(k)
        ind.scyl("stair_post", 0.022, 0.95, (sx + 1.6 * math.cos(a), TY + 1.6 * math.sin(a), 0.22 * (k + 1)),
                 yel, CW, segs=8)

    # ---- flare stack: plinth, stack, tip and flame, platform with railing, caged ladder, pilot line
    fx, fy = 6.6, 16.3
    flare = [ind.scyl("flare_plinth", 0.55, 0.3, (fx, fy, 0.0), conc, CW, segs=28),
             ind.scyl("flare_stack", 0.18, 6.1, (fx, fy, 0.3), galv, CW, segs=24),
             ind.scyl("flare_deck", 0.7, 0.06, (fx, fy, 5.0), MAT["grating"], CW, segs=36),
             ind.scyl("flare_tip", 0.24, 0.45, (fx, fy, 6.4), steel, CW, segs=24, r2=0.2),
             ind.scyl("flare_shield", 0.34, 0.08, (fx, fy, 6.8), steel, CW, segs=24)]
    flames = [lathe("flame", [(0.2, 0.0), (0.3, 0.22), (0.24, 0.6), (0.0, 1.2)], (fx, fy, 6.86), m["fire"],
                    segs=12, seed=2, jitter=0.12),
              lathe("flame_core", [(0.12, 0.0), (0.14, 0.2), (0.07, 0.55), (0.0, 0.85)], (fx, fy, 6.86),
                    MAT["flame_core"], segs=10, seed=3, jitter=0.1)]
    mover("fire_flare", (fx, fy, 6.86), None, flames)
    FIRES.append(("fire_flare", (fx, fy, 6.86), "flare"))
    for z in (1.6, 3.2):
        ind.scyl("flare_band", 0.19, 0.08, (fx, fy, z), MAT["red_paint"], CW, segs=24)
    ind.railing("flare_rail", ind.ring_pts((fx, fy), 0.66, 5.06, -math.pi / 2 + 0.36, 1.5 * math.pi - 0.36,
                                           n=40), yel, CW, h=1.0, post=0.9, kick=yel)
    ind.ladder("flare_ladder", (fx, fy - 0.18, 0.3), 5.06, (0, -1, 0), yel, CW)
    ind.tube("flare_pilot", [(fx + 0.2, fy + 0.1, 0.3), (fx + 0.2, fy + 0.1, 6.6)], 0.028, yel, CW, segs=8)
    ico("flare_beacon", 0.07, (fx + 0.6, fy, 6.2), MAT["beacon_red"], CW, subdiv=1)
    det("flare stack", "industrial yard", *flare)
    lamp((fx, fy, 7.7), T.hexlin("#ff9a40"), 220, 0.35)
    claim(fx, fy, 1.0)

    # ---- pipe rack: H-section bents and girts with knee braces; pipes bend off the tanks, run along the
    # rack (Spot walks under it) and drop through valves into the ground at the east end
    RX, RY, RZ = (0.8, 3.6, 8.6, 11.4), (13.0, 13.8), 2.75
    for px in RX:
        for py in RY:
            ind.hbeam("rack_col", (px, py, 0.0), (px, py, RZ + 0.09), 0.2, steel, CW)
            box("rack_footing", (0.42, 0.42, 0.08), (px, py, 0.04), conc, CW)
        ind.hbeam("rack_beam", (px, RY[0] - 0.12, RZ), (px, RY[1] + 0.12, RZ), 0.18, steel, CW)
        claim(px, 13.4, 0.6)
    for py in RY:
        ind.hbeam("rack_girt", (RX[0] - 0.1, py, RZ), (RX[-1] + 0.1, py, RZ), 0.16, steel, CW)
        for px in RX:
            for s in (-1, 1):
                if RX[0] <= px + s * 0.7 <= RX[-1]:
                    ind.tube("rack_brace", [(px, py, RZ - 0.7), (px + s * 0.7, py, RZ - 0.09)], 0.035, steel, CW,
                             segs=8)
    top = RZ + 0.09
    wy_ = TY - 0.57                                                # nozzles on the tank walls, facing the rack
    runs = [("pipe_product", 0.12, galv, 13.15, 11.65, [(2.62, wy_ + 0.05, 0.55), (2.62, 13.15, 0.55)], 0.9),
            ("pipe_gas", 0.15, yel, 13.45, 11.95, [(3.38, wy_ + 0.05, 0.55), (3.38, 13.45, 0.55)], 1.3),
            ("pipe_fire", 0.1, MAT["red_paint"], 13.7, 12.25, [(0.45, 13.7, 0.0)], 1.7)]
    pipes = []
    for name, r, mat, py, xd, head, vz in runs:
        pts = head + [(head[-1][0], py, top + r), (xd, py, top + r), (xd, py, 0.0)]
        pipes += ind.pipe(name, pts, r, mat, CW, IM())
        pipes += ind.valve(name + "_valve", (xd, py, vz), (0, 0, 1), IM(), CW, r=r * 0.85, up=(0, -1, 0))
        box("pipe_sleeve", (0.45, 0.45, 0.12), (xd, py, 0.05), conc, CW)
    det("pipe rack", "industrial yard", *pipes[:3])

    cont = container(14.2, 1.7, 0.0, MAT["box_blue"]) + container(14.2, 1.7, 2.4, MAT["box_red"])
    det("container", "industrial yard", *cont)
    claim(14.2, 1.7, 2.8)

    # ---- fenced transformer: radiator fins, ribbed bushings, conservator tank
    tx, ty = 10.85, 5.9
    sub = [ind.finish(box("transformer", (1.2, 1.6, 1.6), (tx, ty, 0.85), MAT["tank_white"], CW, bevel=0.04))]
    for k in range(7):
        sub.append(box("fin", (0.3, 0.04, 1.2), (tx - 0.75, ty - 0.66 + k * 0.22, 0.85), m["dark"], CW))
    rib = [(0.07, 0.0)] + [(r, 0.06 + k * 0.045) for k in range(9) for r in ((0.12,) if k % 2 == 0 else (0.075,))] + \
          [(0.05, 0.5), (0.03, 0.56), (0.0, 0.57)]
    for k in range(3):
        sub.append(ind.finish(lathe("bushing", rib, (tx + 0.2, ty - 0.5 + k * 0.5, 1.65), MAT["porcelain"], segs=14)))
    sub.append(ind.scyl("conservator", 0.2, 1.0, (tx - 0.5, ty + 0.55, 2.0), MAT["tank_white"], CW, axis=(1, 0, 0)))
    for sx_ in (-0.35, 0.35):
        box("conservator_leg", (0.06, 0.06, 0.4), (tx + sx_, ty + 0.55, 1.82), steel, CW)
    det("transformer", "industrial yard", *sub)
    fence_rect(9.3, 12.4, 3.6, 8.2)
    claim(10.85, 5.9, 2.6)

    cz = terrain_h(9.6, 16.1)
    office = [ind.finish(box("mine_office", (2.0, 1.5, 2.2), (9.6, 16.1, cz + 1.1), MAT["cabin"], CW, bevel=0.03))]
    box("mine_office_roof", (2.2, 1.7, 0.12), (9.6, 16.1, cz + 2.26), m["concrete"], CW)
    box("mine_office_door", (0.8, 0.05, 1.7), (10.1, 15.33, cz + 0.85), m["dark"], CW)
    box("mine_office_win", (0.7, 0.05, 0.6), (9.1, 15.33, cz + 1.4), MAT["warm_window"], CW)
    box("mine_office_lamp", (0.22, 0.08, 0.1), (10.1, 15.31, cz + 1.95), MAT["led"], CW)
    lamp((10.1, 15.0, cz + 1.8), LED, 35, 0.15)
    det("mine office", "industrial yard", *office)
    claim(9.6, 16.1, 1.5)
    street_pole("yard_light", 2.2, 12.85, -math.pi / 2)
    street_pole("yard_light", 10.2, 12.85, -math.pi / 2, "light pole", "industrial yard")
    street_pole("apron_light", 12.75, 16.75, -math.pi / 2, h=5.6, arm=1.1)


GATE_X = 0.3                        # the industrial site's fence line, facing the city across x = 0.3
GATE = (8.7, 12.5)                  # its entrance: gate pillars either side of the street


def wire_panel(name, p0, p1, z0, z1):
    """Chain-link mesh between two points: one quad, UV in metres (u along, v up). Not baked: the browser
    draws the wire pattern on it (`wiremesh_*`, joined into `wire_mesh`)."""
    a, b = Vector(p0), Vector(p1)
    L = (b - a).length
    me = bpy.data.meshes.new(name)
    me.from_pydata([(a.x, a.y, z0), (b.x, b.y, z0), (b.x, b.y, z1), (a.x, a.y, z1)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new(name="UVMap")
    for li, (u, v) in enumerate(((0, z0), (L, z0), (L, z1), (0, z1))):
        uv.data[li].uv = (u, v)
    me.materials.append(MAT["fence"])
    ob = bpy.data.objects.new(name, me)
    CW.objects.link(ob)
    return ob


def mesh_fence(name, pts, h=1.9, post=2.5):
    """Wire-mesh security fence along a polyline on paved ground: steel posts with top and mid rails, the
    chain-link panels, and three strands of barbed wire on arms leaning out toward the city (-x)."""
    galv = MAT["galv"]
    obs = ind.railing(name, [(x, y, 0.0) for x, y in pts], galv, CW, h=h, post=post, r=0.03)
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        obs.append(wire_panel(f"wiremesh_{name}", (xa, ya), (xb, yb), 0.04, h - 0.03))
    P = [Vector((x, y, 0.0)) for x, y in pts]
    for p in ind._along(P, post):
        obs.append(ind.tube(name + "_arm", [p + Vector((0, 0, h)), p + Vector((-0.32, 0, h + 0.32))], 0.014, galv, CW,
                            segs=6))
    for k in range(1, 4):
        d = 0.32 * k / 3
        obs.append(ind.tube(name + "_barb", [p + Vector((-d, 0, h + d)) for p in P], 0.006, MAT["steel_dark"], CW, segs=5))
    return obs


def build_gate(m):
    """Where the street runs from the city into the industrial site: a wire-mesh fence either side of the
    road, gate pillars, the sliding gate run back open along the fence, a boom barrier down across the
    inbound lane, a guard booth and a warning sign facing the city."""
    fx, (g0, g1) = GATE_X, GATE
    steel, yel = MAT["steel_dark"], m["yellow"]
    south = mesh_fence("fence_s", [(fx, 1.6), (fx, g0 - 0.12)])
    mesh_fence("fence_n", [(fx, g1 + 0.12), (fx, B - 0.12)])
    det("fence", "industrial yard", *[o for o in south if not o.name.startswith("wiremesh_")])
    pillars = []
    for y in (g0, g1):
        pillars.append(ind.finish(box("gate_pillar", (0.22, 0.22, 2.4), (fx, y, 1.2), steel, CW, bevel=0.02)))
        pillars.append(box("gate_cap", (0.28, 0.28, 0.05), (fx, y, 2.42), yel, CW))
    # the sliding gate, open: parked on the city side of the south fence on its two wheels, with its guide
    gx, gl = fx - 0.16, g1 - g0 - 0.15
    ya, yb = g0 - 0.1, g0 - 0.1 - gl
    gate = []
    for z in (0.16, 1.95):
        gate.append(ind.tube("gate_rail", [(gx, ya, z), (gx, yb, z)], 0.035, MAT["galv"], CW, segs=8))
    for y in (ya, yb, (ya + yb) / 2):
        gate.append(ind.tube("gate_stile", [(gx, y, 0.16), (gx, y, 1.95)], 0.035, MAT["galv"], CW, segs=8))
    gate.append(ind.tube("gate_brace", [(gx, ya, 0.16), (gx, (ya + yb) / 2, 1.95)], 0.025, MAT["galv"], CW, segs=8))
    gate.append(wire_panel("wiremesh_gate", (gx, ya), (gx, yb), 0.18, 1.93))
    for y in (ya - 0.35, yb + 0.35):
        gate.append(ind.scyl("gate_wheel", 0.08, 0.05, (gx - 0.025, y, 0.08), steel, CW, segs=14, axis=(1, 0, 0)))
    gate.append(ind.finish(box("gate_guide", (0.14, 0.14, 2.1), (gx - 0.14, yb - 0.25, 1.05), steel, CW, bevel=0.02)))
    det("gate", "industrial yard", *pillars, *gate)
    # boom barrier down across the inbound (south) lane, red and white
    bx, by = fx + 0.62, g0 - 0.25
    barrier = [ind.finish(box("barrier_housing", (0.32, 0.32, 1.0), (bx, by, 0.5), yel, CW, bevel=0.03))]
    n = 7
    y0, y1 = by + 0.15, (T.STREET[2] + T.STREET[3]) / 2 - 0.1
    for k in range(n):
        ya_, yb_ = y0 + (y1 - y0) * k / n, y0 + (y1 - y0) * (k + 1) / n
        barrier.append(box("barrier_arm", (0.07, yb_ - ya_, 0.09), (bx, (ya_ + yb_) / 2, 0.92),
                           MAT["red_paint"] if k % 2 else m["white"], CW))
    barrier.append(box("barrier_rest", (0.08, 0.08, 0.85), (bx, y1 + 0.05, 0.43), yel, CW))
    det("boom barrier", "industrial yard", *barrier)
    # guard booth just inside, by the barrier: windows on the road and city sides, flat roof, door at the back
    cx, cy, w, d, h = fx + 0.82, g0 - 1.25, 0.85, 0.95, 2.3
    booth = [box("booth_plinth", (w + 0.08, d + 0.08, 0.12), (cx, cy, 0.06), MAT["concrete_tex"], CW),
             ind.finish(box("booth_body", (w, d, h - 0.12), (cx, cy, 0.12 + (h - 0.12) / 2), MAT["cladding"], CW,
                            bevel=0.02)),
             box("booth_roof", (w + 0.3, d + 0.3, 0.1), (cx, cy, h + 0.05), steel, CW),
             box("booth_win_n", (w - 0.2, 0.03, 0.75), (cx, cy + d / 2 + 0.01, 1.45), m["window"], CW),
             box("booth_win_w", (0.03, d - 0.25, 0.75), (cx - w / 2 - 0.01, cy, 1.45), m["window"], CW),
             box("booth_door", (0.03, 0.55, 1.85), (cx + w / 2 + 0.01, cy - 0.1, 1.05), m["dark"], CW)]
    lamp((cx, cy, 1.9), WARM, 20, 0.15)
    det("guard booth", "industrial yard", *booth)
    claim(cx, cy, 0.9)
    # warning sign on the south fence, facing the city
    sy = g0 - 2.9
    sign = [box("sign_plate", (0.03, 1.3, 0.62), (fx - 0.05, sy, 1.25), yel, CW),
            text_mesh("sign_txt", "RESTRICTED AREA", 0.13, m["dark"], (fx - 0.07, sy, 1.36), "-x", depth=0.004),
            text_mesh("sign_txt", "AUTHORISED PERSONNEL ONLY", 0.07, m["dark"], (fx - 0.07, sy, 1.13), "-x",
                      depth=0.003)]
    det("sign", "industrial yard", *sign)


def container(cx, cy, z0, mat):
    """20 ft-style shipping container along x, doors at +x: corrugated sides (ribs), corner posts and
    castings, top and bottom rails, roof panels, door leaves with lock rods and handles, a label plate."""
    L, W, H = 5.0, 2.3, 2.4
    x0, x1 = cx - L / 2, cx + L / 2
    steel, dark = MAT["steel_dark"], MAT["lhd_dark"]
    obs = [box("container", (L - 0.1, W - 0.12, H - 0.1), (cx, cy, z0 + H / 2), mat, CW)]
    for sy in (-1, 1):
        y = cy + sy * (W / 2 - 0.07)
        for k in range(int((L - 0.5) / 0.26)):
            box("container_rib", (0.11, 0.07, H - 0.34), (x0 + 0.34 + k * 0.26, y, z0 + H / 2), mat, CW)
        for z in (z0 + 0.08, z0 + H - 0.08):
            box("container_rail", (L - 0.02, 0.1, 0.16), (cx, cy + sy * (W / 2 - 0.05), z), mat, CW)
    for x in (x0 + 0.06, x1 - 0.06):
        for sy in (-1, 1):
            box("container_post", (0.12, 0.12, H), (x, cy + sy * (W / 2 - 0.06), z0 + H / 2), mat, CW)
            for z in (z0 + 0.06, z0 + H - 0.06):
                box("container_casting", (0.17, 0.17, 0.12), (x, cy + sy * (W / 2 - 0.06), z), steel, CW)
    for k in range(int((L - 0.4) / 0.55)):
        box("container_roof", (0.32, W - 0.22, 0.03), (x0 + 0.45 + k * 0.55, cy, z0 + H - 0.035), mat, CW)
    for k in range(7):
        box("container_endrib", (0.07, 0.11, H - 0.34), (x0 + 0.02, cy - W / 2 + 0.33 + k * 0.27, z0 + H / 2), mat, CW)
    for sy in (-1, 1):                                             # doors: two leaves, lock rods, handles
        box("container_door", (0.05, W / 2 - 0.14, H - 0.3), (x1 - 0.01, cy + sy * (W / 4 - 0.02), z0 + H / 2), mat, CW)
        for off in (0.28, 0.8):
            y = cy + sy * off
            ind.tube("container_rod", [(x1 + 0.03, y, z0 + 0.16), (x1 + 0.03, y, z0 + H - 0.16)], 0.022, steel, CW,
                     segs=8)
            box("container_handle", (0.05, 0.05, 0.22), (x1 + 0.05, y + sy * 0.06, z0 + 1.1), steel, CW)
            for z in (z0 + 0.35, z0 + H - 0.35):
                box("container_keeper", (0.05, 0.1, 0.06), (x1 + 0.025, y, z), dark, CW)
    box("container_label", (0.9, 0.02, 0.32), (cx + 1.1, cy - W / 2 - 0.04, z0 + H - 0.5), MAT["tank_white"], CW)
    box("container_label", (0.5, 0.02, 0.12), (cx - 1.4, cy - W / 2 - 0.04, z0 + H - 0.45), dark, CW)
    return obs


def build_utilities(m):
    """Under the industrial site, cut open on the back face (after the production drift and wells on
    aakapatel.com): a utility gallery under the tank farm (flanged pipe bundle, cable trays, a pump, risers
    up to the tanks), its caged ladder shaft up to the yard, and an oil well whose casing runs down a bore
    to a reservoir pocket at the depth of the metro, with a flowline back up into the gallery."""
    gx0, gx1, gy, gz0, gz1 = T.GALLERY
    sx0, sx1, sy = T.SHAFT
    wx, wy, wz = T.WELL
    rx, rhx, rhz = T.RESERVOIR
    steel, yel, galv, dark = MAT["steel_dark"], m["yellow"], MAT["galv"], m["dark"]
    L, xm = gx1 - gx0, (gx0 + gx1) / 2
    box("gallery_floor", (L, B - gy - 0.05, 0.2), (xm, (gy + B) / 2, gz0), MAT["slab"], CW)
    box("gallery_kerb", (L, 0.25, 0.18), (xm, gy + 0.13, gz0 + 0.09), MAT["concrete_tex"], CW)
    for k in range(int(L / 1.4) + 1):                              # pipe supports along the back wall
        x = gx0 + 0.3 + k * 1.4
        ind.hbeam("gal_post", (x, gy + 0.08, gz0), (x, gy + 0.08, gz1), 0.1, steel, CW)
        for z in (gz0 + 0.42, gz0 + 1.1, gz0 + 1.8):
            box("gal_arm", (0.07, 0.75, 0.06), (x, gy + 0.42, z), steel, CW)
    pipes = ((gz0 + 0.68, gy + 0.42, 0.22, m["pipe_blue"]),          # water main
             (gz0 + 1.3, gy + 0.3, 0.13, yel),                       # gas
             (gz0 + 1.3, gy + 0.62, 0.15, galv),                     # process line
             (gz0 + 2.18, gy + 0.55, 0.12, MAT["red_paint"]))        # fire water (under the roof)
    for z, y, r, mat in pipes:
        ind.pipe("gal_pipe", [(gx0 + 0.1, y, z), (gx1 - 0.1, y, z)], r, mat, CW, IM(), flange_every=2.6)
    box("cable_tray", (L - 0.2, 0.5, 0.06), (xm, gy + 0.36, gz0 + 1.86), dark, CW)
    for k, (dy, mat) in enumerate(((0.2, m["pipe_green"]), (0.32, dark), (0.44, MAT["red_paint"]),
                                   (0.56, m["orange"]))):
        ind.tube("cable", [(gx0 + 0.15, gy + dy, gz0 + 1.92), (gx1 - 0.15, gy + dy, gz0 + 1.92)], 0.035, mat, CW,
                 segs=6)
    for tx in (1.8, 4.2):                                          # risers up to the storage tanks
        ind.tube("riser", [(tx, gy + 0.3, gz0 + 1.3), (tx, gy + 0.3, 0.3)], 0.1, yel, CW, segs=12)
        ind.valve("riser_valve", (tx, gy + 0.3, gz0 + 1.75), (0, 0, 1), IM(), CW, r=0.08, up=(0, 1, 0))
    px = 3.0                                                       # booster pump on a skid
    box("pump_skid", (1.5, 0.75, 0.12), (px, gy + 1.35, gz0 + 0.16), yel, CW)
    ind.scyl("pump_motor", 0.24, 0.7, (px - 0.6, gy + 1.35, gz0 + 0.46), m["pipe_blue"], CW, axis=(1, 0, 0))
    for k in range(6):
        ind.scyl("motor_fin", 0.26, 0.03, (px - 0.52 + k * 0.1, gy + 1.35, gz0 + 0.46), m["pipe_blue"], CW,
                 axis=(1, 0, 0))
    ind.scyl("pump_volute", 0.3, 0.3, (px + 0.2, gy + 1.35, gz0 + 0.46), m["pipe_green"], CW, axis=(1, 0, 0))
    ind.pipe("pump_suction", [(px + 0.35, gy + 1.35, gz0 + 0.46), (px + 0.35, gy + 0.42, gz0 + 0.46)], 0.1, galv,
             CW, IM())
    box("panel", (0.22, 0.7, 1.0), (gx0 + 0.12, 16.3, gz0 + 0.62), MAT["tank_white"], CW)    # on the end wall
    box("panel_screen", (0.03, 0.3, 0.2), (gx0 + 0.24, 16.3, gz0 + 0.86), MAT["green_light"], CW)
    for x in (1.2, 3.8, 6.4):                                      # lights under the roof
        box("gal_light", (0.9, 0.12, 0.05), (x, gy + 1.1, gz1 - 0.05), MAT["led"], CW)
        lamp((x, gy + 1.1, gz1 - 0.3), LED, 40, 0.3, spot=False)
    lamp((xm, B - 0.9, gz0 + 1.2), WARM, 25, 0.4, spot=False)
    # ladder shaft up to the yard: caged ladder on the east wall, railed concrete collar round the top
    lx, ly = (sx0 + sx1) / 2, 16.2
    ind.ladder("shaft_ladder", (sx1, ly, gz0 + 0.1), 0.25, (-1, 0, 0), yel, CW, over=1.1)
    for xa, xb, ya, yb in ((sx0 - 0.15, sx0, sy - 0.15, B - 0.02), (sx1, sx1 + 0.15, sy - 0.15, B - 0.02),
                           (sx0, sx1, sy - 0.15, sy)):
        box("shaft_collar", (xb - xa, yb - ya, 0.25), ((xa + xb) / 2, (ya + yb) / 2, 0.12), MAT["concrete_tex"], CW)
    rail = ind.railing("shaft_rail", [(sx0 - 0.08, B - 0.06, 0.25), (sx0 - 0.08, sy - 0.08, 0.25),
                                      (sx1 + 0.08, sy - 0.08, 0.25), (sx1 + 0.08, B - 0.06, 0.25)], yel, CW,
                       post=0.8, kick=yel)
    det("shaft", "industrial yard", *rail)
    claim(lx, ly, 1.0)
    # oil well: wellhead ("christmas tree") on the yard, casing down the bore to the reservoir
    for sx_ in (-1, 1):
        box("well_pad", (0.45, B - wy + 0.9, 0.1), (wx + sx_ * 0.51, (wy - 0.9 + B) / 2 - 0.02, 0.05),
            MAT["concrete_tex"], CW)
    box("well_pad", (0.6, 0.58, 0.1), (wx, wy - 0.61, 0.05), MAT["concrete_tex"], CW)
    wm = dict(IM(), valve=MAT["red_paint"])
    tree = [ind.scyl("casing_head", 0.3, 0.22, (wx, wy, 0.0), steel, CW, segs=28),
            ind.flange("tree_flange", (wx, wy, 0.26), (0, 0, 1), 0.24, steel, CW)]
    tree.append(ind.tube("tree_bore", [(wx, wy, 0.22), (wx, wy, 1.8)], 0.075, MAT["red_paint"], CW, segs=14))
    tree.append(ind.tube("tree_stub", [(wx, wy, 1.38), (wx + 0.6, wy, 1.38)], 0.06, MAT["red_paint"], CW, segs=12))
    tree += ind.valve("master_valve", (wx, wy, 0.55), (0, 0, 1), wm, CW, r=0.1, up=(-1, 0, 0))
    tree += ind.valve("master_valve", (wx, wy, 0.98), (0, 0, 1), wm, CW, r=0.1, up=(-1, 0, 0))
    tree.append(ind.finish(box("tree_cross", (0.34, 0.3, 0.3), (wx, wy, 1.38), MAT["red_paint"], CW, bevel=0.03)))
    tree += ind.valve("wing_valve", (wx + 0.42, wy, 1.38), (1, 0, 0), wm, CW, r=0.08, up=(0, 0, 1))
    tree += ind.valve("swab_valve", (wx, wy, 1.76), (0, 0, 1), wm, CW, r=0.08, up=(0, -1, 0))
    tree.append(ind.scyl("tree_cap", 0.12, 0.14, (wx, wy, 1.95), steel, CW, segs=16))
    tree.append(ind.scyl("tree_gauge", 0.09, 0.04, (wx - 0.17, wy, 1.38), MAT["tank_white"], CW, segs=16,
                         axis=(-1, 0, 0)))
    tree += ind.pipe("tree_line", [(wx + 0.6, wy, 1.38), (wx + 0.95, wy, 1.38), (wx + 0.95, wy, 0.0)], 0.07,
                     steel, CW, IM(), bend=0.25)
    det("wellhead", "industrial yard", *tree)
    claim(wx, wy, 1.0)
    ind.scyl("casing", 0.16, -wz + 0.6, (wx, wy, wz - 0.6), galv, CW, segs=20)
    for z in range(-2, int(wz) + 2, -3):                           # centralizers
        ind.scyl("centralizer", 0.21, 0.1, (wx, wy, z), steel, CW, segs=20)
    for k in range(4):                                             # perforated zone in the pay
        ind.scyl("perforation", 0.172, 0.07, (wx, wy, wz - 0.4 + k * 0.22), dark, CW, segs=20)
    ind.scyl("packer", 0.24, 0.35, (wx, wy, wz + 1.7), m["orange"], CW, segs=20)
    # flowline from the casing into the gallery, ending in a valve by the shaft
    ind.pipe("flowline", [(wx, 16.6, -1.9), (gx1 - 0.4, 16.6, -1.9), (gx1 - 0.4, 15.85, -1.9)], 0.12, steel, CW,
             IM(), bend=0.35)
    ind.valve("flowline_valve", (gx1 - 0.4, 16.25, -1.9), (0, 1, 0), IM(), CW, r=0.1, up=(0, 0, -1))
    # reservoir pocket: crude oil filling its lower part, gas above it
    box("crude", (2 * rhx + 1.0, B - 13.4 - 0.04, 2.0), (rx, (13.4 + B - 0.04) / 2, wz - 0.3 - 1.0), MAT["crude"], CW)
    for k in (-1, 0, 1):                                           # lit along its length
        lamp((rx + k * rhx * 0.62, B - 1.6, wz + 0.6), T.hexlin("#ffb070"), 80, 0.4, spot=False)


def build_mine(m):
    """Decline portal at the end of the haul road: an open cut between retaining walls down to a
    rectangular concrete portal, the main vent fan on the ground above the tunnel with its duct running
    over the headwall and down the ramp roof into the loading bay; shotcrete decline and drift."""
    conc = MAT["concrete_tex"]
    yp, fp = PORTAL_Y, fz_ramp(PORTAL_Y)
    roof = fp + DECLINE_H
    hull("retain", [(x, y, z) for x in (13.0, 13.3) for y, f in ((14.0, 0.0), (yp, fp)) for z in (f, 0.7)],
         CW, conc)
    for y in (13.0, 11.0, 9.0, 7.6):                               # jersey barriers on the wall edge
        box("barrier", (0.32, 1.6, 0.55), (12.7, y, 0.27 + terrain_h(12.7, y)), conc, CW)
    # portal: headwall over the rectangular opening, steel lintel with hazard stripes, lit sign
    portal = [box("portal_headwall", (B - 13.0, 0.4, 0.95 - roof), ((B + 13.0) / 2, yp + 0.1, (roof + 0.95) / 2),
                  conc, CW)]
    portal.append(box("portal_lintel", (B - 13.3, 0.08, 0.22), ((B + 13.3) / 2, yp + 0.33, roof + 0.11),
                      m["yellow"], CW))
    for k in range(8):
        stripe = box("portal_stripe", (0.14, 0.09, 0.26), (13.6 + k * 0.42, yp + 0.335, roof + 0.11), m["dark"], CW)
        stripe.rotation_euler = (0, 0.6, 0)
    box("portal_coping", (B - 12.9, 0.55, 0.08), ((B + 12.9) / 2, yp + 0.1, 0.99), conc, CW)
    box("portal_sign", (1.3, 0.04, 0.32), (15.2, yp + 0.32, 0.62), MAT["led"], CW)
    box("portal_sign_frame", (1.4, 0.03, 0.4), (15.2, yp + 0.305, 0.62), m["dark"], CW)
    for fx_ in (14.1, 15.6):                                       # flood lights on the headwall, down the cut
        _, lp = ind.floodlight("portal_flood", (fx_, yp + 0.42, 0.25), math.pi / 2, 0.7, IM(), CW, size=0.34)
        lamp(lp, LED, 90, 0.2)
    det("mine portal", "mine ramp", *portal)
    _, lp = ind.floodlight("portal_flood", (13.15, 13.4, 0.75), 0.0, 0.75, IM(), CW)
    lamp(lp, LED, 100, 0.2)
    # main fan on the ground over the tunnel, blowing north into the duct
    duct, fx_, fz_ = MAT["galv"], 13.9, 1.05
    box("fan_base", (1.7, 2.4, 0.25), (fx_, 4.9, 0.125), conc, CW)
    fan = [ind.scyl("fan_body", 0.75, 1.8, (fx_, 5.8, fz_), duct, CW, segs=32, axis=(0, -1, 0)),
           ind.scyl("fan_ring", 0.86, 0.22, (fx_, 4.0, fz_), m["yellow"], CW, segs=32, axis=(0, -1, 0)),
           ind.scyl("fan_grill", 0.7, 0.04, (fx_, 3.78, fz_), m["dark"], CW, segs=32, axis=(0, -1, 0)),
           ind.scyl("fan_reducer", 0.75, 0.55, (fx_, 5.8, fz_), duct, CW, segs=32, axis=(0, 1, 0), r2=0.34)]
    for k in range(4):
        ind.scyl("fan_band", 0.77, 0.06, (fx_, 5.6 - k * 0.42, fz_), MAT["steel_dark"], CW, segs=32, axis=(0, -1, 0))
    for sy in (4.3, 5.4):
        box("fan_saddle", (1.3, 0.2, fz_ - 0.25), (fx_, sy, 0.25 + (fz_ - 0.25) / 2 - 0.3), MAT["steel_dark"], CW)
    box("fan_motor_box", (0.4, 0.5, 0.45), (fx_ + 0.95, 4.6, 0.47), MAT["tank_white"], CW)
    det("vent fan", "mine ramp", *fan)
    claim(fx_, 4.8, 1.6)
    # decline + drift
    hull("decline_floor", [(x, y, f + dz) for x in (13.4, B) for y, f in ((13.9, 0.0), (0.8, -6.0))
                           for dz in (-0.02, 0.04)], CW, MAT["mine_floor"])
    box("drift_floor", (B - 13.4, 1.2 + 12.6, 0.06), ((B + 13.4) / 2, (1.2 - 12.6) / 2, -5.98),
        MAT["mine_floor"], CW)
    bx0, by0, by1 = T.BAY
    box("bay_floor", (13.4 - bx0 + 0.2, by1 - by0, 0.06), ((bx0 + 13.4) / 2, (by0 + by1) / 2, -5.985),
        MAT["mine_floor"], CW)
    # vent duct: out of the fan, over the headwall, down into the cut, along the ramp roof, into the bay
    dz = 2.5
    ind.tube("vent_duct", [(fx_, 6.3, fz_), (fx_, 7.25, fz_), (fx_, 7.25, fz_ramp(7.25) + dz),
                           (fx_, 1.0, -6.0 + dz), (fx_, -0.7, -3.25), (11.3, -0.7, -3.2), (11.3, -7.2, -3.15)],
             0.3, m["yellow"], CW, bend=0.6, segs=20)
    ind.scyl("vent_mouth", 0.38, 0.35, (11.3, -7.2, -3.15), m["yellow"], CW, segs=20, axis=(0, -1, 0), r2=0.45)
    for y in np.arange(6.0, 1.0, -1.6):                            # hangers along the ramp roof
        z = fz_ramp(y) + DECLINE_H
        ind.tube("duct_hanger", [(fx_, y, z), (fx_, y, fz_ramp(y) + dz)], 0.015, MAT["steel_dark"], CW, segs=6)
    box("cable_tray", (0.08, by1 - by0 - 0.6, 0.12), (bx0 + 0.3, (by0 + by1) / 2, -3.9), m["dark"], CW)
    for k in range(5):
        y = 0.8 - 2.9 * k
        ico("bulb", 0.07, (15.6, y, -2.5), m["warm_light"], CW, subdiv=1)
        lamp((15.6, y, -2.75), WARM, 45, 0.1)
    for y in (-1.0, -5.2, -9.4):                                   # bay lights on the deep wall
        ico("bulb", 0.07, (bx0 + 0.35, y, -3.4), m["warm_light"], CW, subdiv=1)
        lamp((bx0 + 0.6, y, -3.6), WARM, 45, 0.15)
    for y in (5.0, 2.4):                                           # decline lights under the roof
        box("decline_light", (0.1, 0.6, 0.06), (16.4, y, fz_ramp(y) + DECLINE_H - 0.04), MAT["led"], CW)
        lamp((16.2, y, fz_ramp(y) + DECLINE_H - 0.35), WARM, 50, 0.15)
    # loading bay: refuge chamber against the deep wall, the LHD mucking the blasted end of the bay and
    # tipping its bucket into an ore pass (the LHD is animated in the browser, see MOVERS)
    rx, ry = bx0 + 1.7, by1 - 0.72                                 # across the north end, door toward the face
    refuge = [box("refuge", (2.8, 1.1, 2.0), (rx, ry, -5.0), MAT["refuge"], CW)]
    box("refuge_band", (2.82, 1.12, 0.22), (rx, ry, -4.55), m["orange"], CW)
    box("refuge_door", (0.04, 0.75, 1.5), (rx + 1.41, ry, -5.18), m["dark"], CW)
    box("refuge_sign", (0.6, 0.04, 0.3), (rx + 0.6, ry - 0.56, -4.9), MAT["green_light"], CW)
    for k in range(3):                                             # compressed-air bottles
        cyl("refuge_bottle", 0.11, 1.2, (rx - 0.9 + k * 0.25, ry - 0.7, -5.95), MAT["lhd_steel"], CW, segs=10)
    ico("refuge_light", 0.08, (rx + 1.2, ry, -3.85), MAT["green_light"], CW, subdiv=1)
    det("refuge chamber", "mine bay", *refuge)
    claim(rx, ry, 1.6)
    body = lhd(LHD[0], LHD[1], LHD[2], m)
    det("LHD loader", "mine bay", *body)
    lhd_movers(body)
    TRAVEL["LHD loader"] = Vector((0, -LHD_TRAVEL, 0))
    gy = LHD[1] - 4.85                                             # ore pass grizzly just ahead of the parked bucket
    grz = [box("orepass", (2.2, 1.3, 0.02), (LHD[0], gy, -5.94), m["dark"], CW)]
    for k in range(7):
        grz.append(box("grizzly", (2.3, 0.06, 0.08), (LHD[0], gy - 0.6 + k * 0.2, -5.9), MAT["lhd_steel"], CW))
    for sx in (-1, 1):
        grz.append(box("grizzly_curb", (0.15, 1.5, 0.2), (LHD[0] + sx * 1.2, gy, -5.88), m["yellow"], CW))
    det("ore pass", "mine bay", *grz)
    rnd = random.Random(5)
    my = LHD[1] - LHD_TRAVEL - 4.6                                 # blasted rock at the end of the bay
    muck = [boulder(rnd.uniform(LHD[0] - 1.3, LHD[0] + 1.3), rnd.uniform(my - 0.9, my + 0.2), -6.0,
                    rnd.uniform(0.22, 0.48), 60 + i, MAT["ore"], flat=0.55, sink=0.1) for i in range(16)]
    det("muck pile", "mine bay", *muck)
    for i in range(6):                                             # leftovers at the heading
        boulder(rnd.uniform(15.9, 16.5), rnd.uniform(HEADING + 0.3, HEADING + 1.4), -6.0, rnd.uniform(0.2, 0.4),
                90 + i, MAT["ore"], flat=0.55, sink=0.1)


def build_mine_services(m):
    """Air and water lines from a compressor beside the portal, over the headwall, down the ramp roof and
    across the bay to a hose station; rock bolts, an emergency station and a traffic light in the bay."""
    bx0, by0, by1 = T.BAY
    conc, steel = MAT["concrete_tex"], MAT["steel_dark"]
    # compressor skid with louvres and an air receiver
    comp = [ind.finish(box("compressor", (1.4, 1.9, 1.3), (16.1, 4.45, 0.8), MAT["pipe_green"], CW, bevel=0.04)),
            box("compressor_skid", (1.6, 2.1, 0.15), (16.1, 4.45, 0.075), steel, CW)]
    for k in range(6):
        box("compressor_louvre", (0.02, 1.2, 0.05), (15.39, 4.45, 0.55 + k * 0.13), m["dark"], CW)
    comp.append(ind.scyl("air_receiver", 0.34, 1.5, (15.55, 6.05, 0.1), MAT["tank_white"], CW, segs=24))
    ind.scyl("receiver_cap", 0.34, 0.12, (15.55, 6.05, 1.6), MAT["tank_white"], CW, segs=24, r2=0.15)
    ind.tube("receiver_line", [(15.55, 5.71, 0.9), (15.55, 5.4, 0.9), (15.6, 5.4, 0.9)], 0.05, MAT["galv"], CW)
    det("compressor", "mine ramp", *comp)
    claim(16.0, 4.9, 1.4)
    # two lines: north over the headwall, down into the cut, along the ramp roof, across the bay roof
    def line(o, r, mat, name):
        x = 16.1 + o
        pts = [(x, 5.42, 0.7), (x, 5.42, 1.2), (x, PORTAL_Y + 0.5, 1.2), (x, PORTAL_Y + 0.5, fz_ramp(PORTAL_Y + 0.5) + 2.8),
               (x, 1.0, -6.0 + 2.8), (x, -3.4 - o, -3.25), (9.75, -3.4 - o, -3.25), (9.75, -3.4 - o, -4.4)]
        obs = ind.pipe(name, pts, r, mat, CW, IM(), bend=0.35, flange_every=3.0)
        obs += ind.valve(name + "_valve", (9.75, -3.4 - o, -4.75), (0, 0, 1), IM(), CW, r=r * 0.9, up=(1, 0, 0))
        ind.tube(name + "_hose", [(9.75, -3.4 - o, -5.05), (9.8, -3.4 - o, -5.6), (10.3, -3.4 - o, -5.93),
                                  (10.9, -3.0 - o, -5.93)], 0.035, m["dark"], CW, bend=0.25, segs=8)
        return obs
    svc = line(0.0, 0.08, MAT["galv"], "air_line") + line(0.26, 0.065, m["pipe_blue"], "water_line")
    for y in np.arange(5.6, 1.0, -1.5):                            # hangers on the ramp roof
        z = fz_ramp(y)
        ind.tube("pipe_hanger", [(16.23, y, z + DECLINE_H), (16.23, y, z + 2.7)], 0.012, steel, CW, segs=6)
    # rock bolts with face plates on the deep wall of the bay
    for y in np.arange(-11.8, -1.2, 1.1):
        for z in (-5.25, -4.45):
            box("bolt_plate", (0.2, 0.15, 0.15), (bx0 + 0.02, y + (0.3 if z > -5 else 0.0), z), steel, CW)
            ind.scyl("bolt_nut", 0.03, 0.05, (bx0 + 0.12, y + (0.3 if z > -5 else 0.0), z), m["dark"], CW, segs=6,
                     axis=(1, 0, 0))
    # emergency station: extinguishers, first-aid box, phone, green sign
    ex, ey = bx0 + 0.25, -2.6
    em = [box("em_board", (0.04, 1.3, 1.0), (bx0 + 0.12, ey, -4.9), MAT["tank_white"], CW)]
    for dy in (-0.35, 0.0):
        em.append(ind.scyl("extinguisher", 0.08, 0.5, (ex, ey + dy, -5.95), MAT["red_paint"], CW, segs=14))
        ind.scyl("extinguisher_top", 0.03, 0.08, (ex, ey + dy, -5.45), m["dark"], CW, segs=8)
    em.append(box("first_aid", (0.15, 0.35, 0.3), (ex, ey + 0.4, -4.75), MAT["green_light"], CW))
    em.append(box("em_phone", (0.15, 0.25, 0.35), (ex, ey - 0.05, -4.6), m["yellow"], CW))
    box("em_sign", (0.03, 0.6, 0.18), (bx0 + 0.16, ey, -4.2), MAT["green_light"], CW)
    det("emergency station", "mine bay", *em)
    # traffic light at the bay entrance
    tl = [box("traffic_box", (0.18, 0.22, 0.5), (13.25, 0.15, -4.4), m["dark"], CW),
          ico("traffic_red", 0.06, (13.25, 0.03, -4.27), MAT["beacon_red"], CW, subdiv=1),
          ico("traffic_green", 0.06, (13.25, 0.03, -4.53), MAT["green_light"], CW, subdiv=1)]
    tl.append(ind.tube("traffic_post", [(13.25, 0.2, -4.65), (13.25, 0.2, -5.98)], 0.03, steel, CW, segs=8))
    det("traffic light", "mine bay", *tl)


def build_haulage(m):
    """Rail haulage level under the mine drift, cut open on the right face: track, services, the ore chute
    under the ore pass the LHD tips into, and the ore train (animated in the browser: it runs in through
    the back face, fills one car after another under the chute and leaves through the front face)."""
    H, xw = HAUL_Z, HAUL_X - HAUL_W / 2
    ya, yb = -B + 0.02, B - 0.02
    yl = yb - ya
    box("haul_bed", (1.9, yl, 0.08), (ORE_X, 0.0, H + 0.04), MAT["ballast"], CW)
    for k in range(int(yl / 0.7)):
        box("haul_sleeper", (1.35, 0.18, 0.08), (ORE_X, ya + 0.35 + k * 0.7, H + 0.12), MAT["timber_dark"], CW)
    for s in (-1, 1):
        box("haul_rail", (0.06, yl, 0.09), (ORE_X + s * 0.45, 0.0, H + 0.205), MAT["lhd_steel"], CW)
    for z, r, mat in ((H + 2.05, 0.09, MAT["galv"]), (H + 1.78, 0.07, m["pipe_blue"])):
        ind.tube("haul_pipe", [(xw + 0.3, ya, z), (xw + 0.3, yb, z)], r, mat, CW, segs=14)
    for k in range(9):
        y = ya + 1.9 + k * 3.9
        if abs(y - CHUTE_Y) < 1.6:
            continue
        box("haul_bracket", (0.4, 0.05, 0.05), (xw + 0.2, y, H + 2.15), MAT["steel_dark"], CW)
        box("haul_light", (0.1, 0.5, 0.08), (xw + 0.35, y, H + 2.75), MAT["led"], CW)
        lamp((xw + 0.7, y, H + 2.5), WARM, 85, 0.2, spot=False)
    for k in range(9):                                             # strip lights over the track, toward the face
        y = ya + 3.85 + k * 3.9
        if abs(y - CHUTE_Y) < 1.8 or y > yb - 0.6:
            continue
        box("haul_strip_box", (0.22, 1.3, 0.1), (ORE_X + 0.55, y, H + 2.98), MAT["lum_head"], CW)
        box("haul_strip", (0.14, 1.2, 0.03), (ORE_X + 0.55, y, H + 2.92), MAT["led"], CW)
        for sy in (-0.5, 0.5):
            box("haul_strip_hanger", (0.02, 0.02, 0.3), (ORE_X + 0.55, y + sy, H + 3.15), MAT["steel_dark"], CW)
        lamp((ORE_X + 0.6, y, H + 2.75), LED, 110, 0.25, spot=False)
    # ore chute under the ore pass: concrete pillars, a steel chute over the track, gate and ram
    yc = CHUTE_Y
    for s in (-1, 1):
        box("chute_pillar", (0.4, 0.35, 3.0), (xw + 0.2, yc + s * 0.85, H + 1.5), MAT["concrete_tex"], CW)
    hull("chute", [(x, y, z) for x, zs in ((xw, (H + 3.05, H + 2.5)), (ORE_X + 0.3, (H + 2.05, H + 1.9)))
                   for z in zs for y in (yc - 0.6, yc + 0.6)], CW, MAT["lhd_steel"])
    box("chute_gate", (0.06, 1.2, 0.45), (ORE_X + 0.34, yc, H + 1.78), m["dark"], CW)
    ind.tube("chute_ram", [(xw + 0.35, yc + 0.72, H + 2.75), (ORE_X + 0.3, yc + 0.72, H + 2.0)], 0.05, MAT["chrome"],
             CW, segs=10)
    rnd = random.Random(11)
    for i in range(5):
        boulder(xw + 0.3 + i * 0.22, yc + rnd.uniform(-0.35, 0.35), H + 2.95 - i * 0.2, rnd.uniform(0.12, 0.2),
                200 + i, MAT["ore"], flat=0.6, sink=0.4)
    ico("chute_beacon", 0.07, (xw + 0.2, yc + 0.85, H + 3.05), MAT["beacon"], CW, subdiv=1)
    lamp((xw + 0.9, yc, H + 2.7), T.hexlin("#ffb060"), 45, 0.2, spot=False)
    # ore train: battery locomotive in front (toward -y), ORE_N side-dump cars behind it, car 0 under the chute
    zr = H + 0.25                                                  # rail top
    body, loads = [], []

    def wheels(cy, dy, r):
        for sy in (-dy, dy):
            for s in (-1, 1):
                body.append(ind.scyl("ore_wheel", r, 0.08, (ORE_X + s * 0.45 - 0.04, cy + sy, zr + r), m["dark"],
                                     CW, segs=16, axis=(1, 0, 0)))
    for k in range(ORE_N):
        cy = yc + k * ORE_P
        wheels(cy, 0.6, 0.17)
        body.append(box("car_chassis", (1.0, 2.0, 0.14), (ORE_X, cy, zr + 0.39), MAT["steel_dark"], CW))
        body.append(hull("car_body", [(x, y, z) for z, hx_, hy_ in ((zr + 0.46, 0.42, 0.9), (zr + 1.3, 0.62, 1.0))
                                      for x in (ORE_X - hx_, ORE_X + hx_) for y in (cy - hy_, cy + hy_)],
                         CW, MAT["ore_car"]))
        body.append(box("car_hole", (1.14, 1.9, 0.01), (ORE_X, cy, zr + 1.305), m["dark"], CW))
        for sx_ in (-1, 1):
            body.append(box("car_rim", (0.07, 2.04, 0.08), (ORE_X + sx_ * 0.6, cy, zr + 1.32), MAT["steel_dark"], CW))
            body.append(box("car_rim", (1.3, 0.07, 0.08), (ORE_X, cy + sx_ * 1.0, zr + 1.32), MAT["steel_dark"], CW))
            body.append(box("car_rib", (0.05, 0.06, 0.8), (ORE_X + sx_ * 0.53, cy, zr + 0.88), MAT["steel_dark"], CW))
        body.append(box("coupler", (0.16, ORE_P - 1.9, 0.1), (ORE_X, cy - ORE_P / 2, zr + 0.4), m["dark"], CW))
        for sx_ in (-1, 1):
            xs_ = ORE_X + sx_ * 0.58
            for dy_ in (-0.6, 0.6):                                # axle boxes
                body.append(box("car_axlebox", (0.1, 0.2, 0.16), (xs_ - sx_ * 0.05, cy + dy_, zr + 0.2), m["dark"], CW))
            for dy_ in (-0.62, 0.62):                              # side ribs
                body.append(box("car_rib", (0.05, 0.06, 0.8), (ORE_X + sx_ * 0.53, cy + dy_, zr + 0.88),
                                MAT["steel_dark"], CW))
            body.append(ind.tube("car_hinge", [(ORE_X + sx_ * 0.47, cy - 0.95, zr + 0.52),
                                               (ORE_X + sx_ * 0.47, cy + 0.95, zr + 0.52)], 0.04, MAT["steel_dark"],
                                 CW, segs=8))
            body.append(box("car_plate", (0.02, 0.3, 0.16), (ORE_X + sx_ * 0.575, cy + 0.3, zr + 1.05), m["white"], CW))
            body.append(box("car_reflector", (0.02, 0.08, 0.08), (ORE_X + sx_ * 0.6, cy - 0.85, zr + 1.18),
                            MAT["beacon"], CW))
        if k:                                                      # brake hose to the car ahead
            body.append(ind.tube("brake_hose", [(ORE_X + 0.3, cy - 1.0, zr + 0.42), (ORE_X + 0.3, cy - ORE_P / 2, zr + 0.3),
                                                (ORE_X + 0.3, cy - ORE_P + 1.0, zr + 0.42)], 0.025, m["dark"], CW,
                                 segs=6, bend=0.15))
        if k == ORE_N - 1:                                         # tail lamps on the last car
            for sx_ in (-0.35, 0.35):
                body.append(box("car_tail", (0.12, 0.03, 0.1), (ORE_X + sx_, cy + 1.02, zr + 0.9), MAT["tail_light"], CW))
        loads.append(ico("ore_load", 1.0, (ORE_X, cy, zr + 1.3), MAT["ore"], CW, subdiv=2,
                         squash=(0.56, 0.92, 0.34), jitter=0.18, seed=k + 3))
    ly = yc - 1.0 - (ORE_P - 2.0) - 1.4                            # locomotive centre
    wheels(ly, 0.85, 0.2)
    body.append(ind.finish(box("loco_body", (1.15, 2.8, 0.8), (ORE_X, ly, zr + 0.82), MAT["lhd_yellow"], CW,
                               bevel=0.06)))
    body.append(box("loco_frame", (1.22, 2.9, 0.16), (ORE_X, ly, zr + 0.4), MAT["steel_dark"], CW))
    for k in range(3):                                             # battery box lids
        body.append(box("loco_lid", (1.0, 0.5, 0.03), (ORE_X, ly - 1.0 + k * 0.55, zr + 1.235), m["dark"], CW))
    cy_ = ly + 0.95                                                # operator's canopy at the rear
    for sx_ in (-1, 1):
        for sy in (-0.35, 0.35):
            body.append(ind.tube("canopy_post", [(ORE_X + sx_ * 0.5, cy_ + sy, zr + 1.22),
                                                 (ORE_X + sx_ * 0.5, cy_ + sy, zr + 2.05)], 0.035, MAT["steel_dark"],
                                 CW, segs=8))
    body.append(ind.finish(box("canopy_roof", (1.2, 0.95, 0.06), (ORE_X, cy_, zr + 2.07), MAT["lhd_yellow"], CW,
                               bevel=0.02)))
    body.append(ico("loco_beacon", 0.07, (ORE_X, cy_, zr + 2.15), MAT["beacon"], CW, subdiv=1))
    for sx_ in (-0.38, 0.38):
        body.append(box("loco_headlight", (0.16, 0.03, 0.12), (ORE_X + sx_, ly - 1.415, zr + 1.0), MAT["lamp_lens"], CW))
        body.append(box("loco_tail", (0.1, 0.03, 0.08), (ORE_X + sx_, ly + 1.415, zr + 0.9), MAT["tail_light"], CW))
    for sy in (-1, 1):
        body.append(box("loco_buffer", (1.0, 0.1, 0.18), (ORE_X, ly + sy * 1.48, zr + 0.45), m["dark"], CW))
        for j in range(6):                                         # hazard stripes on the buffer beams
            body.append(box("loco_hazard", (0.083, 0.012, 0.16), (ORE_X - 0.42 + j * 0.167, ly + sy * 1.535,
                                                                 zr + 0.45), MAT["lhd_yellow"] if j % 2 else m["dark"], CW))
    fy_ = ly - 1.4                                                 # front: grille, lamp housings
    body.append(box("loco_grille", (0.5, 0.03, 0.32), (ORE_X, fy_ - 0.01, zr + 0.75), m["dark"], CW))
    for j in range(5):
        body.append(box("loco_slat", (0.48, 0.02, 0.025), (ORE_X, fy_ - 0.03, zr + 0.63 + j * 0.06), MAT["chrome"], CW))
    for sx_ in (-0.38, 0.38):
        body.append(ind.scyl("loco_lamp_hood", 0.1, 0.1, (ORE_X + sx_, fy_ + 0.02, zr + 1.0), MAT["steel_dark"], CW,
                             segs=14, axis=(0, -1, 0)))
        body.append(ind.scyl("loco_lamp_glass", 0.075, 0.012, (ORE_X + sx_, fy_ - 0.08, zr + 1.0), MAT["lamp_lens"],
                             CW, segs=14, axis=(0, -1, 0)))
    for sx_ in (-1, 1):                                            # handrails and steps along the sides
        xr = ORE_X + sx_ * 0.66
        body.append(ind.tube("loco_rail", [(ORE_X + sx_ * 0.58, ly - 1.25, zr + 0.9), (xr, ly - 1.25, zr + 1.15),
                                           (xr, ly + 0.45, zr + 1.15), (ORE_X + sx_ * 0.58, ly + 0.45, zr + 0.9)],
                             0.022, MAT["lhd_yellow"], CW, segs=8, bend=0.08))
        body.append(box("loco_step", (0.2, 0.3, 0.03), (ORE_X + sx_ * 0.66, cy_, zr + 0.3), MAT["grating"], CW))
        body.append(box("loco_step", (0.2, 0.3, 0.03), (ORE_X + sx_ * 0.66, cy_, zr + 0.62), MAT["grating"], CW))
        body.append(box("loco_plate", (0.02, 0.5, 0.2), (ORE_X + sx_ * 0.585, ly - 0.5, zr + 0.75), m["white"], CW))
        body.append(box("loco_stripe", (0.015, 2.6, 0.06), (ORE_X + sx_ * 0.58, ly, zr + 0.5), m["dark"], CW))
    for k in range(2):                                             # battery cables between the lids
        body.append(ind.tube("loco_cable", [(ORE_X - 0.42, ly - 0.75 + k * 0.55, zr + 1.25),
                                            (ORE_X - 0.42, ly - 0.725 + k * 0.55 + 0.12, zr + 1.33),
                                            (ORE_X - 0.42, ly - 0.7 + k * 0.55 + 0.25, zr + 1.25)], 0.025,
                             MAT["red_paint"], CW, segs=6, bend=0.06))
    # cab: seat, controller and a small lit panel, mesh guard at the front of the canopy
    body.append(box("loco_seat", (0.45, 0.4, 0.12), (ORE_X + 0.15, cy_ + 0.15, zr + 1.5), m["dark"], CW))
    body.append(box("loco_pedestal", (0.2, 0.2, 0.25), (ORE_X + 0.15, cy_ + 0.15, zr + 1.33), MAT["steel_dark"], CW))
    body.append(box("loco_back", (0.45, 0.08, 0.45), (ORE_X + 0.15, cy_ + 0.38, zr + 1.75), m["dark"], CW))
    body.append(box("loco_console", (0.5, 0.25, 0.4), (ORE_X - 0.15, cy_ - 0.3, zr + 1.45), MAT["steel_dark"], CW))
    body.append(box("loco_screen", (0.18, 0.012, 0.1), (ORE_X - 0.25, cy_ - 0.43, zr + 1.58), MAT["green_light"], CW))
    body.append(ind.tube("loco_lever", [(ORE_X - 0.05, cy_ - 0.3, zr + 1.65), (ORE_X - 0.05, cy_ - 0.38, zr + 1.85)],
                         0.015, MAT["chrome"], CW, segs=6))
    for j in range(5):
        body.append(box("canopy_guard", (0.02, 0.02, 0.8), (ORE_X - 0.4 + j * 0.2, cy_ - 0.46, zr + 1.63),
                        MAT["steel_dark"], CW))
    body.append(box("canopy_light", (0.3, 0.1, 0.03), (ORE_X, cy_, zr + 2.03), MAT["led"], CW))
    lamp((ORE_X, cy_, zr + 1.9), LED, 25, 0.1, spot=False)          # cab light
    lamp((ORE_X, ly - 2.4, zr + 0.9), LED, 40, 0.15, spot=False)    # headlights on the track ahead
    ORE_LAMPS[:] = [(ORE_X + sx_, fy_ - 0.09, zr + 1.0) for sx_ in (-0.38, 0.38)]
    ORE_LAMPS.append((ORE_X, cy_, zr + 2.15))                      # beacon
    mover("ore_train", (ORE_X, yc, H))
    mover("ore_train_body", (ORE_X, yc, H), "ore_train", body)
    for k, ob in enumerate(loads):
        mover(f"ore_load{k}", (ORE_X, yc + k * ORE_P, zr + 1.3), "ore_train", [ob])


def lhd(cx, cy, z0, m):
    """Underground LHD loader (load-haul-dump, the size of an Epiroc ST7 / Sandvik LH307 scaled to the
    drift): articulated frame, low side-mounted cab, four big tyres, boom and bucket facing -y."""
    P = lambda lx, ly, lz: (cx + lx, cy + ly, z0 + lz)
    yel, steel, tyre = MAT["lhd_yellow"], MAT["lhd_steel"], MAT["tyre"]
    obs = []

    def bx(name, lo, hi, mat):
        c = [(a + b) / 2 for a, b in zip(lo, hi)]
        o = box(name, [b - a for a, b in zip(lo, hi)], P(*c), mat, CW)
        obs.append(o)
        return o

    def hl(name, pts, mat):
        o = hull(name, [P(*p) for p in pts], CW, mat)
        obs.append(o)
        return o

    R, Wt = 0.56, 0.44
    for ly in (-1.55, 1.75):                                       # tyres, rims, fenders
        for sx in (-1, 1):
            lx = sx * 0.66
            obs.append(cyl("lhd_tyre", R, Wt, P(lx - Wt / 2, ly, R), tyre, CW, segs=22, rot=(0, math.pi / 2, 0)))
            for k in range(11):                                    # tread lugs
                a = 2 * math.pi * k / 11
                lug = box("lhd_lug", (Wt * 0.9, 0.1, 0.05),
                          P(lx, ly + math.cos(a) * R, R + math.sin(a) * R), tyre, CW)
                lug.rotation_euler = (a + math.pi / 2, 0, 0)
                obs.append(lug)
            obs.append(cyl("lhd_rim", 0.3, Wt + 0.04, P(lx - Wt / 2 - 0.02, ly, R), steel, CW, segs=16,
                           rot=(0, math.pi / 2, 0)))
            bx("lhd_fender", (min(lx - 0.25, lx + 0.25), ly - 0.6, 1.13), (max(lx - 0.25, lx + 0.25), ly + 0.6, 1.19), yel)
    bx("lhd_front_frame", (-0.5, -2.35, 0.42), (0.5, -0.4, 1.05), yel)
    bx("lhd_hinge", (-0.32, -0.45, 0.5), (0.32, 0.45, 0.95), MAT["lhd_dark"])
    bx("lhd_rear_frame", (-0.8, 0.4, 0.45), (0.8, 3.3, 1.12), yel)
    hl("lhd_hood", [(x, y, z) for x, y, z in ((-0.74, 1.3, 1.12), (0.74, 1.3, 1.12), (-0.74, 3.3, 1.12),
                                              (0.74, 3.3, 1.12), (-0.62, 1.55, 1.4), (0.62, 1.55, 1.4),
                                              (-0.62, 3.15, 1.4), (0.62, 3.15, 1.4))], yel)
    for k in range(5):                                             # engine-bay louvres
        bx("lhd_louvre", (-0.5, 1.75 + k * 0.26, 1.4), (0.5, 1.87 + k * 0.26, 1.42), MAT["lhd_dark"])
    for sx in (-1, 1):                                             # black/yellow warning stripes at the rear
        for k in range(4):
            bx("lhd_stripe", (sx * 0.81 - 0.01, 2.6 + k * 0.17, 0.5), (sx * 0.81 + 0.01, 2.68 + k * 0.17, 0.62),
                    MAT["lhd_dark"])
    bx("lhd_grille", (-0.6, 3.3, 0.6), (0.6, 3.36, 1.06), MAT["lhd_dark"])
    bx("lhd_counterweight", (-0.82, 3.2, 0.32), (0.82, 3.52, 0.66), steel)
    for sx in (-1, 1):
        bx("lhd_tail", (sx * 0.62 - 0.08, 3.36, 1.0), (sx * 0.62 + 0.08, 3.4, 1.1), MAT["tail_light"])
    # operator cab, low and on the side (left, toward the walkway)
    bx("lhd_cab", (-0.86, 0.3, 1.12), (-0.22, 1.25, 1.3), yel)
    bx("lhd_glass", (-0.85, 0.35, 1.3), (-0.23, 1.2, 1.68), MAT["lhd_glass"])
    for px in (-0.86, -0.26):
        for py in (0.3, 1.21):
            bx("lhd_pillar", (px, py, 1.3), (px + 0.04, py + 0.04, 1.7), yel)
    bx("lhd_roof", (-0.92, 0.24, 1.7), (-0.16, 1.32, 1.77), yel)
    bx("lhd_worklight", (-0.74, 0.2, 1.62), (-0.34, 0.24, 1.68), MAT["lamp_lens"])
    obs.append(ico("lhd_beacon", 0.05, P(-0.54, 0.8, 1.82), MAT["beacon"], CW, subdiv=1))
    # boom arms + tilt cylinder
    for sx in (-1, 1):
        x0, x1 = sx * 0.4 - 0.07, sx * 0.4 + 0.07
        hl("lhd_boom", [(x, y, z) for x in (x0, x1) for y, z in ((-0.7, 0.85), (-0.7, 1.18), (-2.8, 0.42),
                                                                  (-2.8, 0.72))], yel)
    hl("lhd_tilt", [(x, y, z) for x in (-0.06, 0.06) for y, z in ((-0.6, 1.12), (-0.6, 1.24), (-2.62, 0.98),
                                                                    (-2.62, 1.08))], MAT["chrome"])
    for sx in (-1, 1):
        bx("lhd_headlight", (sx * 0.36 - 0.07, -2.38, 0.9), (sx * 0.36 + 0.07, -2.34, 0.98), MAT["lamp_lens"])
    # --- detail: lift cylinders and hoses (move with the boom), steering cylinders, pins, rails, steps,
    # air filter, fire suppression, hydraulic tank, mirrors, work lights, mud flaps
    W_ = lambda pts: [P(*q) for q in pts]
    for sx in (-1, 1):
        x = sx * 0.24
        obs.append(ind.tube("lhd_tilt", W_([(x, -0.95, 0.52), (x, -1.6, 0.6)]), 0.075, yel, CW, segs=12))
        obs.append(ind.tube("lhd_tilt", W_([(x, -1.55, 0.6), (x, -2.15, 0.67)]), 0.04, MAT["chrome"], CW, segs=10))
        obs.append(ind.tube("lhd_boom", W_([(sx * 0.3, -0.55, 1.25), (sx * 0.3, -1.4, 1.02), (sx * 0.3, -2.55, 0.8)]),
                            0.025, MAT["lhd_dark"], CW, bend=0.3, segs=8))
        obs.append(ind.tube("lhd_steer", W_([(sx * 0.42, 0.75, 0.72), (sx * 0.36, -0.7, 0.72)]), 0.045,
                            MAT["chrome"], CW, segs=10))
        obs.append(ind.tube("lhd_steer", W_([(sx * 0.42, 1.0, 0.72), (sx * 0.42, 0.55, 0.72)]), 0.07, yel, CW, segs=12))
        bx("lhd_flap", (sx * 0.66 - 0.22, 2.38, 0.3), (sx * 0.66 + 0.22, 2.42, 0.95), MAT["lhd_dark"])
        bx("lhd_flap", (sx * 0.66 - 0.22, -0.92, 0.3), (sx * 0.66 + 0.22, -0.88, 0.95), MAT["lhd_dark"])
    for z in (0.47, 0.97):                                         # articulation pins
        obs.append(ind.scyl("lhd_pin", 0.09, 0.08, P(0, 0, z), MAT["lhd_dark"], CW, segs=14))
    obs.append(ind.tube("lhd_rail", W_([(-0.93, 0.25, 1.2), (-0.93, 0.25, 1.62), (-0.93, 1.3, 1.62),
                                        (-0.93, 1.3, 1.2)]), 0.022, yel, CW, bend=0.08, segs=8))
    obs.append(ind.tube("lhd_rail", W_([(0.82, 1.35, 1.42), (0.82, 3.15, 1.42)]), 0.022, yel, CW, segs=8))
    for k, z in enumerate((0.42, 0.72)):                           # steps up to the cab
        bx("lhd_step", (-0.98, 1.0, z), (-0.82, 1.35, z + 0.04), MAT["lhd_steel"])
    obs.append(ind.scyl("lhd_airfilter", 0.13, 0.32, P(0.48, 1.62, 1.12), MAT["lhd_dark"], CW, segs=16))
    obs.append(ind.scyl("lhd_airfilter_cap", 0.15, 0.06, P(0.48, 1.62, 1.44), MAT["lhd_dark"], CW, segs=16))
    obs.append(ind.tube("lhd_intake", W_([(0.48, 1.62, 1.35), (0.48, 1.9, 1.35), (0.3, 2.1, 1.42)]), 0.05,
                        MAT["lhd_dark"], CW, bend=0.12, segs=10))
    obs.append(ind.scyl("lhd_exhaust", 0.06, 0.5, P(0.5, 2.95, 1.38), MAT["lhd_steel"], CW, segs=12))
    obs.append(ind.scyl("lhd_firebottle", 0.07, 0.42, P(0.62, 0.62, 1.12), MAT["red_paint"], CW, segs=14))
    bx("lhd_hydtank", (0.15, 0.4, 1.12), (0.75, 1.15, 1.5), yel)
    for sx in (-1, 1):
        obs.append(ind.tube("lhd_mirror_arm", W_([(sx * 0.8, -0.2, 1.1), (sx * 0.98, -0.25, 1.35)]), 0.015,
                            MAT["lhd_dark"], CW, segs=6))
        bx("lhd_mirror", (sx * 0.98 - 0.03, -0.32, 1.3), (sx * 0.98 + 0.03, -0.18, 1.48), MAT["lhd_glass"])
        bx("lhd_worklight", (sx * 0.55 - 0.08, 3.38, 1.3), (sx * 0.55 + 0.08, 3.42, 1.4), MAT["lamp_lens"])
        bx("lhd_worklight", (sx * 0.5 - 0.08, -0.42, 1.05), (sx * 0.5 + 0.08, -0.38, 1.13), MAT["lamp_lens"])
    for k in range(4):                                             # rear ladder
        bx("lhd_rung", (-0.3, 3.53, 0.4 + k * 0.22), (0.3, 3.56, 0.42 + k * 0.22), MAT["lhd_steel"])
    # bucket (open toward -y) with cutting edge, teeth and a load of ore
    W2 = 0.88
    hl("lhd_bucket_floor", [(x, y, z) for x in (-W2, W2) for y, z in ((-2.75, 0.15), (-3.9, 0.1), (-2.75, 0.22),
                                                                       (-3.9, 0.17))], MAT["lhd_bucket"])
    hl("lhd_bucket_back", [(x, y, z) for x in (-W2, W2) for y, z in ((-2.75, 0.15), (-2.85, 0.15), (-2.58, 1.05),
                                                                      (-2.68, 1.05))], MAT["lhd_bucket"])
    for sx in (-1, 1):
        xa, xb = sx * W2, sx * (W2 - 0.06)
        hl("lhd_bucket_side", [(x, y, z) for x in (xa, xb) for y, z in ((-2.75, 0.15), (-3.95, 0.1), (-2.58, 1.05),
                                                                         (-3.45, 0.62))], yel)
    bx("lhd_edge", (-W2 - 0.02, -4.0, 0.06), (W2 + 0.02, -3.86, 0.15), steel)
    for k in range(6):
        x = -0.72 + k * 0.288
        bx("lhd_tooth", (x - 0.05, -4.12, 0.07), (x + 0.05, -3.98, 0.13), steel)
    for i in range(5):
        obs.append(boulder(cx - 0.5 + i * 0.25, cy - 3.25 + (i % 2) * 0.3, z0 + 0.3, 0.3, 120 + i, MAT["ore"],
                           flat=0.6, sink=0.0))
    return obs


def cave_floor():
    """Separate floor mesh for the cave: bumps, hollows (marked `wet`), and a skirt down the front face."""
    xs = np.append(np.arange(-10.85, B - 0.03, 0.25), B - 0.03)
    ys = np.arange(-B + 0.03, -11.2, 0.25)          # just behind the face: only seen through the openings
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    Z = cave_floor_z(X, Y)
    R = cave_relief(X, Y)
    bm = bmesh.new()
    V = [[bm.verts.new((X[i, j], Y[i, j], Z[i, j])) for j in range(len(ys))] for i in range(len(xs))]
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            if xs[i] > 9.0 and ys[j + 1] > -12.55:                # the mine has its own floor there
                continue
            bm.faces.new((V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1]))
    skirt = [bm.verts.new((X[i, 0], -B + 0.03, Z[i, 0] - 1.2)) for i in range(len(xs))]
    for i in range(len(xs) - 1):
        bm.faces.new((skirt[i], skirt[i + 1], V[i + 1][0], V[i][0]))
    me = bpy.data.meshes.new("cave_floor")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(MAT["cave_floor"])
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    wet = T.smooth(-0.04, -0.22, cave_relief(co[:, 0], co[:, 1]))
    at = me.attributes.new("wet", "FLOAT", "POINT")
    at.data.foreach_set("value", wet.astype(np.float32))
    ob = bpy.data.objects.new("cave_floor", me)
    CW.objects.link(ob)
    return R


def build_cave(m):
    """Front face: a natural cave of irregular chambers, from the mine breakthrough down to the station."""
    rnd = random.Random(9)
    cave_floor()
    stone = MAT["boulder_dark"]
    flow = MAT["flowstone"]

    def floor(x, y):
        return cave_floor_z(x, y) - 0.05

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()

    def roof(x, y):
        """Cave roof straight above (x, y), or None if (x, y) isn't under a chamber."""
        z = floor(x, y)
        hit, loc, nrm, _, ob, _ = bpy.context.scene.ray_cast(dg, Vector((x, y, z + 0.3)), Vector((0, 0, 1)),
                                                             distance=9.0)
        if not hit or ob.name != "terrain_cut" or nrm.z > -0.3:
            return None
        return loc.z

    def stalactite(x, y, zr, h, r, seed):
        """Hanging cone of flowstone, rooted a little into the roof, with uneven growth rings."""
        rr = random.Random(seed)
        prof = [(r * 1.25, -0.3), (r, 0.0)]
        for t in (0.2, 0.4, 0.6, 0.78, 0.9):
            prof.append((r * (1 - t) ** 1.25 * rr.uniform(0.85, 1.12) + 0.012, t * h))
        prof.append((0.0, h))
        return lathe("stalactite", prof, (x, y, zr), flow, segs=8, seed=seed, jitter=0.1, rot=(math.pi, 0, 0))

    def stalagmite(x, y, h, seed, r=None):
        """Rounded-top mound of flowstone, wide at the foot."""
        r = 0.36 * h / 1.6 + 0.04 if r is None else r
        prof = [(r * 1.25, -0.15), (r, 0.08 * h), (r * 0.78, 0.3 * h), (r * 0.6, 0.55 * h), (r * 0.42, 0.78 * h),
                (r * 0.3, 0.92 * h), (r * 0.14, 0.99 * h), (0.0, h)]
        return lathe("stalagmite", prof, (x, y, floor(x, y) - 0.05), flow, segs=9, seed=seed, jitter=0.12)

    def column(x, y, zr, seed):
        """Stalactite and stalagmite grown together: an hourglass of flowstone from floor to roof."""
        z0 = floor(x, y) - 0.1
        H = zr - z0 + 0.3
        prof = [(0.55, 0.0), (0.42, 0.12 * H), (0.24, 0.35 * H), (0.16, 0.5 * H), (0.2, 0.62 * H),
                (0.3, 0.8 * H), (0.48, 0.95 * H), (0.6, H)]
        return lathe("cave_column", prof, (x, y, z0), flow, segs=10, seed=seed, jitter=0.12)

    # stalactites in clusters where a ray up from the floor meets the roof, a stalagmite growing under
    # some of them (where Spot doesn't walk), and columns where the two have met
    keep = [(8.4, -15.9, 1.1), (-3.0, -15.9, 1.1), (11.4, -13.4, 0.7), (10.8, -13.2, 0.5), (0.8, -13.3, 0.8),
            (1.5, -13.0, 0.6), (6.0, -13.7, 0.9), (5.2, -14.2, 0.6), (-6.8, -13.6, 0.8),
            (SKYLIGHT[0], -12.7, 2.4)]   # placed below (the last: the mouth of the side passage)

    def room(x, y, r):
        if any(math.hypot(x - a, y - b) < r + c for a, b, c in keep):
            return False
        keep.append((x, y, r))
        return True
    hang, mites, cols, tries = 0, 0, 0, 0
    while hang < 64 and tries < 400:
        tries += 1
        x, y = rnd.uniform(-10.0, 14.6), rnd.uniform(-16.7, -12.9)
        zr = roof(x, y)
        if zr is None or zr - floor(x, y) < 2.0:
            continue
        clear = zr - floor(x, y)
        for k in range(rnd.choice((1, 2, 3, 3, 4))):
            px, py = x + rnd.uniform(-0.45, 0.45), min(-12.9, y + rnd.uniform(-0.35, 0.35))
            pz = roof(px, py)
            if pz is None:
                continue
            straw = rnd.random() < 0.3
            h = rnd.uniform(0.2, 0.5) if straw else rnd.uniform(0.35, min(1.6, 0.36 * clear))
            stalactite(px, py, pz, h, 0.035 if straw else h * rnd.uniform(0.17, 0.24), rnd.randrange(9999))
            hang += 1
            if not straw and rnd.random() < 0.5 and not near_route(px, py, floor(px, py), 0.9) and \
                    room(px, py, 0.4):
                g = (pz - h) - floor(px, py)
                if g < 2.3 and cols < 3 and not near_route(px, py, floor(px, py), 1.4):
                    column(px, py, pz, rnd.randrange(9999))
                    cols += 1
                else:
                    stalagmite(px, py, rnd.uniform(0.3, min(1.3, 0.4 * g)), rnd.randrange(9999))
                    mites += 1
    for i in range(400):                                       # free-standing stalagmites
        if mites >= 36:
            break
        x, y = rnd.uniform(-10.0, 14.6), rnd.uniform(-16.8, -12.9)
        zr = roof(x, y)
        if zr is None or near_route(x, y, floor(x, y), 0.9) or not room(x, y, 0.4):
            continue
        stalagmite(x, y, rnd.uniform(0.25, min(1.2, 0.35 * (zr - floor(x, y)))), rnd.randrange(9999))
        mites += 1
    say("cave formations", hang, mites, cols)
    # bats' flight corridor: along the cave, a little above half height between floor and roof
    path = []
    for x in np.arange(-9.6, 13.61, 0.6):
        y = -15.3
        zr, zf = roof(x, y), floor(x, y)
        if zr is None or zr - zf < 1.4:
            continue
        path.append((float(x), y, zf + min(max(1.1, 0.6 * (zr - zf)), zr - zf - 0.55)))
    BATS[:] = path


    def crystals(xx, yy, nm):
        """Druse of ice crystals on a rock: a few big hexagonal prisms standing nearly upright in the middle
        and more, smaller and leaning further out, round them, down to splinters at the foot. Kept apart
        from the baked props (`icecr*`), the browser draws them with a glassy shader. Icicles hang from the
        roof over the two tallest, dripping onto their tips (DRIPS)."""
        z0 = floor(xx, yy)
        o = [boulder(xx, yy, z0, 0.5, rnd.randrange(999), stone, flat=0.5, sink=0.45)]
        tips = []
        sizes = [1.45, 1.2, 1.05] + [rnd.uniform(0.55, 0.85) for _ in range(8)] + \
                [rnd.uniform(0.25, 0.5) for _ in range(16)] + [rnd.uniform(0.1, 0.22) for _ in range(18)]
        for k, L in enumerate(sizes):
            big = L / 1.45
            a = rnd.uniform(0, 2 * math.pi)
            ring = (1 - big) ** 0.8 * rnd.uniform(0.75, 1.15)            # small ones further out
            lean = 0.12 + 0.95 * ring + rnd.uniform(-0.08, 0.08)
            d = Vector((math.cos(a) * lean, math.sin(a) * lean * 0.85, 1.0)).normalized()
            bx_, by_ = xx + math.cos(a) * 0.62 * ring, yy + math.sin(a) * 0.5 * ring
            base = Vector((bx_, by_, floor(bx_, by_) + 0.16 * (1 - ring) + 0.02))
            r = L * rnd.uniform(0.1, 0.15) if L > 0.3 else L * rnd.uniform(0.13, 0.2)
            o.append(ice_crystal(f"icecr_{nm}_{k}", base, d, L, r, rnd.randrange(99999)))
            if L > 0.9:
                tips.append(base + d * L)
        lamp((xx, yy + 0.7, z0 + 1.0), ICE, 60, 0.4)
        dg_ = bpy.context.evaluated_depsgraph_get()
        for tip in sorted(tips, key=lambda v: -v.z)[:2]:
            hit, loc, nrm, _, ob, _ = bpy.context.scene.ray_cast(dg_, tip + Vector((0, 0, 0.05)), Vector((0, 0, 1)),
                                                                 distance=6.0)
            if not hit or ob.name != "terrain_cut":
                continue
            h = rnd.uniform(0.25, 0.45)
            ic = lathe("icicle", [(0.05, 0.0), (0.035, 0.4 * h), (0.0, h)], (tip.x, tip.y, loc.z + 0.05),
                       MAT["crystal"], segs=6, rot=(math.pi, 0, 0))
            DRIPS.append(((tip.x, tip.y, loc.z + 0.05 - h), (tip.x, tip.y, tip.z)))
        return o

    det("stalagmite", "cave passage", stalagmite(11.4, -13.4, 1.6, 3), stalagmite(10.8, -13.2, 0.9, 5))
    det("ice crystals", "cave passage", *crystals(8.4, -15.9, "cr0"))
    det("rubble", "cave passage", boulder(6.0, -13.7, floor(6.0, -13.7), 0.7, 101, MAT["rubble"], flat=0.6),
        boulder(5.2, -14.2, floor(5.2, -14.2), 0.45, 102, MAT["rubble"], flat=0.6))
    det("stalagmite", "cave chamber", stalagmite(0.8, -13.3, 1.9, 4), stalagmite(1.5, -13.0, 1.1, 6))
    det("ice crystals", "cave chamber", *crystals(-3.0, -15.9, "cr1"))
    det("rubble", "cave chamber", boulder(-6.8, -13.6, floor(-6.8, -13.6), 0.65, 103, MAT["rubble"], flat=0.6))
    det("collapse", "cave chamber", *skylight_debris())
    # loose stones, and puddles in the hollows of the floor
    for i in range(60):
        x, y = rnd.uniform(-10.5, 15.0), rnd.uniform(-16.9, -12.9)
        if near_route(x, y, fz_cave(x), 0.75):
            continue
        boulder(x, y, floor(x, y), rnd.uniform(0.1, 0.35), 200 + i, MAT["rubble"], flat=0.55, sink=0.25)
    pud = 0
    for i in range(200):
        if pud >= 7:
            break
        x, y = rnd.uniform(-10.0, 14.0), rnd.uniform(-15.6, -13.4)
        r = float(cave_relief(x, y))
        if r > -0.18 or near_route(x, y, fz_cave(x), 1.0):
            continue
        lathe("puddle", [(rnd.uniform(0.7, 1.2), 0.0), (0.0, 0.0)], (x, y, fz_cave(x) + r + 0.09), MAT["water"],
              segs=14, seed=i, jitter=0.25, cap=False)
        pud += 1
    for cx, _, _, _, dy in CHAMBERS:                           # one lamp per chamber, half way up
        zr, zf = roof(cx, CAVE_Y + dy + 0.3), floor(cx, CAVE_Y + dy + 0.3)
        if zr is not None:
            lamp((cx, CAVE_Y + dy + 0.1, zf + 0.5 * (zr - zf)), WARM, 70, 0.35)


def ice_crystal(name, base, d, L, r, seed):
    """One ice crystal: a hexagonal prism with faces of unequal width, a little wider toward the top,
    ending in a six-faced point whose apex sits off the axis (or, now and then, broken off flat).
    Flat facets; UV u runs 0 -> 1 from the foot to the tip and v is a random id, for the browser's shader."""
    rnd = random.Random(seed)
    ang = [2 * math.pi * i / 6 + rnd.uniform(-0.13, 0.13) for i in range(6)]
    wid = [rnd.uniform(0.85, 1.12) for _ in range(6)]
    prism = rnd.uniform(0.62, 0.78)
    broken = rnd.random() < 0.22
    rings = [(-0.06 * L, 0.88), (0.0, 0.92), (prism * L, 1.0)]
    if broken:
        rings.append((rnd.uniform(0.86, 0.94) * L, rnd.uniform(0.3, 0.45)))
    bm = bmesh.new()
    V = [[bm.verts.new((r * f * w * math.cos(a), r * f * w * math.sin(a), z)) for a, w in zip(ang, wid)]
         for z, f in rings]
    for k in range(len(V) - 1):
        for i in range(6):
            bm.faces.new((V[k][i], V[k][(i + 1) % 6], V[k + 1][(i + 1) % 6], V[k + 1][i]))
    bm.faces.new(V[0][::-1])
    if broken:
        bm.faces.new(V[-1])
    else:
        apex = bm.verts.new((rnd.uniform(-0.15, 0.15) * r, rnd.uniform(-0.15, 0.15) * r, L))
        for i in range(6):
            bm.faces.new((V[-1][i], V[-1][(i + 1) % 6], apex))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    uv = me.uv_layers.new(name="UVMap")
    vid = rnd.random()
    for li, lp in enumerate(me.loops):
        uv.data[li].uv = (max(0.0, me.vertices[lp.vertex_index].co.z / L), vid)
    me.materials.append(MAT["crystal"])
    ob = bpy.data.objects.new(name, me)
    CW.objects.link(ob)
    ob.location = base
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(d) @ Quaternion((0, 0, 1), rnd.uniform(0, 6.28))
    return ob


def skylight_debris():
    """What came down when the roof gave way: a cone of broken rock under the hole with the snow that has
    fallen in since heaped on top, a spruce trunk that went down with it, and moonlight coming in. Up
    top: rocks round the broken rim and a spruce on the edge, leaning in."""
    from mathutils.bvhtree import BVHTree
    sx, sy = SKYLIGHT
    rnd = random.Random(71)
    bvh = BVHTree.FromObject(bpy.data.objects["terrain_cut"], bpy.context.evaluated_depsgraph_get())
    mid = SKY_ROOM[3] + SKY_ROOM[2] * 1.1                            # well inside the chamber

    def floor(x, y):                                                # the chamber floor, from the cut itself
        hit = bvh.ray_cast(Vector((x, y, mid)), Vector((0, 0, -1)), 4.0)
        return hit[0].z - 0.05 if hit[0] is not None else SKY_ROOM[3]
    zf = floor(sx, sy)
    obs = []
    H, RP = 1.5, 1.8                                                # the rock cone: height, foot radius

    def cone(x, y):
        return H * max(0.0, 1.0 - math.hypot(x - sx, (y - sy) / 0.85) / RP)
    mats = (MAT["rubble"], MAT["boulder_dark"], MAT["rubble"], MAT["boulder"])
    for i in range(105):
        a, u = rnd.uniform(0, 2 * math.pi), math.sqrt(rnd.random())
        x, y = sx + RP * u * math.cos(a), sy + 0.85 * RP * u * math.sin(a)
        r = rnd.uniform(0.1, 0.22) + 0.3 * u * rnd.random()             # the big blocks rolled to the foot
        if near_route(x, y, floor(x, y), r + 0.45):
            continue
        obs.append(boulder(x, y, floor(x, y) + cone(x, y) * 0.85 - 0.1, r, 500 + i, rnd.choice(mats),
                           flat=rnd.uniform(0.5, 0.8), sink=0.35))
    # the snow that keeps falling in: a cone of its own over the rocks, the bigger blocks poking out of it
    obs.append(lathe("snow_cone", [(1.7, -0.2), (1.42, 0.12), (1.02, 0.46), (0.63, 0.78), (0.29, 1.02), (0.0, 1.15)],
                     (sx + 0.1, sy + 0.1, zf - 0.02), MAT["snow"], segs=16, seed=7, jitter=0.16))
    # a spruce trunk that came down with the roof, lying across the heap
    log = kit.cyl("fallen_trunk", 0.11, 2.6, (0, 0, 0), MAT["bark"], CW, segs=7, r2=0.06)
    log.rotation_euler = (0.0, math.radians(72), 0.55)
    log.location = (sx - 1.1, sy - 0.35, zf + 0.35)
    obs.append(log)
    for k in range(3):                                               # snapped branches
        b = kit.cyl("branch", 0.03, rnd.uniform(0.4, 0.7), (0, 0, 0), MAT["bark"], CW, segs=5, r2=0.01)
        b.rotation_euler = (rnd.uniform(-1.2, 1.2), rnd.uniform(0.6, 1.4), rnd.uniform(0, 6.28))
        t = 0.3 + 0.25 * k
        b.location = (sx - 1.1 + 2.6 * t * math.cos(0.55) * math.sin(math.radians(72)),
                      sy - 0.35 + 2.6 * t * math.sin(0.55) * math.sin(math.radians(72)), zf + 0.35 + 2.6 * t * 0.31)
        obs.append(b)
    hit = bvh.ray_cast(Vector((sx + 1.4, sy, mid)), Vector((0, 0, 1)), 4.0)
    zr = min(hit[0].z if hit[0] is not None else -4.8, -4.6)
    hit = bvh.ray_cast(Vector((sx, -10.4, -7.6)), Vector((0, 0, -1)), 3.0)           # a little light down the passage
    lamp((sx, -10.4, (hit[0].z if hit[0] is not None else -8.7) + 1.4), T.hexlin("#9fb2e6"), 30, 0.5)
    lamp((sx, sy, zr - 0.2), T.hexlin("#aebfff"), 160, 1.0)                  # the moonlight coming in
    zt = float(terrain_h(sx, sy))
    SKY.update(top=(sx, sy, zt), roof=(sx, sy, zr), bottom=(sx, sy, zf + H * 0.9), r=1.0)
    # up top: rocks round the broken rim, and a spruce on the edge that has started to lean in
    claim(sx, sy, 3.2)
    for i in range(11):
        a = 2 * math.pi * i / 11 + rnd.uniform(-0.2, 0.2)
        d = rnd.uniform(1.55, 1.95)
        x, y = sx + d * math.cos(a), sy + 0.85 * d * math.sin(a)
        if route_dist(x, y) < 1.0 or max(abs(x), abs(y)) > B - 0.5:
            continue
        boulder(x, y, ground_z(x, y, 0.3), rnd.uniform(0.3, 0.55), 600 + i, MAT["boulder"], flat=0.7, sink=0.35)
    a = math.radians(75)                                            # on the back rim, clear of the front views
    px, py = sx + 2.15 * math.cos(a), sy + 0.85 * 2.15 * math.sin(a)
    z0 = ground_z(px, py, 0.35)
    tree = pine(px, py, 4.2, 4242, z=z0, snowy=True)
    bpy.context.view_layer.update()
    axis = Vector((-(sy - py), sx - px, 0)).normalized()             # leans toward the hole
    M = Matrix.Translation((px, py, z0)) @ Matrix.Rotation(math.radians(17), 4, axis) @ Matrix.Translation((-px, -py, -z0))
    for o in tree:
        o.matrix_world = M @ o.matrix_world
    return obs


METRO_CAR, METRO_GAP = 4.2, 0.3     # car length, gangway between the two cars


def metro_train(z, m):
    """Two-car metro unit, cab at each end (the front one toward the buffer stop): stainless body with a
    rounded roof, a sloped windscreen, plug doors with windows, lit interior seen through the windows,
    colour bands, roof units, bogies and underframe boxes, headlights, tail lights and destination sign."""
    X, Hw = TRACK_X, 1.17
    zb, zt = z - 0.22, z + 2.62                                    # bottom of the skirt, roof crown
    prof = [(1.1, zb), (1.15, z + 0.2), (Hw, z + 1.05), (1.15, z + 1.95), (1.08, z + 2.25), (0.9, z + 2.45),
            (0.5, z + 2.58), (0.0, zt)]
    prof = prof + [(-u, v) for u, v in reversed(prof[:-1])]
    k_ = 0.55 / (zt - z - 0.9)

    def setback(v):                                                # the nose: vertical below, sloped above
        return 0.05 + k_ * max(0.0, v - z - 0.9)
    obs = []
    y_front = TRAIN[1] - METRO_CAR - METRO_GAP / 2
    for c in range(2):
        y0 = y_front + c * (METRO_CAR + METRO_GAP)
        y1 = y0 + METRO_CAR
        cab, far = (y0, y1) if c == 0 else (y1, y0)
        sgn = -1 if c == 0 else 1                                   # direction the cab faces (along y)
        pts = [(X + u, far, v) for u, v in prof] + [(X + u, cab - sgn * 0.75, v) for u, v in prof] + \
              [(X + u, cab - sgn * setback(v), v) for u, v in prof]
        obs.append(ind.finish(hull("metro_body", pts, CW, MAT["metro_steel"]), 30.0))
        lo, hi = min(cab - sgn * 0.85, far + sgn * 0.1), max(cab - sgn * 0.85, far + sgn * 0.1)
        ym = (lo + hi) / 2
        doors = (ym - 1.0, ym + 1.0)
        spans = [(lo, doors[0] - 0.5), (doors[0] + 0.5, doors[1] - 0.5), (doors[1] + 0.5, hi)]
        for side in (-1, 1):
            xs = X + side * (Hw + 0.012)
            o_ = side * 0.006
            obs.append(box("metro_band", (0.02, hi - lo, 0.22), (xs, ym, z + 0.72), MAT["metro_red"], CW))
            for k in range(5):                                     # fluted stainless below the band
                obs.append(box("metro_flute", (0.014, hi - lo + 0.5, 0.025), (xs, (lo + hi) / 2, z + 0.1 + k * 0.1),
                               MAT["metro_roof"], CW))
            obs.append(box("metro_band2", (0.02, hi - lo, 0.05), (xs, ym, z + 2.0), MAT["metro_red"], CW))
            for y_ in doors:
                obs.append(box("metro_door_frame", (0.02, 1.0, 1.95), (xs, y_, z + 0.98), MAT["lhd_dark"], CW))
                for leaf in (-1, 1):
                    yl = y_ + leaf * 0.235
                    obs.append(box("metro_door", (0.03, 0.43, 1.85), (xs + o_, yl, z + 0.96), MAT["metro_door"], CW))
                    obs.append(box("metro_door_win", (0.035, 0.26, 0.75), (xs + 1.3 * o_, yl, z + 1.45),
                                   MAT["metro_window"], CW))
                obs.append(box("metro_door_led", (0.03, 0.12, 0.05), (xs + o_, y_, z + 2.0), MAT["tail_light"], CW))
            for s0, s1 in spans:                                   # windows, split by mullions
                w = s1 - s0 - 0.2
                if w < 0.3:
                    continue
                yc_ = (s0 + s1) / 2
                obs.append(box("metro_win_frame", (0.02, w + 0.08, 0.86), (xs, yc_, z + 1.45), MAT["lhd_dark"], CW))
                obs.append(box("metro_window", (0.03, w, 0.76), (xs + o_, yc_, z + 1.45), MAT["metro_window"], CW))
                # inside, against the light: seat backs, heads of a few passengers, the grab rail
                nseat = max(1, int(w / 0.5))
                for k in range(nseat):
                    yk = s0 + 0.1 + (k + 0.5) * w / nseat
                    obs.append(box("metro_seat", (0.03, w / nseat - 0.08, 0.2), (xs + 1.3 * o_, yk, z + 1.17),
                                   MAT["metro_seat"], CW))
                    if (k * 7 + c * 3 + int(yc_ * 10)) % 3 == 0:
                        obs.append(ico("metro_head", 0.1, (xs + 1.3 * o_, yk + 0.05, z + 1.38), MAT["metro_seat"], CW,
                                       subdiv=1, squash=(0.25, 1.0, 1.15)))
                obs.append(box("metro_grab", (0.03, w, 0.025), (xs + 1.3 * o_, yc_, z + 1.74), MAT["lhd_dark"], CW))
                n = int(w / 0.6)
                for k in range(1, n + 1):
                    obs.append(box("metro_mullion", (0.035, 0.04, 0.76), (xs + 1.3 * o_, s0 + 0.1 + k * w / (n + 1),
                                                                          z + 1.45), MAT["lhd_dark"], CW))
            # driver's side window just behind the nose
            obs.append(box("metro_cab_win", (0.03, 0.42, 0.62), (xs + o_, cab - sgn * 0.55, z + 1.55),
                           MAT["lhd_glass"], CW))
        # roof: air-conditioning pods
        for dy_ in (-0.9, 0.9):
            obs.append(ind.finish(box("metro_ac", (1.3, 1.2, 0.22), (X, ym + dy_, zt + 0.06), MAT["metro_roof"], CW,
                                      bevel=0.06)))
            obs.append(box("metro_ac_grille", (0.9, 0.8, 0.02), (X, ym + dy_, zt + 0.18), MAT["lhd_dark"], CW))
        # underframe: bogies (side frames outside the wheels), equipment boxes between them
        for yb_ in (y0 + 0.8, y1 - 0.8):
            for sx_ in (-1, 1):
                obs.append(box("metro_sideframe", (0.08, 1.5, 0.2), (X + sx_ * 0.84, yb_, z - 0.33), MAT["lhd_dark"], CW))
                for dy_ in (-0.45, 0.45):
                    obs.append(ind.scyl("metro_wheel", 0.22, 0.08, (X + sx_ * 0.7 - 0.04, yb_ + dy_, z - 0.34),
                                        MAT["lhd_steel"], CW, segs=16, axis=(1, 0, 0)))
                    obs.append(box("metro_axlebox", (0.12, 0.2, 0.16), (X + sx_ * 0.9, yb_ + dy_, z - 0.34),
                                   MAT["steel_dark"], CW))
            obs.append(box("metro_bolster", (1.7, 0.3, 0.14), (X, yb_, z - 0.26), MAT["lhd_dark"], CW))
        for dy_ in (-0.5, 0.5):
            obs.append(box("metro_underbox", (1.5, 0.8, 0.24), (X, (y0 + y1) / 2 + dy_, z - 0.32), MAT["lhd_dark"], CW))
        # cab end: windscreen on the sloped nose, destination sign, head and tail lights, coupler
        va, vb = z + 1.05, zt - 0.22
        A = Vector((0, cab - sgn * setback(va), va))
        Bv = Vector((0, cab - sgn * setback(vb), vb))
        nrm = Vector((0, sgn, k_)).normalized()

        def quad(name, u0, u1, t0, t1, mat, off):
            bm = bmesh.new()
            vs = [bm.verts.new(Vector((X + u, 0, 0)) + A.lerp(Bv, t) + nrm * off)
                  for u, t in ((u0, t0), (u1, t0), (u1, t1), (u0, t1))]
            bm.faces.new(vs)
            return kit._obj(name, bm, mat, CW)
        obs.append(quad("metro_screen", -0.92, 0.92, 0.04, 0.8, MAT["lhd_glass"], 0.012))
        obs.append(quad("metro_dest", -0.6, 0.6, 0.84, 0.97, MAT["metro_dest"], 0.012))
        obs.append(quad("metro_wiper", -0.42, -0.39, 0.05, 0.5, MAT["lhd_dark"], 0.02))
        heads = [X + sx_ for sx_ in (-0.6, 0.6)]
        for xh in heads:
            obs.append(ind.scyl("metro_headlight", 0.09, 0.02, (xh, cab - sgn * 0.06, z + 0.55), MAT["lamp_lens"], CW,
                                segs=14, axis=(0, sgn, 0)))
            obs.append(box("metro_tail", (0.12, 0.02, 0.08), (xh + (0.2 if xh > X else -0.2), cab - sgn * 0.04,
                                                               z + 0.55), MAT["tail_light"], CW))
        if c == 0:
            METRO_LAMPS[:] = [(xh, cab - 0.05, z + 0.55) for xh in heads]
        obs.append(box("metro_anticlimber", (1.6, 0.1, 0.16), (X, cab, z + 0.05), MAT["lhd_dark"], CW))
        obs.append(box("metro_coupler", (0.22, 0.16, 0.16), (X, cab + sgn * 0.12, z - 0.12), MAT["steel_dark"], CW))
        obs.append(box("metro_number", (0.4, 0.02, 0.12), (X, cab - sgn * 0.04, z + 0.82), m["white"], CW))
    # gangway bellows between the cars
    for k in range(5):
        obs.append(box("metro_bellows", (1.5 - 0.06 * (k % 2), 0.05, 2.0 - 0.06 * (k % 2)),
                       (X, TRAIN[1] - METRO_GAP / 2 + 0.04 + k * (METRO_GAP - 0.08) / 4, z + 1.05), MAT["lhd_dark"], CW))
    return obs


def build_metro(m):
    """Left face: subway station (platform by the face, train behind it), stairs up to the city."""
    z = METRO_Z
    box("platform", (B - 13.8, 10.0, 0.9), ((-B - 13.8) / 2, -7.4, z - 0.45), MAT["slab"], CW)
    box("concourse", (B - 10.8, B - 12.4, 0.9), ((-B - 10.8) / 2, (-B - 12.4) / 2, z - 0.45), MAT["slab"], CW)
    box("edge", (0.3, 10.0, 0.012), (-13.95, -7.4, z + 0.006), m["yellow"], CW)
    # track: from the buffer stop at the concourse, through the station and up the running tunnel
    y0, y1 = -12.4, B - 0.02
    box("trackbed", (3.0, y1 - y0, 0.1), (TRACK_X, (y0 + y1) / 2, z - 0.85), MAT["ballast"], CW)
    for k in range(int((y1 - y0 - 0.3) / 0.6) + 1):                # sleepers + rails
        box("sleeper", (2.2, 0.22, 0.1), (TRACK_X, y0 + 0.3 + k * 0.6, z - 0.75), MAT["timber_dark"], CW)
    for xr in (TRACK_X - 0.7, TRACK_X + 0.7):
        box("rail", (0.08, y1 - y0, 0.14), (xr, (y0 + y1) / 2, z - 0.63), MAT["lhd_steel"], CW)
    buf = [box("buffer_stop", (2.0, 0.35, 0.7), (TRACK_X, y0 + 0.2, z - 0.25), MAT["red_paint"], CW)]
    for sx in (-0.6, 0.6):
        buf.append(cyl("buffer", 0.14, 0.25, (TRACK_X + sx, y0 + 0.38, z - 0.2), MAT["lhd_steel"], CW, segs=10,
                       rot=(-math.pi / 2, 0, 0)))
    box("buffer_stripe", (2.02, 0.37, 0.12), (TRACK_X, y0 + 0.2, z - 0.05), m["white"], CW)
    det("buffer stop", "metro platform", *buf)
    for yy in np.arange(0.0, B, 3.0):                              # running tunnel: lights on the wall
        box("tunnel_light", (0.06, 0.5, 0.12), (TRACK_X - 1.46, yy, z + 1.6), m["cool_light"], CW)
    lamp((TRACK_X, B - 1.0, z + 2.4), COOL, 25, 0.3)
    # the train (animated in the browser: it runs in from the tunnel, stops here, and leaves again)
    train = metro_train(z, m)
    det("train", "subway train", *train)
    for yy in (-10.0, -4.8):                                       # platform-edge lights on the train side
        lamp((-14.4, yy, z + 2.9), COOL, 40, 0.3, spot=False)
    mover("train", (TRACK_X, TRAIN[1], z - 0.75))
    mover("train_cars", (TRACK_X, TRAIN[1], z - 0.75), "train", train)
    white = kit.mat("column_white", (0.86, 0.87, 0.88), 0.4)
    cols = [box("column", (0.4, 0.4, 5.0), (-14.1, yy, z + 2.5), white, CW) for yy in (-11.0, -7.4, -3.8)]
    for xx in (-15.6, -12.3):
        box("ceiling_light", (0.25, 14.0, 0.08), (xx, -9.4, z + 4.9), m["cool_light"], CW)
    for yy in (-10.0, -5.4):
        box("sign_panel", (0.06, 2.2, 0.6), (-10.85, yy, z + 3.0), m["sign"], CW)
        box("sign_m", (0.07, 0.35, 0.35), (-10.86, yy - 0.75, z + 3.0), m["white"], CW)
    for yy in (-15.5, -11.5, -7.5, -3.5):
        for xx in (-15.6, -12.3):
            lamp((xx, yy, z + 4.6), COOL, 60, 0.4)
    det("bench", "metro platform", *bench(-16.3, -8.2, z, 0.0))
    det("trash can", "metro platform", K("furniture-kit", "trashcan", -16.4, -6.2, z))
    det("map board", "metro platform", K("city-kit-roads", "road-sign-empty", -16.2, -11.2, z, rot=-math.pi / 2,
                                         s=0.6))
    # lower flight: stairs by the face, escalator on the inside
    flight("y", STAIRS_LO, fz_low, (-B, -15.1), m)
    escalator("y", STAIRS_LO, fz_low, (-15.0, -14.05), m)
    for yy in (-1.0, 2.0, 5.0):
        lamp((-15.6, yy, fz_low(yy) + 3.2), COOL, 45, 0.2)


def flight(axis, span, fz, across, m, step=0.3):
    """Straight flight of concrete steps climbing along `axis` ('x' or 'y') over `span`, `across` wide."""
    a0, a1 = span
    n = max(2, int(round(abs(fz(a1) - fz(a0)) / 0.17)))
    da = (a1 - a0) / n
    c0, c1 = across
    for i in range(n):
        a = a0 + da * i
        zt, zb = fz(a + da), fz(a) - 0.35
        size, centre = (abs(da) + 0.02, c1 - c0, zt - zb), (a + da / 2, (c0 + c1) / 2, (zt + zb) / 2)
        if axis == "y":
            size, centre = (size[1], size[0], size[2]), (centre[1], centre[0], centre[2])
        box("step", size, centre, MAT["slab"], CW)
        box("nosing", (size[0], 0.04, 0.02) if axis == "y" else (0.04, size[1], 0.02),
            (centre[0], a + da, zt + 0.005) if axis == "y" else (a + da, centre[1], zt + 0.005), m["yellow"], CW)
    run = math.hypot(a1 - a0, fz(a1) - fz(a0))
    ang = math.atan2(fz(a1) - fz(a0), a1 - a0)
    for c in (c0 + 0.08, c1 - 0.08):
        mid = ((a0 + a1) / 2, c, (fz(a0) + fz(a1)) / 2 + 0.9)
        if axis == "y":
            r = box("handrail", (0.05, run, 0.05), (mid[1], mid[0], mid[2]), m["metal"], CW)
            r.rotation_euler.x = ang
        else:
            r = box("handrail", (run, 0.05, 0.05), mid, m["metal"], CW)
            r.rotation_euler.y = -ang


def escalator(axis, span, fz, across, m):
    """Escalator: grooved steel run between two balustrades with a black handrail."""
    a0, a1 = span
    run = math.hypot(a1 - a0, fz(a1) - fz(a0))
    ang = math.atan2(fz(a1) - fz(a0), a1 - a0)
    c0, c1 = across
    mid = (a0 + a1) / 2, (fz(a0) + fz(a1)) / 2

    def bar(size, c, dz, mat):
        if axis == "y":
            o = box("escalator", (size[1], size[0], size[2]), (c, mid[0], mid[1] + dz), mat, CW)
            o.rotation_euler.x = ang
        else:
            o = box("escalator", size, (mid[0], c, mid[1] + dz), mat, CW)
            o.rotation_euler.y = -ang
        return o
    bar((run, c1 - c0 - 0.2, 0.25), (c0 + c1) / 2, 0.0, MAT["lhd_steel"])
    for c in (c0 + 0.06, c1 - 0.06):
        bar((run, 0.1, 0.9), c, 0.45, MAT["escalator_glass"])
        bar((run, 0.12, 0.08), c, 0.95, m["dark"])


def metro_entrance(m):
    """Sidewalk entrance to the upper flight: railings round the stairwell, glass canopy, 'M' totem."""
    x_open = STAIRS_UP[0] + (STAIRS_UP[1] - STAIRS_UP[0]) * (1 - 4.2 / -MALL_Z) - 0.2   # where the well opens
    rail = MAT["galv"]
    box("well_rail", (STAIRS_UP[1] - x_open, 0.05, 0.05), ((x_open + STAIRS_UP[1]) / 2, 14.3, 1.05), rail, CW)
    box("well_glass", (STAIRS_UP[1] - x_open, 0.03, 0.8), ((x_open + STAIRS_UP[1]) / 2, 14.3, 0.6),
        MAT["escalator_glass"], CW)
    for k in range(int(STAIRS_UP[1] - x_open) + 1):
        box("well_post", (0.06, 0.06, 1.05), (x_open + k * 1.0, 14.3, 0.52), rail, CW)
    box("well_rail_end", (0.05, B - 14.3, 1.05), (x_open, (14.3 + B) / 2, 0.52), rail, CW)
    canopy = []
    cx0, cx1 = STAIRS_UP[1] - 3.2, STAIRS_UP[1] + 0.3
    for x in (cx0, cx1):                                           # cantilevered from the sidewalk side
        canopy.append(box("canopy_post", (0.12, 0.12, 2.75), (x, 14.15, 1.37), rail, CW))
        box("canopy_arm", (0.1, 2.75, 0.12), (x, 15.5, 2.68), m["dark"], CW)
    canopy.append(box("canopy_roof", (cx1 - cx0 + 0.4, 2.8, 0.06), ((cx0 + cx1) / 2, 15.55, 2.77),
                      MAT["escalator_glass"], CW))
    box("canopy_frame", (cx1 - cx0 + 0.4, 0.1, 0.12), ((cx0 + cx1) / 2, 14.15, 2.72), m["dark"], CW)
    totem = [box("totem_pole", (0.14, 0.14, 2.8), (-0.3, 16.3, 1.4), m["dark"], CW),
             box("totem_sign", (0.7, 0.7, 0.7), (-0.3, 16.3, 3.1), m["sign"], CW),
             box("totem_m", (0.72, 0.72, 0.32), (-0.3, 16.3, 3.1), m["white"], CW)]
    det("metro entrance", "sidewalk", *canopy)
    det("metro sign", "sidewalk", *totem)
    lamp(((cx0 + cx1) / 2, 15.6, 2.4), COOL, 40, 0.3)


def build_mall(m):
    """Underground shopping concourse at -6 m between the two flights (left and back faces)."""
    x0, x1, y0, y1 = MALL
    z = MALL_Z
    box("mall_floor", (x1 - x0, y1 - y0, 0.9), ((x0 + x1) / 2, (y0 + y1) / 2, z - 0.45), MAT["mall_floor"], CW)
    for yy in (6.6, 10.3):                                         # columns, in line with the shop piers
        box("mall_column", (0.45, 0.45, 4.0), (-12.9, yy, z + 2.0), MAT["column_white"], CW)
    for xx in (-15.8, -12.6):                                      # ceiling light strips
        box("mall_light", (0.3, y1 - y0 - 0.6, 0.06), (xx, (y0 + y1) / 2, z + 3.95), m["cool_light"], CW)
        for yy in (7.5, 10.5, 13.5, 16.2):
            lamp((xx, yy, z + 3.6), T.hexlin("#fff3e2"), 55, 0.4)
    # two shops in recesses behind the inner wall (x = x1), open toward the cut face
    cafe_front, cafe = build_cafe(*SHOPS[0][:2], z, x1, m)
    market_front, stand = build_market(*SHOPS[1][:2], z, x1, m)
    det("shop", "shopping concourse", *cafe_front)
    det("shop", "shopping concourse", *market_front)
    det("cafe table", "shopping concourse", *cafe)
    kiosk = [box("kiosk", (1.2, 1.6, 1.1), (-16.25, 16.05, z + 0.55), MAT["kiosk_wood"], CW),
             box("kiosk_top", (1.4, 1.8, 0.06), (-16.25, 16.05, z + 1.13), m["dark"], CW)]
    box("kiosk_sign", (0.06, 1.2, 0.3), (-16.87, 16.05, z + 1.5), W.emission_mat("kiosk_sign", (1.0, 0.35, 0.2), 3.0),
        CW)
    det("kiosk", "shopping concourse", *kiosk)
    vend = []
    for i, yy in enumerate((13.3, 14.2)):
        vend.append(box("vending", (0.8, 0.85, 1.9), (-16.5, yy, z + 0.95), MAT["red_paint"] if i else
                        MAT["container_blue"], CW))
        box("vending_front", (0.04, 0.6, 1.3), (-16.08, yy, z + 1.15), m["window"], CW)
    det("vending machine", "shopping concourse", *vend)
    det("bench", "shopping concourse", *bench(-16.35, 10.1, z, 0.0))
    det("plant", "shopping concourse", K("furniture-kit", "pottedPlant", -16.6, 8.6, z, s=1.3),
        K("furniture-kit", "pottedPlant", -16.6, 12.0, z, s=1.3))
    for k in range(3):                                             # ticket gates at the top of the lower flight
        gx = -16.7 + k * 1.15 if k < 2 else -14.3
        box("gate", (0.22, 1.1, 1.0), (gx, 7.2, z + 0.5), MAT["lhd_steel"], CW)
        box("gate_flap", (0.5, 0.04, 0.6), (gx + 0.34, 7.2, z + 0.7), MAT["escalator_glass"], CW)
    # upper flight along the back face, up to the sidewalk
    flight("x", STAIRS_UP, fz_up, (14.4, B), m)
    for xx in (-10.0, -6.5):
        lamp((xx, 15.6, fz_up(xx) + 3.0), COOL, 45, 0.2)


def fence_rect(x0, x1, y0, y1, h=1.6):
    """Security fence: round posts every metre, top and mid rails (tubes)."""
    ind.railing("fence", [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)], MAT["fence"], CW, h=h,
                post=1.0, r=0.03, closed=True)


def check_bounds(skip):
    """Props must stay inside the cube: report detected ones, drop scattered ones."""
    dets = {id(o) for _, obs, _ in DETS for o in obs}
    gone = []
    for o in list(CW.objects):
        if o.type != "MESH" or o.name in skip:
            continue
        co = np.empty(len(o.data.vertices) * 3)                     # real vertices, not the rotated bbox
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3]
        over = float(np.abs(co[:, :2]).max()) - B
        if over > 0.02:
            if id(o) in dets:
                say(f"OUTSIDE (detected, fix by hand): {o.name} by {over:.2f} m at {tuple(round(v, 1) for v in o.location)}")
            else:
                gone.append(f"{o.name}({over:.2f})")
                bpy.data.objects.remove(o)
    if gone:
        say("removed outside the cube:", ", ".join(gone))


def materials():
    m = W.M()
    m["bark"] = kit.mat("pine_bark", T.hexlin("#4a3528"), 0.9)
    m["needles"] = kit.mat("needles", T.hexlin("#2a3f30"), 0.9)
    m["fire"] = W.emission_mat("embers", (1.0, 0.33, 0.05), 3.2)
    m["ice"] = W.emission_mat("ice_glow", T.hexlin("#bfe6ff"), 2.2)
    m["crystal"] = look.crystal_mat()
    m["snow_block"] = look.rock_mat("snow_block", "#e6edf4", "rough_concrete", scale=2.4, contrast=0.35, sat=0.3)
    m["fur"] = kit.mat("fur", T.hexlin("#6d5440"), 1.0)
    m["canvas"] = kit.mat("canvas", T.hexlin("#6b6a4c"), 0.9)
    m["metro_steel"] = kit.mat("metro_steel", T.hexlin("#d9dde1"), 0.4)
    m["metro_seat"] = kit.mat("metro_seat", T.hexlin("#2a3442"), 0.8)
    m["metro_roof"] = kit.mat("metro_roof", T.hexlin("#7d8389"), 0.5)
    m["metro_red"] = kit.mat("metro_red", T.hexlin("#b8322a"), 0.45)
    m["metro_door"] = kit.mat("metro_door", T.hexlin("#9ea4aa"), 0.4)
    m["metro_window"] = W.emission_mat("metro_window", T.hexlin("#dce8f7"), 1.1)
    m["metro_dest"] = W.emission_mat("metro_dest", T.hexlin("#ffb347"), 5.0)
    m["flowstone"] = look.rock_mat("flowstone", "#a08e78", "rock_face", scale=2.2, contrast=1.25, sat=0.55)
    m["box_blue"] = look.container_mat("box_blue", "#45627a")
    m["box_red"] = look.container_mat("box_red", "#8a4636")
    m["shingle"] = look.rock_mat("shingle", "#3e4a44", "corrugated_iron_02", scale=0.8, contrast=1.2, sat=0.5)
    m["green_light"] = W.emission_mat("green_light", (0.2, 1.0, 0.35), 12.0)
    m["pad_glow"] = W.emission_mat("pad_glow", (0.35, 0.85, 1.0), 6.0)
    m["cabin"] = kit.mat("cabin", T.hexlin("#5e7a66"), 0.8)
    m["refuge"] = kit.mat("refuge", T.hexlin("#d9dbd6"), 0.6)
    m["tank_white"] = kit.mat("tank_white", T.hexlin("#cfcdc6"), 0.5)
    m["steel_dark"] = kit.mat("steel_dark", T.hexlin("#3b3f44"), 0.5, 0.5)
    m["red_paint"] = kit.mat("red_paint", T.hexlin("#9a3326"), 0.6)
    m["fence"] = kit.mat("fence", T.hexlin("#7d848a"), 0.5, 0.6)
    m["cladding"] = look.rock_mat("cladding", "#a3adb4", "corrugated_iron_02", scale=1.6, contrast=1.3, sat=0.3)
    m["container_blue"] = look.rock_mat("container_blue", "#4b6274", "corrugated_iron_02", scale=1.2,
                                        contrast=1.3, sat=1.0)
    m["container_red"] = look.rock_mat("container_red", "#84493a", "corrugated_iron_02", scale=1.2,
                                       contrast=1.3, sat=1.0)
    m["lhd_yellow"] = kit.mat("lhd_yellow", T.hexlin("#b9831c"), 0.55)
    m["lhd_bucket"] = look.rock_mat("lhd_bucket", "#6d6558", "rough_concrete", scale=1.2, contrast=1.4, sat=0.5)
    m["lhd_steel"] = kit.mat("lhd_steel", T.hexlin("#5a5d61"), 0.45, 0.6)
    m["lhd_dark"] = kit.mat("lhd_dark", T.hexlin("#26282b"), 0.6)
    m["lhd_glass"] = kit.mat("lhd_glass", T.hexlin("#1f272e"), 0.15)
    m["chrome"] = kit.mat("chrome", T.hexlin("#8a8e93"), 0.3, 0.8)
    m["lamp_lens"] = W.emission_mat("lamp_lens", (1.0, 0.92, 0.8), 3.0)
    m["tyre"] = kit.mat("tyre", T.hexlin("#1d1d1e"), 0.9)
    m["tail_light"] = W.emission_mat("tail_light", (1.0, 0.12, 0.06), 6.0)
    m["beacon"] = W.emission_mat("beacon", (1.0, 0.55, 0.1), 10.0)
    m["escalator_glass"] = kit.mat("escalator_glass", T.hexlin("#9fb4bf"), 0.1, 0.2)
    m["shop_window"] = W.emission_mat("shop_window", T.hexlin("#f3d9b4"), 0.9)
    m["mall_floor"] = look.rock_mat("mall_floor", "#c9c4ba", "long_white_tiles", scale=2.5, contrast=0.9, sat=0.3)
    m["kiosk_wood"] = look.rock_mat("kiosk_wood", "#8a6a4e", "wood_floor", scale=2.0, contrast=1.0, sat=0.8)
    m["column_white"] = kit.mat("column_white", (0.86, 0.87, 0.88), 0.4)
    m["timber_dark"] = kit.mat("timber_dark", T.hexlin("#4a3a2c"), 0.9)
    m["galv"] = kit.mat("galvanised", T.hexlin("#9ea5ab"), 0.4, 0.6)
    m["pipe_blue"] = kit.mat("pipe_blue", T.hexlin("#3e6683"), 0.5)
    m["pole_grey"] = kit.mat("pole_grey", T.hexlin("#5f646a"), 0.45, 0.6)
    m["lum_head"] = kit.mat("lum_head", T.hexlin("#2c2f34"), 0.5, 0.3)
    m["led"] = W.emission_mat("led", T.hexlin("#ffe2b8"), 14.0)
    m["flame_core"] = W.emission_mat("flame_core", T.hexlin("#ffc65a"), 4.5)
    m["warm_window"] = W.emission_mat("warm_window", T.hexlin("#ffc07a"), 3.0)
    m["beacon_red"] = W.emission_mat("beacon_red", (1.0, 0.07, 0.04), 18.0)
    m["grating"] = kit.mat("grating", T.hexlin("#4a4e53"), 0.6, 0.5)
    m["porcelain"] = kit.mat("porcelain", T.hexlin("#7a3424"), 0.3)
    m["ore_car"] = look.rock_mat("ore_car", "#6b3d2c", "metal_plate", scale=1.4, contrast=1.3, sat=0.8)
    m["pipe_green"] = kit.mat("pipe_green", T.hexlin("#4f7a52"), 0.5)
    m["crude"] = kit.mat("crude", T.hexlin("#2b1f14"), 0.12)
    m["boulder"] = look.rock_mat("boulder", "#7f7d79", "rock_face", sat=0.2)
    m["boulder_dark"] = look.rock_mat("boulder_dark", "#4f5560", "dark_rock", sat=0.4)
    m["rubble"] = look.rock_mat("rubble", "#5f5049", "dark_rock", sat=0.8)
    m["ore"] = look.rock_mat("ore", "#6a5446", "dark_rock", sat=0.8)
    m["mine_floor"] = look.rock_mat("mine_floor", "#7a6247", "brown_mud_rocks_01", scale=2.4)
    m["cave_floor"] = look.cave_floor_mat()
    m["ballast"] = look.rock_mat("ballast", "#77736d", "gravel_ground_01", sat=0.4)
    m["slab"] = look.rock_mat("slab", "#a19e97", "concrete_floor_02", scale=3.0, contrast=1.0, sat=0.4)
    m["concrete_tex"] = look.rock_mat("concrete_tex", "#b0ada5", "concrete_wall_008", scale=3.0, sat=0.4)
    m["water"] = look.water_mat()
    m["lake"] = look.water_mat("lake", "#2a4250", "#9fb6c1", 0.55)
    m["lily"] = kit.mat("lily", T.hexlin("#4d6b3a"), 0.7)
    m["snowman"] = kit.mat("snowman", T.hexlin("#eef2f6"), 0.8)
    m["coal"] = kit.mat("coal", T.hexlin("#1c1c1e"), 0.9)
    m["carrot"] = kit.mat("carrot", T.hexlin("#e07a28"), 0.6)
    m["snowpath"] = m["snow"]
    # lake: water in section, rowboat, ducks
    m["lake_section"] = kit.mat("lake_section", T.hexlin("#2d5568"), 0.3)
    m["lily_flower"] = kit.mat("lily_flower", T.hexlin("#f3d6e4"), 0.6)
    m["rope"] = kit.mat("rope", T.hexlin("#b49a6a"), 0.9)
    m["boat_white"] = kit.mat("boat_white", T.hexlin("#e4e2da"), 0.45)
    m["boat_stripe"] = kit.mat("boat_stripe", T.hexlin("#2f5d4a"), 0.45)
    m["boat_bottom"] = kit.mat("boat_bottom", T.hexlin("#8e3a2c"), 0.6)
    m["boat_lap"] = kit.mat("boat_lap", T.hexlin("#bdb9ad"), 0.5)
    m["boat_wood"] = look.rock_mat("boat_wood", "#9a6b3f", "wood_floor", scale=2.2, contrast=0.9, sat=0.9)
    for k, c in (("grey", "#9a9a94"), ("brown", "#7a5a3c"), ("dark", "#3b3530"), ("green", "#1f5a3a"),
                 ("chest", "#6b3a26"), ("white", "#f2f2ee"), ("yellow", "#e9cf5a"), ("down", "#a68a3e"),
                 ("beak", "#e0a12a")):
        m["duck_" + k] = kit.mat("duck_" + k, T.hexlin(c), 0.7)
    # city cars
    m["car_red"] = kit.mat("car_red", T.hexlin("#a3302c"), 0.3)
    m["taxi_yellow"] = kit.mat("taxi_yellow", T.hexlin("#e3a922"), 0.3)
    m["car_glass"] = kit.mat("car_glass", T.hexlin("#26313c"), 0.08)
    m["car_trim"] = kit.mat("car_trim", T.hexlin("#17181a"), 0.6)
    m["car_chrome"] = kit.mat("car_chrome", T.hexlin("#b4b9bf"), 0.25)
    m["alloy"] = kit.mat("alloy", T.hexlin("#a9aeb4"), 0.35)
    m["car_plate"] = kit.mat("car_plate", T.hexlin("#e8e6dc"), 0.5)
    m["car_head"] = W.emission_mat("car_head", T.hexlin("#fff1d6"), 4.0)
    m["car_amber"] = W.emission_mat("car_amber", (1.0, 0.5, 0.08), 3.0)
    m["taxi_sign"] = W.emission_mat("taxi_sign", T.hexlin("#fff3c4"), 3.0)
    # shops and cafe
    m["fascia"] = kit.mat("fascia", T.hexlin("#26292e"), 0.5)
    m["shop_frame"] = kit.mat("shop_frame", T.hexlin("#3a3d42"), 0.4)
    m["cafe_wall"] = kit.mat("cafe_wall", T.hexlin("#a8775a"), 0.8)
    m["shop_wall"] = kit.mat("shop_wall", T.hexlin("#e4e6e8"), 0.7)
    m["counter_top"] = kit.mat("counter_top", T.hexlin("#2f3033"), 0.3)
    m["marble"] = kit.mat("marble", T.hexlin("#e9e6df"), 0.3)
    m["chair_frame"] = kit.mat("chair_frame", T.hexlin("#202124"), 0.4)
    m["awning_a"] = kit.mat("awning_a", T.hexlin("#2f5d46"), 0.8)
    m["awning_b"] = kit.mat("awning_b", T.hexlin("#e8e1cf"), 0.8)
    m["beans"] = kit.mat("beans", T.hexlin("#4a2c1a"), 0.7)
    m["pastry"] = kit.mat("pastry", T.hexlin("#c98b43"), 0.7)
    m["chalkboard"] = kit.mat("chalkboard", T.hexlin("#22282a"), 0.9)
    m["menu_chalk"] = W.emission_mat("menu_chalk", T.hexlin("#fff6e4"), 2.2)
    m["menu_ink"] = W.emission_mat("menu_ink", T.hexlin("#e9e2d2"), 1.2)
    m["copper"] = kit.mat("copper", T.hexlin("#a8653a"), 0.4)
    m["gondola"] = kit.mat("gondola", T.hexlin("#cfd3d6"), 0.5)
    m["shelf_tag"] = kit.mat("shelf_tag", T.hexlin("#f1c232"), 0.6)
    m["fridge_glow"] = W.emission_mat("fridge_glow", T.hexlin("#d9f0ff"), 2.0)
    m["poster"] = kit.mat("poster", T.hexlin("#c73a3a"), 0.6)
    m["crate"] = kit.mat("crate", T.hexlin("#9a7650"), 0.9)
    for k, c in (("orange", "#ef8a1d"), ("apple", "#b8231f"), ("lime", "#7cb342"), ("aubergine", "#4a2350")):
        m["fruit_" + k] = kit.mat("fruit_" + k, T.hexlin(c), 0.5)
    GOODS[:] = [kit.mat("goods_" + c[1:], T.hexlin(c), 0.5) for c in
                ("#d33f3f", "#f2b632", "#3f7fd3", "#3fae6a", "#f07b2a", "#8e44ad", "#e8e8e8", "#2c3e50", "#e86a92",
                 "#16a5a5")]
    return m


# ------------------------------------------------------------------ grouping for the bake
SCAN_STEP, SCAN_HALF, SCAN_N = 0.5, 1.5, 13     # terrain scan corridor: station spacing, half width, points across


def scan_corridor(out, meshes, samples):
    """Ground Spot's lidar sees along its walk, for the scan animation in the browser: every SCAN_STEP m of
    the route, SCAN_N points across a 2 * SCAN_HALF m corridor, each dropped from 1.2 m above the path onto
    the static world (terrain, floors, steps, props); `c` marks the points with nothing there (9, outside
    the cube), and `r` is the tallest riser (cm) on the centre line up to the next station, sampled every
    5 cm, so the browser can tell stairs from a ramp. The browser classes the points itself. Added to
    scene.json."""
    from mathutils.bvhtree import BVHTree
    verts, polys = [], []
    for ob in meshes:
        me = ob.data
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        base = len(verts)
        verts += [tuple(v) for v in co.reshape(-1, 3)]
        polys += [tuple(base + i for i in pl.vertices) for pl in me.polygons]
    bvh = BVHTree.FromPolygons(verts, polys)
    every = int(round(SCAN_STEP / 0.1))
    stations = samples[::every]
    ns = len(stations)
    Z = np.full((ns, SCAN_N), np.nan)
    P = np.zeros((ns, SCAN_N, 3))
    down = Vector((0, 0, -1))
    for k, p in enumerate(stations):
        t = stations[(k + 1) % ns] - stations[k - 1]
        t.z = 0
        lat = Vector((-t.y, t.x, 0)).normalized() if t.length > 1e-6 else Vector((1, 0, 0))
        for j, l in enumerate(np.linspace(-SCAN_HALF, SCAN_HALF, SCAN_N)):
            q = p + lat * l
            P[k, j] = (q.x, q.y, p.z)
            if abs(q.x) > B - 0.05 or abs(q.y) > B - 0.05:
                continue
            hit = bvh.ray_cast(Vector((q.x, q.y, p.z + 1.2)), down, 3.2)
            if hit[0] is not None:
                Z[k, j] = hit[0].z
                P[k, j, 2] = hit[0].z
    cls = np.where(np.isnan(Z), 9, 0)
    risers = []
    for k, p in enumerate(stations):                  # risers on the centre line, 5 cm apart
        q = stations[(k + 1) % ns]
        zs = []
        for t in np.linspace(0, 1, 11):
            a = p.lerp(q, t)
            hit = bvh.ray_cast(Vector((a.x, a.y, a.z + 1.2)), down, 3.2)
            if hit[0] is not None:
                zs.append(hit[0].z)
        risers.append(int(round(100 * max([abs(b - a) for a, b in zip(zs, zs[1:])] + [0.0]))))
    pts = []
    for k in range(ns):
        for j in range(SCAN_N):
            pts += [round(float(v), 2) for v in to3(P[k, j])]
    path = os.path.join(out, "scene.json")
    with open(path) as f:
        scene = json.load(f)
    scene["scan"] = dict(step=SCAN_STEP, n=SCAN_N, half=SCAN_HALF, p=pts,
                         c="".join(str(c) for c in cls.ravel()), r=risers)
    with open(path, "w") as f:
        json.dump(scene, f, separators=(",", ":"))
    say("scan corridor", ns, "stations", int((cls == 9).sum()), "empty,", sum(r > 8 for r in risers), "with risers")


def join_group(name, obs):
    """Join objects into one mesh at the origin (single-user copies, transforms applied)."""
    me = bpy.data.meshes.new(name)
    root = bpy.data.objects.new(name, me)
    CW.objects.link(root)
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        if o.data.users > 1:
            o.data = o.data.copy()
        o.select_set(True)
    root.select_set(True)
    bpy.context.view_layer.objects.active = root
    bpy.ops.object.join()
    return root


def set_snow(ob, sp):
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    s = T.sample(sp["snow"], co[:, 0], co[:, 1]) * (co[:, 2] > terrain_h(co[:, 0], co[:, 1]) - 0.4)
    s *= ~((co[:, 0] > 13.1) & (co[:, 1] < 14.3))          # not inside the mine decline
    old = me.attributes.get("snow")                          # snow already given (the snowy pines)
    if old is not None:
        prev = np.empty(len(me.vertices), np.float32)
        old.data.foreach_get("value", prev)
        s = np.maximum(s, prev)
        me.attributes.remove(old)
    at = me.attributes.new("snow", "FLOAT", "POINT")
    at.data.foreach_set("value", s.astype(np.float32))


def split_movers(ob):
    """Cut the baked movers mesh back into its parts: one node per part, origin at its pivot,
    parented as in MOVERS (all parts share the movers atlas)."""
    made = {}
    for i, (name, obs, pivot, parent) in enumerate(MOVERS):
        me = None
        if obs:
            me = ob.data.copy()
            me.name = name
            bm = bmesh.new()
            bm.from_mesh(me)
            lay = bm.faces.layers.int["part"]
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if f[lay] != i], context="FACES")
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
            bmesh.ops.translate(bm, verts=bm.verts, vec=-pivot)
            bm.to_mesh(me)
            bm.free()
            me.attributes.remove(me.attributes["part"])
        o = bpy.data.objects.new(name, me)
        CW.objects.link(o)
        if parent:
            o.parent = made[parent]
            o.location = pivot - next(p for n, _, p, _ in MOVERS if n == parent)
        else:
            o.location = pivot
        made[name] = o
    bpy.data.objects.remove(ob)
    return list(made.values())


# ------------------------------------------------------------------ build + export
def to3(v):
    return [round(v[0], 3), round(v[2], 3), round(-v[1], 3)]


def arg(name, default):
    return type(default)(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    out = sys.argv[sys.argv.index("--") + 1]
    poster = "--poster" in sys.argv
    samples, size = arg("--samples", 256), arg("--size", 4096)
    os.makedirs(out, exist_ok=True)
    os.makedirs(BAKED, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    global CW, MAT, ROUTE_PTS, SAMPLES
    CW = kit.col("world")
    MAT = materials()
    samples_r, tags, total = route_samples()
    ROUTE_PTS = samples_r[::5]
    SAMPLES = samples_r
    trail = [(p.x, p.y) for p, t in zip(samples_r[::4], tags[::4]) if t in ("forest", "snow") and p.z > -0.3]
    say("splat maps")
    sp = T.surface_splat(1024, trail)
    zones = T.tunnel_zones(512)
    terr = build_block(look.ground_mat(sp), look.strata_mat(), look.tunnel_mat(zones))
    say("block cut")
    for fn in (build_city, build_industry, build_gate, build_utilities, build_mine, build_mine_services, build_haulage, build_cave, build_metro, build_mall, build_forest,
               build_snow):
        fn(MAT)
        say(fn.__name__)
    bpy.context.view_layer.update()
    check_bounds(set(terr))
    say("props placed")

    def nearest_s(c, tag):
        """Route position closest to c, only along the part of the walk that belongs to its area."""
        best, bs = 1e9, 0.0
        for i, p in enumerate(samples_r):
            if tags[i] != tag:
                continue
            d = math.hypot((p - c).x, (p - c).y, 3.0 * (p - c).z)   # stay on the same level
            if d < best:
                best, bs = d, i * 0.1
        return bs
    objects = []
    for label, obs, area in DETS:
        lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
        for o in obs:
            for c in o.bound_box:
                p = o.matrix_world @ Vector(c)
                for q in (p, p + TRAVEL.get(label, Vector())):      # moving machines: their whole run
                    lo = Vector(map(min, lo, q))
                    hi = Vector(map(max, hi, q))
        lo -= Vector((0.1, 0.1, 0.04))
        hi += Vector((0.1, 0.1, 0.06))
        objects.append(dict(label=label, area=area, c=(lo + hi) / 2, size=hi - lo,
                            s=nearest_s((lo + hi) / 2, AREA_TAG[area])))
    write_scene(out, objects, samples_r, tags, total)

    # ---- bake groups
    moving = [o for _, obs, _, _ in MOVERS for o in obs]
    ice = [o for o in CW.objects if o.name.startswith("icecr_")]     # drawn by the browser's own shader
    wire = [o for o in CW.objects if o.name.startswith("wiremesh_")]  # likewise (and not in the bake)
    props = [o for o in CW.objects if o.type == "MESH" and o.name not in terr and o not in moving
             and o not in ice and o not in wire]
    for o in props + moving:
        for s in o.material_slots:
            look.restyle(s.material)
    for i, (_, obs, _, _) in enumerate(MOVERS):                     # remember which part each face is
        for o in obs:
            if o.data.users > 1:
                o.data = o.data.copy()
            at = o.data.attributes.new("part", "INT", "FACE")
            at.data.foreach_set("value", [i] * len(o.data.polygons))
    def cz(o):
        return sum((o.matrix_world @ Vector(c)).z for c in o.bound_box) / 8
    top = [o for o in props if cz(o) > -1.5]
    under = [o for o in props if o not in top]
    groups = dict(terr)
    groups["props_top"] = join_group("props_top", top)
    groups["props_under"] = join_group("props_under", under)
    groups["movers"] = join_group("movers", moving)
    ice = join_group("ice_crystals", ice)
    wire = join_group("wire_mesh", wire)
    wire.hide_render = True
    for k in ("props_top", "props_under", "terrain_cut"):
        # the camera stays above the horizon, so faces turned straight down are never seen
        bake.delete_faces(groups[k], lambda f: f.normal.z > -0.97)
    for k in ("props_top", "props_under"):
        set_snow(groups[k], sp)
    say("joined", {k: len(v.data.polygons) for k, v in groups.items()})
    scan_corridor(out, [groups[k] for k in ("terrain_top", "terrain_cut", "props_top", "props_under")], samples_r)
    bake.uv_top(groups["terrain_top"])
    bake.uv_faces(groups["terrain_face"])
    for k in ("terrain_cut", "props_top", "props_under", "movers"):
        bake.uv_smart(groups[k])
        say("uv", k)
    bake.setup_cycles(samples)
    bake.setup_lights(LIGHTS)
    if poster:
        render_poster(out)
        say("poster")
    exposure = {"terrain_top": 0.95, "terrain_face": 0.95, "terrain_cut": 1.0, "props_top": 0.95,
                "props_under": 1.0, "movers": 1.0}
    for k, ob in groups.items():
        # the machines move, so they must not leave baked shadows behind (and are baked where they stop)
        groups["movers"].hide_render = k != "movers"
        img = bake.bake_group(ob, size if k != "movers" else size // 2)
        webp = bake.save_webp(img, os.path.join(BAKED, f"{k}.webp"), exposure[k])
        bake.final_material(ob, webp)
        say("baked", k)
    groups["movers"].hide_render = False
    nodes = split_movers(groups.pop("movers"))
    for o in (ice, wire):                                           # plain: the browser replaces them
        o.data.materials.clear()
        o.data.materials.append(bpy.data.materials.new(o.name))
    wire.hide_render = False
    export(out, list(groups.values()) + nodes + [ice, wire])
    say("DIORAMA OK", len(objects), "objects", round(total, 1), "m route")


# which stretch of the walk (route tag) each detection area belongs to
AREA_TAG = {"city street": "city", "sidewalk": "city", "workshop": "industry", "industrial yard": "industry",
            "forest campsite": "forest", "forest clearing": "forest", "lakeshore": "forest",
            "snowy campsite": "snow", "snowy trail": "snow", "mine ramp": "mine", "mine bay": "mine",
            "mine drift": "mine", "cave passage": "cave", "cave chamber": "cave", "metro platform": "metro",
            "subway train": "metro", "shopping concourse": "mall"}


def write_scene(out, objects, samples, tags, total):
    order = []
    for o in sorted(objects, key=lambda o: o["s"]):
        if o["area"] not in order:
            order.append(o["area"])
    ENV = {"city street": "outdoor", "sidewalk": "outdoor", "workshop": "indoor", "industrial yard": "outdoor",
           "forest campsite": "outdoor", "forest clearing": "outdoor", "lakeshore": "outdoor",
           "snowy campsite": "outdoor", "snowy trail": "outdoor", "mine ramp": "indoor", "mine bay": "indoor",
           "mine drift": "indoor", "cave passage": "indoor", "cave chamber": "indoor", "metro platform": "indoor",
           "subway train": "indoor", "shopping concourse": "indoor"}
    areas = []
    for a in order:
        mem = [i for i, o in enumerate(objects) if o["area"] == a]
        cx = sum(objects[i]["c"].x for i in mem) / len(mem)
        cy = sum(objects[i]["c"].y for i in mem) / len(mem)
        s_lo = min(objects[i]["s"] for i in mem) - 2.5
        s_hi = max(objects[i]["s"] for i in mem) + 2.5
        areas.append(dict(name=a, env=ENV[a], members=mem, c=Vector((cx, cy, Z_AREA)),
                          s=max(objects[i]["s"] for i in mem) - 1.0, s_range=(s_lo, s_hi)))
    envs = []
    for i, a in enumerate(areas):
        if envs and envs[-1]["cls"] == a["env"]:
            envs[-1]["areas"].append(i)
        else:
            envs.append(dict(cls=a["env"], areas=[i]))
    for e in envs:
        e["s"] = areas[e["areas"][0]]["s"] + 1.5
        track = []
        for j in range(len(e["areas"])):
            sub = e["areas"][:j + 1]
            track.append([areas[sub[-1]]["s"] + 1.5,
                          to3((sum(areas[i]["c"].x for i in sub) / len(sub),
                               sum(areas[i]["c"].y for i in sub) / len(sub), Z_ENV))])
        e["track"] = track
        e["c"] = track[-1][1]
    env_of_tag = dict(city="outdoor", industry="outdoor", forest="outdoor", snow="outdoor", mine="indoor",
                      cave="indoor", metro="indoor", mall="indoor")
    kf, sval, KF_AT = [], 0.0, []
    while sval < total:
        i = int(sval / 0.1)
        p = samples[i]
        cls = "indoor" if T.rect_dist(p.x, p.y, T.WORKSHOP) == 0 else env_of_tag[tags[i]]
        kf.append(dict(s=round(sval, 2), p=to3((p.x, p.y, p.z + 1.0)), cls=cls))
        KF_AT.append((p, tags[i]))
        sval += 1.2
    # red edges (as feta's minimal_keyframe_set): a keyframe observes the objects within R_OBS of it on its
    # own stretch of the walk; each area links only to the smallest set of keyframes that together observe
    # all of its objects (ties: the one closest to them)
    R_OBS = 5.5

    def kdist(p, o):
        c = objects[o]["c"]
        return math.hypot(p.x - c.x, p.y - c.y) + max(0.0, abs(p.z - c.z) - 2.0)
    for a in areas:
        tag = AREA_TAG[a["name"]]
        cand = [j for j, (p, t) in enumerate(KF_AT) if t == tag]
        if a["name"] == "workshop":
            inside = [j for j in cand if T.rect_dist(KF_AT[j][0].x, KF_AT[j][0].y, T.WORKSHOP) == 0]
            cand = inside or cand
        sees = {j: frozenset(o for o in a["members"] if kdist(KF_AT[j][0], o) <= R_OBS) for j in cand}
        for o in a["members"]:                   # an object nobody sees close up: its nearest keyframe sees it
            if not any(o in v for v in sees.values()) and cand:
                j = min(cand, key=lambda j: kdist(KF_AT[j][0], o))
                sees[j] = sees[j] | {o}
        sees = {j: v for j, v in sees.items() if v}
        need = frozenset(o for v in sees.values() for o in v)
        # one keyframe per distinct view (the closest), and none whose view another one contains
        by_set = {}
        for j, v in sees.items():
            c = sum(kdist(KF_AT[j][0], o) for o in v)
            if v not in by_set or c < by_set[v][0]:
                by_set[v] = (c, j)
        sees = {j: v for v, (c, j) in by_set.items() if not any(v < w for w in by_set)}
        best = None
        for k in range(1, len(need) + 1):
            for combo in itertools.combinations(sorted(sees), k):
                if frozenset().union(*(sees[j] for j in combo)) != need:
                    continue
                cost = sum(min(kdist(KF_AT[j][0], o) for j in combo if o in sees[j]) for o in need)
                if best is None or cost < best[0]:
                    best = (cost, combo)
            if best is not None:
                break
        a["kfs"] = sorted(best[1]) if best else []
    # lamps that light Spot in the browser (the world itself has them baked in)
    lights = [dict(p=to3(p), color=[round(c, 3) for c in col], intensity=round(w / 12, 2), distance=7.0)
              for p, col, w, _ in LIGHTS if (p[2] < -1.0 or w >= 60) and p not in NO_SPOT]
    scene = dict(
        block=dict(half=B, depth=BZ),
        route=dict(total=round(total, 2), step=0.1, pts=[to3(p) for p in samples], tags=tags),
        objects=[dict(label=o["label"], area=o["area"], c=to3(o["c"]),
                      size=[round(o["size"].x, 3), round(o["size"].z, 3), round(o["size"].y, 3)], s=round(o["s"], 2))
                 for o in objects],
        areas=[dict(name=a["name"], env=a["env"], members=a["members"], c=to3(a["c"]), s=round(a["s"], 2), kfs=a["kfs"])
               for a in areas],
        envs=[dict(cls=e["cls"], areas=e["areas"], c=e["c"], s=round(e["s"], 2), track=e["track"]) for e in envs],
        world=dict(c=to3((0, 0, Z_WORLD))),
        keyframes=kf,
        lights=lights,
        snow=dict(min=to3((0.4, -0.4, 0.0)), max=to3((17.0, -17.0, 6.0))),
        # animated machines (three.js axes): the LHD trams toward +z by `travel`, the train comes in
        # from -z (the back face) and stops `far` metres later
        movers=dict(lhd=dict(travel=LHD_TRAVEL, wheel=0.56), train=dict(far=TRAIN_FAR),
                    ore=dict(pitch=ORE_P, far=ORE_FAR, lamps=[to3(p) for p in ORE_LAMPS]),
                    train_lamps=[to3(p) for p in METRO_LAMPS],
                    snowman=dict(s=round(SNOWMAN["s"], 2), axis=to3(SNOWMAN["axis"])),
                    ducks=[dict(nodes=g["nodes"], path=[to3(p) for p in g["path"]], speed=g["speed"], gap=g["gap"])
                           for g in DUCKS]),
        fires=[dict(node=n, p=to3(p), kind=k) for n, p, k in FIRES],
        drips=[dict(top=to3(a), bottom=to3(b)) for a, b in DRIPS],
        bats=[to3(p) for p in BATS],
        skylight=dict(top=to3(SKY["top"]), roof=to3(SKY["roof"]), bottom=to3(SKY["bottom"]), r=SKY["r"]) if SKY else None,
    )
    with open(os.path.join(out, "scene.json"), "w") as f:
        json.dump(scene, f, separators=(",", ":"))


def export(out, groups):
    bpy.ops.object.select_all(action="DESELECT")
    for o in groups:
        o.select_set(True)
    bpy.context.view_layer.objects.active = groups[0]
    common = dict(export_format="GLB", use_selection=True, export_apply=True, export_yup=True,
                  export_lights=False, export_cameras=False, export_extras=False, export_normals=False,
                  export_texcoords=True, export_image_format="WEBP", export_materials="EXPORT",
                  export_vertex_color="NONE")
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, "world.glb"), export_draco_mesh_compression_enable=True,
                              export_draco_mesh_compression_level=7, export_draco_texcoord_quantization=14,
                              **common)
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, "_world_raw.glb"), **common)

    for o in list(bpy.data.objects):
        o.select_set(False)
    root, body, legs = spot.build_spot()
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name.startswith("spot_"):
            d = o.modifiers.new("dec", "DECIMATE")
            d.ratio = 0.05 if len(o.data.vertices) > 20000 else 0.35
    bpy.ops.object.select_all(action="DESELECT")
    stack = [root]
    while stack:
        o = stack.pop()
        o.select_set(True)
        stack.extend(o.children)
    sp = dict(export_format="GLB", use_selection=True, export_apply=True, export_yup=True, export_lights=False,
              export_cameras=False, export_texcoords=False)
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, "spot.glb"), export_draco_mesh_compression_enable=True,
                              export_draco_mesh_compression_level=7, **sp)
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, "_spot_raw.glb"), **sp)
    write_assets_js(out)


def write_assets_js(out):
    """Same assets inlined as base64 for previewing index.html straight from disk (file://).
    Uncompressed: the Draco decoder runs in a worker, which file:// pages cannot start."""
    import base64
    blobs = {}
    for k in ("world", "spot"):
        path = os.path.join(out, f"_{k}_raw.glb")
        with open(path, "rb") as f:
            blobs[k] = base64.b64encode(f.read()).decode()
        os.remove(path)
    with open(os.path.join(out, "scene.json")) as f:
        sc = f.read()
    with open(os.path.join(out, "assets.js"), "w") as f:
        f.write("// Generated by _hero3d/diorama.py. Only loaded when the page is opened from disk (file://).\n")
        f.write(f'window.HERO3D_ASSETS={{world:"{blobs["world"]}",spot:"{blobs["spot"]}",scene:{sc}}};\n')


def render_poster(out):
    """Still for browsers without WebGL: same lighting, rendered (not baked) with Cycles."""
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 1000, 1000
    sc.render.film_transparent = True
    sc.cycles.samples = 96
    sc.cycles.use_denoising = True
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Base Contrast"
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    d = Vector((-0.6, -0.75, 0.62)).normalized() * 108
    cam.location = Vector((0, 0, -1.5)) + d
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = 50
    sc.render.filepath = os.path.join(out, "poster.png")
    bpy.ops.render.render(write_still=True)
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"


main()
