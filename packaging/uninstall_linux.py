"""Remove only files managed by the per-user Linux installer."""
import argparse
import json
from pathlib import Path,PurePosixPath

SIGNATURE='# Managed by FoamLSN Linux installer'


def uninstall(prefix):
    prefix=Path(prefix).expanduser().resolve()
    marker=prefix/'.foamlsn-install.json'
    data=json.loads(marker.read_text())
    if data.get('product')!='FoamLSN' or data.get('prefix')!=str(prefix):
        raise ValueError('A pasta não é uma instalação gerenciada do FoamLSN.')
    directories=set()
    for name in data['files']:
        relative=PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Caminho inválido no manifesto de instalação.')
        path=prefix.joinpath(*relative.parts)
        if not path.parent.resolve().is_relative_to(prefix):continue
        if path.is_file() or path.is_symlink():path.unlink()
        directories.update(parent for parent in path.parents if parent!=prefix and parent.is_relative_to(prefix))
    for name in data.get('entries',[]):
        path=Path(name)
        if path.is_file() and SIGNATURE in path.read_text(errors='replace') and str(prefix) in path.read_text(errors='replace'):
            path.unlink()
    marker.unlink()
    for folder in sorted(directories,key=lambda p:len(p.parts),reverse=True):
        try:folder.rmdir()
        except OSError:pass
    try:prefix.rmdir()
    except OSError:pass
    print('FoamLSN removido. Projetos, preferências e ambientes OpenFOAM/CFDEM foram preservados.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Desinstalar o FoamLSN, preservando os dados do usuário.')
    parser.add_argument('--prefix',type=Path,required=True)
    args=parser.parse_args()
    try:uninstall(args.prefix)
    except (OSError,ValueError) as error:parser.exit(1,str(error)+'\n')
