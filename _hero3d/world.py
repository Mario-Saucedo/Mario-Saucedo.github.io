"""The seven environments Spot walks through, as low-poly diorama sections.

Path: y = 0, walking +x. The camera sits on the +y side, so "behind" is -y.
Each section is SEG metres long; build(kind, x0) is deterministic per kind, so
the copies placed before/after the loop are identical (seamless loop)."""
import math
import random

import bpy

import kit
from kit import box, cyl, ico, mat, emission_mat, invisible

SEG = 12.0
FRAMES = 1260          # set by main.py
ORDER = ["city", "office", "forest", "snow", "mine", "cave", "metro"]
SLAB_Y = (-11.0, 4.5)
SLAB_T = 1.4

INFO = {
    "city":   dict(env="outdoor", areas=["city street", "sidewalk"]),
    "office": dict(env="indoor",  areas=["office", "lounge"]),
    "forest": dict(env="outdoor", areas=["forest trail", "forest clearing"]),
    "snow":   dict(env="outdoor", areas=["snowy trail", "snowy clearing"]),
    "mine":   dict(env="indoor",  areas=["mine drift", "mine junction"]),
    "cave":   dict(env="indoor",  areas=["cave passage", "cave chamber"]),
    "metro":  dict(env="indoor",  areas=["metro platform", "train platform"]),
}


class Section:
    def __init__(self, kind, x0, collection):
        self.kind, self.x0, self.C = kind, x0, collection
        self.rnd = random.Random(hash(kind) % 9973)
        self.dets = []   # (label, [objects], area_idx)

    def det(self, label, area, *obs):
        self.dets.append((label, list(obs), area))

    def n(self, s):
        return f"{self.kind}_{self.x0:+.0f}_{s}"

    def X(self, x):
        return self.x0 + x


# ---------------------------------------------------------------- materials
def M():
    return dict(
        asphalt=mat("asphalt", (0.07, 0.075, 0.085), 0.9),
        concrete=mat("concrete", (0.42, 0.42, 0.40), 0.85),
        curb=mat("curb", (0.6, 0.6, 0.58), 0.8),
        lane=emission_mat("lane", (0.9, 0.9, 0.85), 0.6),
        soil=mat("soil", (0.16, 0.1, 0.06), 1.0),
        grass=mat("grass", (0.13, 0.32, 0.08), 0.95),
        dirt=mat("dirt", (0.32, 0.22, 0.12), 1.0),
        snow=mat("snow", (0.86, 0.9, 0.95), 0.6),
        snowpath=mat("snowpath", (0.66, 0.7, 0.76), 0.7),
        bark=mat("bark", (0.22, 0.13, 0.07), 0.95),
        leaf=mat("leaf", (0.16, 0.42, 0.1), 0.9),
        leaf2=mat("leaf2", (0.28, 0.5, 0.12), 0.9),
        pine=mat("pine", (0.06, 0.24, 0.12), 0.9),
        rock=mat("rock", (0.3, 0.3, 0.3), 0.95),
        rock_dark=mat("rock_dark", (0.12, 0.1, 0.09), 0.95),
        rock_cave=mat("rock_cave", (0.09, 0.1, 0.13), 0.9),
        gravel=mat("gravel", (0.19, 0.15, 0.12), 1.0),
        timber=mat("timber", (0.36, 0.24, 0.12), 0.9),
        rail=mat("rail", (0.35, 0.33, 0.32), 0.4, 0.8),
        rust=mat("rust", (0.45, 0.2, 0.08), 0.7, 0.3),
        wood=mat("wood", (0.5, 0.33, 0.18), 0.6),
        floor_wood=mat("floor_wood", (0.45, 0.31, 0.19), 0.5),
        wall=mat("wall", (0.78, 0.76, 0.72), 0.9),
        wall_dark=mat("wall_dark", (0.32, 0.34, 0.37), 0.9),
        tile=mat("tile", (0.62, 0.64, 0.66), 0.35),
        tile_wall=mat("tile_wall", (0.75, 0.78, 0.8), 0.3),
        metal=mat("metal", (0.5, 0.52, 0.55), 0.35, 0.8),
        dark=mat("dark", (0.04, 0.04, 0.045), 0.6),
        fabric=mat("fabric", (0.18, 0.35, 0.55), 0.9),
        fabric2=mat("fabric2", (0.55, 0.25, 0.18), 0.9),
        red=mat("red", (0.7, 0.06, 0.05), 0.5),
        orange=mat("orange", (0.95, 0.35, 0.05), 0.6),
        white=mat("white", (0.85, 0.85, 0.85), 0.6),
        yellow=mat("yellowline", (0.95, 0.75, 0.05), 0.6),
        green_bin=mat("green_bin", (0.12, 0.3, 0.2), 0.6),
        pot=mat("pot", (0.55, 0.3, 0.2), 0.8),
        screen=emission_mat("screen", (0.35, 0.6, 1.0), 2.5),
        warm_light=emission_mat("warm_light", (1.0, 0.75, 0.4), 12.0),
        cool_light=emission_mat("cool_light", (0.8, 0.9, 1.0), 6.0),
        window=emission_mat("window_glow", (0.75, 0.85, 1.0), 1.5),
        crystal=emission_mat("crystal", (0.3, 0.9, 1.0), 6.0),
        crystal2=emission_mat("crystal2", (0.75, 0.35, 1.0), 6.0),
        water=mat("water", (0.02, 0.04, 0.06), 0.05),
        train=mat("train", (0.82, 0.84, 0.86), 0.35, 0.3),
        train_band=mat("train_band", (0.1, 0.35, 0.75), 0.4),
        sign=emission_mat("sign", (0.1, 0.45, 1.0), 4.0),
        car_cols=[mat("car_red", (0.6, 0.05, 0.05), 0.3, 0.4), mat("car_blue", (0.08, 0.2, 0.55), 0.3, 0.4),
                  mat("car_white", (0.85, 0.85, 0.86), 0.3, 0.4), mat("car_grey", (0.25, 0.27, 0.3), 0.3, 0.4)],
        glass=mat("glass", (0.05, 0.07, 0.1), 0.1, 0.5),
        facades=[mat("brick", (0.45, 0.2, 0.13), 0.9), mat("facade_beige", (0.68, 0.6, 0.48), 0.9),
                 mat("facade_grey", (0.4, 0.43, 0.47), 0.9), mat("facade_teal", (0.2, 0.38, 0.4), 0.9)],
    )


def building_facade_mat(base):
    """Facade with a grid of lit/unlit windows (brick texture: bricks=windows)."""
    name = base.name + "_windows"
    if name in kit._MATS:
        return kit._MATS[name]
    m = base.copy()
    m.name = name
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (math.pi / 2, 0, 0)  # x,z of the facade -> x,y of the texture
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.offset = 0.0
    br.inputs["Scale"].default_value = 0.6
    br.inputs["Mortar Size"].default_value = 0.2
    br.inputs["Brick Width"].default_value = 1.3
    br.inputs["Row Height"].default_value = 1.0
    br.inputs["Color1"].default_value = (0.95, 0.8, 0.5, 1)
    br.inputs["Color2"].default_value = (0.06, 0.08, 0.12, 1)
    br.inputs["Mortar"].default_value = (0, 0, 0, 1)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], br.inputs["Vector"])
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(br.outputs["Fac"], inv.inputs[1])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    nt.links.new(inv.outputs[0], mix.inputs[0])                       # Factor
    mix.inputs[6].default_value = bsdf.inputs["Base Color"].default_value  # A (colour)
    nt.links.new(br.outputs["Color"], mix.inputs[7])                  # B (colour)
    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])            # Result (colour)
    # warm windows glow a little
    nt.links.new(br.outputs["Color"], bsdf.inputs["Emission Color"])
    em = nt.nodes.new("ShaderNodeMath")
    em.operation = "MULTIPLY"
    em.inputs[1].default_value = 0.35
    nt.links.new(inv.outputs[0], em.inputs[0])
    nt.links.new(em.outputs[0], bsdf.inputs["Emission Strength"])
    kit._MATS[name] = m
    return m


# ---------------------------------------------------------------- props
def tree(S, m, x, y, h=3.4, r=1.1, name="tree", leaf=None):
    t = cyl(S.n(name + "_trunk"), 0.12, h * 0.55, (S.X(x), y, 0), m["bark"], S.C, segs=7)
    c = ico(S.n(name + "_crown"), r, (S.X(x), y, h * 0.55 + r * 0.6), leaf or m["leaf"], S.C,
            subdiv=1, squash=(1, 1, 1.15), jitter=0.12, seed=int(x * 10))
    return [t, c]


def pine(S, m, x, y, h=3.6, snowy=False, name="pine"):
    obs = [cyl(S.n(name + "_trunk"), 0.1, h * 0.25, (S.X(x), y, 0), m["bark"], S.C, segs=6)]
    for i, (z, r) in enumerate(((0.2, 0.95), (0.45, 0.72), (0.68, 0.48))):
        obs.append(cyl(S.n(f"{name}_c{i}"), r * h / 3.6, h * 0.38, (S.X(x), y, z * h), m["pine"], S.C,
                       segs=8, r2=0.0))
        if snowy:
            obs.append(cyl(S.n(f"{name}_s{i}"), r * h / 3.6 * 0.55, h * 0.2, (S.X(x), y, z * h + h * 0.2),
                           m["snow"], S.C, segs=8, r2=0.0))
    return obs


def rock(S, m, x, y, r=0.5, material=None, name="rock", snowy=False):
    o = ico(S.n(name), r, (S.X(x), y, r * 0.45), material or m["rock"], S.C, subdiv=1,
            squash=(1.2, 1.0, 0.75), jitter=0.22, seed=int(x * 7 + y * 3))
    obs = [o]
    if snowy:
        obs.append(ico(S.n(name + "_snow"), r * 0.8, (S.X(x), y, r * 0.75), m["snow"], S.C, subdiv=1,
                       squash=(1.25, 1.05, 0.35), jitter=0.1, seed=int(x * 5)))
    return obs


def log(S, m, x, y, L=2.0, r=0.22, name="log"):
    return [cyl(S.n(name), r, L, (S.X(x) - L / 2, y, r), m["bark"], S.C, segs=8, rot=(0, math.pi / 2, 0.3))]


def stump(S, m, x, y, snowy=False, name="stump"):
    obs = [cyl(S.n(name), 0.3, 0.45, (S.X(x), y, 0), m["bark"], S.C, segs=8, r2=0.26)]
    if snowy:
        obs.append(cyl(S.n(name + "_snow"), 0.27, 0.08, (S.X(x), y, 0.45), m["snow"], S.C, segs=8))
    return obs


def bush(S, m, x, y, r=0.6, name="bush"):
    return [ico(S.n(name), r, (S.X(x), y, r * 0.6), m["leaf2"], S.C, subdiv=1, squash=(1.3, 1, 0.8),
                jitter=0.15, seed=int(x * 11))]


def bench(S, m, x, y, rot=0.0, name="bench"):
    X = S.X(x)
    obs = [box(S.n(name + "_seat"), (1.6, 0.45, 0.06), (X, y, 0.45), m["wood"], S.C),
           box(S.n(name + "_back"), (1.6, 0.06, 0.4), (X, y - 0.2, 0.75), m["wood"], S.C)]
    for dx in (-0.65, 0.65):
        obs.append(box(S.n(name + "_leg"), (0.06, 0.45, 0.45), (X + dx, y, 0.22), m["dark"], S.C))
    return obs


def car(S, m, x, y, color, name="car"):
    X = S.X(x)
    obs = [box(S.n(name + "_body"), (3.8, 1.7, 0.6), (X, y, 0.55), color, S.C, bevel=0.08),
           box(S.n(name + "_cabin"), (2.1, 1.5, 0.55), (X - 0.2, y, 1.1), m["glass"], S.C, bevel=0.1),
           box(S.n(name + "_roof"), (1.9, 1.52, 0.08), (X - 0.2, y, 1.37), color, S.C, bevel=0.03)]
    for dx in (-1.25, 1.25):
        for dy in (-0.78, 0.78):
            obs.append(cyl(S.n(name + "_wheel"), 0.33, 0.24, (X + dx, y + dy - 0.12, 0.33), m["dark"], S.C,
                           segs=12, rot=(math.pi / 2, 0, 0)))
    return obs


def lamp_post(S, m, x, y, name="lamp"):
    X = S.X(x)
    return [cyl(S.n(name + "_pole"), 0.06, 3.2, (X, y, 0), m["dark"], S.C, segs=8),
            box(S.n(name + "_arm"), (0.7, 0.08, 0.08), (X + 0.3, y, 3.15), m["dark"], S.C),
            box(S.n(name + "_head"), (0.4, 0.22, 0.1), (X + 0.6, y, 3.1), m["warm_light"], S.C)]


# ---------------------------------------------------------------- sections
def slab(S, top, side=None):
    X = S.x0
    y0, y1 = SLAB_Y
    box(S.n("slab"), (SEG, y1 - y0, SLAB_T), (X + SEG / 2, (y0 + y1) / 2, -SLAB_T / 2), side or top, S.C)
    return box(S.n("ground"), (SEG, y1 - y0, 0.02), (X + SEG / 2, (y0 + y1) / 2, -0.01), top, S.C)


def enclose(S, height=4.2):
    """Invisible roof + front wall so the sun does not reach indoor/underground sections."""
    X = S.x0
    y0, y1 = SLAB_Y
    invisible(box(S.n("roof"), (SEG + 0.6, y1 - y0 + 6, 0.2), (X + SEG / 2, (y0 + y1) / 2, height),
                  None, S.C))
    invisible(box(S.n("front"), (SEG + 0.6, 0.2, height + 1), (X + SEG / 2, y1 + 0.5, height / 2), None, S.C))


def build_city(S, m):
    slab(S, m["concrete"], m["soil"])
    X = S.X
    box(S.n("street"), (SEG, 5.6, 0.03), (X(6), -4.6, 0.0), m["asphalt"], S.C)
    box(S.n("curb"), (SEG, 0.25, 0.14), (X(6), -1.75, 0.05), m["curb"], S.C)
    for i in range(4):
        box(S.n("lane"), (1.4, 0.12, 0.035), (X(1.5 + i * 3), -4.6, 0.0), m["lane"], S.C)
    # facades behind the street
    xs, rnd = 0.0, random.Random(7)
    i = 0
    while xs < SEG - 0.5:
        w = min(rnd.uniform(3.0, 4.6), SEG - xs)
        h = rnd.uniform(6.5, 10.5)
        f = building_facade_mat(m["facades"][i % 4])
        box(S.n("bldg"), (w - 0.15, 3.0, h), (X(xs + w / 2), -9.0, h / 2), f, S.C)
        xs += w
        i += 1
    S.det("lamp post", 0, *lamp_post(S, m, 1.0, -1.45))
    S.det("car", 0, *car(S, m, 3.4, -3.0, m["car_cols"][0]))
    cone = [cyl(S.n("cone"), 0.2, 0.55, (X(5.6), -1.3, 0), m["orange"], S.C, segs=10, r2=0.03),
            cyl(S.n("cone_band"), 0.13, 0.1, (X(5.6), -1.3, 0.24), m["white"], S.C, segs=10, r2=0.1)]
    S.det("traffic cone", 0, *cone)
    hyd = [cyl(S.n("hydrant"), 0.14, 0.55, (X(4.6), 1.6, 0), m["red"], S.C, segs=10),
           ico(S.n("hydrant_cap"), 0.14, (X(4.6), 1.6, 0.58), m["red"], S.C, subdiv=1)]
    S.det("hydrant", 0, *hyd)
    S.det("bench", 1, *bench(S, m, 7.6, 1.8))
    S.det("tree", 1, *tree(S, m, 9.2, -1.4, h=3.1, r=0.95))
    S.det("car", 1, *car(S, m, 10.6, -3.0, m["car_cols"][1]))
    S.det("trash bin", 1, cyl(S.n("bin"), 0.25, 0.85, (X(11.2), 1.7, 0), m["green_bin"], S.C, segs=12))
    lamp_post(S, m, 7.0, -1.45, "lamp2")


def build_office(S, m):
    slab(S, m["floor_wood"], m["soil"])
    enclose(S, 3.6)
    X = S.X
    wall_y = -6.2
    box(S.n("backwall"), (SEG, 0.25, 3.4), (X(6), wall_y, 1.7), m["wall"], S.C)
    for i in range(4):  # windows
        box(S.n("win"), (1.8, 0.05, 1.5), (X(1.6 + i * 3), wall_y + 0.14, 1.9), m["window"], S.C)
    for xx in (0.12, SEG - 0.12):  # side walls (behind the path only)
        box(S.n("sidewall"), (0.25, 4.8, 3.4), (X(xx), wall_y + 2.4, 1.7), m["wall"], S.C)
    box(S.n("rug"), (3.6, 2.4, 0.01), (X(8.8), -3.6, 0.005), m["fabric"], S.C)
    # interior lights
    for xx in (3.0, 9.0):
        L = bpy.data.lights.new(S.n("arealight"), "AREA")
        L.energy, L.size, L.color = 380, 3.0, (1.0, 0.92, 0.8)
        ob = bpy.data.objects.new(S.n("arealight"), L)
        ob.location = (X(xx), -1.5, 3.4)
        S.C.objects.link(ob)
    for i, xx in enumerate((1.8, 4.6)):
        desk = [box(S.n(f"desk{i}"), (1.6, 0.8, 0.05), (X(xx), -3.2, 0.75), m["wood"], S.C)]
        for dx in (-0.72, 0.72):
            desk.append(box(S.n(f"desk{i}_leg"), (0.05, 0.75, 0.75), (X(xx + dx), -3.2, 0.37), m["dark"], S.C))
        S.det("desk", 0, *desk)
        mon = [box(S.n(f"mon{i}"), (0.6, 0.05, 0.38), (X(xx), -3.45, 1.05), m["screen"], S.C),
               box(S.n(f"mon{i}_st"), (0.06, 0.06, 0.25), (X(xx), -3.5, 0.85), m["dark"], S.C)]
        S.det("monitor", 0, *mon)
        ch = [box(S.n(f"chair{i}"), (0.5, 0.5, 0.06), (X(xx), -2.4, 0.48), m["dark"], S.C),
              box(S.n(f"chair{i}_b"), (0.5, 0.06, 0.55), (X(xx), -2.15, 0.78), m["dark"], S.C),
              cyl(S.n(f"chair{i}_p"), 0.04, 0.45, (X(xx), -2.4, 0), m["metal"], S.C, segs=6)]
        S.det("chair", 0, *ch)
    plant = [cyl(S.n("pot"), 0.22, 0.4, (X(5.6), 1.6, 0), m["pot"], S.C, segs=10, r2=0.17),
             ico(S.n("plant"), 0.42, (X(5.6), 1.6, 0.75), m["leaf"], S.C, subdiv=1, jitter=0.2, seed=3)]
    S.det("plant", 0, *plant)
    sofa = [box(S.n("sofa"), (2.2, 0.9, 0.45), (X(8.4), -4.9, 0.25), m["fabric2"], S.C, bevel=0.05),
            box(S.n("sofa_b"), (2.2, 0.25, 0.5), (X(8.4), -5.3, 0.7), m["fabric2"], S.C, bevel=0.05),
            box(S.n("sofa_a1"), (0.22, 0.9, 0.35), (X(7.4), -4.9, 0.55), m["fabric2"], S.C, bevel=0.05),
            box(S.n("sofa_a2"), (0.22, 0.9, 0.35), (X(9.4), -4.9, 0.55), m["fabric2"], S.C, bevel=0.05)]
    S.det("sofa", 1, *sofa)
    S.det("table", 1, box(S.n("ctable"), (1.2, 0.7, 0.4), (X(8.6), -3.5, 0.2), m["wood"], S.C, bevel=0.03))
    shelf = [box(S.n("shelf"), (1.3, 0.4, 2.1), (X(11.0), -5.75, 1.05), m["wood"], S.C)]
    for k in range(4):
        shelf.append(box(S.n("books"), (1.1, 0.3, 0.3), (X(11.0), -5.65, 0.35 + k * 0.5),
                         m["fabric"] if k % 2 else m["red"], S.C))
    S.det("bookshelf", 1, *shelf)
    plant2 = [cyl(S.n("pot2"), 0.2, 0.38, (X(11.2), 1.5, 0), m["pot"], S.C, segs=10, r2=0.16),
              ico(S.n("plant2"), 0.38, (X(11.2), 1.5, 0.72), m["leaf2"], S.C, subdiv=1, jitter=0.2, seed=5)]
    S.det("plant", 1, *plant2)


def build_forest(S, m):
    slab(S, m["grass"], m["soil"])
    X = S.X
    box(S.n("trail"), (SEG, 1.4, 0.02), (X(6), 0, 0.005), m["dirt"], S.C)
    rnd = random.Random(21)
    for i in range(26):  # backdrop woods
        x, y = rnd.uniform(0.3, SEG - 0.3), rnd.uniform(-10.5, -4.5)
        if rnd.random() < 0.55:
            tree(S, m, x, y, h=rnd.uniform(3.2, 4.8), r=rnd.uniform(0.9, 1.4), name=f"bg{i}",
                 leaf=m["leaf"] if i % 3 else m["leaf2"])
        else:
            pine(S, m, x, y, h=rnd.uniform(3.6, 5.2), name=f"bgp{i}")
    for i in range(5):
        bush(S, m, rnd.uniform(0.5, SEG - 0.5), rnd.uniform(2.6, 3.8), r=rnd.uniform(0.3, 0.5), name=f"fb{i}")
    S.det("tree", 0, *tree(S, m, 1.6, -2.2, h=3.2, r=1.0))
    S.det("rock", 0, *rock(S, m, 3.6, 1.5, 0.45))
    S.det("log", 0, *log(S, m, 5.2, -1.9))
    S.det("bush", 1, *bush(S, m, 7.2, 1.6))
    S.det("stump", 1, *stump(S, m, 8.8, -1.7))
    S.det("tree", 1, *tree(S, m, 10.4, -2.6, h=3.3, r=1.05, leaf=m["leaf2"]))
    S.det("rock", 1, *rock(S, m, 11.2, 1.4, 0.38, name="rock2"))


def snowfall(S, frames, count=900, height=9.0, laps=10):
    """Flakes falling inside the section; integer laps per loop keeps it seamless."""
    ng = bpy.data.node_groups.get("Snowfall")
    if ng is None:
        ng = bpy.data.node_groups.new("Snowfall", "GeometryNodeTree")
        it = ng.interface
        it.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        it.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        N, L = ng.nodes, ng.links
        gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
        pts = N.new("GeometryNodePoints")
        pts.inputs["Count"].default_value = count
        pts.inputs["Radius"].default_value = 0.035
        rnd = N.new("FunctionNodeRandomValue")
        rnd.data_type = "FLOAT_VECTOR"
        rnd.inputs["Min"].default_value = (0.0, -10.5, 0.0)
        rnd.inputs["Max"].default_value = (SEG, 4.0, 1.0)
        rnd.inputs["Seed"].default_value = 7
        sep = N.new("ShaderNodeSeparateXYZ")
        L.new(rnd.outputs["Value"], sep.inputs[0])
        t = N.new("GeometryNodeInputSceneTime")
        ph = N.new("ShaderNodeMath"); ph.operation = "MULTIPLY"; ph.inputs[1].default_value = laps / frames
        L.new(t.outputs["Frame"], ph.inputs[0])
        add = N.new("ShaderNodeMath"); add.operation = "ADD"
        L.new(ph.outputs[0], add.inputs[0]); L.new(sep.outputs["Z"], add.inputs[1])
        fr = N.new("ShaderNodeMath"); fr.operation = "FRACT"
        L.new(add.outputs[0], fr.inputs[0])
        z = N.new("ShaderNodeMath"); z.operation = "MULTIPLY_ADD"
        L.new(fr.outputs[0], z.inputs[0]); z.inputs[1].default_value = -height; z.inputs[2].default_value = height
        wob = N.new("ShaderNodeMath"); wob.operation = "SINE"
        L.new(z.outputs[0], wob.inputs[0])
        wx = N.new("ShaderNodeMath"); wx.operation = "MULTIPLY_ADD"
        L.new(wob.outputs[0], wx.inputs[0]); wx.inputs[1].default_value = 0.25; L.new(sep.outputs["X"], wx.inputs[2])
        comb = N.new("ShaderNodeCombineXYZ")
        L.new(wx.outputs[0], comb.inputs["X"]); L.new(sep.outputs["Y"], comb.inputs["Y"]); L.new(z.outputs[0], comb.inputs["Z"])
        L.new(comb.outputs[0], pts.inputs["Position"])
        ico_ = N.new("GeometryNodeMeshIcoSphere")
        ico_.inputs["Radius"].default_value = 0.04
        ico_.inputs["Subdivisions"].default_value = 1
        inst = N.new("GeometryNodeInstanceOnPoints")
        L.new(pts.outputs[0], inst.inputs["Points"]); L.new(ico_.outputs[0], inst.inputs["Instance"])
        sm = N.new("GeometryNodeSetMaterial")
        sm.inputs["Material"].default_value = emission_mat("flake", (0.9, 0.95, 1.0), 1.2)
        L.new(inst.outputs[0], sm.inputs["Geometry"])
        L.new(sm.outputs[0], go.inputs[0])
    me = bpy.data.meshes.new(S.n("snowfall"))
    ob = bpy.data.objects.new(S.n("snowfall"), me)
    ob.location = (S.x0, 0, 0)
    S.C.objects.link(ob)
    ob.modifiers.new("snow", "NODES").node_group = ng


def build_snow(S, m):
    slab(S, m["snow"], m["soil"])
    snowfall(S, FRAMES)
    X = S.X
    box(S.n("trail"), (SEG, 1.3, 0.02), (X(6), 0, 0.005), m["snowpath"], S.C)
    rnd = random.Random(33)
    for i in range(24):
        x, y = rnd.uniform(0.3, SEG - 0.3), rnd.uniform(-10.5, -4.5)
        pine(S, m, x, y, h=rnd.uniform(3.4, 5.4), snowy=True, name=f"bg{i}")
    for i in range(4):
        rock(S, m, rnd.uniform(0.5, SEG - 0.5), rnd.uniform(2.6, 3.8), 0.3, name=f"fr{i}", snowy=True)
    S.det("pine", 0, *pine(S, m, 1.8, -2.4, h=3.3, snowy=True, name="p0"))
    S.det("rock", 0, *rock(S, m, 3.8, 1.4, 0.5, snowy=True))
    S.det("stump", 0, *stump(S, m, 5.4, -1.6, snowy=True))
    S.det("pine", 1, *pine(S, m, 7.6, -2.6, h=3.4, snowy=True, name="p1"))
    S.det("log", 1, *log(S, m, 9.2, -1.7, L=1.8))
    S.det("rock", 1, *rock(S, m, 10.6, 1.5, 0.42, snowy=True, name="rock2"))


def build_mine(S, m):
    slab(S, m["gravel"], m["rock_dark"])
    enclose(S, 4.0)
    X = S.X
    kit.rock_wall(S.n("wall"), S.x0, S.x0 + SEG, -4.4, 4.6, m["rock_dark"], S.C, seed=3, rough=0.35)
    for k in range(2):  # rails + sleepers
        box(S.n("rail"), (SEG, 0.07, 0.08), (X(6), -2.2 + (k - 0.5) * 0.9, 0.1), m["rail"], S.C)
    for i in range(16):
        box(S.n("sleeper"), (0.18, 1.4, 0.06), (X(0.4 + i * 0.75), -2.2, 0.03), m["timber"], S.C)
    for i, xx in enumerate((1.0, 5.0, 9.0)):  # timber sets
        for yy in (-3.8, 2.9):
            box(S.n(f"post{i}"), (0.22, 0.22, 3.3), (X(xx), yy, 1.65), m["timber"], S.C)
        box(S.n(f"cap{i}"), (0.26, 7.0, 0.26), (X(xx), -0.45, 3.35), m["timber"], S.C)
        bulb = ico(S.n(f"bulb{i}"), 0.09, (X(xx + 0.6), -3.6, 2.9), m["warm_light"], S.C, subdiv=1)
        L = bpy.data.lights.new(S.n("lamp"), "POINT")
        L.energy, L.color, L.shadow_soft_size = 160, (1.0, 0.7, 0.4), 0.2
        ob = bpy.data.objects.new(S.n("lamp"), L)
        ob.location = bulb.location
        ob.location.y += 0.6
        S.C.objects.link(ob)
    def cart(xx, nm):
        Xc = X(xx)
        o = [box(S.n(nm), (1.5, 1.0, 0.7), (Xc, -2.2, 0.65), m["rust"], S.C, bevel=0.04),
             box(S.n(nm + "_ore"), (1.3, 0.85, 0.2), (Xc, -2.2, 1.0), m["rock"], S.C)]
        for dx in (-0.45, 0.45):
            for dy in (-0.45, 0.45):
                o.append(cyl(S.n(nm + "_w"), 0.16, 0.1, (Xc + dx, -2.2 + dy - 0.05, 0.18), m["dark"], S.C,
                             segs=10, rot=(math.pi / 2, 0, 0)))
        return o
    S.det("mine cart", 0, *cart(2.8, "cart0"))
    S.det("barrel", 0, cyl(S.n("barrel0"), 0.3, 0.9, (X(4.2), 1.5, 0), m["rust"], S.C, segs=12))
    S.det("crate", 0, box(S.n("crate0"), (0.8, 0.8, 0.7), (X(5.8), -3.4, 0.35), m["timber"], S.C, bevel=0.03))
    S.det("barrel", 1, cyl(S.n("barrel1"), 0.3, 0.9, (X(7.6), 1.6, 0), m["orange"], S.C, segs=12))
    S.det("mine cart", 1, *cart(9.6, "cart1"))
    S.det("crate", 1, box(S.n("crate1"), (0.9, 0.8, 0.8), (X(11.2), -3.4, 0.4), m["timber"], S.C, bevel=0.03))
    rnd = random.Random(5)
    for i in range(6):
        rock(S, m, rnd.uniform(0.5, SEG - 0.5), rnd.uniform(3.0, 4.0), rnd.uniform(0.25, 0.5),
             material=m["rock_dark"], name=f"fr{i}")


def build_cave(S, m):
    slab(S, m["rock_cave"], m["rock_cave"])
    enclose(S, 4.6)
    X = S.X
    kit.rock_wall(S.n("wall"), S.x0, S.x0 + SEG, -4.8, 5.4, m["rock_cave"], S.C, seed=11, rough=0.8, res=0.7)
    for i, (xx, yy, w) in enumerate(((2.2, 1.9, 1.4), (8.6, -1.2, 1.8))):
        box(S.n(f"puddle{i}"), (w, 0.9, 0.01), (X(xx), yy, 0.01), m["water"], S.C)
    rnd = random.Random(9)
    def crystals(xx, yy, mm, nm):
        o = []
        for k in range(4):
            ang = rnd.uniform(-0.5, 0.5)
            o.append(cyl(S.n(f"{nm}{k}"), 0.09, rnd.uniform(0.4, 0.8),
                         (X(xx + rnd.uniform(-0.25, 0.25)), yy + rnd.uniform(-0.15, 0.15), 0),
                         mm, S.C, segs=6, r2=0.0, rot=(ang, rnd.uniform(-0.4, 0.4), 0)))
        L = bpy.data.lights.new(S.n("glow"), "POINT")
        L.energy, L.color = 140, mm.node_tree.nodes["Emission"].inputs["Color"].default_value[:3]
        ob = bpy.data.objects.new(S.n("glow"), L)
        ob.location = (X(xx), yy + 0.4, 0.8)
        S.C.objects.link(ob)
        return o
    def stalag(xx, yy, h, nm):
        return [cyl(S.n(nm), 0.32, h, (X(xx), yy, 0), m["rock"], S.C, segs=7, r2=0.02)]
    S.det("stalagmite", 0, *stalag(1.4, -2.2, 1.5, "st0"))
    S.det("boulder", 0, *rock(S, m, 3.6, 1.5, 0.6, material=m["rock_cave"], name="b0"))
    S.det("crystal", 0, *crystals(5.4, -3.2, m["crystal"], "cr0"))
    S.det("stalagmite", 1, *stalag(7.2, 1.6, 1.2, "st1"))
    S.det("boulder", 1, *rock(S, m, 9.0, -2.6, 0.7, material=m["rock_cave"], name="b1"))
    S.det("crystal", 1, *crystals(11.0, -3.4, m["crystal2"], "cr1"))
    for i in range(7):
        stalag(rnd.uniform(0.3, SEG - 0.3), rnd.uniform(-4.2, -3.0), rnd.uniform(0.6, 2.2), f"bgst{i}")
    for i in range(5):
        rock(S, m, rnd.uniform(0.3, SEG - 0.3), rnd.uniform(3.0, 4.0), rnd.uniform(0.3, 0.5),
             material=m["rock_cave"], name=f"fr{i}")


def build_metro(S, m):
    slab(S, m["tile"], m["wall_dark"])
    enclose(S, 4.4)
    X = S.X
    # track bed (lowered) behind the platform edge
    box(S.n("trackbed"), (SEG, 4.2, 0.9), (X(6), -4.75, -0.45), m["gravel"], S.C)
    box(S.n("edge"), (SEG, 0.3, 0.012), (X(6), -2.5, 0.006), m["yellow"], S.C)
    for k in range(2):
        box(S.n("rail"), (SEG, 0.07, 0.1), (X(6), -4.6 + (k - 0.5) * 1.0, -0.85), m["rail"], S.C)
    box(S.n("backwall"), (SEG, 0.3, 4.4), (X(6), -7.0, 1.2), m["tile_wall"], S.C)
    box(S.n("strip"), (SEG, 0.05, 0.12), (X(6), -6.83, 3.2), m["cool_light"], S.C)
    box(S.n("signboard"), (3.0, 0.05, 0.7), (X(6.0), -6.82, 2.3), m["sign"], S.C)
    for xx in (2.0, 10.0):
        L = bpy.data.lights.new(S.n("arealight"), "AREA")
        L.energy, L.size, L.color = 450, 3.5, (0.85, 0.92, 1.0)
        ob = bpy.data.objects.new(S.n("arealight"), L)
        ob.location = (X(xx), -1.0, 4.0)
        S.C.objects.link(ob)
    train = [box(S.n("train"), (11.0, 2.6, 2.8), (X(6.6), -4.7, 0.65), m["train"], S.C, bevel=0.12),
             box(S.n("train_band"), (11.04, 2.64, 0.25), (X(6.6), -4.7, 0.2), m["train_band"], S.C)]
    for i in range(6):
        train.append(box(S.n("train_win"), (1.1, 2.62, 0.8), (X(2.1 + i * 1.8), -4.7, 1.25), m["window"], S.C))
    S.det("train", 1, *train)
    S.det("bench", 0, *bench(S, m, 1.6, 1.8))
    S.det("pillar", 0, box(S.n("pillar0"), (0.5, 0.5, 4.0), (X(3.6), -1.9, 2.0), m["tile_wall"], S.C))
    S.det("trash bin", 0, cyl(S.n("bin0"), 0.24, 0.85, (X(5.2), 1.6, 0), m["metal"], S.C, segs=12))
    S.det("pillar", 1, box(S.n("pillar1"), (0.5, 0.5, 4.0), (X(8.4), -1.9, 2.0), m["tile_wall"], S.C))
    S.det("bench", 1, *bench(S, m, 10.6, 1.8, name="bench1"))
    sign = [cyl(S.n("signpost"), 0.05, 2.0, (X(11.6), -1.6, 0), m["metal"], S.C, segs=6),
            box(S.n("signpanel"), (0.9, 0.06, 0.5), (X(11.6), -1.6, 2.1), m["sign"], S.C)]
    S.det("sign", 1, *sign)


BUILDERS = dict(city=build_city, office=build_office, forest=build_forest, snow=build_snow,
                mine=build_mine, cave=build_cave, metro=build_metro)


def build_sections(k_range, root):
    m = M()
    sections = []
    for k in k_range:
        kind = ORDER[k % len(ORDER)]
        C = kit.col(f"sec_{k:+d}_{kind}", root)
        S = Section(kind, k * SEG, C)
        S.k = k
        BUILDERS[kind](S, m)
        sections.append(S)
    return sections, m
