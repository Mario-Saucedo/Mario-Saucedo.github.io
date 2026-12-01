"""Light baking: every static mesh gets its lighting (sun, sky, lamps, bounce light, soft shadows)
baked by Cycles into a texture atlas, so the browser only has to draw unlit textured meshes.

Groups (one mesh + one 4K atlas each):
  terrain_top   ground surface, planar UVs from above
  terrain_face  the four outer cut faces, one quadrant each
  terrain_cut   tunnel interiors (smart UV project)
  props_top / props_under   everything placed on / below the surface
"""
import math
import os

import bmesh
import bpy
import numpy as np

import terrain as T


# ------------------------------------------------------------------ UVs
def _uv_layer(ob):
    me = ob.data
    keep = me.uv_layers.active.name if me.uv_layers else None
    uv = me.uv_layers.new(name="bake")
    me.uv_layers.active = uv
    if keep:
        me.uv_layers[keep].active_render = True
    return uv


def uv_top(ob):
    uv = _uv_layer(ob)
    me = ob.data
    for poly in me.polygons:
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = ((co.x + T.B) / (2 * T.B), (co.y + T.B) / (2 * T.B))


H_FACE = T.BZ + 2.5   # height range covered by each face quadrant (relief tops out below +2.5)


def uv_faces(ob):
    """Front, right, back, left cut faces into the four quadrants, as seen from outside."""
    uv = _uv_layer(ob)
    me = ob.data
    pad = 0.004
    s = (0.5 - 2 * pad) / (2 * T.B)

    for poly in me.polygons:
        n = poly.normal
        if abs(n.y) > abs(n.x):
            q, side = ((0, 0), "front") if n.y < 0 else ((0, 1), "back")
        else:
            q, side = ((1, 0), "right") if n.x > 0 else ((1, 1), "left")
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            h = {"front": co.x + T.B, "right": co.y + T.B, "back": T.B - co.x, "left": T.B - co.y}[side]
            uv.data[li].uv = (q[0] * 0.5 + pad + h * s, q[1] * 0.5 + pad + (co.z + T.BZ) * s)


def uv_smart(ob, margin=0.0005, angle=80):
    _uv_layer(ob)
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin_method="FRACTION", margin=margin,
                            shape_method="CONCAVE")
    bpy.ops.object.mode_set(mode="OBJECT")


# ------------------------------------------------------------------ lighting
def setup_cycles(samples):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == "OPTIX"
    sc.cycles.device = "GPU"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 6
    sc.cycles.diffuse_bounces = 4
    sc.cycles.glossy_bounces = 1
    sc.cycles.caustics_reflective = sc.cycles.caustics_refractive = False
    sc.cycles.sample_clamp_indirect = 6.0
    sc.view_settings.view_transform = "Standard"


SKY, SKY_STRENGTH = "#47577a", 1.4          # night: deep blue sky light
MOON, MOON_ENERGY = "#c4cfff", 1.8          # moonlight, from where the sun used to be (front-right, high)


def setup_lights(lamps):
    """Clear night: a deep blue sky, a cool moon from the front-right, and every lamp doing the real work."""
    sc = bpy.context.scene
    w = bpy.data.worlds.new("sky")
    sc.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    bg.inputs["Color"].default_value = (*T.hexlin(SKY), 1)
    bg.inputs["Strength"].default_value = SKY_STRENGTH
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sc.collection.objects.link(sun)
    sun.data.energy = MOON_ENERGY
    sun.data.angle = math.radians(1.5)
    sun.data.color = T.hexlin(MOON)
    d = (0.45, -0.62, 0.78)          # direction toward the moon: front-right, high
    from mathutils import Vector
    sun.rotation_euler = (-Vector(d)).to_track_quat("-Z", "Y").to_euler()
    for i, (p, col, watts, radius) in enumerate(lamps):
        L = bpy.data.objects.new(f"lamp{i}", bpy.data.lights.new(f"lamp{i}", "POINT"))
        L.data.energy = watts
        L.data.color = col
        L.data.shadow_soft_size = radius
        L.location = p
        sc.collection.objects.link(L)


# ------------------------------------------------------------------ bake
def bake_group(ob, size, margin=12):
    img = bpy.data.images.new("bake_" + ob.name, size, size, alpha=False, float_buffer=True)
    for slot in ob.material_slots:
        m = slot.material
        if m is None or not m.use_nodes:
            continue
        nd = m.node_tree.nodes.get("__bake")
        if nd is None:
            nd = m.node_tree.nodes.new("ShaderNodeTexImage")
            nd.name = "__bake"
        nd.image = img
        for n in m.node_tree.nodes:
            n.select = False
        nd.select = True
        m.node_tree.nodes.active = nd
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bk = bpy.context.scene.render.bake
    bk.use_pass_direct = bk.use_pass_indirect = bk.use_pass_color = True
    bk.use_pass_diffuse = bk.use_pass_emit = True
    bk.use_pass_glossy = bk.use_pass_transmission = False
    bk.margin, bk.margin_type, bk.use_clear, bk.target = margin, "EXTEND", True, "IMAGE_TEXTURES"
    bpy.ops.object.bake(type="COMBINED")
    return img


def tonemap(rgb, exposure):
    """Soft filmic shoulder (keeps lamp glow from clipping hard), slight desaturation, sRGB."""
    x = np.maximum(rgb * exposure, 0.0)
    y = x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14)       # ACES fit (Narkowicz)
    y = np.clip(y, 0.0, 1.0)
    lum = (y * np.array([0.2126, 0.7152, 0.0722])).sum(-1, keepdims=True)
    y = lum + (y - lum) * 0.92
    y = np.clip(y, 0.0, 1.0)
    return np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(y, 1 / 2.4) - 0.055)


def denoise(px, mask_rgb_valid=None):
    """Light 3x3 bilateral-ish smoothing to tame residual bake noise."""
    k = np.zeros_like(px)
    wsum = np.zeros(px.shape[:2] + (1,))
    lum = px.mean(-1, keepdims=True)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            sh = np.roll(np.roll(px, dy, 0), dx, 1)
            sl = np.roll(np.roll(lum, dy, 0), dx, 1)
            w = np.exp(-((sl - lum) ** 2) / (2 * (0.08 + 0.15 * lum) ** 2)) * (1.0 if dx == dy == 0 else 0.6)
            k += sh * w
            wsum += w
    return k / wsum


def save_webp(img, path, exposure, quality=80, smooth=True):
    n = img.size[0]
    px = np.empty(n * n * 4, np.float32)
    img.pixels.foreach_get(px)
    rgb = px.reshape(n, n, 4)[..., :3].astype(np.float64)
    if smooth:
        rgb = denoise(rgb)
    out = tonemap(rgb, exposure)
    o = bpy.data.images.new(os.path.basename(path).split(".")[0], n, n, alpha=False)
    o.colorspace_settings.name = "sRGB"
    full = np.ones((n, n, 4), np.float32)
    full[..., :3] = out
    o.pixels.foreach_set(full.ravel())
    o.file_format = "WEBP"
    o.filepath_raw = path
    o.save(filepath=path, quality=quality)
    o.source = "FILE"
    o.reload()
    return o


def final_material(ob, image):
    """Replace all slots by one textured material carrying the baked atlas."""
    m = bpy.data.materials.new("baked_" + ob.name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = image
    nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 1.0
    me = ob.data
    me.materials.clear()
    me.materials.append(m)
    for name in [u.name for u in me.uv_layers if u.name != "bake"]:
        me.uv_layers.remove(me.uv_layers[name])
    me.uv_layers["bake"].active = me.uv_layers["bake"].active_render = True
    for a in [a.name for a in me.attributes if a.name in ("snow", "d")]:
        me.attributes.remove(me.attributes[a])
    # vertex colours from the Kenney imports would be exported too and tint the texture
    for a in list(me.color_attributes):
        me.color_attributes.remove(a)
    return m


def delete_faces(ob, keep):
    """Remove faces where keep(poly) is False (e.g. the hidden bottom of the block)."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    dead = [f for f in bm.faces if not keep(f)]
    bmesh.ops.delete(bm, geom=dead, context="FACES")
    bm.to_mesh(ob.data)
    bm.free()
