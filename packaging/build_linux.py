"""Build Debian and self-extracting Linux x86_64 installers from source."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import tomllib


ROOT=Path(__file__).resolve().parents[1]


def write(path,text,mode=0o644):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(text,encoding='utf-8',newline='\n');path.chmod(mode)


def payload(root,destination,commit):
    ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo','*.dll','*.so','*.pyd','.renderer-*','*-cases')
    for name in ('foamstudio','examples'):
        shutil.copytree(root/name,destination/name,ignore=ignore)
    for name in ('README.md','CHANGELOG.md'):shutil.copy2(root/name,destination/name)
    for name in ('install_openfoam.sh','install_cfdem.sh','cfdem-profile.sh'):
        write(destination/name,(root/'packaging'/name).read_text(),0o755)
    write(destination/'uninstall_linux.py',(root/'packaging/uninstall_linux.py').read_text())
    write(destination/'bin/foamlsn',(root/'packaging/linux_launcher.sh').read_text(),0o755)
    for name in ('raster.c','cuts.c'):
        write(destination/'packaging'/name,(root/'packaging'/name).read_text())
    for path in destination.rglob('*'):
        if path.is_file():path.chmod(0o755 if path.suffix=='.sh' or path.name=='foamlsn' else 0o644)
    for name,target in (('raster.c','_raster.so'),('cuts.c','_slicer_'+hashlib.sha256((destination/'packaging/cuts.c').read_bytes()).hexdigest()[:12]+'.so')):
        subprocess.run(['gcc','-O3','-shared','-fPIC','-std=c11',str(destination/'packaging'/name),
                        '-o',str(destination/'foamstudio'/target),'-lm'],check=True)
    version=tomllib.loads((root/'pyproject.toml').read_text())['project']['version']
    write(destination/'BUILDINFO.json',json.dumps({'version':version,'source_commit':commit,'architecture':'x86_64',
          'python_minimum':'3.12','build_platform':platform.platform()},indent=2)+'\n')
    return version


def tar_payload(source):
    data=io.BytesIO()
    with gzip.GzipFile(fileobj=data,mode='wb',mtime=0) as compressed:
        with tarfile.open(fileobj=compressed,mode='w',format=tarfile.PAX_FORMAT) as archive:
            for path in sorted(source.rglob('*')):
                if not path.is_file():continue
                info=tarfile.TarInfo(path.relative_to(source).as_posix())
                info.size=path.stat().st_size;info.mode=0o755 if path.stat().st_mode & 0o111 else 0o644
                with path.open('rb') as stream:archive.addfile(info,stream)
    return data.getvalue()


def build_run(root,source,target,version):
    body=tar_payload(source)
    code=(root/'packaging/install_linux.py').read_text()
    header=("#!/bin/sh\nset -eu\npython=${FOAMLSN_PYTHON:-python3}\n"
            'command -v "$python" >/dev/null 2>&1 || { echo "Instale Python 3.12+ e Tkinter." >&2; exit 2; }\n'
            'exec "$python" - "$0" "$@" <<\'__FOAMLSN_INSTALL_PYTHON__\'\n'
            f'BUNDLE_VERSION={version!r}\nPAYLOAD_SHA256={hashlib.sha256(body).hexdigest()!r}\n'+code+
            '\n__FOAMLSN_INSTALL_PYTHON__\n__FOAMLSN_PAYLOAD_BELOW__\n')
    target.write_bytes(header.encode('utf-8')+body);target.chmod(0o755)


def build_deb(source,target,version):
    with TemporaryDirectory(prefix='foamlsn-deb-') as folder:
        stage=Path(folder);app=stage/'opt/foamlsn';shutil.copytree(source,app)
        commands={'foamlsn':'exec /opt/foamlsn/bin/foamlsn "$@"',
                  'foamlsn-install-openfoam':'if [ "$#" -eq 0 ]; then set -- 2606; fi\nexec /opt/foamlsn/install_openfoam.sh "$@"',
                  'foamlsn-install-cfdem':'exec /opt/foamlsn/install_cfdem.sh "$@"'}
        for name,command in commands.items():write(stage/'usr/bin'/name,'#!/bin/sh\n'+command+'\n',0o755)
        write(stage/'usr/share/applications/io.github.Ig80r.FoamLSN.desktop',
              '[Desktop Entry]\nType=Application\nName=FoamLSN\nComment=CFD e CFD–DEM com OpenFOAM\n'
              'Exec=/usr/bin/foamlsn\nIcon=io.github.Ig80r.FoamLSN\nTerminal=false\nCategories=Science;Engineering;\n')
        icon=stage/'usr/share/icons/hicolor/scalable/apps/io.github.Ig80r.FoamLSN.svg'
        icon.parent.mkdir(parents=True);shutil.copy2(source/'foamstudio/assets/mark.svg',icon)
        docs=stage/'usr/share/doc/foamlsn';docs.mkdir(parents=True)
        shutil.copy2(source/'README.md',docs/'README.md')
        size=sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())//1024+1
        write(stage/'DEBIAN/control',f'Package: foamlsn\nVersion: {version}\nArchitecture: amd64\n'
              'Maintainer: Ig80r <117681740+Ig80r@users.noreply.github.com>\nSection: science\nPriority: optional\n'
              f'Installed-Size: {size}\nDepends: python3 (>= 3.12), python3-tk, libc6 (>= 2.39)\n'
              'Homepage: https://github.com/Ig80r/FoamLSN\nDescription: Desktop CFD and CFD-DEM workspace for OpenFOAM\n'
              ' Prepares meshes, flow models, particle insertion and parallel results.\n'
              ' OpenFOAM and CFDEM runtimes are installed separately by provided helpers.\n')
        subprocess.run(['dpkg-deb','--root-owner-group','-Zgzip','--build',str(stage),str(target)],check=True)


def build(output,*,root=ROOT,commit='working-tree'):
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','amd64'):
        raise RuntimeError('Construa estes instaladores em Linux x86_64 (Ubuntu 24.04+).')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='foamlsn-linux-') as folder:
        source=Path(folder)/'app';source.mkdir()
        version=payload(Path(root),source,commit)
        run=output/f'FoamLSN-{version}-Linux-x86_64.run'
        deb=output/f'FoamLSN-{version}-Linux-amd64.deb'
        if run.exists() or deb.exists():raise FileExistsError('Os instaladores de destino já existem. Use outra pasta de saída.')
        build_run(Path(root),source,run,version);build_deb(source,deb,version)
        checksum=output/f'FoamLSN-{version}-Linux-SHA256SUMS.txt'
        write(checksum,''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in (run,deb)))
        print(json.dumps({'version':version,'run':str(run),'deb':str(deb),'checksums':str(checksum)},indent=2))
        return run,deb,checksum


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--source-commit',default='working-tree')
    args=parser.parse_args();build(args.output,commit=args.source_commit)
