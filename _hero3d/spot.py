"""Spot robot for the hero render: URDF meshes (spot_description, MIT) rigged with
empties at the URDF joint origins, animated with a procedural trot (2-link IK)."""
import math
import os

import bpy

SPOT_DIR = os.path.expanduser(
    "~/colcon_workspaces/inspection_ws/src/spot_description-main/spot_description/meshes/base/visual")

# URDF joint origins (spot_macro.xacro / accessories.urdf.xacro)
HIP_X = {"front_left": (0.29785, 0.055), "front_right": (0.29785, -0.055),
         "rear_left": (-0.29785, 0.055), "rear_right": (-0.29785, -0.055)}
HIP_Y_OFF = 0.110945
KNEE = (0.025, -0.3205)     # (x, z) in the upper-leg frame
FOOT = (0.0, -0.3365)       # (x, z) in the lower-leg frame
FOOT_R = 0.036              # foot collision sphere radius
BODY_Z = 0.55               # nominal hip-joint height above the ground


def _import_obj(name):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=os.path.join(SPOT_DIR, name + ".obj"),
                          forward_axis="Y", up_axis="Z")
    new = [o for o in bpy.data.objects if o not in before]
    if len(new) > 1:  # join multi-object OBJs
        bpy.ops.object.select_all(action="DESELECT")
        for o in new:
            o.select_set(True)
        bpy.context.view_layer.objects.active = new[0]
        bpy.ops.object.join()
        new = [bpy.context.view_layer.objects.active]
    ob = new[0]
    ob.name = "spot_" + name
    return ob


def _empty(name, parent=None, loc=(0, 0, 0)):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.05
    bpy.context.scene.collection.objects.link(e)
    if parent:
        e.parent = parent
    e.location = loc
    return e


def _materials():
    yellow = bpy.data.materials.new("spot_yellow")
    yellow.use_nodes = True
    b = yellow.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.93, 0.62, 0.08, 1)
    b.inputs["Roughness"].default_value = 0.42
    black = bpy.data.materials.new("spot_black")
    black.use_nodes = True
    b = black.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.025, 0.025, 0.028, 1)
    b.inputs["Roughness"].default_value = 0.5
    grey = bpy.data.materials.new("spot_grey")
    grey.use_nodes = True
    b = grey.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.2, 0.21, 0.22, 1)
    b.inputs["Roughness"].default_value = 0.45
    b.inputs["Metallic"].default_value = 0.6
    return yellow, black, grey


def _restyle(ob, yellow, black, grey):
    for i, slot in enumerate(ob.material_slots):
        n = (slot.material.name if slot.material else "").lower()
        if "wrap" in n:
            ob.material_slots[i].material = yellow
        elif "black" in n or not n:
            ob.material_slots[i].material = black
        else:
            ob.material_slots[i].material = grey
    if not ob.material_slots:
        ob.data.materials.append(grey)


def build_spot():
    """Returns (root, legs) where legs[name] = (hip_y_empty, knee_empty)."""
    yellow, black, grey = _materials()
    root = _empty("spot_root")
    body = _empty("spot_body", root)
    ob = _import_obj("body")
    ob.parent = body
    _restyle(ob, yellow, black, grey)
    legs = {}
    for leg, (x, y) in HIP_X.items():
        hipx = _empty(f"{leg}_hip_x", body, (x, y, 0))
        hip = _import_obj(f"{leg}_hip")
        hip.parent = hipx
        _restyle(hip, yellow, black, grey)
        side = 1 if "left" in leg else -1
        hipy = _empty(f"{leg}_hip_y", hipx, (0, side * HIP_Y_OFF, 0))
        up = _import_obj(f"{leg}_upper_leg")
        up.parent = hipy
        _restyle(up, yellow, black, grey)
        knee = _empty(f"{leg}_knee", hipy, (KNEE[0], 0, KNEE[1]))
        lo = _import_obj(f"{leg}_lower_leg")
        lo.parent = knee
        _restyle(lo, yellow, black, grey)
        legs[leg] = (hipy, knee)
    # Payload: pack + lidar mount + VLP-16 (as on the lab's Spot)
    pack = _empty("pack_mount", body, (-0.019986, 0, 0.093662))
    for n in ("pack_top", "pack_body"):
        o = _import_obj(n)
        o.parent = pack
        o.data.materials.clear()
        o.data.materials.append(black if n == "pack_body" else grey)
    lid = _empty("lidar_mount", pack, (0.015, 0, 0.149285))
    for n in ("lidar_mount", "velo"):
        o = _import_obj(n)
        o.parent = lid
        o.data.materials.clear()
        o.data.materials.append(grey if n == "velo" else black)
    return root, body, legs


# ---------- trot gait ----------
LA = math.hypot(*KNEE)
LB = math.hypot(*FOOT)
ALPHA_A = math.atan2(KNEE[1], KNEE[0])
ALPHA_B = math.atan2(FOOT[1], FOOT[0])


def leg_ik(fx, fz):
    """Foot target (x, z) relative to the hip_y joint -> (hip_y, knee) in URDF sign
    convention (positive rotation about +Y). Knees bend backwards like Spot's."""
    d = min(math.hypot(fx, fz), LA + LB - 1e-4)
    c = (d * d - LA * LA - LB * LB) / (2 * LA * LB)
    c = max(-1.0, min(1.0, c))
    best = None
    for delta in (math.acos(c), -math.acos(c)):
        a1 = math.atan2(fz, fx) - math.atan2(LB * math.sin(delta), LA + LB * math.cos(delta))
        a2 = a1 + delta
        phi1 = a1 - ALPHA_A
        phi2 = a2 - ALPHA_B - phi1
        hy, kn = -phi1, -phi2
        if kn < 0 and (best is None or abs(hy) < abs(best[0])):
            best = (hy, kn)
    return best


def animate_trot(body, legs, frames, fps, speed, freq, x_of_frame,
                 swing_h=0.11, phase_shift=0.0):
    """Keyframes every frame: root/body x via x_of_frame, legs via IK."""
    stride = speed / freq          # world distance per gait cycle
    half = stride / 4.0            # stance foot travels +-half relative to the hip
    offsets = {"front_left": 0.0, "rear_right": 0.0, "front_right": 0.5, "rear_left": 0.5}
    for f in range(frames):
        t = f / fps
        ph0 = (t * freq + phase_shift) % 1.0
        body.location = (x_of_frame(f), 0, BODY_Z + 0.012 * math.cos(4 * math.pi * ph0))
        body.rotation_euler = (0, 0.012 * math.sin(2 * math.pi * ph0), 0)
        body.keyframe_insert("location", frame=f)
        body.keyframe_insert("rotation_euler", frame=f)
        for leg, (hipy, knee) in legs.items():
            ph = (ph0 + offsets[leg]) % 1.0
            if ph < 0.5:            # stance: foot slides back at body speed
                u = ph / 0.5
                fx = half - 2 * half * u
                lift = 0.0
            else:                   # swing: smooth forward with an arc
                u = (ph - 0.5) / 0.5
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                fx = -half + 2 * half * s
                lift = swing_h * math.sin(math.pi * u) ** 1.2
            fz = -(BODY_Z - FOOT_R) + lift
            hy, kn = leg_ik(fx + 0.02, fz)
            hipy.rotation_euler = (0, hy, 0)
            knee.rotation_euler = (0, kn, 0)
            hipy.keyframe_insert("rotation_euler", frame=f)
            knee.keyframe_insert("rotation_euler", frame=f)
