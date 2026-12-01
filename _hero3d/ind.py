"""Industrial detail kit: smooth swept pipes with real bends and flanges, round-tube handrails with
kick plates, caged ladders, LED light poles, flood lights, valves with handwheels, H-section steel.

Everything is smooth shaded with sharp edges kept by angle, so the Cycles bake gives round pipes
soft highlights instead of facets (after the industrial props on aakapatel.com)."""
import math

import bmesh
import bpy
from mathutils import Vector

import kit

Z = Vector((0, 0, 1))


# ------------------------------------------------------------------ mesh helpers
def finish(ob, deg=40.0):
    """Smooth shading, keeping edges sharper than `deg` (caps, box corners) crisp."""
    me = ob.data
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(deg))
    return ob


def _new(name, bm, material, C):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material)
    ob = bpy.data.objects.new(name, me)
    C.objects.link(ob)
    return finish(ob)


def scyl(name, r, h, loc, material, C, segs=24, r2=None, axis=None):
    """Smooth cylinder standing on loc, along +z or along `axis` (a direction vector)."""
    ob = kit.cyl(name, r, h, loc, material, C, segs=segs, r2=r2)
    if axis is not None:
        ob.rotation_euler = Z.rotation_difference(Vector(axis).normalized()).to_euler()
    return finish(ob)


def fillet(pts, rb, n=7):
    """Round every corner of a polyline with a bend of radius ~rb (quadratic Bezier through the corner)."""
    P = [Vector(p) for p in pts]
    if len(P) < 3 or rb <= 0:
        return P
    out = [P[0]]
    for i in range(1, len(P) - 1):
        a, b, c = P[i - 1], P[i], P[i + 1]
        d1, d2 = (b - a), (c - b)
        l1, l2 = d1.length, d2.length
        d1.normalize()
        d2.normalize()
        ang = d1.angle(d2, 0.0)
        if ang < 1e-3:
            out.append(b)
            continue
        t = min(rb * math.tan(ang / 2), l1 * 0.48, l2 * 0.48)
        p0, p1 = b - d1 * t, b + d2 * t
        for k in range(n + 1):
            s = k / n
            out.append((1 - s) ** 2 * p0 + 2 * (1 - s) * s * b + s * s * p1)
    out.append(P[-1])
    clean = [out[0]]
    for p in out[1:]:
        if (p - clean[-1]).length > 1e-4:
            clean.append(p)
    return clean


def sweep(name, pts, profile, material, C, closed=False, caps=True):
    """Sweep a 2D profile [(u, v)] along a path (parallel-transport frames). For a horizontal path
    u is horizontal (left of travel) and v points down."""
    P = [Vector(p) for p in pts]
    n = len(P)
    T = []
    for i in range(n):
        if closed:
            t = P[(i + 1) % n] - P[i - 1]
        else:
            t = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]
        T.append(t.normalized())
    up = Z if abs(T[0].z) < 0.9 else Vector((1, 0, 0))
    nrm = T[0].cross(up).normalized()
    bm = bmesh.new()
    rings = []
    for i in range(n):
        if i:
            nrm = T[i - 1].rotation_difference(T[i]) @ nrm
            nrm = (nrm - T[i] * nrm.dot(T[i])).normalized()
        b = T[i].cross(nrm)
        rings.append([bm.verts.new(P[i] + nrm * u + b * v) for u, v in profile])
    k = len(profile)
    for i in range(n if closed else n - 1):
        A, B_ = rings[i], rings[(i + 1) % n]
        for j in range(k):
            bm.faces.new((A[j], A[(j + 1) % k], B_[(j + 1) % k], B_[j]))
    if caps and not closed:
        bm.faces.new(rings[0])
        bm.faces.new(list(reversed(rings[-1])))
    return _new(name, bm, material, C)


def circle(r, segs=14):
    return [(r * math.cos(2 * math.pi * k / segs), r * math.sin(2 * math.pi * k / segs)) for k in range(segs)]


def tube(name, pts, r, material, C, bend=None, segs=14, closed=False):
    """Round tube along a polyline, corners bent with radius `bend` (default 2.5 r)."""
    path = list(pts) if closed else fillet(pts, 2.5 * r if bend is None else bend)
    return sweep(name, path, circle(r, segs), material, C, closed=closed)


def ring_pts(c, r, z, a0=0.0, a1=2 * math.pi, n=48):
    """Points on a horizontal arc (radians, counter-clockwise from +x)."""
    return [(c[0] + r * math.cos(a0 + (a1 - a0) * k / n), c[1] + r * math.sin(a0 + (a1 - a0) * k / n), z)
            for k in range(n + 1)]


def _along(pts, step):
    """Post positions: a short polyline keeps its corners and splits each leg into <= `step` pieces;
    a sampled curve (8+ points) is resampled evenly every ~`step` metres."""
    P = [Vector(p) for p in pts]
    seg = [(b - a).length for a, b in zip(P, P[1:])]
    if len(P) < 8:
        out = [P[0]]
        for (a, b), L in zip(zip(P, P[1:]), seg):
            n = max(1, math.ceil(L / step - 1e-6))
            out += [a + (b - a) * (k / n) for k in range(1, n + 1)]
        return out
    total = sum(seg)
    n = max(1, round(total / step))
    out, acc, i = [P[0]], 0.0, 0
    for k in range(1, n + 1):
        target = total * k / n
        while i < len(seg) - 1 and acc + seg[i] < target:
            acc += seg[i]
            i += 1
        f = (target - acc) / seg[i] if seg[i] > 0 else 0.0
        out.append(P[i] + (P[i + 1] - P[i]) * min(1.0, f))
    return out


# ------------------------------------------------------------------ assemblies
def railing(name, pts, material, C, h=1.1, post=1.2, r=0.024, kick=None, mid=True, closed=False):
    """Handrail along a path (at its floor height): round posts, top and mid rails, toe board."""
    P = [Vector(p) for p in pts]
    if closed and (P[0] - P[-1]).length < 1e-4:
        P = P[:-1]
    obs = []
    posts = _along(P + [P[0]] if closed else P, post)
    for p in (posts[:-1] if closed else posts):
        obs.append(scyl(name + "_post", r, h, p, material, C, segs=10))
    for f in ((1.0, 0.5) if mid else (1.0,)):
        rail = [p + Vector((0, 0, h * f)) for p in P]
        obs.append(tube(name + "_rail", rail, r if f == 1.0 else r * 0.8, material, C, bend=0.12, segs=10,
                        closed=closed))
    if kick is not None:                                           # toe board: a thin band on the floor
        path = P if closed else fillet(P, 0.1)
        obs.append(sweep(name + "_kick", path, [(-0.006, -0.01), (0.006, -0.01), (0.006, -0.11), (-0.006, -0.11)],
                         kick, C, closed=closed))
    return obs


def ladder(name, base, top_z, out, material, C, w=0.46, cage=True, over=1.05):
    """Fixed ladder against a wall: `base` = foot (x, y, z) on the wall, `out` = horizontal direction away
    from the wall. Rails run `over` m past the landing; a safety cage above 2.2 m."""
    base, out = Vector(base), Vector(out).normalized()
    side = out.cross(Z).normalized()
    foot = base + out * 0.18
    z1 = top_z + over
    obs = []
    for s in (-1, 1):
        a = foot + side * (s * w / 2)
        obs.append(tube(name + "_rail", [a, Vector((a.x, a.y, z1))], 0.024, material, C, segs=10))
    k = 1
    while base.z + 0.3 * k < top_z + 0.05:
        z = base.z + 0.3 * k
        obs.append(tube(name + "_rung", [foot - side * (w / 2) + Vector((0, 0, z - foot.z)),
                                         foot + side * (w / 2) + Vector((0, 0, z - foot.z))], 0.014, material, C,
                        segs=8))
        k += 1
    if cage and z1 - base.z > 2.6:
        R = 0.36
        c = foot + out * (R - 0.05)
        hoops = []
        z = base.z + 2.2
        while z < z1 + 0.01:
            arc = [c + side * (R * math.cos(a)) + out * (R * math.sin(a)) + Vector((0, 0, z - c.z))
                   for a in [math.pi * k / 14 - 0.0 for k in range(15)]]
            arc = [foot + side * (w / 2) + Vector((0, 0, z - foot.z))] + arc[1:-1] + \
                  [foot - side * (w / 2) + Vector((0, 0, z - foot.z))]
            obs.append(tube(name + "_hoop", arc, 0.018, material, C, bend=0.05, segs=8))
            hoops.append(z)
            z += 0.9
        if len(hoops) > 1:
            for a in (0.35, math.pi / 2, math.pi - 0.35):
                p = c + side * (R * math.cos(a)) + out * (R * math.sin(a))
                obs.append(tube(name + "_strap", [Vector((p.x, p.y, hoops[0])), Vector((p.x, p.y, hoops[-1]))],
                                0.014, material, C, segs=6))
    return obs


def pole(name, x, y, z, yaw, M, C, h=5.2, arm=1.3, double=False):
    """LED street / yard light: base plate, tapered round pole, bent outreach arm, flat luminaire.
    Returns (objects, list of lamp positions under the heads). M: dict with pole, head, lens materials."""
    obs = [scyl(name + "_base", 0.2, 0.06, (x, y, z), M["pole"], C, segs=20),
           scyl(name + "_pole", 0.085, h, (x, y, z + 0.06), M["pole"], C, segs=18, r2=0.05)]
    lamps = []
    for d in ((yaw, yaw + math.pi) if double else (yaw,)):
        dx, dy = math.cos(d), math.sin(d)
        tip = Vector((x + dx * arm, y + dy * arm, z + h + 0.28))
        obs.append(tube(name + "_arm", [(x, y, z + h - 0.45), (x, y, z + h + 0.05), tip], 0.042, M["pole"], C,
                        bend=0.45, segs=12))
        hx, hy = x + dx * (arm + 0.22), y + dy * (arm + 0.22)
        head = kit.box(name + "_head", (0.62, 0.24, 0.09), (hx, hy, tip.z), M["head"], C, rot_z=d, bevel=0.03)
        lens = kit.box(name + "_lens", (0.5, 0.17, 0.012), (hx, hy, tip.z - 0.05), M["lens"], C, rot_z=d)
        obs += [finish(head), lens]
        lamps.append((hx, hy, tip.z - 0.35))
    return obs, lamps


def floodlight(name, p, yaw, tilt, M, C, size=0.42):
    """Rectangular flood light on a bracket, aimed along yaw and tilted down by `tilt` (radians).
    Returns (objects, lamp position in front of the glass)."""
    p = Vector(p)
    d = Vector((math.cos(yaw) * math.cos(tilt), math.sin(yaw) * math.cos(tilt), -math.sin(tilt)))
    obs = []
    hous = kit.box(name + "_housing", (0.16, size, size * 0.75), p, M["head"], C, bevel=0.02)
    lens = kit.box(name + "_glass", (0.015, size * 0.86, size * 0.62), p + d * 0.085, M["lens"], C)
    for o in (hous, lens):
        o.rotation_euler = (0, tilt, yaw)
    obs += [finish(hous), lens]
    obs.append(tube(name + "_bracket", [p - d * 0.3 + Vector((0, 0, -0.05)), p - d * 0.06], 0.025, M["pole"], C))
    return obs, tuple(p + d * 0.45)


def flange(name, p, axis, r, material, C, t=0.07):
    axis = Vector(axis).normalized()
    return scyl(name, r, t, Vector(p) - axis * (t / 2), material, C, segs=20, axis=axis)


def handwheel(name, c, axis, r, material, C):
    """Handwheel: a torus rim with two spokes, in the plane normal to `axis`."""
    c, axis = Vector(c), Vector(axis).normalized()
    u = axis.cross(Z if abs(axis.z) < 0.9 else Vector((1, 0, 0))).normalized()
    v = axis.cross(u)
    rim = [c + (u * math.cos(2 * math.pi * k / 20) + v * math.sin(2 * math.pi * k / 20)) * r for k in range(20)]
    obs = [sweep(name + "_rim", rim, circle(r * 0.12, 8), material, C, closed=True)]
    for w in (u, v):
        obs.append(tube(name + "_spoke", [c - w * r, c + w * r], r * 0.07, material, C, segs=6))
    obs.append(scyl(name + "_hub", r * 0.2, r * 0.25, c - axis * (r * 0.12), material, C, segs=10, axis=axis))
    return obs


def valve(name, p, along, M, C, r=0.12, up=(0, 0, 1)):
    """Gate valve in a pipe running along `along` at p: flanged body, bonnet, stem, handwheel."""
    p, along, up = Vector(p), Vector(along).normalized(), Vector(up).normalized()
    obs = [scyl(name + "_body", r * 1.35, r * 3.2, p - along * (r * 1.6), M["valve"], C, segs=20, axis=along)]
    for s in (-1, 1):
        obs.append(flange(name + "_fl", p + along * (s * r * 1.65), along, r * 1.75, M["valve"], C))
    obs.append(scyl(name + "_bonnet", r * 0.9, r * 2.6, p, M["valve"], C, segs=16, axis=up, r2=r * 0.6))
    obs.append(scyl(name + "_stem", r * 0.18, r * 2.0, p + up * (r * 2.6), M["steel"], C, segs=8, axis=up))
    obs += handwheel(name + "_wheel", p + up * (r * 4.4), up, r * 1.9, M["wheel"], C)
    return obs


def pipe(name, pts, r, material, C, M=None, bend=None, flange_every=4.0, end_flanges=True, segs=18):
    """Process pipe: a bent tube with flange pairs at its ends and every few metres of straight run."""
    P = [Vector(p) for p in pts]
    obs = [tube(name, P, r, material, C, bend=bend if bend is not None else max(0.3, 3 * r), segs=segs)]
    fm = (M or {}).get("flange", material)
    rb = bend if bend is not None else max(0.3, 3 * r)
    for i, (a, b) in enumerate(zip(P, P[1:])):
        d = b - a
        L = d.length
        if L < 1e-6:
            continue
        d.normalize()
        a_, b_ = a + d * (rb if i > 0 else 0.0), b - d * (rb if i < len(P) - 2 else 0.0)
        span = (b_ - a_).length
        spots = []
        if end_flanges and i == 0:
            spots.append(a + d * 0.12)
        if end_flanges and i == len(P) - 2:
            spots.append(b - d * 0.12)
        n = int(span // flange_every)
        spots += [a_ + (b_ - a_) * (k / (n + 1)) for k in range(1, n + 1)]
        for s in spots:
            obs.append(flange(name + "_flange", s, d, r * 1.45, fm, C))
    return obs


def hbeam(name, p0, p1, size, material, C):
    """Axis-aligned H-section member from p0 to p1 (flanges across the first horizontal axis)."""
    p0, p1 = Vector(p0), Vector(p1)
    d = p1 - p0
    L = d.length
    c = (p0 + p1) / 2
    ax = max(range(3), key=lambda k: abs(d[k]))
    tf, tw = size * 0.12, size * 0.08
    if ax == 2:      # column: flanges facing x
        parts = [((tf, size, L), (-size / 2 + tf / 2, 0, 0)), ((tf, size, L), (size / 2 - tf / 2, 0, 0)),
                 ((size, tw, L), (0, 0, 0))]
    elif ax == 0:    # beam along x: flanges top and bottom
        parts = [((L, size, tf), (0, 0, size / 2 - tf / 2)), ((L, size, tf), (0, 0, -size / 2 + tf / 2)),
                 ((L, tw, size), (0, 0, 0))]
    else:            # beam along y
        parts = [((size, L, tf), (0, 0, size / 2 - tf / 2)), ((size, L, tf), (0, 0, -size / 2 + tf / 2)),
                 ((tw, L, size), (0, 0, 0))]
    return [kit.box(name, s, c + Vector(o), material, C) for s, o in parts]
