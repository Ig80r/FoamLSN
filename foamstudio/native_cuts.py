"""Optional native tetrahedral sections; general polyhedra keep the Python slicer."""
import ctypes as ct
from array import array
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


@lru_cache(maxsize=1)
def library():
    package=Path(__file__).resolve().parent
    source=package.parent/'packaging'/'cuts.c'
    suffix='.dll' if os.name=='nt' else '.so'
    target=package/('_slicer'+suffix)
    if source.is_file():
        target=package/('_slicer_'+sha256(source.read_bytes()).hexdigest()[:12]+suffix)
    try:return ct.CDLL(str(target))
    except OSError:pass
    compiler=shutil.which('gcc') or shutil.which('clang')
    if not compiler or not source.is_file():return None
    try:
        with TemporaryDirectory(dir=package,prefix='.renderer-') as folder:
            output=Path(folder)/target.name
            command=[compiler,'-O3','-shared','-std=c11',str(source),'-o',str(output)]
            if os.name!='nt':command+=['-fPIC','-lm']
            subprocess.run(command,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            os.replace(output,target)
        return ct.CDLL(str(target))
    except (OSError,subprocess.SubprocessError):return None


class TetSlicer:
    @classmethod
    def build(cls,mesh):
        if any(len(face)!=3 for face in mesh.faces):return None
        lib=library()
        if lib is None:return None
        uint=ct.c_uint32;ptr=ct.POINTER(uint);double=ct.POINTER(ct.c_double)
        lib.build_tets.argtypes=(ptr,ptr,ptr,uint,uint,uint,ptr);lib.build_tets.restype=ct.c_int
        lib.slice_tets.argtypes=(double,ptr,uint,ct.c_int,ct.c_double,double,ptr,ct.POINTER(ct.c_uint8))
        lib.slice_tets.restype=uint
        def buffer(kind,ctype,values):
            data=array(kind,values)
            return (ctype*len(data)).from_buffer(data)
        faces=buffer('I',uint,(i for face in mesh.faces for i in face))
        owners=buffer('I',uint,mesh.owners);neighbours=buffer('I',uint,mesh.neighbours)
        tets=(uint*(4*mesh.count))()
        if not lib.build_tets(faces,owners,neighbours,len(mesh.faces),len(mesh.neighbours),mesh.count,tets):return None
        result=cls();result.lib=lib;result.mesh=mesh;result.tets=tets
        result.points=buffer('d',ct.c_double,(v for p in mesh.points for v in p))
        return result

    def slice(self,axis,fraction):
        from .volume_view import Surface
        low,high=self.mesh.low[axis],self.mesh.high[axis]
        plane=low+fraction*(high-low)+(high-low)*1e-9*(-1 if fraction>=.5 else 1)
        args=self.points,self.tets,self.mesh.count,axis,plane
        capacity=self.lib.slice_tets(*args,None,None,None)
        xyz=(ct.c_double*(12*capacity))();ids=(ct.c_uint32*capacity)();sizes=(ct.c_uint8*capacity)()
        count=self.lib.slice_tets(*args,xyz,ids,sizes)
        points=[];triangles=[];labels=[];edges=set()
        for i in range(count):
            polygon=tuple(tuple(xyz[12*i+3*j+k] for k in range(3)) for j in range(sizes[i]))
            base=len(points);points.extend(polygon)
            for j in range(1,len(polygon)-1):triangles.append((base,base+j,base+j+1));labels.append(ids[i])
            for a,b in zip(polygon,polygon[1:]+polygon[:1]):edges.add((a,b) if a<b else (b,a))
        return Surface(tuple(points),tuple(triangles),tuple(labels),tuple(edges))
