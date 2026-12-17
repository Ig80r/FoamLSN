"""Apply planar path edits and Boolean operations to the fluid domain."""

import math
from collections import Counter
from dataclasses import replace
from itertools import groupby

from .geometry import Profile, Solid
from .planar import area, boolean, cross, delta, edges, inside, overlay
from .surfaces import section


def domain_profile(project):
    if project.profile:
        return project.profile
    x, y = project.geometry.length, project.geometry.height
    inlet, outlet, lower, upper = project.boundaries.faces[:4]
    pairs = tuple(pair for role, pair in ((inlet, (3, 1)), (lower, (0, 2))) if role == "cyclic")
    return Profile(((0, 0), (x, 0), (x, y), (0, y)), (lower, outlet, upper, inlet), pairs)


def with_boundaries(points, handles, original, sources):
    """Keep the roles of surviving edges, and keep only complete cyclic pairs."""
    normalized = Profile(points, handles=handles)
    if normalized.points != tuple(points):
        sources = (*sources[-2::-1], sources[-1])
    points, handles = normalized.points, normalized.handles
    roles = [original.roles[i] if i is not None and original.roles[i] != "cyclic" else "wall" for i in sources]
    counts = Counter(sources)
    pairs = []
    for a, b in original.pairs:
        if counts[a] != 1 or counts[b] != 1:
            continue
        i, j = sources.index(a), sources.index(b)
        if handles and (handles[i] or handles[j]):
            continue
        p, q = points[i], points[(i + 1) % len(points)]
        r, s = points[j], points[(j + 1) % len(points)]
        if math.dist(delta(s, p), delta(r, q)) <= 1e-8 * max(math.dist(p, q), math.dist(r, s)):
            pairs.append((i, j))
            roles[i] = roles[j] = "cyclic"
    return Profile(points, roles, pairs, handles)


def apply_profile(project, profile, solids):
    # Box dimensions also define the canvas. Expand it and rebase if needed.
    contour, _ = profile.samples
    x, y = zip(*contour)
    dx, dy = max(0, -min(x)), max(0, -min(y))
    parts = project.parts
    if dx or dy:
        def shift(point):
            return point[0] + dx, point[1] + dy

        handles = tuple(tuple(map(shift, pair)) if pair else None for pair in profile.handles)
        profile = Profile(tuple(map(shift, profile.points)), profile.roles, profile.pairs, handles)
        solids = tuple(replace(solid, x=solid.x + dx, y=solid.y + dy) for solid in solids)
        parts = tuple(replace(part, shape=replace(part.shape, x=part.shape.x + dx, y=part.shape.y + dy))
                      for part in parts)
    x, y = zip(*profile.samples[0])
    box = project.geometry
    box = replace(box, length=max(box.length + dx, max(x)), height=max(box.height + dy, max(y)))
    return replace(project, geometry=box, profile=profile, solids=solids, parts=parts,
                   mesh=replace(project.mesh, method="gmsh"), flow=replace(project.flow, adaptive=False))


def _restore_curves(loop, mapped, profiles):
    """Recover intact curves and keep clipped curves as sampled line segments."""
    keys = [(side, profiles[side].samples[1][index]) for side, index in mapped]
    start = next((i for i, key in enumerate(keys) if keys[i - 1] != key), 0)
    indices = (*range(start, len(loop)), *range(start))
    points, handles, sources = [], [], []
    for (side, edge), sequence in groupby(indices, key=keys.__getitem__):
        indices_on_edge = list(sequence)
        profile = profiles[side]
        first, last = indices_on_edge[0], (indices_on_edge[-1] + 1) % len(loop)
        a, b = profile.points[edge], profile.points[(edge + 1) % len(profile.points)]
        tolerance = math.dist(a, b) * 1e-7
        pair = profile.handles[edge] if profile.handles else None
        forward = math.dist(loop[first], a) <= tolerance and math.dist(loop[last], b) <= tolerance
        backward = math.dist(loop[first], b) <= tolerance and math.dist(loop[last], a) <= tolerance
        if pair and (forward or backward):
            points.append(loop[first])
            handles.append(pair if forward else pair[::-1])
            sources.append(edge if side == 0 else None)
        else:
            points.extend(loop[index] for index in indices_on_edge)
            handles.extend([None] * len(indices_on_edge))
            sources.extend([edge if side == 0 else None] * len(indices_on_edge))
    return tuple(points), tuple(handles), tuple(sources)


def combine_domain(project, operand, operation, solid_index=None):
    original = domain_profile(project)
    loops = boolean(original.samples[0], operand.samples[0], operation, mapped=True)
    exteriors = [(loop, mapped) for loop, mapped in loops if area(loop) > 0]
    if len(exteriors) != 1:
        raise ValueError("A operação deve deixar uma única região fluida conectada. "
                         "Para unir regiões, faça os contornos se sobreporem ou compartilharem uma aresta.")
    points, handles, sources = _restore_curves(*exteriors[0], (original, operand))
    profile = with_boundaries(points, handles, original, sources)
    solids = [solid for i, solid in enumerate(project.solids) if i != solid_index]
    for loop, _ in loops:
        if area(loop) < 0:
            initial = project.solids[solid_index] if solid_index is not None else None
            if initial and operand.points == tuple(section(initial, 96)) and not operand.handles:
                solids.append(initial)
            else:
                solids.append(Solid.polygon(f"Recorte interno {len(solids) + 1}", loop, project.geometry.depth))
    return apply_profile(project, profile, tuple(solids))


def part_profile(shape):
    if shape.kind not in ("circle", "ellipse"):
        return Profile(section(shape))
    a, b = shape.a, shape.b if shape.kind == "ellipse" else shape.a
    x, y = shape.x, shape.y
    u, v = a * 0.5522847498307936, b * 0.5522847498307936
    points = ((x + a, y), (x, y + b), (x - a, y), (x, y - b))
    handles = (((x + a, y + v), (x + u, y + b)), ((x - u, y + b), (x - a, y + v)),
               ((x - a, y - v), (x - u, y - b)), ((x + u, y - b), (x + a, y - v)))
    return Profile(tuple(map(shape.rotate_xy, points)),
                   handles=tuple(tuple(map(shape.rotate_xy, pair)) for pair in handles))


def _coincident_sources(points, handles, original):
    old = tuple(edges(original.points))
    old_controls = original.handles or (None,) * len(old)
    tolerance = max(math.dist(original.points[0], q) for q in original.points) * 1e-8

    def match(a, b, controls, p, q, old_pair):
        if controls or old_pair:
            return controls and old_pair and all(
                math.dist(a, b) <= tolerance for a, b in zip((a, *controls, b), (p, *old_pair, q))
            )
        dx, dy = segment = delta(q, p)
        length = math.hypot(dx, dy)
        for end in (a, b):
            v = delta(end, p)
            projection = (v[0] * dx + v[1] * dy) / length
            if abs(cross(segment, v)) > tolerance * length or not -tolerance <= projection <= length + tolerance:
                return False
        return True

    return tuple(next((i for i, ((p, q), old_pair) in enumerate(zip(old, old_controls))
                       if match(a, b, controls, p, q, old_pair)), None)
                 for (a, b), controls in zip(edges(points), handles))


def build_assembly(project, parts):
    if not project.geometry.planar:
        raise ValueError("A montagem por formas está disponível para projetos 2D.")
    inputs = tuple(part for part in parts if part.role != "guide")
    if not any(part.role == "fluid" for part in inputs):
        raise ValueError("Marque ao menos uma forma como Fluido.")
    # Keep periodic obstacles editable instead of baking their cut into the
    # exterior contour, which would discard the pair and its opposite image.
    original=domain_profile(project)
    obstacles=tuple(part.shape for part in inputs if part.role=='obstacle')
    if original.pairs and obstacles:
        domain=build_assembly(replace(project,solids=()),tuple(part for part in parts if part.role!='obstacle'))
        if domain.profile.pairs:
            return replace(domain,parts=parts,solids=obstacles)
    profiles = tuple(part_profile(part.shape) for part in inputs)
    polygons = tuple(profile.samples[0] for profile in profiles)
    groups = {"fluid": [], "obstacle": []}
    for part, polygon in zip(inputs, polygons):
        x, y = zip(*polygon)
        groups[part.role].append((min(x), min(y), max(x), max(y), polygon))

    def covers(point, group):
        x, y = point
        return any(a <= x <= c and b <= y <= d and inside(point, polygon)
                   for a, b, c, d, polygon in groups[group])

    def filled(point):
        return covers(point, "fluid") and not covers(point, "obstacle")

    loops = overlay(polygons, filled)
    exteriors = [(loop, provenance) for loop, provenance in loops if area(loop) > 0]
    if len(exteriors) != 1:
        raise ValueError("A montagem precisa deixar uma única região fluida conectada. "
                         "Sobreponha as formas de fluido ou faça-as compartilhar uma aresta.")
    points, handles, _ = _restore_curves(*exteriors[0], profiles)
    original = domain_profile(project)
    profile = with_boundaries(points, handles, original, _coincident_sources(points, handles, original))
    solids = []
    for loop, provenance in loops:
        if area(loop) >= 0:
            continue
        side = provenance[0][0]
        owned = set(provenance)
        original_edges = {(side, index) for index in range(len(polygons[side]))}
        if inputs[side].role == "obstacle" and owned == original_edges and len(loop) == len(owned):
            solids.append(inputs[side].shape)
        else:
            solids.append(Solid.polygon(f"Obstáculo {len(solids) + 1}", loop, project.geometry.depth))
    return apply_profile(replace(project, parts=parts), profile, tuple(solids))
