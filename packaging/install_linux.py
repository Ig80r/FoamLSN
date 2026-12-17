"""Embedded by build_linux.py into the self-extracting, per-user .run installer."""
import argparse
import hashlib
import io
import json
import os
import platform
from pathlib import Path,PurePosixPath
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid

SIGNATURE='# Managed by FoamLSN Linux installer'


def extract_payload(bundle,destination):
    raw=Path(bundle).read_bytes()
    marker=b'\n__FOAMLSN_PAYLOAD_BELOW__\n'
    position=raw.index(marker)
    body=raw[position+len(marker):]
    if hashlib.sha256(body).hexdigest()!=PAYLOAD_SHA256:
        raise ValueError('O instalador está corrompido: checksum do conteúdo inválido.')
    names=[]
    with tarfile.open(fileobj=io.BytesIO(body),mode='r:gz') as archive:
        for entry in archive:
            path=PurePosixPath(entry.name)
            if path.is_absolute() or '..' in path.parts or not (entry.isfile() or entry.isdir()):
                raise ValueError('O pacote contém um caminho ou tipo de arquivo inválido.')
            target=destination.joinpath(*path.parts)
            if not target.resolve().is_relative_to(destination.resolve()):raise ValueError('Caminho fora da instalação.')
            if entry.isdir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with archive.extractfile(entry) as source,target.open('xb') as output:shutil.copyfileobj(source,output)
            target.chmod(0o755 if entry.mode & 0o111 else 0o644)
            names.append(path.as_posix())
    return names


def desktop_quote(value):
    return '"'+str(value).replace('\\','\\\\').replace('"','\\"').replace('`','\\`').replace('$','\\$').replace('%','%%')+'"'


def install(bundle,prefix,bin_dir,desktop_dir):
    prefix=prefix.expanduser().resolve();home=Path.home().resolve()
    if home.is_relative_to(prefix) or prefix==Path('/') or any(c in str(prefix) for c in '\n\r'):
        raise ValueError('Escolha uma subpasta exclusiva para o aplicativo.')
    marker=prefix/'.foamlsn-install.json';old=None
    if prefix.exists():
        if not marker.is_file():raise ValueError('A pasta de destino já existe e não é uma instalação gerenciada.')
        old=json.loads(marker.read_text())
        if old.get('product')!='FoamLSN' or old.get('prefix')!=str(prefix):raise ValueError('Instalação existente inválida.')
    prefix.parent.mkdir(parents=True,exist_ok=True)
    bin_dir=bin_dir.expanduser().resolve();desktop_dir=desktop_dir.expanduser().resolve()
    for directory in (bin_dir,desktop_dir):directory.mkdir(parents=True,exist_ok=True)
    commands={
        'foamlsn':f'exec {shlex.quote(str(prefix/"bin/foamlsn"))} "$@"',
        'foamlsn-install-openfoam':f'if [ "$#" -eq 0 ]; then set -- 2606; fi\nexec {shlex.quote(str(prefix/"install_openfoam.sh"))} "$@"',
        'foamlsn-install-cfdem':f'exec {shlex.quote(str(prefix/"install_cfdem.sh"))} "$@"',
        'foamlsn-uninstall':f'exec {shlex.quote(sys.executable)} {shlex.quote(str(prefix/"uninstall_linux.py"))} --prefix {shlex.quote(str(prefix))} "$@"',
    }
    entries={bin_dir/name:'#!/bin/sh\n'+SIGNATURE+' '+str(prefix)+'\n'+command+'\n' for name,command in commands.items()}
    desktop=desktop_dir/'io.github.Ig80r.FoamLSN.desktop'
    entries[desktop]=(f'[Desktop Entry]\n{SIGNATURE} {prefix}\nType=Application\nName=FoamLSN\n'
                      f'Comment=Simulação CFD e CFD–DEM com OpenFOAM\nExec={desktop_quote(prefix/"bin/foamlsn")}\n'
                      f'Icon={prefix/"foamstudio/assets/mark.svg"}\nTerminal=false\nCategories=Science;Engineering;\n')
    for path in entries:
        if path.exists() and (SIGNATURE not in path.read_text(errors='replace') or str(prefix) not in path.read_text(errors='replace')):
            raise FileExistsError(f'O instalador não substitui o arquivo existente: {path}')
    backup=prefix.parent/('.foamlsn-previous-'+uuid.uuid4().hex)
    with tempfile.TemporaryDirectory(dir=prefix.parent,prefix='.foamlsn-install-') as folder:
        incoming=Path(folder)/'app';incoming.mkdir()
        files=extract_payload(bundle,incoming)
        if old:
            managed=set(old['files'])|{'.foamlsn-install.json'}
            # Preserve user-added projects or other files even inside the app folder.
            for source in prefix.rglob('*'):
                relative=source.relative_to(prefix)
                if relative.as_posix() in managed or (incoming/relative).exists():continue
                target=incoming/relative
                if source.is_symlink():
                    target.parent.mkdir(parents=True,exist_ok=True);target.symlink_to(os.readlink(source))
                elif source.is_file():
                    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
        manifest={'product':'FoamLSN','version':BUNDLE_VERSION,'prefix':str(prefix),'files':files,'entries':list(map(str,entries))}
        (incoming/'.foamlsn-install.json').write_text(json.dumps(manifest,indent=2)+'\n')
        if prefix.exists():prefix.rename(backup)
        try:
            incoming.rename(prefix)
            for path,text in entries.items():
                path.write_text(text,encoding='utf-8');path.chmod(0o644 if path==desktop else 0o755)
        except BaseException:
            if prefix.exists():shutil.rmtree(prefix)
            if backup.exists():backup.rename(prefix)
            raise
    if backup.exists():shutil.rmtree(backup)
    print(f'FoamLSN {BUNDLE_VERSION} instalado em {prefix}')
    print(f'Abra FoamLSN no menu de aplicativos ou execute {bin_dir/"foamlsn"}.')
    print('Os projetos e as preferências usam $XDG_DATA_HOME/foamlsn/workspace (padrão: ~/.local/share/foamlsn/workspace).')
    return prefix


def main():
    parser=argparse.ArgumentParser(description='Instalar o FoamLSN para o usuário atual, sem WSL.')
    parser.add_argument('bundle',type=Path)
    data=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))
    parser.add_argument('--prefix',type=Path,default=data/'foamlsn/app')
    parser.add_argument('--bin-dir',type=Path,default=Path.home()/'.local/bin')
    parser.add_argument('--desktop-dir',type=Path,default=data/'applications')
    parser.add_argument('--extract',type=Path,help='Extrair sem instalar nem registrar atalhos.')
    parser.add_argument('--install-deps',action='store_true',help='Instalar Python/Tkinter via apt (requer sudo).')
    parser.add_argument('--with-openfoam',action='store_true',help='Instalar OpenFOAM v2606 via apt.')
    parser.add_argument('--with-cfdem',action='store_true',help='Instalar/compilar o perfil CFDEM Foundation 6.')
    args=parser.parse_args()
    if not args.extract and os.geteuid()==0:raise ValueError('Execute o .run sem sudo. Para instalar no sistema, use o pacote .deb.')
    if args.install_deps:
        if not shutil.which('apt-get'):raise ValueError('Instale Python >=3.12 e Tkinter pelo gerenciador da sua distribuição.')
        subprocess.run(['sudo','apt-get','update'],check=True)
        subprocess.run(['sudo','apt-get','install','-y','python3','python3-tk'],check=True)
    if sys.version_info<(3,12):raise ValueError('Requer Python >=3.12. Use Ubuntu 24.04+ ou selecione FOAMLSN_PYTHON.')
    if args.extract:
        destination=args.extract.expanduser().resolve()
        if destination.exists():raise ValueError('O destino da extração já existe.')
        destination.mkdir(parents=True);extract_payload(args.bundle,destination)
        print(destination);return
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','amd64'):
        raise ValueError('Este pacote requer Linux x86_64.')
    libc,version=platform.libc_ver()
    if libc!='glibc' or tuple(map(int,version.split('.')[:2]))<(2,39):
        raise ValueError('Este pacote requer glibc >=2.39 (por exemplo, Ubuntu 24.04+).')
    try:import tkinter
    except ImportError:raise ValueError('Tkinter ausente. Em Ubuntu 24.04+, execute com --install-deps.')
    prefix=install(args.bundle,args.prefix,args.bin_dir,args.desktop_dir)
    if args.with_openfoam:subprocess.run(['bash',str(prefix/'install_openfoam.sh'),'2606'],check=True)
    if args.with_cfdem:subprocess.run(['bash',str(prefix/'install_cfdem.sh')],check=True)


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        print('Instalação não concluída: '+str(error),file=sys.stderr);sys.exit(1)
