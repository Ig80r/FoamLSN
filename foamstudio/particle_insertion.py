"""One deterministic insertion plan shared by the physics preview and DEM writer."""

import math
import random
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING

from .cfdem_periodic import nearby_images


def insertion_plan(settings, low, high, planar, dt, mesh_points=()):
    middle_z = (low[2] + high[2]) / 2
    cylinder = planar and settings.coupling in ("auto", "resolved")
    if settings.insertion_mode == "script":
        return tuple((step, (*point[:2], middle_z) if len(point) == 2 or cylinder else point, velocity)
                     for step, point, velocity in settings.insertion_events)
    origin = settings.insertion_origin_m or tuple((a + b) / 2 for a, b in zip(low, high))
    rng = random.Random(settings.insertion_seed)
    result = []
    batches = defaultdict(list)
    for index in range(settings.particles):
        if settings.insertion_mode == "per_second":
            step = int((Decimal(index) / Decimal(str(settings.insertion_rate)) /
                        Decimal(str(dt))).to_integral_value(rounding=ROUND_CEILING))
        elif settings.insertion_mode == "per_steps":
            step = (index // settings.insertion_batch) * settings.insertion_every
        else:
            step = 0
        batches[step + settings.insertion_start].append(index)
    for step, indices in batches.items():
        placed = []
        for number, index in enumerate(indices):
            if settings.insertion_pattern == "mesh":
                points = settings.positions_for_insertion or mesh_points
                if not points:
                    raise ValueError("Gere a malha para visualizar a inserção automática, ou escolha Linha/Nuvem.")
                point = points[index % len(points)]
                point = (*point[:2], origin[2]) if len(point) == 2 else point
            elif settings.insertion_pattern == "line":
                point = list(origin)
                axis = settings.insertion_axis
                if planar and axis == 2:
                    raise ValueError("Em 2D, a linha deve seguir X ou Y.")
                point[axis] += ((number / (len(indices) - 1) - .5) if len(indices) > 1 else 0) * settings.insertion_extent_m[axis]
                point = tuple(point)
            else:
                diameter = settings.diameter_um * 1e-6
                for _ in range(10000):
                    point = tuple(origin[axis] + (rng.random() - .5) * settings.insertion_extent_m[axis]
                                  if axis < 2 or not planar else origin[axis] for axis in range(3))
                    if all(math.dist(point, other) >= diameter * (1 + 1e-9) for other in placed):
                        break
                else:
                    raise ValueError("A nuvem é pequena para o lote e o diâmetro. Aumente a região de inserção.")
            if cylinder:
                point = (*point[:2], middle_z)
            placed.append(point)
            result.append((step, tuple(point), settings.insertion_velocity))
    return tuple(result)


def write_insertion_schedule(dem, events, substeps, exchanges, diameter, density, low, high, periodic):
    """Advance DEM exactly to each event inside a CFD exchange; never overlap particles.

    All commands run collectively through CFDEM's insertion model. A temporary
    spherical region checks the actual current particle centers before insertion,
    including periodic images. Unlike insert/pack, this also supports dimension 2.
    """
    schedule = dem / "schedule"
    schedule.mkdir(exist_ok=True)
    by_exchange = defaultdict(list)
    for event in events:
        if event[0] > 0:
            by_exchange[event[0] // substeps].append(event)
    for exchange in range(exchanges):
        current = exchange * substeps
        lines = []
        for step, point, velocity in by_exchange[exchange]:
            if step > current:
                lines.append(f"run {step - current}")
                current = step
            images = tuple(nearby_images(point, diameter, low, high, periodic))
            for index, image in enumerate(images):
                coordinates = " ".join(f"{v:.17g}" for v in image)
                lines.append(f"region foamlsnCheck{index} sphere {coordinates} {diameter * (1 + 1e-10):.17g} units box")
            if len(images) > 1:
                lines.append(f"region foamlsnCheck union {len(images)} " + " ".join(f"foamlsnCheck{i}" for i in range(len(images))))
                region = "foamlsnCheck"
            else:
                region = "foamlsnCheck0"
            coordinates = " ".join(f"{v:.17g}" for v in point)
            speed = " ".join(f"{v:.17g}" for v in velocity)
            lines += [f"group foamlsnNear region {region}",
                      "group foamlsnBefore union all",
                      f'if "$(count(foamlsnNear)) == 0" then "create_atoms 1 single {coordinates} units box" '
                      f'"print \'FOAMLSN_INSERTED step={step}\'" '
                      f'else "print \'FOAMLSN_INSERTION_SKIPPED step={step} position={coordinates}: local ocupado\'"',
                      "group foamlsnNew subtract all foamlsnBefore",
                      f"set group foamlsnNew diameter {diameter:.17g} density {density:.17g}",
                      f"velocity foamlsnNew set {speed} units box",
                      "group foamlsnNew delete", "group foamlsnBefore delete", "group foamlsnNear delete"]
            if len(images) > 1:
                lines.append("region foamlsnCheck delete")
            lines.extend(f"region foamlsnCheck{i} delete" for i in range(len(images)))
        lines.append(f"run {(exchange + 1) * substeps - current}")
        (schedule / f"{exchange * substeps}.in").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (dem / "insertion.in").write_text('include ../DEM/schedule/$(step).in\n', encoding="ascii")
    return ("liggghtsCommandModels (foamlsnInsertion writeLiggghts);\n"
            'writeLiggghtsProps { writeLastOnly off; path "../DEM/post/restart"; overwrite on; }\n')
