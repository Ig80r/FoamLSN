"""Match rectangular translational CFD periodicity to the native DEM box."""
import math
from itertools import product
from pathlib import Path
import sys


def periodic_axes(mesh, roles, *, allow_partial=False):
    """Validate box periodicity; optionally accept conformal fluid openings."""
    widths=tuple(b-a for a,b in zip(mesh.low,mesh.high))
    tolerance=max(1e-12,math.hypot(*widths)*1e-7)
    areas={}
    faces_by_side={}
    for name,role in roles.items():
        if role!='cyclic':continue
        faces=[mesh.faces[i] for i in mesh.patches.get(name,())]
        vertices={i for face in faces for i in face}
        candidates=[(axis,side) for axis in range(3) for side,plane in enumerate((mesh.low[axis],mesh.high[axis]))
                    if vertices and all(abs(mesh.points[i][axis]-plane)<=tolerance for i in vertices)]
        if len(candidates)!=1:
            raise ValueError('O DEM periódico requer faces opostas da caixa em X, Y ou Z; '
                             f'a fronteira {name} é inclinada, interna ou incompleta.')
        axis,side=candidates[0];u,v=[k for k in range(3) if k!=axis]
        faces_by_side.setdefault((axis,side),[]).extend(faces)
        area=sum(abs(sum(mesh.points[a][u]*mesh.points[b][v]-mesh.points[b][u]*mesh.points[a][v]
                         for a,b in zip(face,face[1:]+face[:1])))/2 for face in faces)
        areas[axis,side]=areas.get((axis,side),0)+area
    result=[]
    for axis in range(3):
        active=any((axis,side) in areas for side in (0,1))
        expected=math.prod(widths[k] for k in range(3) if k!=axis)
        if active and allow_partial:
            first,second=(areas.get((axis,side),0) for side in (0,1))
            if first<=0 or second<=0 or abs(first-second)>max(first,second)*1e-5 or max(first,second)>expected*(1+1e-5):
                raise ValueError(f'As aberturas periódicas DEM em {"XYZ"[axis]} precisam ter a mesma área nas faces opostas.')
            from .periodic import order_faces
            groups={name:[(0,face) for face in faces_by_side.get((axis,side),())]
                    for side,name in enumerate(('periodic_lower','periodic_upper'))}
            shift=tuple(widths[k] if k==axis else 0 for k in range(3))
            try:
                order_faces(groups,mesh.points,(('periodic_lower','periodic_upper',shift),))
            except ValueError as error:
                raise ValueError(f'Os recortes dos obstáculos e os nós periódicos em {"XYZ"[axis]} '
                                 'precisam coincidir por translação.') from error
        elif active and any(abs(areas.get((axis,side),0)-expected)>expected*1e-5 for side in (0,1)):
            raise ValueError(f'A periodicidade DEM em {"XYZ"[axis]} exige as duas faces completas '
                             'e opostas do domínio, com a mesma translação da caixa.')
        result.append(active)
    return tuple(result)


def canonical_position(point, low, high, axes):
    return tuple(a+(p-a)%(b-a) if active else p for p,a,b,active in zip(point,low,high,axes))


def image_distance(first,second,low,high,axes):
    delta=[a-b for a,b in zip(first,second)]
    for k,active in enumerate(axes):
        if active:
            length=high[k]-low[k];delta[k]-=round(delta[k]/length)*length
    return math.hypot(*delta)


def nearby_images(point,radius,low,high,axes):
    coordinates=[]
    for p,a,b,active in zip(point,low,high,axes):
        options=[p]
        if active and p-radius<a:options.append(p+b-a)
        if active and p+radius>b:options.append(p-b+a)
        coordinates.append(options)
    return product(*coordinates)


def patch_native_sources(source):
    """Make the pinned public divided mapper honour nonperiodic directions too."""
    source=Path(source)/'lagrangian/cfdemParticle'
    changes=[]
    marker='FOAMLSN_PERIODIC_AXES_V1'
    cloud=source/'cfdemCloud/cfdemCloud.C'
    data=cloud.read_text()
    if marker not in data:
        needle='#include "versionInfo.H"'
        if data.count(needle)!=1:raise ValueError('Versão CFDEM não reconhecida para o mapeamento periódico.')
        block='''
    // FOAMLSN_PERIODIC_AXES_V1: also used by the non-IB divided mapper.
    if (checkPeriodicCells_ && couplingProperties_.found("wall_blockPeriodicityCheck"))
    {
        const dictionary& blocked = couplingProperties_.subDict("wall_blockPeriodicityCheck");
        wall_periodicityCheckRange_[0] = readBool(blocked.lookup("x")) ? 0 : 1;
        wall_periodicityCheckRange_[1] = readBool(blocked.lookup("y")) ? 0 : 1;
        wall_periodicityCheckRange_[2] = readBool(blocked.lookup("z")) ? 0 : 1;
    }
'''
        changes.append((cloud,data.replace(needle,needle+'\n'+block,1)))
    weighted=source/'subModels/voidFractionModel/dividedVoidFraction/setWeightedSource.H'
    data=weighted.read_text()
    if marker not in data:
        needle='for(int iDir=0;iDir<3;iDir++) {'
        if data.count(needle)!=1:raise ValueError('Modelo divided do CFDEM não reconhecido para periodicidade.')
        replacement=needle+'\n        // '+marker+'\n        if (particleCloud_.wall_periodicityCheckRange(iDir) == 0) continue;'
        changes.append((weighted,data.replace(needle,replacement,1)))
    for path,data in changes:path.write_text(data)
    print('Mapeamento periódico CFDEM por direção: '+('atualizado' if changes else 'já atualizado'))


if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--patch':raise SystemExit('Uso: cfdem_periodic.py --patch CFDEM_SRC_DIR')
    patch_native_sources(sys.argv[2])
