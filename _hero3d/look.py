"""Shaders used only while baking: photo textures (Poly Haven, CC0, in textures/) blended by
splat maps so neighbouring environments fade into each other instead of meeting at a seam.

ground_mat   top surface: paving / asphalt / grass / dirt trail / mine gravel / snow
strata_mat   outer cut faces: wavy rock layers with thin ochre and rust bands
tunnel_mat   underground: shotcrete + bare rock (mine), dark rock (cave), tiles (metro), concrete,
             oily rock deep down (reservoir)
restyle      props: muted colours, a little grime, and snow on upward faces in the snowy forest
"""
import os

import bpy
import numpy as np

import terrain as T

HERE = os.path.dirname(os.path.abspath(__file__))
TEXDIR = os.path.join(HERE, "textures")


# ------------------------------------------------------------------ images
def photo(name):
    return bpy.data.images.load(os.path.join(TEXDIR, name + "_diff.jpg"), check_existing=True)


_MEANS = {}


def photo_mean(name):
    """Mean linear colour of a photo texture."""
    if name not in _MEANS:
        img = photo(name)
        px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
        img.pixels.foreach_get(px)
        c = px.reshape(-1, 4)[:, :3].astype(np.float64)
        if not img.is_float:          # byte images hand back sRGB-encoded values
            c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        _MEANS[name] = tuple(c.mean(0))
    return _MEANS[name]


def data_image(name, chans):
    """1-3 numpy grids (rows = y, cols = x) -> float RGB image, non-colour."""
    n = chans[0].shape[0]
    img = bpy.data.images.new(name, n, n, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    px = np.ones((n, n, 4), np.float32)
    for i, c in enumerate(chans):
        px[..., i] = c
    img.pixels.foreach_set(px.ravel())
    img.update()
    return img


# ------------------------------------------------------------------ node helper
class G:
    def __init__(self, name):
        self.mat = bpy.data.materials.new(name)
        self.mat.use_nodes = True
        self.nt = self.mat.node_tree
        self.nt.nodes.remove(self.nt.nodes["Principled BSDF"])
        self.out = self.nt.nodes["Material Output"]
        self._geo = None

    @classmethod
    def on(cls, mat):
        g = cls.__new__(cls)
        g.mat, g.nt, g._geo = mat, mat.node_tree, None
        g.out = next(n for n in g.nt.nodes if n.type == "OUTPUT_MATERIAL")
        return g

    def set(self, sock, v):
        if v is None:
            return
        if isinstance(v, bpy.types.NodeSocket):
            self.nt.links.new(v, sock)
        elif isinstance(v, (tuple, list)):
            dv = sock.default_value
            v = tuple(v)
            if len(dv) == 4 and len(v) == 3:
                v = v + (1.0,)
            sock.default_value = v
        else:
            sock.default_value = v

    def new(self, typ, ins=(), **props):
        n = self.nt.nodes.new(typ)
        for k, v in props.items():
            setattr(n, k, v)
        items = ins.items() if isinstance(ins, dict) else enumerate(ins)
        for k, v in items:
            self.set(n.inputs[k], v)
        return n

    # geometry
    def geo(self):
        if self._geo is None:
            self._geo = self.new("ShaderNodeNewGeometry")
        return self._geo

    def pos(self):
        return self.geo().outputs["Position"]

    def nz(self):
        return self.sep(self.geo().outputs["Normal"])[2]

    def sep(self, v):
        n = self.new("ShaderNodeSeparateXYZ", [v])
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def xyz(self, x, y, z=0.0):
        return self.new("ShaderNodeCombineXYZ", [x, y, z]).outputs[0]

    def attr(self, name):
        return self.new("ShaderNodeAttribute", attribute_name=name).outputs["Fac"]

    # maths
    def m(self, op, a, b=0.0, clamp=False):
        return self.new("ShaderNodeMath", [a, b], operation=op, use_clamp=clamp).outputs[0]

    def add(self, a, b):
        return self.m("ADD", a, b)

    def mul(self, a, b):
        return self.m("MULTIPLY", a, b)

    def lerp(self, a, b, t):   # floats
        return self.new("ShaderNodeMapRange", {0: t, 1: 0.0, 2: 1.0, 3: a, 4: b}, clamp=False).outputs[0]

    def ss(self, e0, e1, x):
        """smoothstep(e0, e1, x); e0 > e1 gives the falling edge."""
        if e0 > e1:
            return self.m("SUBTRACT", 1.0, self.ss(e1, e0, x))
        return self.new("ShaderNodeMapRange", {0: x, 1: e0, 2: e1, 3: 0.0, 4: 1.0},
                        interpolation_type="SMOOTHSTEP", clamp=True).outputs[0]

    def vscale(self, v, s):
        return self.new("ShaderNodeVectorMath", {0: v, 3: s}, operation="SCALE").outputs[0]

    def vadd(self, a, b):
        return self.new("ShaderNodeVectorMath", [a, b], operation="ADD").outputs[0]

    # colour
    def mix(self, a, b, f, blend="MIX"):
        return self.new("ShaderNodeMixRGB", [f, a, b], blend_type=blend).outputs[0]

    def cmul(self, a, b):
        return self.mix(a, b, 1.0, "MULTIPLY")

    def grade(self, c, sat=1.0, val=1.0, hue=0.5):
        return self.new("ShaderNodeHueSaturation", {"Hue": hue, "Saturation": sat, "Value": val, "Fac": 1.0,
                                                    "Color": c}).outputs[0]

    def lum(self, c):
        return self.new("ShaderNodeRGBToBW", [c]).outputs[0]

    def noise(self, v, scale, detail=3.0, rough=0.55):
        return self.new("ShaderNodeTexNoise", {"Vector": v, "Scale": scale, "Detail": detail,
                                               "Roughness": rough}).outputs["Fac"]

    def img(self, image, vec, proj="FLAT", blend=0.3, ext="REPEAT"):
        n = self.new("ShaderNodeTexImage", [vec], image=image, projection=proj, projection_blend=blend,
                     extension=ext, interpolation="Linear")
        return n.outputs["Color"]

    def photo(self, name, scale, color, proj="FLAT", contrast=1.0, sat=1.0, two=False):
        """(colour, height) of a tiled photo texture in world space. The photo is divided by its own
        mean, so it only adds detail: `color` (sRGB hex) sets the average albedo, `contrast` the
        strength of the detail. `two` hides the repetition by mixing a rotated, rescaled sample."""
        p = self.pos()
        v = self.vscale(p, 1.0 / scale)
        c = self.img(photo(name), v, proj)
        if two:
            x, y, z = self.sep(p)
            v2 = self.vadd(self.vscale(self.xyz(y, x, z), 1.0 / (scale * 1.63)), (0.37, 0.71, 0.13))
            c2 = self.img(photo(name), v2, proj)
            c = self.mix(c, c2, self.ss(0.42, 0.58, self.noise(p, 0.18, 2.0)))
        mean = photo_mean(name)
        c = self.cmul(c, tuple(1.0 / max(1e-3, m) for m in mean))
        h = self.mul(self.lum(c), 0.5)
        if sat != 1.0:
            c = self.grade(c, sat)
        if contrast != 1.0:
            c = self.new("ShaderNodeGamma", {"Color": c, "Gamma": contrast}).outputs[0]
        c = self.cmul(c, T.hexlin(color) if isinstance(color, str) else color)
        return c, h

    def hblend(self, A, B, w, sharp=3.0, k=1.6):
        """Height-aware blend: B creeps in through the low spots of A first."""
        ca, ha = A
        cb, hb = B
        f = self.add(self.mul(self.add(w, -0.5), sharp), 0.5)
        f = self.add(f, self.mul(self.m("SUBTRACT", hb, ha), k))
        f = self.ss(0.0, 1.0, f)
        f = self.mul(f, self.ss(0.0, 0.02, w))          # exactly A where w = 0
        f = self.m("MAXIMUM", f, self.ss(0.98, 1.0, w))  # exactly B where w = 1
        return self.mix(ca, cb, f), self.lerp(ha, hb, f)

    def splat(self, image):
        uv = self.vadd(self.vscale(self.pos(), 1.0 / (2 * T.B)), (0.5, 0.5, 0.0))
        n = self.new("ShaderNodeSeparateColor", [self.img(image, uv, ext="EXTEND")])
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def finish(self, color, height=None, bump=0.3, rough=0.9):
        b = self.new("ShaderNodeBsdfPrincipled", {"Base Color": color, "Roughness": rough})
        b.inputs["Specular IOR Level"].default_value = 0.2
        if height is not None and bump > 0:
            bn = self.new("ShaderNodeBump", {"Strength": bump, "Distance": 0.05, "Height": height})
            self.set(b.inputs["Normal"], bn.outputs[0])
        self.set(self.out.inputs["Surface"], b.outputs[0])
        return self.mat


def macro(g, c, scale=0.12, amount=0.22):
    """Large-scale brightness variation so big surfaces don't look flat."""
    f = g.lerp(1 - amount, 1 + amount, g.noise(g.pos(), scale, 2.0))
    return g.mix(c, g.cmul(c, g.xyz(f, f, f)), 1.0)


# ------------------------------------------------------------------ ground
def ground_mat(sp):
    """sp = T.surface_splat(...)."""
    s1 = data_image("splat_a", [sp["nat"], sp["snow"], sp["path"]])
    s2 = data_image("splat_b", [sp["road"], sp["marks"], sp["gravel"]])
    s3 = data_image("splat_c", [sp["lot"]])
    g = G("ground")
    nat, snow, path = g.splat(s1)
    road, marks, gravel = g.splat(s2)
    lot = g.splat(s3)[0]
    pave = g.photo("concrete_pavement", 3.0, "#aaa69f", contrast=1.1, sat=0.4, two=True)
    lotc = g.photo("concrete_floor_02", 4.0, "#9f9b94", sat=0.4, two=True)
    asph = g.photo("asphalt_02", 3.5, "#4c4e52", contrast=1.2, sat=0.3, two=True)
    grass = g.photo("sparse_grass", 2.6, "#5b6440", contrast=0.9, sat=0.8, two=True)
    grass2 = g.photo("leafy_grass", 3.0, "#66654a", sat=0.8, two=True)
    dirt = g.photo("forest_ground_04", 2.6, "#6c5c49", two=True)
    grav = g.photo("gravel_ground_01", 2.6, "#8c877f", contrast=1.2, sat=0.5, two=True)
    snowc = g.photo("snow_02", 3.2, "#dfe4eb", contrast=1.6, sat=0.5, two=True)
    paint = ((0.78, 0.78, 0.74, 1.0), 0.8)
    p = g.pos()

    c = g.hblend(pave, lotc, lot, sharp=2.0)
    c = (g.mix(c[0], asph[0], road), g.lerp(c[1], asph[1], road))
    c = (g.mix(c[0], paint[0], g.mul(marks, 0.92)), c[1])
    gr = g.hblend(grass, grass2, g.noise(p, 0.09, 2.0), sharp=4.0)
    patches = g.ss(0.56, 0.7, g.noise(p, 0.07, 3.0))
    gr = g.hblend(gr, dirt, g.m("MAXIMUM", patches, path), sharp=2.5)
    c = g.hblend(c, gr, nat, sharp=2.2, k=2.0)
    c = g.hblend(c, grav, gravel, sharp=2.0)
    trod = (g.mix(snowc[0], dirt[0], g.mul(path, 0.35)), snowc[1])
    c = g.hblend(c, trod, snow, sharp=2.6, k=1.2)
    col = macro(g, c[0], 0.1, 0.16)
    return g.finish(col, c[1], bump=0.35)


# ------------------------------------------------------------------ strata
# (depth below the surface in m, sRGB colour). Pairs of close stops make the thin bands.
STRATA = [(0.0, "#4b3a2c"), (0.32, "#54412f"), (0.42, "#857563"), (1.05, "#7a6c5c"),
          (1.12, "#9a5532"), (1.3, "#8f4c2c"), (1.38, "#40444d"), (3.75, "#3a3e47"),
          (3.83, "#a88a4c"), (3.97, "#9d8146"), (4.05, "#737985"), (6.35, "#6d7380"),
          (6.43, "#2b2f37"), (6.6, "#2b2f37"), (6.68, "#9ea4ad"), (8.95, "#959ba5"),
          (9.03, "#8a4a2b"), (9.18, "#7f4428"), (9.26, "#363a43"), (12.55, "#33373f"),
          (12.63, "#a88a4c"), (12.78, "#9d8146"), (12.86, "#646a76"), (15.5, "#5f6571"),
          (15.6, "#8f8268"), (17.1, "#8a7d63"), (17.2, "#2a2e36"), (17.35, "#2a2e36"),
          (17.45, "#858b96"), (26.5, "#757b86")]
D_SPAN = 27.0


def strata_mat():
    g = G("strata")
    p = g.pos()
    d = g.attr("d")
    d = g.add(d, g.mul(g.add(g.noise(p, 0.07, 2.0), -0.5), 1.6))
    d = g.add(d, g.mul(g.add(g.noise(p, 0.3, 1.0), -0.5), 0.12))
    ramp = g.new("ShaderNodeValToRGB", [g.mul(d, 1.0 / D_SPAN)])
    cr = ramp.color_ramp
    cr.interpolation = "LINEAR"
    els = cr.elements
    for i, (dep, hx) in enumerate(STRATA):
        e = els[i] if i < 2 else els.new(dep / D_SPAN)
        e.position = dep / D_SPAN
        e.color = (*T.hexlin(hx), 1.0)
    col = ramp.outputs["Color"]
    rock = g.photo("rough_concrete", 6.0, (1.0, 1.0, 1.0), "BOX", contrast=1.3, sat=0.0)
    col = g.mix(col, g.cmul(col, rock[0]), 0.7)
    lam = g.lerp(0.965, 1.02, g.m("SINE", g.mul(d, 9.0)))           # faint laminations
    lam = g.lerp(1.0, lam, g.ss(0.3, 0.7, g.noise(p, 0.3, 2.0)))
    col = g.cmul(col, g.xyz(lam, lam, lam))
    col = macro(g, col, 0.08, 0.1)
    return g.finish(col, rock[1], bump=0.5)


# ------------------------------------------------------------------ tunnels
def tunnel_mat(zones):
    z1 = data_image("zones_a", [zones["mine"], zones["cave"], zones["metro"]])
    z2 = data_image("zones_b", [zones["shot"], zones["res"]])
    g = G("tunnel")
    mine, cave, metro = g.splat(z1)
    shot, res, _ = g.splat(z2)
    p = g.pos()
    floor = g.ss(0.45, 0.8, g.nz())
    z = g.sep(p)[2]

    rawr = g.photo("dark_rock", 2.4, "#6e5a4c", "BOX", contrast=1.1, sat=0.8)
    shotc = g.photo("rough_concrete", 2.2, "#b4b1a9", "BOX", contrast=1.3, sat=0.4)
    m_wall = g.hblend(rawr, shotc, shot, sharp=2.5)
    m_floor = g.photo("brown_mud_rocks_01", 2.4, "#7a6247", "BOX", contrast=1.1, two=True)
    cv_wall = g.photo("dark_rock", 3.0, "#57575a", "BOX", contrast=1.15, sat=0.5)
    cv_floor = g.photo("river_small_rocks", 2.2, "#4e4d4b", "BOX", contrast=1.2, sat=0.6, two=True)
    tiles = g.photo("long_white_tiles", 2.0, "#d4d4ce", "BOX", sat=0.4)
    conc = g.photo("concrete_wall_008", 3.0, "#a8a59e", "BOX", sat=0.4)
    slab = g.photo("concrete_floor_02", 3.0, "#9c9992", "BOX", sat=0.4)
    y = g.sep(p)[1]
    tile_top = g.lerp(-9.2, -3.2, g.ss(0.0, 4.0, y))          # 3 m of tiles in the station and the concourse
    tile_bot = g.lerp(-14.0, -7.2, g.ss(-2.8, -2.2, y))      # none in the train tunnel under the concourse
    band = g.mul(g.ss(-0.15, 0.15, g.m("SUBTRACT", z, tile_bot)),
                 g.m("SUBTRACT", 1.0, g.ss(-0.15, 0.15, g.m("SUBTRACT", z, tile_top))))
    mt_wall = g.hblend(conc, tiles, band, sharp=6.0)

    def surf(wall, flr):
        return g.hblend(wall, flr, floor, sharp=3.0)
    c = surf(conc, slab)                                     # stairs
    c = g.hblend(c, surf(mt_wall, slab), metro, sharp=6.0)
    c = g.hblend(c, surf(cv_wall, cv_floor), cave, sharp=2.0)
    c = g.hblend(c, surf(m_wall, m_floor), mine, sharp=2.0)
    # the oil reservoir pocket under the industrial site (back face): its plan footprint, deep down
    res_wall = g.photo("dark_rock", 2.0, "#4c4035", "BOX", contrast=1.25, sat=0.7)
    res_floor = g.photo("brown_mud_rocks_01", 2.0, "#3b3027", "BOX", contrast=1.1)
    c = g.hblend(c, surf(res_wall, res_floor), g.mul(res, g.ss(-9.3, -9.9, z)), sharp=4.0)
    col = macro(g, c[0], 0.2, 0.18)
    return g.finish(col, c[1], bump=0.6)


# ------------------------------------------------------------------ props
RECOLOR = {   # Kenney material -> muted, more natural colour (sRGB)
    "nature-kit:grass": "#4a5a34", "nature-kit:leafsDark": "#2a4032", "nature-kit:leafsGreen": "#4a6038",
    "nature-kit:stone": "#8a8f96", "nature-kit:dirt": "#6b5a4a", "nature-kit:woodBark": "#5a4030",
    "nature-kit:woodBarkDark": "#4a3427", "nature-kit:wood": "#7a5a3e", "nature-kit:woodDark": "#5e4430",
    "nature-kit:woodInner": "#b59a78", "nature-kit:colorRed": "#9c3a2a", "nature-kit:colorTan": "#b08a64",
    "nature-kit:colorYellow": "#c9a040", "nature-kit:_defaultMat": "#8b8f95",
    "furniture-kit:wood": "#a07a58", "furniture-kit:woodDark": "#7a5a40", "furniture-kit:carpet": "#7a3a34",
    "furniture-kit:carpetDarker": "#5a2c28", "furniture-kit:plant": "#3c6a40", "furniture-kit:metal": "#a9b0b4",
    "furniture-kit:metalMedium": "#6a7274", "furniture-kit:metalDark": "#454b4d",
}
SNOW = T.hexlin("#e4e9f0")


def restyle(mat):
    """Mute a prop material and give it a little grime and snow (vertex attribute `snow`)."""
    if mat is None or mat.get("styled") or not mat.use_nodes:
        return
    mat["styled"] = True
    g = G.on(mat)
    b = next((n for n in g.nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if b is None:
        return
    if mat.name in RECOLOR:
        b.inputs["Base Color"].default_value = (*T.hexlin(RECOLOR[mat.name]), 1.0)
    sock = b.inputs["Base Color"]
    src = sock.links[0].from_socket if sock.is_linked else tuple(sock.default_value)
    if sock.is_linked:
        g.nt.links.remove(sock.links[0])
    p = g.pos()
    c = g.grade(src if isinstance(src, bpy.types.NodeSocket) else g.mix(src, src, 0.0), sat=0.78, val=0.95)
    grime = g.lerp(0.84, 1.06, g.noise(p, 1.6, 4.0))
    c = g.cmul(c, g.xyz(grime, grime, grime))
    snowf = g.mul(g.attr("snow"), g.ss(0.42, 0.7, g.nz()))
    snowf = g.mul(snowf, g.lerp(0.6, 1.3, g.noise(p, 2.5, 2.0)))
    c = g.mix(c, (*SNOW, 1.0), g.m("MINIMUM", snowf, 1.0))
    g.set(sock, c)
    if mat.name == "city-kit-commercial:colormap":
        night_windows(g, b)
    b.inputs["Metallic"].default_value = min(b.inputs["Metallic"].default_value, 0.3)
    b.inputs["Specular IOR Level"].default_value = 0.25


def night_windows(g, b):
    """Kenney city buildings: the glass cells of the colour atlas (the two blue columns) glow at night,
    some windows warm, some cool, some dark."""
    uv = g.sep(g.new("ShaderNodeUVMap").outputs[0])
    glass = g.mul(g.mul(g.ss(0.495, 0.505, uv[0]), g.ss(0.755, 0.745, uv[0])),
                  g.mul(g.ss(0.495, 0.505, uv[1]), g.ss(0.755, 0.745, uv[1])))
    p = g.pos()
    cell = g.new("ShaderNodeTexWhiteNoise", {0: g.vscale(g.new("ShaderNodeVectorMath", {0: g.vscale(p, 1.7)},
                                                                 operation="FLOOR").outputs[0], 1.0)},
                 noise_dimensions="3D")
    lit = g.ss(0.38, 0.42, cell.outputs["Value"])
    warm = g.mix((1.0, 0.62, 0.3, 1.0), (0.75, 0.85, 1.0, 1.0), g.ss(0.9, 0.93, cell.outputs["Value"]))
    g.set(b.inputs["Emission Color"], warm)
    g.set(b.inputs["Emission Strength"], g.mul(g.mul(glass, lit), 0.9))


def container_mat(name, color):
    """Shipping container steel: corrugated photo texture, vertical rust streaks running down from the
    roof, darker grime along the bottom, snow on top like the other props."""
    g = G(name)
    c = g.photo("corrugated_iron_02", 1.1, color, "BOX", contrast=1.45, sat=1.0)
    p = g.pos()
    stretched = g.new("ShaderNodeVectorMath", {0: p, 1: (4.0, 4.0, 0.22)}, operation="MULTIPLY").outputs[0]
    rust = g.mul(g.ss(0.52, 0.72, g.noise(stretched, 1.6, 4.0)), 0.6)
    col = g.mix(c[0], (*T.hexlin("#6a3f26"), 1.0), rust)
    spots = g.ss(0.62, 0.7, g.noise(p, 3.5, 3.0))
    col = g.mix(col, (*T.hexlin("#5a3420"), 1.0), g.mul(spots, 0.7))
    snowf = g.mul(g.attr("snow"), g.ss(0.3, 0.65, g.nz()))
    col = g.mix(col, (*SNOW, 1.0), g.m("MINIMUM", snowf, 1.0))
    m = g.finish(col, c[1], bump=0.9)
    m["styled"] = True
    return m


def crystal_mat():
    """Ice crystals: glowing, with every flat facet a different shade (reads as refraction once baked)
    and a little cloudiness inside."""
    g = G("crystal")
    nrm = g.geo().outputs["Normal"]
    d = g.new("ShaderNodeVectorMath", [nrm, (0.55, 0.35, 0.76)], operation="DOT_PRODUCT").outputs["Value"]
    f = g.m("ABSOLUTE", d)
    cloud = g.lerp(0.65, 1.15, g.noise(g.pos(), 7.0, 3.0))
    col = g.mix((*T.hexlin("#2c78b4"), 1.0), (*T.hexlin("#e6f8ff"), 1.0), g.m("MINIMUM", g.mul(f, cloud), 1.0))
    em = g.new("ShaderNodeEmission", {"Color": col, "Strength": 2.0})
    g.nt.links.new(em.outputs[0], g.out.inputs["Surface"])
    g.mat["styled"] = True
    return g.mat


def rock_mat(name, color, tex, scale=1.6, contrast=1.15, sat=0.6):
    """Prop material from a photo texture (box-mapped), with snow on top like the other props."""
    g = G(name)
    c = g.photo(tex, scale, color, "BOX", contrast=contrast, sat=sat)
    p = g.pos()
    snowf = g.mul(g.attr("snow"), g.ss(0.3, 0.65, g.nz()))
    snowf = g.mul(snowf, g.lerp(0.7, 1.3, g.noise(p, 2.0, 2.0)))
    col = g.mix(c[0], (*SNOW, 1.0), g.m("MINIMUM", snowf, 1.0))
    m = g.finish(col, c[1], bump=0.6)
    m["styled"] = True
    return m


def cave_floor_mat():
    """Uneven cave floor: river stones and mud, darker and cooler where water collects (`wet`)."""
    g = G("cave_floor")
    p = g.pos()
    a = g.photo("river_small_rocks", 2.0, "#5d5a55", "BOX", contrast=1.25, sat=0.6, two=True)
    b = g.photo("brown_mud_rocks_01", 2.4, "#5f5246", "BOX", contrast=1.15, sat=0.7, two=True)
    c = g.hblend(a, b, g.noise(p, 0.25, 2.0), sharp=3.0)
    col = g.mix(c[0], g.cmul(c[0], T.hexlin("#8c96a4")), g.mul(g.attr("wet"), 0.9))
    col = macro(g, col, 0.3, 0.15)
    m = g.finish(col, c[1], bump=0.8)
    m["styled"] = True
    return m


def water_mat(name="water", dark="#1f2a31", light="#7f909c", amount=0.45):
    """Dark water with faint ripple highlights (the bake is diffuse only, so fake the sheen)."""
    g = G(name)
    p = g.pos()
    x, y, z = g.sep(p)
    w = g.new("ShaderNodeTexWave", {"Vector": p, "Scale": 5.0, "Distortion": 12.0, "Detail": 4.0,
                                    "Detail Scale": 2.0}, wave_type="BANDS", bands_direction="X").outputs["Fac"]
    hi = g.mul(g.ss(0.9, 0.99, w), g.ss(0.35, 0.65, g.noise(p, 1.2, 2.0)))
    col = g.mix((*T.hexlin(dark), 1.0), (*T.hexlin(light), 1.0), g.mul(hi, amount))
    m = g.finish(col, None, rough=0.1)
    m["styled"] = True
    return m
