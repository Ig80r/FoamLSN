"""Read serial or uncollated MPI fields on the original mesh, without reconstruction.

cellProcAddressing maps each rank's cell labels to the original global mesh.
Only addressing is cached; time fields are loaded when requested by the viewer.
"""
import re
import json
from pathlib import Path

from .field_data import field_times,read_items
from .solution_results import internal_values,patch_fluxes


class CaseFields:
    def __init__(self,case,*,decomposed=None):
        self.case=Path(case)
        self.ranks=sorted((p for p in self.case.glob('processor*') if p.is_dir() and re.fullmatch(r'processor\d+',p.name)),
                          key=lambda p:int(p.name[9:]))
        root_times=field_times(self.case)
        if decomposed is None and self.ranks:
            result=self.case/'result.json'
            if result.is_file():
                mode=json.loads(result.read_text(encoding='utf-8')).get('reconstruction',{})
                if isinstance(mode,dict) and mode.get('mode')=='decomposed':decomposed=True
            coupled=self.case.parent/'cfdem-input.json'
            if self.case.name=='CFD' and coupled.is_file():
                if json.loads(coupled.read_text(encoding='utf-8')).get('reconstruction_mode')=='decomposed':decomposed=True
        self.decomposed=bool(self.ranks and not any(float(t)>0 for t in root_times)) if decomposed is None else decomposed
        self.address=None;self.count=None
        if self.decomposed:
            if not self.ranks:raise ValueError('Não há pastas processorN para ler os resultados decompostos.')
            if [int(p.name[9:]) for p in self.ranks]!=list(range(len(self.ranks))):
                raise ValueError('Há uma pasta processorN ausente nos resultados MPI.')
            common=set(field_times(self.ranks[0]))
            for rank in self.ranks[1:]:common.intersection_update(field_times(rank))
            self.times=sorted(common,key=float)
        else:self.times=root_times

    def _addressing(self,count):
        if self.address is not None:
            if count!=self.count:raise ValueError('A malha global mudou depois da leitura do mapeamento MPI.')
            return self.address
        maps=[];seen=bytearray(count)
        for rank in self.ranks:
            path=rank/'constant/polyMesh/cellProcAddressing'
            if not path.is_file():raise ValueError(f'Mapeamento cellProcAddressing ausente em {rank.name}.')
            labels=read_items(path,lambda body:tuple(map(int,body.split())))
            for label in labels:
                if not 0<=label<count or seen[label]:
                    raise ValueError('O mapeamento MPI tem células repetidas ou fora da malha global.')
                seen[label]=1
            maps.append(labels)
        if not all(seen):raise ValueError('Os resultados MPI não cobrem todas as células da malha global.')
        self.address=tuple(maps);self.count=count
        return self.address

    def has_field(self,time,name):
        roots=self.ranks if self.decomposed else (self.case,)
        return all((root/time/name).is_file() for root in roots)

    def read(self,time,name,kind,count,*,vectors=False):
        if not self.decomposed:return internal_values(self.case/time/name,kind,count,vectors=vectors)
        if time not in self.times:raise ValueError(f'O instante {time} não está completo em todos os processos MPI.')
        values=[None]*count
        for rank,labels in zip(self.ranks,self._addressing(count)):
            local=internal_values(rank/time/name,kind,len(labels),vectors=vectors)
            for label,value in zip(labels,local):values[label]=value
        return values

    def fluxes(self,time,names):
        """Sum only physical patch fluxes; processor interfaces never contribute."""
        total={}
        for rank in self.ranks:
            text=(rank/'constant/polyMesh/boundary').read_text(encoding='ascii')
            sizes={}
            for name in names:
                match=re.search(rf'(?m)^\s*{re.escape(name)}\s*\{{[^{{}}]*\bnFaces\s+(\d+)\s*;',text)
                if match:sizes[name]=int(match[1])
            for name,value in patch_fluxes(rank/time/'phi',sizes).items():
                total[name]=total.get(name,0.)+value
        return total
