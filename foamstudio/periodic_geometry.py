"""Periodic images of editable obstacles; the project stores each obstacle once."""
import math
import threading
from collections import OrderedDict
from dataclasses import replace
from functools import lru_cache
from itertools import product

from .planar import BoxGrid, area, boolean, edges, inside, intersections, overlay
from .surfaces import section
from .geometry import PLANAR_KINDS


def domain_contour(project):
    if project.profile:return project.profile.samples[0]
    x,y=project.geometry.length,project.geometry.height
    return ((0,0),(x,0),(x,y),(0,y))


def periodic_edges(project):
    if not project.profile:return tuple(edges(domain_contour(project)))
    profile=project.profile
    return tuple((profile.points[i],profile.points[(i+1)%len(profile.points)])
                 for i,role in enumerate(profile.roles) if role=='cyclic')


def contacts(path,contour,tolerance):
    lo=tuple(map(min,zip(*path)));hi=tuple(map(max,zip(*path)))
    nearby=[(a,b) for a,b in edges(contour) if all(max(a[k],b[k])>=lo[k]-tolerance
             and min(a[k],b[k])<=hi[k]+tolerance for k in range(2))]
    return any(intersections(a,b,c,d,tolerance) for a,b in nearby for c,d in edges(path))


@lru_cache(maxsize=2048)
def periodic_outline(solid,contour,count=128,cut_lines=()):
    """Place curve samples at the cuts, avoiding arbitrarily tiny last edges."""
    if solid.kind not in ('circle','ellipse'):return section(solid,count)
    a,b=solid.a,solid.a if solid.kind=='circle' else solid.b
    co,si=math.cos(math.radians(solid.angle)),math.sin(math.radians(solid.angle))
    cuts=[]
    for p,q in cut_lines or edges(contour):
        nx,ny=p[1]-q[1],q[0]-p[0]
        u=a*(nx*co+ny*si);v=b*(-nx*si+ny*co)
        c=nx*(p[0]-solid.x)+ny*(p[1]-solid.y);radius=math.hypot(u,v)
        if abs(c)<radius*(1-1e-13):
            phase=math.atan2(v,u);angle=math.acos(c/radius)
            for t in ((phase-angle)%math.tau,(phase+angle)%math.tau):
                if not any(abs(math.remainder(t-other,math.tau))<1e-10 for other in cuts):cuts.append(t)
    if not cuts:return section(solid,count)
    cuts.sort();angles=[]
    for start,end in zip(cuts,(*cuts[1:],cuts[0]+math.tau)):
        steps=max(1,math.ceil((end-start)*count/math.tau))
        angles.extend(start+(end-start)*i/steps for i in range(steps))
    return tuple(solid.rotate_xy((solid.x+a*math.cos(t),solid.y+b*math.sin(t))) for t in angles)


def box_axes(project):
    return tuple(not project.profile and project.boundaries.faces[2*k] == 'cyclic'
                 and (k < 2 or not project.geometry.planar) for k in range(3))


def canonical_solid(project, solid):
    if project.profile:
        return solid
    limits=(project.geometry.length,project.geometry.height,project.geometry.depth)
    values=(solid.x,solid.y,solid.z)
    changes = {name: value % length for name, value, length, active
               in zip('xyz', values, limits, box_axes(project)) if active and not 0 <= value < length}
    return replace(solid, **changes) if changes else solid


def validate_solid(project, solid):
    box=project.geometry
    if not project.profile:
        solid.check_domain(box,periodic=box_axes(project))
        return
    if solid.kind not in PLANAR_KINDS:
        raise ValueError(f'{solid.name} não é compatível com a dimensão do domínio.')
    # The non-periodic sides remain real boundaries, even in a periodic profile.
    contour,sources=project.profile.samples
    scale=max(box.length,box.height);tolerance=scale*1e-10
    polygon=section(solid,96)
    contained=all(inside(p,contour) for p in polygon) and not contacts(polygon,contour,tolerance)
    if contained:return
    polygon=periodic_outline(solid,contour,cut_lines=periodic_edges(project))
    if not project.profile.pairs:
        raise ValueError(f'{solid.name} deve ficar dentro do contorno desenhado.')
    for a,_,shift in project.periodic_translations():
        index=int(a.removeprefix('face_'))-1
        p,q=project.profile.points[index],project.profile.points[(index+1)%len(project.profile.points)]
        normal=(p[1]-q[1],q[0]-p[0])
        projections=[sum(v*n for v,n in zip(point,normal)) for point in polygon]
        period=abs(sum(v*n for v,n in zip(shift,normal)))
        if max(projections)-min(projections)>=period:
            raise ValueError(f'{solid.name} deve ser menor que o período no eixo periódico.')
    images=solid_images(project,solid)
    for image in images:
        path=periodic_outline(image,contour,cut_lines=periodic_edges(project))
        lo=tuple(map(min,zip(*path)));hi=tuple(map(max,zip(*path)))
        for (a,b),source in zip(edges(contour),sources):
            if (project.profile.roles[source]!='cyclic' and all(max(a[k],b[k])>=lo[k]-tolerance
                    and min(a[k],b[k])<=hi[k]+tolerance for k in range(2)) and any(
                    intersections(a,b,c,d,tolerance) for c,d in edges(path))):
                raise ValueError(f'{solid.name} cruza uma fronteira não periódica do contorno.')
    covered=sum(abs(area(piece)) for image in images for piece in planar_pieces(project,image))
    if not math.isclose(covered,abs(area(polygon)),rel_tol=2e-6,abs_tol=tolerance**2):
        raise ValueError(f'{solid.name} deve permanecer no fluido ou atravessar somente fronteiras periódicas.')


def solid_images(project, solid):
    """Only translations whose bounding boxes meet the fundamental domain."""
    box=project.geometry;low,high=solid.bounds(box)
    if not project.profile:
        limits=(box.length,box.height,box.depth)
        shifts=[tuple(i*length for i in range(math.ceil(-hi/length),math.floor((length-lo)/length)+1))
                if active else (0.,) for lo,hi,length,active in zip(low,high,limits,box_axes(project))]
        return tuple(solid if not (dx or dy or dz) else replace(solid,x=solid.x+dx,y=solid.y+dy,z=solid.z+dz)
                     for dx,dy,dz in sorted(product(*shifts),key=lambda p:sum(v*v for v in p))
                     if all(hi+d>0 and lo+d<length for lo,hi,d,length in zip(low,high,(dx,dy,dz),limits)))
    vectors=[shift for _,_,shift in project.periodic_translations()]
    if not vectors:return (solid,)
    contour=project.profile.samples[0]
    lower=tuple(map(min,zip(*contour)));upper=tuple(map(max,zip(*contour)))
    # A profile has at most two independent translations in XY. Bound lattice
    # coefficients using the whole difference box, so distant centres also work.
    first=vectors[0];basis=[first]
    second=next((v for v in vectors[1:] if abs(first[0]*v[1]-first[1]*v[0])>1e-12*math.hypot(*v)*math.hypot(*first)),None)
    if second:basis.append(second)
    corners=tuple(product(*[(a-hi,b-lo) for a,b,lo,hi in zip(lower,upper,low,high)]))
    if len(basis)==1:
        length=sum(v*v for v in first)
        coefficients=[(sum(a*b for a,b in zip(p,first))/length,) for p in corners]
    else:
        a,b=basis;det=a[0]*b[1]-a[1]*b[0]
        coefficients=[((x*b[1]-y*b[0])/det,(a[0]*y-a[1]*x)/det) for x,y in corners]
    ranges=[range(math.floor(min(values))-1,math.ceil(max(values))+2) for values in zip(*coefficients)]
    result=[]
    for row in product(*ranges):
        dx,dy=(sum(n*v[k] for n,v in zip(row,basis)) for k in range(2))
        if all(hi+d>a and lo+d<b for lo,hi,d,a,b in zip(low,high,(dx,dy),lower,upper)):
            result.append(replace(solid,x=solid.x+dx,y=solid.y+dy))
    return tuple(result)


def image_rows(project):
    return tuple((i,image) for i,solid in enumerate(project.solids) for image in solid_images(project,solid))


def crosses_periodic(project):
    if project.profile:
        if not project.profile.pairs:return False
        contour=project.profile.samples[0]
        return any(not all(inside(p,contour) for p in section(s)) or len(solid_images(project,s))>1 for s in project.solids)
    limits=(project.geometry.length,project.geometry.height,project.geometry.depth)
    return any(any(active and (lo<=0 or hi>=length) for lo,hi,length,active in
                   zip(*solid.bounds(project.geometry),limits,box_axes(project))) for solid in project.solids)


def clip_polygon(points, low, high):
    """Clip a convex polygon (2D or 3D) against an axis-aligned box."""
    result=list(points)
    for axis,(lo,hi) in enumerate(zip(low,high)):
        for limit,sign in ((lo,1),(hi,-1)):
            original=result;result=[]
            if not original:return ()
            for a,b in zip(original,original[1:]+original[:1]):
                ia=(a[axis]-limit)*sign>=0;ib=(b[axis]-limit)*sign>=0
                if ia:result.append(a)
                if ia!=ib:
                    t=(limit-a[axis])/(b[axis]-a[axis])
                    result.append(tuple(limit if k==axis else x+t*(y-x) for k,(x,y) in enumerate(zip(a,b))))
    # Intersections at a vertex can occur twice; retain only nonzero edges.
    return tuple(p for i,p in enumerate(result) if math.dist(p,result[i-1])>1e-14)


def clip_segment(a,b,low,high):
    start,end=0.,1.
    for x,y,lo,hi in zip(a,b,low,high):
        if x==y:
            if not lo<=x<=hi:return ()
        else:
            enter,leave=sorted(((lo-x)/(y-x),(hi-x)/(y-x)))
            start,end=max(start,enter),min(end,leave)
            if start>=end:return ()
    return tuple(tuple(x+t*(y-x) for x,y in zip(a,b)) for t in (start,end))


def planar_pieces(project, image):
    contour=domain_contour(project)
    return _planar_pieces(image,contour,project.profile is None,periodic_edges(project))


@lru_cache(maxsize=2048)
def _planar_pieces(image, contour, rectangular,cut_lines):
    path=periodic_outline(image,contour,cut_lines=cut_lines)
    if rectangular and image.kind!='polygon':
        clipped=clip_polygon(path,(0,0),contour[2])
        return (clipped,) if len(clipped)>=3 and abs(area(clipped))>1e-20 else ()
    if all(inside(p,contour) for p in path) and not contacts(path,contour,1e-12):
        return (path,)
    return tuple(boolean(path,contour,'intersection'))


_FLUID_LOOPS_CACHE = OrderedDict()
_FLUID_LOOPS_LOCK = threading.RLock()


def fluid_loops(project):
    """Clipped fluid loops with original boundary identities on every segment."""
    key = (
        project.geometry,
        project.solids,
        project.boundaries,
        project.profile,
        project.patch_pairs,
        project.external is not None,
    )
    with _FLUID_LOOPS_LOCK:
        cached = _FLUID_LOOPS_CACHE.get(key)
        if cached is not None:
            _FLUID_LOOPS_CACHE.move_to_end(key)
            return cached
    result = _compute_fluid_loops(project)
    with _FLUID_LOOPS_LOCK:
        _FLUID_LOOPS_CACHE[key] = result
        if len(_FLUID_LOOPS_CACHE) > 64:
            _FLUID_LOOPS_CACHE.popitem(last=False)
    return result


def _compute_fluid_loops(project):
    rectangular = project.profile is None
    if not rectangular:
        contour, sources = project.profile.samples
        outer_names = tuple(f"face_{i + 1}" for i in sources)
    else:
        x, y = project.geometry.length, project.geometry.height
        contour = ((0, 0), (x, 0), (x, y), (0, y))
        outer_names = ("lower", "outlet", "upper", "inlet")
    cut_lines = periodic_edges(project)
    obs_paths, obs_names = [], []
    images = image_rows(project)
    for index, image in images:
        path = periodic_outline(image, contour, cut_lines=cut_lines)
        groups = image.groups(index + 1)
        obs_names.append(groups if len(groups) > 1 else groups * len(path))
        obs_paths.append(path)
    if not obs_paths:
        return ((contour, outer_names),)
    tolerance = max(
        max(math.dist(contour[0], p) for p in c)
        for c in (contour, *obs_paths)
    ) * 1e-9
    obs_bounds = [(min(xs), min(ys), max(xs), max(ys)) for xs, ys in (zip(*p) for p in obs_paths)]
    grid = BoxGrid(obs_bounds, padding=tolerance)
    isolated_loops = []
    overlay_contours = [contour]
    overlay_names = [outer_names]
    overlay_bounds = []
    def separated_circles(i, j):
        # Bounding squares can touch even in a bed of disjoint circular grains.
        a, b = images[i][1], images[j][1]
        return (a.kind == b.kind == "circle" and
                math.hypot(a.x-b.x, a.y-b.y) > a.a + b.a + 10*tolerance)

    for k, (path, gnames, box) in enumerate(zip(obs_paths, obs_names, obs_bounds)):
        ax0, ay0, ax1, ay1 = box
        overlaps_other = any(
            j != k and ax1 >= obs_bounds[j][0] - tolerance and obs_bounds[j][2] >= ax0 - tolerance
            and ay1 >= obs_bounds[j][1] - tolerance and obs_bounds[j][3] >= ay0 - tolerance
            and not separated_circles(k, j)
            for j in grid.query_box(ax0, ay0, ax1, ay1)
        )
        if not overlaps_other:
            if rectangular:
                strictly_inside = ax0 > tolerance and ay0 > tolerance and ax1 < x - tolerance and ay1 < y - tolerance
            else:
                strictly_inside = inside(path[0], contour) and not contacts(path, contour, tolerance)
        else:
            strictly_inside = False
        if strictly_inside:
            if area(path) > 0:
                isolated_loops.append(((path[0], *path[:0:-1]), gnames[::-1]))
            else:
                isolated_loops.append((path, gnames))
        else:
            overlay_contours.append(path)
            overlay_names.append(gnames)
            overlay_bounds.append(box)
    if len(overlay_contours) == 1:
        return ((contour, outer_names), *isolated_loops)
    overlay_grid = BoxGrid(overlay_bounds, padding=0.0)

    def filled(p):
        if not inside(p, contour):
            return False
        px, py = p
        for idx in overlay_grid.query_point(px, py):
            a, b, c, d = overlay_bounds[idx]
            if a <= px <= c and b <= py <= d and inside(p, overlay_contours[idx + 1]):
                return False
        return True

    result = [(loop, tuple(overlay_names[side][edge] for side, edge in mapping))
              for loop, mapping in overlay(overlay_contours, filled)]
    result.extend(isolated_loops)
    return tuple(result)
