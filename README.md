# Mario-Saucedo.github.io

Personal academic website of Mario Alberto Valdes Saucedo (PhD student, Luleå University of
Technology), served by GitHub Pages. It is a single static page: no build step, no framework.

## Layout

| Path | What it is |
|---|---|
| `index.html` | The whole site: styles, markup and scripts in one file |
| `images/` | Portrait, logos, hero background, YouTube thumbnails (`video/`), paper figures (`papers/`) and project logos (`projects/`) |
| `hero3d/` | The interactive 3D world in the hero (published) |
| `_hero3d/` | Blender sources that generate `hero3d/` (not published: GitHub Pages skips folders starting with `_`) |

### Page sections

- **Hero**: portrait with name, role, about text, contact details and links on the left; the interactive
  3D world on the right. It fills the first screen, and the nav floats over it until you scroll past.
  Its tint runs from a deep navy-teal in the bottom-right corner to teal and then green in the top left.
- **Research**: one card per area (Computer Vision, Semantic Scene Understanding, Spatial Perception,
  Traversability Estimation, Exploration & Mapping) with three visuals each (videos first, then field
  photos). Paper counts and venue chips are filled in from the publication list by script.
- **Projects**: compact cards; projects with a logo show it as a small badge next to the title.
- **Publications**: filterable list (by area, first-author only). Papers without a video show a photo
  of the experiments (robots and environments, not plots) next to the abstract.
- **Education**.

Videos are YouTube embeds that only load when clicked (the thumbnail is a local `.webp`).

## Interactive 3D hero (`hero3d/`)

A cut-section cube of the world at night (34 × 34 × 15 m) with wavy rock strata on its faces, styled after the
diorama on [aakapatel.com](https://aakapatel.com): photo textures, environments that fade into each
other (paving → grass → snow, shotcrete mine → bare rock → cave → tiled station), and night lighting
baked in Blender (deep blue sky, moonlight, warm LED poles, flood lights, lit windows and beacons), so the browser draws unlit textured meshes and only Spot is lit live. A Spot robot walks a
loop (city → forest → snowy forest → industrial site → mine → cave → subway → shopping concourse
→ city, about 190 m, ~105 s) and builds a 3D scene graph as it goes, styled after the markers of the `thocatl_ws` ROS
workspace:

| Layer | Look |
|---|---|
| Keyframes | spheres 1 m above the path, PiYG coloured (pink indoor, green outdoor), white edges |
| Objects | translucent boxes in a per-label colour, with labels |
| Areas | orange cubes with the area name, orange edges to objects, red edges to the key observations only: as `minimal_keyframe_set` in feta, a keyframe observes the objects within 5.5 m of it on its own stretch of the walk, and each area links to the smallest set of keyframes that together observe all of its objects (ties: the closest), so one to four per area |
| Environments | purple `indoor` / `outdoor` cubes that re-centre as areas join |
| World | blue sphere on top |

At the end of each lap the graph fades out and is rebuilt. On wide screens the canvas fills the whole
hero behind the text (which keeps a soft shadow), and the projection is shifted so the cube sits right
of the text, a little toward it; zoomed in, the world spreads under the text. On narrow screens it stays
below the text. The camera frames the whole cube (sized for the narrower side of the shifted centre,
measured to the text on the left, so no part of the lap pushes the cube under the text or off the
canvas) and turns toward the side where Spot is visible; once Spot is underground it looks nearly level
and square on to that cut face. Spot is lit by the moon and the lamps nearest to it, easing to
the tunnel lamps as it goes underground, and a soft blob shadow follows it. Three machines move: the
LHD loader in the mine bay runs a 20 s duty cycle (tram in, scoop, back out, tip the bucket into the
ore pass); the subway train runs in from the tunnel, waits at the platform while Spot walks along it,
and pulls out again (three times a lap); and every 46 s the ore train on the haulage level under the
mine runs in through the back face, stops with each car in turn under the ore chute while it fills,
and pulls out through the front face (both trains are clipped at the cube faces). The two fires (the
flare tip and the campfire) are simulated in the browser: the flame meshes flicker and lean downwind,
embers are particles lifted by buoyancy while hot, slowed toward the wind by drag, stirred by turbulence
and pulled down by gravity as they cool, smoke puffs rise, spread and thin out downwind, and the lamps
next to a fire flicker on Spot. As it walks, Spot analyses the terrain ahead: its lidar projects a
grid onto the ground from 0.45 to 3.45 m in front of it (a faint pyramid of light from the lidar down to
the grid). The grid is draped over the ground, its cross lines stream out away from Spot with a
brighter pulse running out every couple of seconds, and each cell is tinted by traversability (green
clear, amber rough / sloped / a stair step, red an obstacle standing over 0.25 m proud or a drop over
0.35 m, judged against the height of Spot's own path). It is one shader on a 31 × 25 mesh whose
vertices are moved onto the measured ground every frame; the cells are 0.25 m, 0.5 m from afar. A tag above Spot reports what the analysis finds on its own track (±0.25 m)
over the next 3 m: "terrain clear", "rough ground · passable", "slope 22° down", "stairs up · riser
0.17 m" or "obstacle · 0.40 m". The ground comes from `scene.json` → `scan`, measured in Blender by
`scan_corridor`: every 0.5 m of the walk, 13 points across a 3 m corridor dropped from 1.2 m above the
path onto the static world (`p`, three.js axes; `c` = 9 where there is nothing, outside the cube), and
the tallest riser on the centre line up to the next station, sampled every 5 cm (`r`, cm), which tells
stairs from a ramp. The snowman waves his stick arm (swung about his heading) while Spot
walks past in front of him (`movers.snowman` in `scene.json`: where on the route, and the axis). The
cave's ice crystals are not baked: `ice_crystals` in `world.glb` is drawn with a glassy shader (flat
facets, dark depth where you look straight in, light caught in some facets and cloudy veils in others,
bright rims at grazing angles, glints that shift with the view; `uv.x` runs from each crystal's foot to
its tip, `uv.y` is a random id). At the end of a side passage off the cave, where the roof collapsed into the snowy forest (`skylight` in
`scene.json`), a soft column of moonlight comes down the shaft onto the heap of rock and snow, and
snowflakes drift down it. In the cave, water drips from icicles onto the ice crystals: each drop
swells, falls under gravity and splashes (a spreading ring and a few droplets thrown up), and two
little colonies of bats flit through the chambers (along a corridor measured inside the cave,
`bats` in `scene.json`: out along one side and back along the other, with jerky dips, fast wingbeats
and short glides). The two trains carry their headlights with them: an additive light cone from each
lamp and a pool of light on the track ahead (the subway dips them while it stands at the platform),
and the ore locomotive has a flashing amber beacon (beams and beacon are clipped at the cube faces with
the train, so nothing glows once it has left). Ducks paddle round the lake: a hen with three ducklings in
a line behind her, and a pair, each group on its own loop (`movers.ducks`: nodes, loop, speed, spacing). Visitors can drag to orbit and Ctrl/⌘ + scroll to zoom; after
a few seconds the view eases back. An OS "reduce motion" setting keeps the scene still.

Files:

- `hero3d.js`: three.js app (r160, loaded from jsDelivr via the import map in `index.html`). Classic
  script that pulls three.js in with dynamic `import()`, so it also runs from `file://`.
- `world.glb` (~4.4 MB): five Draco-compressed meshes (`terrain_top`, `terrain_face`, `terrain_cut`,
  `props_top`, `props_under`), each with a 4K WebP atlas of baked lighting, plus the node trees of
  the moving machines (`lhd` with body, wheels, boom, bucket and load; `train`, a two-car metro unit
  modelled in `metro_train`; `ore_train` with its body and one `ore_load{k}` per car), which share a 2K
  atlas baked where they stop. On small or low-memory
  devices the atlases are scaled to 2K. `spot.glb`: the robot. `scene.json`: route, detected objects,
  areas, environments, keyframes, the lamps that light Spot, the movers' travel and headlight
  positions, the fires (`fires`: flame node, base, kind), the drips (`drips`: icicle tip, crystal tip),
  the bats' flight corridor (`bats`) and the skylight's light shaft (`skylight`: top, bottom, radius).
- `assets.js`: the same models (uncompressed) and data as base64. Only loaded when the page is opened
  straight from disk, where `fetch()` and the Draco worker are blocked.
- `poster.webp`: still image (rendered with Cycles) shown only when WebGL is unavailable.

Debug URL parameters (handy for checking a moment of the loop):

| Parameter | Effect |
|---|---|
| `?hero3d-t=60` | fast-forward the walk by 60 s |
| `&hero3d-zoom=0.4` | move the camera closer (1 = whole cube) |
| `&hero3d-lean=1` | aim at Spot instead of the cube centre (0.1 by default) |
| `&hero3d-debug` | log each loading step to the console |
| `&hero3d-shot` | after loading, copy the canvas into the element's `data-shot` attribute (for headless screenshots, where WebGL isn't composited) |

### Regenerating the 3D assets

The models are built and baked in Blender 4.2 LTS (installed at `~/opt/blender-4.2.23-linux-x64`) with
Cycles on the GPU (OptiX). The full bake takes about 4 minutes on the RTX 4090:

```sh
cd _hero3d
~/opt/blender-4.2.23-linux-x64/blender -b --factory-startup --python diorama.py -- ../hero3d --poster
# the poster comes out as hero3d/poster.png; convert it to hero3d/poster.webp and delete the png
# quick draft (~30 s): add  --samples 32 --size 2048  and write to a scratch folder instead of ../hero3d
```

To look at a build without a browser, `preview.py` renders a `world.glb` unlit, as the page shows it:

```sh
~/opt/blender-4.2.23-linux-x64/blender -b --factory-startup --python preview.py -- ../hero3d/world.glb out.png -60 32 110 0 0 -5
# azimuth, elevation (degrees), distance, target x y z (Blender axes)
```

Sources in `_hero3d/`:

- `diorama.py`: builds the cube (one solid block with the tunnels cut out by booleans, then the strata
  depth `d` recomputed on every vertex, since the boolean leaves wrong values round each opening; terrain relief,
  props, lamps, route), plans the scene graph, bakes and exports `world.glb`, `spot.glb`, `scene.json`,
  `assets.js`.
- `terrain.py`: noise, terrain relief and the blend masks (numpy): the surface splat map (paving,
  asphalt and road paint, grass, dirt trail, mine-yard gravel, snow) and the underground zones (mine
  shotcrete / bare rock, cave, metro, concrete for the stairs and the utilities, and the plan
  footprint of the oil reservoir, which the tunnel shader turns to oily rock below 10 m). Soft, noisy edges are what make the environments fade
  into each other.
- `look.py`: the bake-time shaders: ground, rock strata (wavy bands with thin ochre and rust lines),
  tunnels, photo-textured rocks, water, and the restyle of the Kenney props (muted colours, grime,
  snow on upward faces in the snowy forest, and the lit windows of the Kenney city buildings:
  `night_windows` makes the glass cells of their colour atlas glow, some warm, some cool, some dark).
- `bake.py`: UV layout, night lighting (sky colour and strength, moon: `SKY*`, `MOON*` at the top
  of the lighting section) + lamps, Cycles bake, tone curve and WebP output. The
  moving machines (`MOVERS` in `diorama.py`) are left out of the other bakes so they leave no shadow
  behind, baked into their own atlas, then split back into parts with their pivots as origins
  (`split_movers`).
- `preview.py`: renders a built `world.glb` unlit, for checking.
- `textures/`: Poly Haven photo textures (CC0, 1K diffuse only). Each one is divided by its own mean
  colour in the shader, so it only adds detail; the palette is set in `look.py`.
- `_baked/`: the last baked atlases, kept for inspection (also packed inside `world.glb`).
- `spot.py`: Spot from the `spot_description` meshes (MIT, in `~/colcon_workspaces/inspection_ws`),
  rigged at the URDF joint origins; also the trot gait IK (mirrored in `hero3d.js`).
- `ind.py`: the industrial detail kit, smooth shaded with sharp edges kept by angle: swept tubes
  with real bends (`tube`, `fillet`, `sweep`), flanged process pipes (`pipe`), round-tube handrails
  with posts, mid rail and toe board (`railing`, also used for fences), caged ladders (`ladder`), LED
  light poles (`pole`), flood lights, gate valves with handwheels, H-section steel (`hbeam`).
- `kit.py`, `world.py`: low-poly primitives and flat materials. Snowy spruces, rocks and rubble, the
  whole industrial site (depot hall, tanks, flare, pipe rack, containers, substation, mine office,
  vent fan, LED poles: `street_pole`, also used for the city street lights), the utilities under it (gallery, shaft, oil well and reservoir), the cave chambers and floor, and the underground LHD loader (`lhd()`: articulated frame,
  side-mounted cab, bucket with teeth, lugged tyres, lift and steering cylinders, hoses, rails, steps,
  air filter, fire bottle, mirrors, work lights) are made in `diorama.py`.
- `kenney/`: the Kenney models used (CC0, see `kenney/License.txt`).

Layout notes for `diorama.py` (Blender axes; the browser uses x, z, −y):
surface quadrants are city (back-left), pine forest (front-left: a campsite with a tent, campfire and
log beside the trail, an octagonal gazebo in the clearing inside the bend of the trail, the lake),
snowy pine forest (front-right, with a snowman, and an igloo camp on the flattest snow south of the
trail: `igloo`, courses of separate snow blocks offset like brickwork with an entrance tunnel vaulted
in blocks and a lamp inside glowing through the joints and the door, and a loaded `sled`; every pine
there carries snow) and the industrial site (back-right): a cutaway depot hall with robot
charging pads and flood lights, two storage tanks with roof railings, a catwalk between their roofs and
a spiral stair, a flare stack with a railed platform and a caged ladder, an H-section pipe rack whose
bent, flanged pipes come off the tanks and drop through valves into the ground, two stacked shipping
containers (`container`: corrugated ribs, corner castings, rails, doors with lock rods, rust-streaked
`container_mat`), a fenced
transformer with ribbed bushings, and the mine office. Where the street comes in from the city the
site is fenced off (`build_gate`, along `GATE_X`): a wire-mesh fence either side of the road (steel posts,
top and mid rails, barbed wire on arms leaning out toward the city), gate pillars at `GATE`, the sliding
gate run back open along the fence on its wheels, a red and white boom barrier down across the inbound
lane, a guard booth with lit windows and a "RESTRICTED AREA" sign facing the city. The chain-link panels
(`wire_panel`, `wiremesh_*`) are left out of the bake and exported as `wire_mesh`, uv in metres; the
browser draws the diamond lattice of wire on them, fading to its average see-through grey where the
wires get finer than a pixel. The city street continues as the haul road to the mine decline: an open cut between retaining walls
(`PORTAL_Y`) down to a rectangular concrete portal (headwall, hazard-striped lintel, lit sign, flood
lights), after which the decline is a rectangular tunnel (`DECLINE_H`). The main vent fan stands on the
ground over the tunnel; its duct runs over the headwall, down the ramp roof and into the loading bay. A
compressor with an air receiver beside the portal feeds air and water lines along the same way to a
hose station in the bay (`build_mine_services`, which also adds rock bolts, an emergency station and a
traffic light to the bay).
Both cars are parked at the kerb on the building side, the street lights hang over the street and the
dumpster stands with its back to the back edge, facing the street; the snowman faces the trail. The
cars are modelled (`car`: one lofted body with a rounded plan, sloping bonnet and boot and a
glasshouse that leans in, each face painted, glazed or trimmed; wheel arches cut by a boolean, alloy
wheels with tyres, light clusters wrapped round the corners, grille, bumpers, shut-lines, handles,
mirrors and plates; the taxi has a lit roof sign and a chequered band). Lettering (shop signs, menus,
the taxi sign) is Blender's built-in font turned into a mesh (`text_mesh`), and the benches are
modelled too (`bench`: cast-iron ends, slatted seat and back). The forest has a lake filling its front-left corner
(`T.LAKE`, centred on the corner: a basin carved into the relief with a muddy shore, cut open by the left
and front faces, where the water shows in section above the lake bed), with a jetty on posts, a
clinker rowboat (`rowboat`: lofted hull shell with transom, rocker and sheer, antifouling, white
topsides with a stripe, lap lines, rubbing strakes, keel, stem, ribs, floorboards, thwarts, one oar
shipped and one stowed, a painter to the jetty), ducks (`duck`: mallard drake and hen, ducklings; see
`DUCKS`), reeds and lily pads with flowers. One cut face per underground world:

- right face, mine: shotcrete decline and drift (6 m down). Past the foot of the ramp the drift opens
  into a deep loading bay (`T.BAY`, about 8 m into the block) with the refuge chamber across its
  north end, an ore pass grizzly and blasted rock at its south end, which the LHD loader (`LHD`,
  `LHD_TRAVEL`) mucks. The ramp itself is kept clear. The drift goes on to a blasted heading
  (`HEADING`) that has broken through into the cave; the cave floor (`cave_floor`) stops at the
  station and at the mine floors, and rises to the mine floor level where the two meet.
- right face, under the drift: the rail haulage level (`HAUL_X`, `HAUL_Z` = 12 m down, level with the subway, track
  `ORE_X`), running through the whole block from the back face to the front face, with pipes and
  lights on its deep wall and an ore chute (`CHUTE_Y`) under the ore pass the LHD tips into. The ore
  train (`build_haulage`: battery locomotive with a canopy, seat, console and mesh guard, grille, lamp
  hoods, handrails, steps, hazard-striped buffers, battery cables; `ORE_N` side-dump cars with hinge
  rails, ribs, axle boxes, plates, reflectors, brake hoses and tail lamps on the last one; a load per
  car) is baked with car 0 under the chute; `ORE_P`, `ORE_FAR` and the headlight / beacon positions
  (`ORE_LAMPS`) go to `scene.json` for the animation. Besides the wall lights, strip lights hang over
  the track all along the level.
- front face, cave: a chain of noisy chambers (`CHAMBERS`, their heights raised by `cave_hz`, which
  keeps about 2 m of rock under the surface) sloping from 6 to 12 m down, with a separate uneven floor
  (`cave_floor`, `cave_relief`: bumps, wet hollows with puddles, loose stones), one lamp half way up
  each chamber, flowstone formations (clusters of stalactites and thin soda straws hung where a ray
  from the floor meets the roof, a stalagmite growing under some of them and more standing free, all
  kept off Spot's path), and two druses of ice crystals on a rock (`ice_crystal`: hexagonal prisms
  with faces of unequal width and an off-axis six-faced point, some broken off flat; three big ones
  nearly upright in the middle, smaller ones leaning further out, splinters at the foot), with icicles
  above them (`DRIPS`). The crystals keep the glowing `crystal_mat` for the bake (their light on the
  rock round them) but are exported apart, unbaked, for the browser's shader. `BATS` is the bats'
  flight corridor along it. From the back of the big chamber a wide, high side gallery rises gently
  about 4 m back into the rock: three overlapping free chambers (`c_side0..2`) sharing one floor
  (`side_floor`, passed to `cave_chamber` as `floor=`: it follows the cave floor's slope where it meets
  the floor mesh, then rises to the room). It opens into a chamber of its own (`SKY_ROOM`) whose roof has collapsed
  (`SKYLIGHT`, cut by `skylight_cutter`: a noisy bell-shaped shaft up through the rock into the snowy
  forest, well away from both trails; a dim lamp lights the passage):
  `skylight_debris` heaps broken rock under it inside a cone of the snow that has fallen in since (the
  bigger blocks poke out of it), a spruce trunk and snapped branches that came down with it, and a cool
  lamp for the moonlight; up top, rocks lie round the broken rim and a spruce on the edge leans in.
- left face, subway: station at 12 m (`METRO_Z`) with the platform by the face and the track behind
  it (`TRACK_X`). The train (`metro_train`, `METRO_CAR`) has two cars with a cab at each end:
  stainless body with a rounded roof and fluting, a sloped windscreen with a lit destination sign,
  plug doors and windows lit from inside (seat backs and a few passengers against the light), red
  bands, roof units, bogies, a gangway, head and tail lights (`METRO_LAMPS`). It is a terminus: the track ends at a buffer stop by the entrance hall the cave
  breaks into, and at the north end it carries on as a running tunnel under the concourse and out
  through the back face. From the platform's north end
  a flight of stairs with an escalator (`STAIRS_LO`) climbs to the shopping concourse at 6 m
  (`MALL`, `build_mall`: two shops, a kiosk in the corner against the left face, vending machines, ticket gates), open on the
  left and back faces. The shops (`SHOPS`, `shop_shell`) sit in recesses cut `SHOP_D` into the rock
  behind the inner wall, with fascias and lit lettering, open glazing frames and a door leaf swung in.
  The café (`build_cafe`) has a striped awning, a counter with an espresso machine, grinder, pastry case
  and till, a back bar of jars and syrups under three lit menu boards, copper pendants, a bar ledge with
  stools, and outside two round tables, each with two chairs facing it (`bistro`), and an A-board. The
  market (`build_market`) has lit drinks chillers, stocked wall and island shelving (`shelving`,
  `goods_row`), a checkout and a fruit stand outside.
- back face: the upper flight (`STAIRS_UP`) climbs from the concourse to the city sidewalk, where it
  comes out as an ordinary metro entrance (`metro_entrance`: railings round the stairwell, glass
  canopy, "M" totem) next to the zebra crossing.
- back face, under the industrial site (`build_utilities`, after the underground side of the
  industrial site on aakapatel.com): a utility gallery under the tank farm (`T.GALLERY`, 1.3 to 3.9 m down:
  pipe bundle on brackets, cable tray, booster pump, control panel, risers up to the tanks) with a
  caged-ladder access shaft up to the yard (`T.SHAFT`, railed collar between the flare and the mine
  office), and an oil well (`T.WELL`): a red wellhead on the yard, its casing down a bore to a reservoir
  pocket at the metro's depth, 12 m down, about 11 m long under the yard (`T.RESERVOIR`, three lamps; crude in the lower half, a perforated tail), with a flowline from the casing into
  the gallery. These lamps are baked only (`lamp(..., spot=False)`), so they never light Spot from
  below.

Only distinct objects are detected (`det`): trees, pines, bushes, structural columns and pipe runs such
as the mine service lines are left out of the scene graph, and each area's members sit together on the
ground so areas don't overlap (the forest has a campsite, a clearing and a lakeshore).

Props are placed on the lowest ground point under their footprint (`ground_z`), so they don't float
on slopes, and `check_bounds` drops scattered props that would stick out of the cube (and reports
any detected object that does).

## Previewing locally

Opening `index.html` directly works (the 3D view falls back to `hero3d/assets.js`). To test the
published path, serve the folder instead:

```sh
python3 -m http.server 8000
# then open http://localhost:8000
```

Either way an internet connection is needed for fonts, icons and three.js.

## To do

- Add `cv.pdf` at the site root (the "Download CV" button links to it).
- Add the ORCID link in the hero (commented out in `index.html`).

## Credits

- 3D props: [Kenney](https://kenney.nl) (CC0).
- Textures: [Poly Haven](https://polyhaven.com) (CC0).
- Look of the diorama inspired by [aakapatel.com](https://aakapatel.com).
- Spot model: `spot_description` by the RAI Institute (MIT).
- [three.js](https://threejs.org), Font Awesome, Academicons, Google Fonts.
