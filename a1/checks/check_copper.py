# /// script
# requires-python = ">=3.11"
# dependencies = ["gerbonara==1.5.0", "shapely==2.2.0"]
# ///
"""Check A1's two-layer EasyEDA Gerber export against its schematic pin groups.

Usage: uv run check_copper.py path/to/Gerber.zip
Distances are in mm. This checks design geometry, not etched dimensions.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
from zipfile import ZipFile

from gerbonara import GerberFile, graphic_primitives as gp
from gerbonara.utils import approximate_arc
from shapely import STRtree, get_parts, union_all
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box

TRACE_MIN = 0.10
# A 0.12 mm test corridor leaves 0.02 mm above the design's hard minimum.
RADIUS = 0.060
EPS = 0.000005


def polygon(p):
    if not p.polarity_dark:
        raise ValueError("Unexpected clear polarity in this copper export")
    if isinstance(p, gp.Circle):
        return Point(p.x, p.y).buffer(p.r, quad_segs=64)
    if isinstance(p, gp.Arc):
        path = approximate_arc(p.cx, p.cy, p.x1, p.y1, p.x2, p.y2, p.clockwise,
                               max_error=0.00005)
        return LineString(list(path)).buffer(p.width / 2, quad_segs=48)
    if isinstance(p, gp.Line):
        return LineString([(p.x1, p.y1), (p.x2, p.y2)]).buffer(p.width / 2, quad_segs=48)
    if isinstance(p, gp.Rectangle):
        rect = box(p.x-p.w/2, p.y-p.h/2, p.x+p.w/2, p.y+p.h/2)
        return rotate(rect, -p.rotation, origin=(p.x, p.y), use_radians=True)
    if isinstance(p, gp.ArcPoly) and not any(p.arc_centers):
        return Polygon(p.outline).buffer(0)
    raise ValueError(f"Unsupported artwork primitive {p!r}")


def read_drills(data):
    diameters = {}
    holes = []
    for line in data.splitlines():
        if match := re.fullmatch(r"(T\d+)C([\d.]+)", line):
            diameters[match[1]] = float(match[2])
        elif line in diameters:
            radius = diameters[line] / 2
        elif line.startswith("X"):
            pairs = re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)(?:G85X(-?[\d.]+)Y(-?[\d.]+))?", line)
            if not pairs:
                raise ValueError(f"Unsupported drill hit {line}")
            xy = [(float(pairs[1]), float(pairs[2]))]
            if pairs[3]:
                xy.append((float(pairs[3]), float(pairs[4])))
            axis = Point(xy[0]) if len(xy) == 1 else LineString(xy)
            holes.append(axis.buffer(radius, quad_segs=64))
    return holes


@dataclass
class Layer:
    metal: object
    pads: list
    centers: list
    vias: list
    traces: list
    axes: list
    widths: list
    pours: list


def read_layer(data, holes):
    header = data.split("G04 Copper Start")[0]
    shapes = {}
    for name, body in re.findall(r"G04 (\w+) Start\*(.*?)G04 \1 End", data, re.S):
        objects = GerberFile.from_string(header + body + "\nM02*").objects
        shapes[name] = [union_all([polygon(p) for p in obj.to_primitives()]) for obj in objects]
        if name == "Track":
            axes = [LineString([(obj.x1, obj.y1), (obj.x2, obj.y2)]) for obj in objects]
            widths = [obj.aperture.diameter for obj in objects]
        if name == "Pad":
            centers = [Point(obj.x, obj.y) for obj in objects]
    if set(shapes) != {"Copper", "Pad", "Via", "Track"}:
        raise ValueError("Unexpected copper sections in EasyEDA export")
    metal = union_all([g for section in shapes.values() for g in section]).difference(holes)
    return Layer(metal, shapes["Pad"], centers, shapes["Via"], shapes["Track"], axes, widths, shapes["Copper"])


def pin_locations(rows, layers, reference):
    pins = []
    matched = Counter()
    aliases = defaultdict(set)
    for _, key, x, y, side, _, label, *_ in rows:
        layer = layers[side]
        position = Point(x * 0.0254, y * 0.0254)
        i = min(range(len(layer.pads)), key=lambda j: position.distance(layer.centers[j]))
        if position.distance(layer.centers[i]) > 0.001:
            raise ValueError(f"No copper flash at {key}")
        if key in reference:
            net = reference[key]
            aliases[label].add(net)
            matched[key] += 1
        else:
            # Keep unused pins in the short test. Mechanical holes can have no copper.
            net = "unused:" + label
        pins.append((key, net, side, i))
    if set(matched) != set(reference) or sum(matched.values()) != 199:
        raise ValueError("Named pads differ from the A1 schematic reference")
    if any(len(v) != 1 for v in aliases.values()) or len(aliases) != len(set(reference.values())):
        raise ValueError("Flying-probe net groups differ from the schematic")
    return pins


def check_networks(layers, pins, barrels, radius, issues):
    islands = {}
    trees = {}
    parent = {}

    def root(node):
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for side, layer in layers.items():
        metal = layer.metal.buffer(-radius, quad_segs=24) if radius else layer.metal
        islands[side] = [g for g in get_parts(metal) if g.area > 1e-8]
        trees[side] = STRtree(islands[side])
        for i in range(len(islands[side])):
            parent[side, i] = (side, i)
    for hole in barrels:
        # Restore only the layer transition at the actual plated wall after erosion.
        wall = hole.buffer(radius + 0.0002)
        contacts = [(side, int(i)) for side, tree in trees.items()
                    for i in tree.query(wall, predicate="intersects")]
        for node in contacts[1:]:
            parent[root(node)] = root(contacts[0])
    net_islands = defaultdict(set)
    island_nets = defaultdict(set)
    for key, net, side, i in pins:
        pad = layers[side].pads[i]
        interior = pad.buffer(-radius) if radius else pad
        touched = [j for j in trees[side].query(interior, predicate="intersects")
                   if islands[side][j].intersection(interior).area > 1e-7]
        if not touched and not net.startswith("unused:"):
            issues.append(f"Missing pad {key} at erosion {radius}")
        for j in touched:
            group = root((side, int(j)))
            net_islands[net].add(group)
            island_nets[group].add(net)
    for net, groups in net_islands.items():
        if not net.startswith("unused:") and len(groups) != 1:
            issues.append(f"Open {net} at erosion {radius}")
    for nets in island_nets.values():
        if len(nets) > 1:
            issues.append(f"Short {sorted(nets)} at erosion {radius}")


def local_corridor(a, b, layer):
    # The window excludes a possible alternative path elsewhere on the board.
    window = a.buffer(.45).intersection(b.buffer(.55)).buffer(RADIUS + .01)
    copper = layer.metal.intersection(window)
    inside_a = a.intersection(copper).buffer(-RADIUS, quad_segs=24)
    inside_b = b.intersection(copper).buffer(-RADIUS, quad_segs=24)
    return any(part.intersection(inside_a).area > 1e-9 and
               part.intersection(inside_b).area > 1e-9
               for part in get_parts(copper.buffer(-RADIUS, quad_segs=24)))


def check_joints(layers, pins, issues):
    counts = Counter()
    for side, layer in layers.items():
        trace_index = STRtree(layer.traces)
        via_index = STRtree(layer.vias)
        # Segments drawn entirely inside a via flash have no independent copper
        # after drilling. Evaluate their connection using the physical via land.
        track_land = []
        for track in layer.traces:
            containers = via_index.query(track, predicate="covered_by")
            track_land.append(layer.vias[containers[0]] if len(containers) else track)
        for key, net, face, i in pins:
            if face != side or net.startswith("unused:"):
                continue
            pad = layer.pads[i]
            x, y, right, top = pad.bounds
            core = pad.buffer(-min(0.10, 0.30 * min(right-x, top-y)))
            adjacent = trace_index.query(pad, predicate="dwithin", distance=EPS)
            if len(adjacent) and not any(layer.axes[j].intersects(core) for j in adjacent):
                issues.append(f"No trace reaches the interior of {key} on {side}")
            for kind, objects, indices in [
                ("pad/track", layer.traces, adjacent),
                ("pad/via", layer.vias, via_index.query(pad, predicate="dwithin", distance=EPS)),
            ]:
                for j in indices:
                    counts[kind] += 1
                    if kind == "pad/via" and not pad.covers(objects[j].centroid):
                        center = objects[j].centroid
                        # Accept horizontal/45-degree bends as well as single segments.
                        window = pad.union(objects[j]).convex_hull.buffer(0.06)
                        # This A1 revision uses a 0.25 mm signal bridge or the
                        # local power routing width if larger. Keep thicker
                        # incoming tracks full-width through the transition.
                        peer = layers["B" if side == "T" else "T"]
                        incoming = [width for axis, width in zip(peer.axes, peer.widths)
                                    if axis.distance(center) <= EPS]
                        power_width = {"VBUS": .32, "SYS": .32, "VOUT2_3V3": .255}
                        bridge_width = max([power_width.get(net, .25), *incoming])
                        paths = union_all([axis.intersection(window)
                                           for axis, width in zip(layer.axes, layer.widths)
                                           if width + EPS >= bridge_width and axis.intersects(window)]).buffer(EPS)
                        if not any(path.covers(center) and path.intersects(core)
                                   for path in get_parts(paths)):
                            issues.append(f"No {bridge_width:.3f} mm track from via center into {key} on {side}")
                    if not local_corridor(pad, objects[j], layer):
                        issues.append(f"Narrow {kind} at {key} on {side}")
        for i, track in enumerate(layer.traces):
            for kind, tree, objects in [
                ("track/track", trace_index, layer.traces), ("track/via", via_index, layer.vias)
            ]:
                for j in tree.query(track, predicate="dwithin", distance=EPS):
                    if kind == "track/track" and i >= j:
                        continue
                    counts[kind] += 1
                    other = track_land[j] if kind == "track/track" else objects[j]
                    if not local_corridor(track_land[i], other, layer):
                        center = track.centroid
                        issues.append(f"Narrow {kind} near {center.x:.3f}, {center.y:.3f} on {side}")
    return counts


def check_trace_ends(layers, issues):
    count = 0
    for side, layer in layers.items():
        terminals = STRtree(layer.pads + layer.vias + layer.pours)
        tracks = STRtree(layer.traces)
        for i, (axis, width) in enumerate(zip(layer.axes, layer.widths)):
            for xy in axis.coords:
                count += 1
                tip = Point(xy)
                # The plotted segment ends in a semicircle of this radius.
                reach = width / 2 + EPS
                if len(terminals.query(tip, predicate="dwithin", distance=reach)):
                    continue
                peers = tracks.query(tip, predicate="dwithin", distance=reach)
                if not any(j != i for j in peers):
                    issues.append(f"Unterminated trace on {side} at {tip.x:.3f}, {tip.y:.3f}")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gerber", type=Path)
    args = parser.parse_args()
    reference = json.loads(Path(__file__).with_name("schematic-pins.json").read_text())
    with ZipFile(args.gerber) as z:
        def read(name):
            return z.read(name).decode()
        barrels = read_drills(read("Drill_PTH_Through.DRL"))
        holes = union_all(barrels + read_drills(read("Drill_NPTH_Through.DRL")))
        layers = {side: read_layer(read(name), holes) for side, name in
                  [("T", "Gerber_TopLayer.GTL"), ("B", "Gerber_BottomLayer.GBL")]}
        pins = pin_locations(json.loads(read("FlyingProbeTesting.json"))["pins"]["rows"], layers, reference)
    issues = []
    minimum = min(min(layer.widths) for layer in layers.values())
    if minimum < TRACE_MIN:
        issues.append(f"Minimum trace width {minimum} below {TRACE_MIN} mm")
    for radius in (0, RADIUS):
        check_networks(layers, pins, barrels, radius, issues)
    counts = check_joints(layers, pins, issues)
    endpoints = check_trace_ends(layers, issues)
    print(json.dumps({"nets": len(set(reference.values())), "min_trace_mm": minimum,
                      "test_corridor_mm": 2 * RADIUS, "joint_checks": counts,
                      "trace_endpoints_checked": endpoints,
                      "issues": issues}, indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
