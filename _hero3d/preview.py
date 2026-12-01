"""Render hero3d/world.glb the way the browser shows it (unlit baked textures), for checking.

  blender -b --factory-startup --python preview.py -- GLB OUT.png [az el dist tx ty tz] [size]
az/el in degrees (Blender axes), target in Blender coordinates."""
import math
import sys

import bpy
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
glb, out = a[0], a[1]
az, el, dist, tx, ty, tz = (float(v) for v in (a[2:8] if len(a) >= 8 else (-50, 32, 120, 0, 0, -5)))
size = int(a[8]) if len(a) > 8 else 1000
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
for m in bpy.data.materials:
    if not m.use_nodes:
        continue
    nt = m.node_tree
    b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    o = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if b is None or o is None or not b.inputs["Base Color"].is_linked:
        continue
    e = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(b.inputs["Base Color"].links[0].from_socket, e.inputs["Color"])
    nt.links.new(e.outputs[0], o.inputs["Surface"])
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE_NEXT"
sc.view_settings.view_transform = "Standard"
sc.render.resolution_x = sc.render.resolution_y = size
sc.render.film_transparent = True
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
sc.camera = cam
d = Vector((math.cos(math.radians(el)) * math.cos(math.radians(az)),
            math.cos(math.radians(el)) * math.sin(math.radians(az)), math.sin(math.radians(el))))
t = Vector((tx, ty, tz))
cam.location = t + d * dist
cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
cam.data.lens = 50
cam.data.clip_end = 1000
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
