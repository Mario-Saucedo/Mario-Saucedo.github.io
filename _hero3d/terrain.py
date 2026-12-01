"""Noise, terrain relief and the surface / underground blend masks (numpy, vectorised).

Every function takes floats or numpy arrays, so the same code places props (scalars) and paints
the splat maps that drive the ground and tunnel shaders (whole grids).
"""
import numpy as np

B, BZ = 17.0, 15.0                    # half-size of the square footprint, depth (2 m under the deepest tunnel)
STREET = (-13.2, 11.0, 8.8, 12.4)    # x0, x1, y0, y1 of the asphalt (city street -> haul road to the mine)
WORKSHOP = (1.6, 8.6, 1.8, 7.6)       # the depot hall in the industrial zone
APRON = (11.0, 17.5, 12.6, 17.5)      # gravel apron at the top of the mine decline
LAKE = (-17.0, -17.0, 7.6, -0.25)     # forest lake round the front-left corner: centre, shore radius, water level
BAY = (9.2, -12.6, 0.4)               # mine bay beside the drift: deep wall x, south and north ends y
GALLERY = (0.4, 9.2, 15.0, -3.9, -1.3)  # utility gallery under the tank farm (back face): x0, x1, back wall y, floor, roof
SHAFT = (7.2, 8.4, 15.4)              # its access shaft up to the yard: x0, x1, back wall y
WELL = (11.4, 16.45, -12.0)           # oil well: wellhead x, y and the depth of the reservoir pocket (metro level)
RESERVOIR = (7.0, 5.4, 1.5)           # reservoir pocket: centre x, half length, half height
# quadrants: city back-left (x<0, y>0), forest front-left, snowy forest front-right, industry back-right


def _h(ix, iy, seed):
    n = (ix * 374761393 + iy * 668265263 + seed * 2147483647) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def vnoise(x, y, seed=0):
    """Smooth value noise in [0, 1]."""
    x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    fx0, fy0 = np.floor(x), np.floor(y)
    ix, iy = fx0.astype(np.int64), fy0.astype(np.int64)
    fx, fy = x - fx0, y - fy0
    sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = _h(ix, iy, seed), _h(ix + 1, iy, seed)
    c, d = _h(ix, iy + 1, seed), _h(ix + 1, iy + 1, seed)
    return a + (b - a) * sx + (c - a) * sy + (a - b - c + d) * sx * sy


def fbm(x, y, seed=0, oct=4):
    v, amp, f, tot = 0.0, 1.0, 1.0, 0.0
    for i in range(oct):
        v = v + amp * vnoise(np.asarray(x) * f, np.asarray(y) * f, seed + i * 17)
        tot += amp
        amp *= 0.5
        f *= 2.0
    return v / tot


def smooth(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _f(v):
    return float(v) if np.ndim(v) == 0 else v


def rect_dist(x, y, r):
    x0, x1, y0, y1 = r
    dx = np.maximum(np.maximum(x0 - x, x - x1), 0.0)
    dy = np.maximum(np.maximum(y0 - y, y - y1), 0.0)
    return np.hypot(dx, dy)


def natural_w(x, y):
    """Relief weight: 0 on paved ground (city / industry, the back half), 1 in the forests (front half)."""
    return _f(smooth(-0.6, 1.6, 0.3 - np.asarray(y) + (fbm(np.asarray(x) * 0.4, 3.1, 5) - 0.5) * 1.2))


def snow_w(x, y):
    """Snowy forest on the right of the front half."""
    edge = 0.6 + 1.3 * (fbm(np.asarray(y) * 0.35, 7.7, 11) - 0.5) * 2
    return _f(smooth(-1.6, 1.6, x - edge + (fbm(np.asarray(x) * 1.3, np.asarray(y) * 1.3, 23) - 0.5) * 1.8))


def lake_d(x, y):
    """Distance to the lake centre (the corner), with a wobbly shore."""
    x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    cx, cy = LAKE[:2]
    return np.hypot(x - cx, y - cy) + (fbm(x * 0.5, y * 0.5, 41) - 0.5) * 1.4


def terrain_h(x, y):
    w = natural_w(x, y)
    h = (fbm(np.asarray(x) * 0.13, np.asarray(y) * 0.13, 2) - 0.5) * 1.8 + \
        (fbm(np.asarray(x) * 0.45, np.asarray(y) * 0.45, 9) - 0.5) * 0.35
    h = h + 0.25 * snow_w(x, y) * (fbm(np.asarray(x) * 0.3, np.asarray(y) * 0.6, 31) - 0.3)
    basin = smooth(LAKE[2] + 1.2, LAKE[2] - 0.5, lake_d(x, y))
    return _f(w * h * (1 - basin) - 1.4 * basin)


def strata_d(x, y, z):
    """Depth coordinate of the rock layers: wavy, and following the relief near the surface."""
    x, y, z = (np.asarray(v, dtype=np.float64) for v in (x, y, z))
    wave = 0.6 * np.sin(0.17 * x + 0.9) + 0.5 * np.cos(0.21 * y + 2.0) + 0.2 * np.sin(0.5 * x + 0.7 * y)
    th = terrain_h(x, y)
    follow = np.clip(1.0 - (th - z) / 3.0, 0.0, 1.0)
    return _f(-z + wave * (1 - follow) + th * follow)


# ------------------------------------------------------------------ splat maps
def grid(n):
    c = (np.arange(n) + 0.5) / n * 2 * B - B
    return np.meshgrid(c, c, indexing="xy")          # [row = y, col = x]


def _min_dist(X, Y, pts, chunk=40):
    d = np.full(X.shape, 1e9)
    for i in range(0, len(pts), chunk):
        P = np.asarray(pts[i:i + chunk])
        dd = np.hypot(X[..., None] - P[:, 0], Y[..., None] - P[:, 1]).min(axis=-1)
        d = np.minimum(d, dd)
    return d


def surface_splat(n, trail_pts):
    """Blend weights for the ground shader, in [0, 1]:
    nat (paved -> natural), snow, path (trodden trail), road (asphalt), marks (paint),
    gravel (mine yard), lot (office forecourt concrete instead of city paving)."""
    X, Y = grid(n)
    n1 = fbm(X * 0.7, Y * 0.7, 77) - 0.5
    n2 = fbm(X * 2.3, Y * 2.3, 78) - 0.5
    nat = smooth(-1.6, 2.6, 0.3 - Y + (fbm(X * 0.4, 3.1, 5) - 0.5) * 1.6 + n1 * 2.2 + n2 * 0.8)
    snow = smooth(-1.8, 1.8, X - (0.6 + 2.6 * (fbm(Y * 0.35, 7.7, 11) - 0.5))
                  + (fbm(X * 1.3, Y * 1.3, 23) - 0.5) * 2.4 + n2 * 1.2)
    snow *= smooth(0.15, 0.6, nat + 0.25)                # no snow on the city paving
    # trail where Spot walks through the forest and snow, plus the old track after the road ends
    d = _min_dist(X, Y, trail_pts)
    path = 1 - smooth(0.25, 0.95 + n1 * 0.8, d)
    path = np.maximum(path, 1 - smooth(0.6, 1.6 + n1, np.abs(lake_d(X, Y) - LAKE[2] - 0.3)))   # muddy shore
    x0, x1, y0, y1 = STREET
    road = (1 - smooth(-0.03, 0.03, np.maximum(y0 - Y, Y - y1))) * (1 - smooth(-0.5, 1.6, X - x1 + n1 * 2.0))
    road *= 1 - smooth(-0.03, 0.03, x0 - 0.6 - X)
    marks = np.zeros_like(X)
    for i in range(5):                                   # dashed centre line
        cx = -12.0 + i * 2.2
        marks = np.maximum(marks, (np.abs(X - cx) < 0.55) & (np.abs(Y - 10.6) < 0.06))
    for k in range(5):                                   # zebra crossing
        cy = 9.05 + k * 0.78
        marks = np.maximum(marks, (np.abs(X + 1.2) < 1.1) & (np.abs(Y - cy) < 0.21))
    marks = marks.astype(np.float64) * road
    industry = smooth(-0.8, 0.8, X - 0.4 + n1 * 1.5) * (1 - nat)
    patches = smooth(0.47, 0.62, fbm(X * 0.22, Y * 0.22, 57) + n2 * 0.3)
    apron = 1 - smooth(0.0, 2.2, rect_dist(X, Y, APRON) + n1 * 2.0 + n2 * 0.6)
    gravel = np.maximum(industry * patches, apron) * (1 - road) * (rect_dist(X, Y, WORKSHOP) > 0.05)
    lot = industry
    return dict(nat=nat, snow=snow, path=path, road=road, marks=marks, gravel=gravel, lot=lot)


def tunnel_zones(n):
    """Plan-view weights for the underground shader: mine, cave, metro (stairs = the rest),
    and how much of the mine wall is sprayed concrete (shotcrete) vs bare rock."""
    X, Y = grid(n)
    n1 = fbm(X * 0.6, Y * 0.6, 91) - 0.5
    n2 = fbm(X * 2.0, Y * 2.0, 92) - 0.5
    cave_y = smooth(-12.2, -13.8, Y + n1 * 1.0 + n2 * 0.4)        # mine drift breaks through into the cave
    metro = smooth(-10.4, -11.2, X) * (smooth(-1.9, -2.7, Y) + smooth(5.4, 6.2, Y))   # station + concourse
    metro = np.maximum(metro, smooth(-10.2, -10.7, X) * smooth(-14.15, -13.95, X))     # train tunnel
    stairs = np.maximum(smooth(-13.9, -14.1, X) * smooth(-3.6, -2.8, Y) * smooth(6.6, 5.8, Y),   # lower flight
                        smooth(13.9, 14.4, Y) * smooth(-11.2, -10.4, X))                     # upper flight
    metro = np.clip(metro - stairs, 0, 1)
    # concrete-lined utilities on the back face of the industrial site: gallery + shaft, well bore + flowline
    gal = smooth(GALLERY[0] - 0.6, GALLERY[0] - 0.1, X) * smooth(GALLERY[1] + 0.6, GALLERY[1] + 0.1, X)
    well = smooth(GALLERY[1] - 0.6, GALLERY[1] - 0.2, X) * smooth(WELL[0] + 0.9, WELL[0] + 0.5, X)
    stairs = np.maximum(stairs, np.maximum(gal * smooth(GALLERY[2] - 0.6, GALLERY[2] - 0.1, Y),
                                           well * smooth(15.4, 15.9, Y)))
    mine = smooth(11.0, 12.6, X + n1 * 1.5) * (1 - cave_y)
    bay = smooth(BAY[0] - 0.8, BAY[0] + 0.2, X + n1 * 0.6) * smooth(BAY[1] - 0.6, BAY[1] + 0.4, Y)
    mine = np.maximum(mine, bay * smooth(BAY[2] + 0.8, BAY[2], Y))
    cave = np.clip(1 - mine - metro - stairs, 0, 1)
    shot = smooth(-9.0, -3.0, Y + n1 * 5.0 + n2 * 2.0)
    # plan footprint of the oil reservoir (the shader only uses it deep down)
    rx, rh = RESERVOIR[0], RESERVOIR[1] + 0.8
    res = smooth(rx - rh - 0.4, rx - rh, X) * smooth(rx + rh + 0.4, rx + rh, X) * smooth(13.4, 14.0, Y)
    return dict(mine=mine, cave=cave, metro=metro, stairs=stairs, shot=shot, res=res)


def sample(arr, x, y):
    """Bilinear lookup of a splat grid at world (x, y)."""
    n = arr.shape[0]
    u = np.clip((np.asarray(x) + B) / (2 * B) * n - 0.5, 0, n - 1.001)
    v = np.clip((np.asarray(y) + B) / (2 * B) * n - 0.5, 0, n - 1.001)
    i0, j0 = np.floor(v).astype(int), np.floor(u).astype(int)
    fv, fu = v - i0, u - j0
    a, b = arr[i0, j0], arr[i0, j0 + 1]
    c, d = arr[i0 + 1, j0], arr[i0 + 1, j0 + 1]
    return a * (1 - fu) * (1 - fv) + b * fu * (1 - fv) + c * (1 - fu) * fv + d * fu * fv


def lin(c):
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)


def hexlin(h):
    h = h.lstrip("#")
    return lin(tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)))

