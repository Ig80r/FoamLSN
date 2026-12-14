$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

$program = Join-Path $PSScriptRoot 'app'
$configuration = Join-Path $program 'installation.json'
if (!(Test-Path -LiteralPath $configuration -PathType Leaf)) { exit 1 }
if ([Windows.Forms.MessageBox]::Show('Remover o FoamStudio deste computador? Seus projetos e o WSL serão preservados.',
        'FoamStudio', 'YesNo', 'Question') -ne 'Yes') { exit 0 }

try {
    $target = Join-Path $program 'FoamStudio.exe'
    $running = Get-Process FoamStudio -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $target }
    if ($running) { throw 'Feche o FoamStudio antes de desinstalar.' }
    Remove-Item -LiteralPath $program -Recurse -Force
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @('Programs', 'DesktopDirectory')) {
        $shortcut = Join-Path ([Environment]::GetFolderPath($folder)) 'FoamStudio.lnk'
        if ((Test-Path -LiteralPath $shortcut) -and $shell.CreateShortcut($shortcut).TargetPath -eq $target) {
            Remove-Item -LiteralPath $shortcut
        }
    }
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FoamStudio'
    if ((Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue).InstallLocation -eq $PSScriptRoot) {
        Remove-Item -LiteralPath $key
    }
    Remove-Item -LiteralPath $PSCommandPath
} catch {
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, 'FoamStudio', 'OK', 'Error')
    exit 1
}
