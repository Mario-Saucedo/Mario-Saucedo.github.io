"""Low-poly building blocks: bmesh primitives, cached materials, collections."""
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

_MATS = {}


def col(name, parent=None):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(c)
    return c


def mat(name, color, rough=0.8, metal=0.0, emit=None, emit_strength=0.0, alpha=None):
    key = name
    if key in _MATS:
        return _MATS[key]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit is not None:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = emit_strength
    if alpha is not None:
        b.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
    _MATS[key] = m
    return m


def emission_mat(name, color, strength=1.0):
    if name in _MATS:
        return _MATS[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*color, 1)
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs[0], out.inputs[0])
    _MATS[name] = m
    return m


def _obj(name, bm, material, collection, loc=(0, 0, 0), rot_z=0.0, smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    if material is not None:
        me.materials.append(material)
    ob.location = loc
    ob.rotation_euler = (0, 0, rot_z)
    collection.objects.link(ob)
    return ob


def box(name, size, loc, material, collection, rot_z=0.0, bevel=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=bm.edges[:] + bm.verts[:], offset=bevel, segments=1, affect="EDGES")
    return _obj(name, bm, material, collection, loc, rot_z)


def cyl(name, r, h, loc, material, collection, segs=12, r2=None, rot=None, smooth=False):
    """Cylinder/cone standing on loc (base at loc z)."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs,
                          radius1=r, radius2=r if r2 is None else r2, depth=h,
                          matrix=Matrix.Translation((0, 0, h / 2)))
    ob = _obj(name, bm, material, collection, loc, smooth=smooth)
    if rot is not None:
        ob.rotation_euler = rot
    return ob


def ico(name, r, loc, material, collection, subdiv=1, squash=(1, 1, 1), jitter=0.0, seed=0, smooth=False):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=r)
    if jitter:
        rnd = random.Random(seed)
        for v in bm.verts:
            v.co *= 1.0 + rnd.uniform(-jitter, jitter)
    bmesh.ops.scale(bm, vec=Vector(squash), verts=bm.verts)
    return _obj(name, bm, material, collection, loc, smooth=smooth)


def rock_wall(name, x0, x1, y, h, material, collection, seed=0, depth=1.2, rough=0.5, res=0.6):
    """Irregular vertical rock face (facing +y) from x0..x1, height h."""
    rnd = random.Random(seed)
    nx = max(2, int((x1 - x0) / res))
    nz = max(2, int(h / res))
    bm = bmesh.new()
    grid = []
    for i in range(nx + 1):
        row = []
        for k in range(nz + 1):
            x = x0 + (x1 - x0) * i / nx
            z = h * k / nz
            dy = rnd.uniform(-rough, rough) + 0.35 * math.sin(x * 0.9 + seed) * rough
            row.append(bm.verts.new((x, y + dy, z)))
        grid.append(row)
    for i in range(nx):
        for k in range(nz):
            bm.faces.new((grid[i][k], grid[i][k + 1], grid[i + 1][k + 1], grid[i + 1][k]))
    # thickness so it casts shadows / looks solid from the side
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=depth)
    return _obj(name, bm, material, collection)


def invisible(ob):
    """Shadow caster the camera never sees (roofs/front walls of indoor sections)."""
    ob.visible_camera = False
    ob.visible_glossy = False
    ob.visible_diffuse = False
    return ob
