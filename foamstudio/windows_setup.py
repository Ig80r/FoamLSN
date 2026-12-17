"""Per-user installer and OpenFOAM provisioning for Windows."""

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .backend import FOAM_VERSIONS, OpenFoam, decode_output, wsl_path


APP_VERSION = __version__
UBUNTU = "Ubuntu-24.04"
SYSTEM = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
POWERSHELL = SYSTEM / "WindowsPowerShell/v1.0/powershell.exe"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FoamStudio"
STEPS = ("Instalar OpenFOAM e CFD–DEM", "Instalar somente o OpenFOAM", "Instalar somente o FoamLSN")


def command(arguments, timeout=35):
    result = subprocess.run([str(arg) for arg in arguments], capture_output=True, timeout=timeout,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            env={**os.environ, "WSL_UTF8": "1"})
    return result.returncode, decode_output(result.stdout + result.stderr).strip()


def interactive(arguments):
    return subprocess.run([str(arg) for arg in arguments], creationflags=subprocess.CREATE_NEW_CONSOLE).returncode


def powershell(script, **settings):
    result = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                            env={**os.environ, **{key: str(value) for key, value in settings.items()}})
    if result.returncode:
        raise OSError(decode_output(result.stderr).strip() or f"Windows retornou {result.returncode}.")


def distributions(output):
    rows = []
    for line in output.splitlines():
        columns = re.split(r"\s{2,}", line.strip().lstrip("*").strip())
        if len(columns) == 3 and columns[-1] in ("1", "2"):
            name, _, version = columns
            rows.append((name, version, line.lstrip().startswith("*")))
    return rows


def linux_bashrc(value, distro):
    if value in ("", "auto"):
        return "auto"
    if value.startswith("/"):
        path = value.rstrip("/")
    else:
        win = PureWindowsPath(value)
        unc = win.drive.lstrip("\\").split("\\")
        if len(unc) == 2 and unc[0].lower() in ("wsl.localhost", "wsl$"):
            if distro and unc[1].casefold() != distro.casefold():
                raise ValueError("O caminho do OpenFOAM pertence a outra distribuição.")
            path = "/" + "/".join(win.parts[1:])
        else:
            path = wsl_path(win)
    return path if path.endswith("/bashrc") else f"{path}/etc/bashrc"


@dataclass(frozen=True)
class Options:
    destination: Path
    wsl: str
    distro: str
    version: str
    bashrc: str
    provision: bool
    desktop: bool

    def backend(self, distro):
        return OpenFoam(distro, linux_bashrc(self.bashrc, distro), self.version, wsl_executable=self.wsl)


def shortcuts(target, desktop, previous):
    powershell(r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$link = $shell.CreateShortcut((Join-Path $programs 'FoamStudio.lnk'))
$link.TargetPath = $env:FOAM_SETUP_TARGET
$link.WorkingDirectory = Split-Path $env:FOAM_SETUP_TARGET
$link.Save()
$desktopLink = Join-Path $desktop 'FoamStudio.lnk'
if ($env:FOAM_SETUP_DESKTOP -eq '1') {
    $link = $shell.CreateShortcut($desktopLink)
    $link.TargetPath = $env:FOAM_SETUP_TARGET
    $link.WorkingDirectory = Split-Path $env:FOAM_SETUP_TARGET
    $link.Save()
} elseif ((Test-Path -LiteralPath $desktopLink) -and
          $shell.CreateShortcut($desktopLink).TargetPath -eq $env:FOAM_SETUP_PREVIOUS) {
    Remove-Item -LiteralPath $desktopLink
}
""", FOAM_SETUP_TARGET=target, FOAM_SETUP_DESKTOP=int(desktop), FOAM_SETUP_PREVIOUS=previous)


def installed_location():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as key:
            return Path(winreg.QueryValueEx(key, "InstallLocation")[0])
    except FileNotFoundError:
        return None


def install(payload, options, distro, register=True, *, cfdem_profile=""):
    workspace = options.destination / "workspace"
    target = options.destination / "app"
    if target.exists() and not (target / "installation.json").is_file():
        raise ValueError(f"Escolha outra pasta. {target} já contém arquivos de outro aplicativo.")
    previous = installed_location() if register else None
    if previous and previous.resolve() != options.destination.resolve():
        raise ValueError(f"Para atualizar, selecione a pasta da instalação existente: {previous}.")
    backend = options.backend(distro)
    options.destination.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".foamstudio-", dir=options.destination) as directory:
        staging = Path(directory) / "app"
        backup = Path(directory) / "previous"
        shutil.copytree(payload, staging)
        (staging / "installation.json").write_text(json.dumps({
            "distro": backend.distro, "version": backend.version, "bashrc": backend.bashrc,
            "wsl_executable": backend.wsl_executable, "workspace": str(workspace),
            "cfdem_profile": cfdem_profile,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        if target.exists():
            target.rename(backup)
        try:
            staging.rename(target)
        except OSError:
            if backup.exists():
                backup.rename(target)
            raise
    launcher = target / "FoamStudio.exe"
    if register:
        import winreg

        shutil.copy2(target / "uninstall.ps1", options.destination / "uninstall.ps1")
        uninstall = options.destination / "uninstall.ps1"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as key:
            for name, value in {
                "DisplayName": "FoamLSN", "DisplayVersion": APP_VERSION, "DisplayIcon": str(launcher),
                "InstallLocation": str(options.destination),
                "UninstallString": f'"{POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "{uninstall}"',
            }.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        shortcuts(launcher, options.desktop, previous / "app/FoamStudio.exe" if previous else "")
    return launcher


def provision(payload, options, status):
    status("Verificando a distribuição WSL…")
    code, output = command([options.wsl, "--list", "--verbose"])
    if "accessdenied" in output.casefold():
        raise OSError(f"O Windows recusou o acesso ao WSL.\n\n{output}")
    rows = distributions(output) if code == 0 else []
    distro = options.distro or next((name for name, _, default in rows if default), "")
    distro = distro or next((name for name, _, _ in rows), UBUNTU)
    versions = {name.casefold(): version for name, version, _ in rows}
    if distro.casefold() not in versions:
        if options.distro and options.distro != UBUNTU:
            raise ValueError(f"Distribuição {distro} indisponível. {output}")
        if options.bashrc not in ("", "auto"):
            raise ValueError(f"Localize a distribuição do caminho informado antes de continuar. {output}")
        if not rows:
            wsl_code, _ = command([options.wsl, "--version"])
            if wsl_code:
                status("Ativando o WSL. Aceite a solicitação do Windows.")
                powershell(r"""
$ErrorActionPreference = 'Stop'
$process = Start-Process -FilePath $env:FOAM_SETUP_WSL -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList '--install','--no-distribution'
if ($process.ExitCode -eq 3010) { throw 'Reinicie o Windows e reabra o instalador para continuar.' }
if ($process.ExitCode -ne 0) { throw "A instalação do WSL retornou $($process.ExitCode)." }
""", FOAM_SETUP_WSL=options.wsl)
        status("Instalando Ubuntu 24.04. Se o terminal solicitar, crie o usuário e digite exit.")
        interactive([options.wsl, "--install", "-d", UBUNTU])
        distro = UBUNTU
        code, output = command([options.wsl, "--list", "--verbose"])
        versions = {name.casefold(): version for name, version, _ in distributions(output)}
        if code or distro.casefold() not in versions:
            raise OSError(f"O Ubuntu ainda está indisponível. Se o Windows solicitou reinício, "
                          f"reinicie e reabra este instalador.\n\n{output}")
    if versions[distro.casefold()] == "1":
        raise ValueError(f"A distribuição {distro} está em WSL 1. Selecione uma distribuição WSL 2 "
                         f"ou converta com wsl --set-version \"{distro}\" 2.")
    backend = options.backend(distro)
    status(f"Verificando o OpenFOAM v{options.version} em {distro}…")
    code, output = command(backend._command("probe"), timeout=60)
    if code and backend.bashrc != "auto":
        raise OSError(output)
    if code:
        status("Instalando o OpenFOAM. Use o terminal se o Ubuntu solicitar a senha do sudo.")
        script = wsl_path(payload / "install_openfoam.sh")
        result = interactive([options.wsl, "-d", distro, "--exec", "bash", script, options.version])
        if result:
            raise OSError("O instalador Linux não concluiu. Consulte o erro no terminal.")
        code, output = command(backend._command("probe"), timeout=60)
        if code:
            raise OSError(output)
    return distro


def provision_cfdem(payload, options, distro, status):
    arguments = [options.wsl, "-d", distro, "--exec", "bash", wsl_path(payload / "install_cfdem.sh")]
    code, profile = command([*arguments, "--locate"], timeout=60)
    if code:
        status("Preparando o CFD–DEM no Ubuntu. A primeira compilação pode demorar. "
               "Use a janela do terminal se o sudo solicitar a senha.")
        if interactive(arguments):
            _, details = command([options.wsl, "-d", distro, "--exec", "bash", "-c",
                                  'tail -n 22 -- "$HOME/.local/share/foamlsn/cfdem-6/install.log"'], timeout=15)
            raise OSError("A instalação do CFD–DEM falhou. Log: "
                          "~/.local/share/foamlsn/cfdem-6/install.log\n\n" + details)
        code, profile = command([*arguments, "--locate"], timeout=60)
    if code or not profile.splitlines() or not profile.splitlines()[-1].startswith("/"):
        raise OSError("O instalador não conseguiu confirmar o perfil CFD–DEM no Ubuntu selecionado.")
    return profile.splitlines()[-1]


class Setup:
    def __init__(self, root, payload):
        self.root = root
        self.payload = payload
        self.events = queue.Queue()
        self.busy = False
        root.title("Instalar FoamLSN")
        root.minsize(735, 435)
        style = ttk.Style(root)
        style.theme_use("clam")
        form = ttk.Frame(root, padding=(26, 18))
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text=f"FoamLSN {APP_VERSION}", font=("Segoe UI", 20, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(form, text="Configure o ambiente da simulação e instale o aplicativo para este usuário.").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(3, 18))
        location = installed_location() or (Path(os.environ["LOCALAPPDATA"]) / "Programs/FoamStudio")
        self.folder = tk.StringVar(value=str(location))
        try:
            current = json.loads((location / "app/installation.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        self.wsl = tk.StringVar(value=current.get("wsl_executable", str(SYSTEM / "wsl.exe")))
        self.distro = tk.StringVar(value=current.get("distro", ""))
        self.version = tk.StringVar(value=current.get("version", FOAM_VERSIONS[0]))
        self.bashrc = tk.StringVar(value=current.get("bashrc", "auto"))
        self.mode = tk.StringVar(value=STEPS[0])
        self.current_profile = current.get("cfdem_profile", "")
        self.desktop = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="")
        ttk.Label(form, text="Distribuição WSL").grid(row=4, column=0, sticky="w", pady=5)
        self.dist = ttk.Combobox(form, textvariable=self.distro)
        self.dist.grid(row=4, column=1, sticky="ew", padx=10, pady=5)
        self.detect_button = ttk.Button(form, text="Detectar WSL", command=self.detect)
        self.detect_button.grid(row=4, column=2, sticky="ew")
        for row, label, variable, browse in (
            (2, "Pasta de instalação", self.folder, self.browse_folder),
            (3, "Executável do WSL", self.wsl, self.browse_wsl),
            (6, "OpenFOAM (arquivo bashrc)", self.bashrc, self.browse_foam),
        ):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Entry(form, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=10)
            ttk.Button(form, text="Procurar…", command=browse).grid(row=row, column=2, sticky="ew")
        for row, label, variable, values in (
            (5, "Versão do OpenFOAM", self.version, FOAM_VERSIONS), (7, "Dependências", self.mode, STEPS),
        ):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Combobox(form, textvariable=variable, values=values, state="readonly").grid(
                row=row, column=1, columnspan=2, sticky="ew", padx=(10, 0))
        ttk.Checkbutton(form, text="Criar atalho na área de trabalho", variable=self.desktop).grid(
            row=8, column=1, sticky="w", padx=10, pady=8)
        ttk.Label(form, textvariable=self.status, wraplength=620).grid(
            row=9, column=0, columnspan=3, sticky="w", pady=8)
        self.install_button = ttk.Button(form, text="Instalar", command=self.start)
        self.install_button.grid(row=10, column=2, sticky="ew", pady=(5, 0))
        root.protocol("WM_DELETE_WINDOW", lambda: None if self.busy else root.destroy())
        root.after(80, self.poll)
        self.detect()

    def browse_folder(self):
        selected = filedialog.askdirectory(parent=self.root)
        if selected:
            self.folder.set(selected)

    def browse_wsl(self):
        selected = filedialog.askopenfilename(parent=self.root, filetypes=[("Executável do WSL", "wsl.exe")])
        if selected:
            self.wsl.set(selected)
            self.detect()

    def browse_foam(self):
        selected = filedialog.askopenfilename(parent=self.root, filetypes=[("OpenFOAM bashrc", "bashrc")])
        if selected:
            self.bashrc.set(selected)

    def run(self, task):
        self.busy = True
        for button in (self.detect_button, self.install_button):
            button.state(["disabled"])

        def worker():
            try:
                self.events.put(task())
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self.events.put(("error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def detect(self):
        executable = self.wsl.get().strip() or str(SYSTEM / "wsl.exe")
        distro, version, bashrc = self.distro.get().strip(), self.version.get(), self.bashrc.get().strip()
        self.status.set("Procurando distribuições e a instalação do OpenFOAM…")

        def task():
            try:
                code, output = command([executable, "--list", "--verbose"])
            except (OSError, subprocess.SubprocessError):
                return "detect", ([], distro, version, False)
            rows = distributions(output) if not code else []
            if not distro:
                distro_choice = next((name for name, _, default in rows if default), rows[0][0] if rows else "")
            else:
                distro_choice = distro
            for candidate in (version, *(v for v in FOAM_VERSIONS if v != version and bashrc in ("", "auto"))):
                if not any(name.casefold() == distro_choice.casefold() for name, _, _ in rows):
                    break
                try:
                    backend = OpenFoam(distro_choice, linux_bashrc(bashrc, distro_choice), candidate,
                                       wsl_executable=executable)
                    code, _ = command(backend._command("probe"), timeout=45)
                except (OSError, ValueError, subprocess.SubprocessError):
                    break
                if not code:
                    return "detect", (rows, distro_choice, candidate, True)
            return "detect", (rows, distro_choice, version, False)

        self.run(task)

    def start(self):
        mode = self.mode.get()
        options = Options(Path(self.folder.get().strip()), self.wsl.get().strip() or str(SYSTEM / "wsl.exe"),
                          self.distro.get().strip(), self.version.get(), self.bashrc.get().strip(),
                          mode != STEPS[2], self.desktop.get())
        if not options.destination.is_absolute() or not options.destination.drive.rstrip(":").isalpha():
            messagebox.showerror("Instalar FoamLSN", "Escolha uma pasta absoluta em um disco local.", parent=self.root)
            return
        self.status.set("Preparando a instalação…")

        def task():
            status = lambda value: self.events.put(("status", value))
            distro = provision(self.payload, options, status) if options.provision else options.distro
            profile = (provision_cfdem(self.payload, options, distro, status) if mode == STEPS[0]
                       else self.current_profile)
            status("Copiando FoamLSN e criando atalhos…")
            return "installed", install(self.payload, options, distro, cfdem_profile=profile)

        self.run(task)

    def poll(self):
        while not self.events.empty():
            event, data = self.events.get()
            if event == "status":
                self.status.set(data)
                continue
            self.busy = False
            for button in (self.detect_button, self.install_button):
                button.state(["!disabled"])
            if event == "detect":
                rows, distro, version, available = data
                self.dist.configure(values=[name for name, _, _ in rows])
                self.distro.set(distro)
                self.version.set(version)
                self.status.set(f"OpenFOAM v{version} detectado em {distro}." if available else
                                "Informe o bashrc ou habilite a instalação automática. "
                                "Sem uma distribuição WSL, o instalador usa Ubuntu 24.04.")
            if event == "error":
                self.status.set("A instalação precisa de atenção. Revise a configuração e tente novamente.")
                messagebox.showerror("Instalar FoamLSN", data[-1700:], parent=self.root)
            if event == "installed":
                if messagebox.askyesno("Instalação concluída", "Abrir o FoamLSN agora?", parent=self.root):
                    os.startfile(data)
                self.root.destroy()
                return
        self.root.after(80, self.poll)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    root = tk.Tk()
    payload = Path(__file__).resolve().parents[1]
    if args.smoke_test:
        root.withdraw()
        assert (payload / "install_openfoam.sh").is_file()
        assert (payload / "install_cfdem.sh").is_file()
        assert (payload / "cfdem-profile.sh").is_file()
        assert (payload / "uninstall.ps1").is_file()
        Setup(root, payload)
        root.update()
        root.destroy()
    else:
        Setup(root, payload)
        root.mainloop()


if __name__ == "__main__":
    main()
