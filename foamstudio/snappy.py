"""Native snappyHexMesh controls for 3D cases and temporary planar slabs."""

import math
from dataclasses import replace

from .geometry import VOLUME_KINDS, foam_vector


SLAB_LAYERS = 4


def slab_depth(project):
    box, mesh = project.geometry, project.mesh
    return SLAB_LAYERS * math.sqrt((box.length / mesh.nx) * (box.height / mesh.ny))


def snappy_case_project(project):
    if project.mesh.method != "snappy":
        return project
    parts = [part for part in project.parts if part.shape.kind in VOLUME_KINDS and part.role != "guide"]
    fluids = [part.shape for part in parts if part.role == "fluid"]
    if not fluids:
        return project
    if len(fluids) != 1 or fluids[0].kind != "box":
        raise ValueError("Para usar snappy nesta montagem, defina uma única caixa de fluido. Use Gmsh 3D para os demais domínios CAD.")
    domain = fluids[0]
    if domain.angle:
        raise ValueError("Domínio girado requer Gmsh 3D; o snappy desta montagem usa caixa alinhada aos eixos.")
    origin, _ = domain.bounds(project.geometry)
    box = replace(project.geometry, length=domain.a, height=domain.b, depth=domain.c)
    solids = tuple(replace(p.shape, x=p.shape.x-origin[0], y=p.shape.y-origin[1], z=p.shape.z-origin[2])
                   for p in parts if p.role == "obstacle")
    return replace(project, geometry=box, solids=solids, profile=None)


def analytic_surface(shape, box, name, depth=None):
    if shape.kind == "sphere":
        return (f"{name} {{ type searchableSphere; centre {foam_vector((shape.x, shape.y, shape.z))};"
                f" radius {shape.a:.15g}; }}")
    if shape.kind in ("circle", "cylinder"):
        if depth is not None and shape.kind == "circle":
            low, high = -depth, 2 * depth
        elif shape.kind == "cylinder":
            a, b = shape.bounds(box)
            low, high = a[2], b[2]
        else:
            return None
        p1, p2 = (foam_vector((shape.x, shape.y, z)) for z in (low, high))
        return f"{name} {{ type searchableCylinder; point1 {p1}; point2 {p2}; radius {shape.a:.15g}; }}"
    return None


def stl_resolution(project, shape):
    box, mesh = project.geometry, project.mesh
    if shape.kind not in ("ellipsoid", "cone"):
        return {}
    h = math.ldexp(min(box.length / mesh.nx, box.height / mesh.ny, box.depth / mesh.nz),
                   -min(16, mesh.refinement))
    radius = max(shape.a, shape.b, shape.c) if shape.kind == "ellipsoid" else shape.a
    angle = math.acos(max(-1., min(1., 1 - .065 * h / radius)))
    count = min(256, max(24, math.ceil(math.pi / angle))) if angle else 256
    return {"samples": count, "stacks": max(12, (count + 1) // 2)}


def snappy_contents(project):
    mesh, box = project.mesh, project.geometry
    planar = mesh.method == "snappy2d"
    names = [f"solid_{i}" for i in range(1, len(project.meshing_solids) + 1)]
    depth = slab_depth(project) if planar else box.depth
    nz = SLAB_LAYERS if planar else mesh.nz
    surfaces = []
    for name, solid in zip(names, project.meshing_solids):
        surface = analytic_surface(solid, box, name, depth if planar else None)
        surfaces.append("    " + (surface or f"{name}.stl {{ type triSurfaceMesh; name {name}; }}"))
    levels = "\n".join(
        f"        {name} {{ level ({mesh.refinement} {mesh.refinement}); patchInfo {{ type wall; }} }}"
        for name in names
    )
    regions = ""
    if planar and mesh.refinement:
        bands = f"({mesh.refine_band:.15g} {mesh.refinement})"
        if mesh.refinement > 1:
            bands += f" ({2 * mesh.refine_band:.15g} {mesh.refinement - 1})"
        regions = "\n".join(f"        {name} {{ mode distance; levels ({bands}); }}" for name in names) if mesh.refine_obstacles else ''
    base=max(box.length/mesh.nx,box.height/mesh.ny)
    if planar:
        for index,region in enumerate(project.refinement_regions,1):
            if not region.enabled:
                continue
            name=f'refine_region_{index}'
            surface=analytic_surface(region.shape,box,name,depth)
            surfaces.append('    '+(surface or f'{name}.stl {{ type triSurfaceMesh; name {name}; }}'))
            level=max(0,math.ceil(math.log2(base/region.cell_size)))
            regions+=f'\n        {name} {{ mode inside; levels ((1e15 {level})); }}'
        if mesh.refine_outer_walls:
            for index,role in enumerate(project.boundaries.faces[:4]):
                if role not in ('wall','slip'):
                    continue
                axis=index//2;side=index%2;size=(box.length,box.height)[axis]
                low=[-1e-8,-1e-8,-depth];high=[box.length+1e-8,box.height+1e-8,2*depth]
                if side:low[axis]=size-mesh.outer_wall_band
                else:high[axis]=mesh.outer_wall_band
                name=f'refine_outer_{index}'
                surfaces.append(f'    {name} {{ type searchableBox; min {foam_vector(low)}; max {foam_vector(high)}; }}')
                level=max(0,math.ceil(math.log2(base/mesh.outer_wall_size))) if mesh.outer_wall_size else mesh.refinement
                regions+=f'\n        {name} {{ mode inside; levels ((1e15 {level})); }}'
    geometry = "\n".join(surfaces)
    background_cells = mesh.nx * mesh.ny * nz
    max_cells = min(2_147_483_647, max(1_000_000, background_cells * 16))
    seed = foam_vector((0.37 * box.length / mesh.nx, 0.37 * box.height / mesh.ny, 0.37 * depth / nz))
    return f"""castellatedMesh true;
snap true;
addLayers false;
singleRegionName true;
mergeTolerance 1e-7;
geometry
{{
{geometry}
}}
castellatedMeshControls
{{
    maxLocalCells {max_cells};
    maxGlobalCells {max_cells};
    minRefinementCells 0;
    maxLoadUnbalance 0.1;
    nCellsBetweenLevels 3;
    features ();
    refinementSurfaces
    {{
{levels}
    }}
    resolveFeatureAngle 30;
    refinementRegions
    {{
{regions}
    }}
    locationInMesh {seed};
    allowFreeStandingZoneFaces true;
}}
snapControls
{{
    nSmoothPatch 3;
    tolerance 2;
    nSolveIter 30;
    nRelaxIter 5;
    nFeatureSnapIter 10;
    implicitFeatureSnap true;
    explicitFeatureSnap false;
    multiRegionFeatureSnap false;
}}
addLayersControls
{{
    relativeSizes true;
    layers {{}}
    expansionRatio 1;
    finalLayerThickness 0.3;
    minThickness 0.1;
    nGrow 0;
    featureAngle 60;
    nRelaxIter 3;
    nSmoothSurfaceNormals 1;
    nSmoothNormals 3;
    nSmoothThickness 10;
    maxFaceThicknessRatio 0.5;
    maxThicknessToMedialRatio 0.3;
    minMedialAxisAngle 90;
    nBufferCellsNoExtrude 0;
    nLayerIter 50;
}}
meshQualityControls
{{
    maxNonOrtho 65;
    maxBoundarySkewness 20;
    maxInternalSkewness 4;
    maxConcave 80;
    minVol 1e-18;
    minTetQuality 1e-15;
    minArea -1;
    minTwist 0.02;
    minDeterminant 0.001;
    minFaceWeight 0.05;
    minVolRatio 0.01;
    minTriangleTwist -1;
    nSmoothScale 4;
    errorReduction 0.75;
}}
"""
