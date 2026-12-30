# Installs or updates AstroVault on Windows, for the current user and without administrator rights.
#
#   install:    powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/HenryLeinen/AstroVault/main/astrovault/installer/install.ps1 | iex"
#   uninstall:  Settings > Apps > AstroVault
#
# Everything goes to %LOCALAPPDATA%\Programs\AstroVault: a Python of its own and the program. In addition there is an entry
# in the Start menu. The catalog lies in %LOCALAPPDATA%\AstroVault and is never touched, and neither are your images.
param([switch]$Uninstall)

function Install-AstroVault([bool]$Remove) {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # its display slows downloads down
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repository = 'HenryLeinen/AstroVault'
    $uvVersion = '0.14.0'
    $uvSum = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
    $python = '3.13'
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA is not set.' }
    $program = Join-Path $env:LOCALAPPDATA 'Programs\AstroVault'
    $marker = Join-Path $program '.astrovault'
    $versions = Join-Path $program 'versions'
    $pointer = Join-Path $program 'current.txt'  # names the version in use; a link would need administrator rights
    $shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'AstroVault.lnk'
    $registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AstroVault'

    # Runs a program and tells whether it worked. Its messages on the error output are not errors for PowerShell.
    function Invoke-Program([string]$File, [string[]]$Arguments) {
        $ErrorActionPreference = 'Continue'
        & $File @Arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        return $LASTEXITCODE -eq 0
    }
    $running = $null
    if (Test-Path -LiteralPath $pointer) {
        $running = Join-Path $versions "$((Get-Content -LiteralPath $pointer -Raw).Trim())\Scripts\astrovault.exe"
        if (-not (Test-Path -LiteralPath $running)) { $running = $null }
    }

    if ($Remove) {
        if (-not (Test-Path -LiteralPath $marker)) { throw "AstroVault is not installed in $program." }
        if ($running -and -not (Invoke-Program $running @('--quit'))) { throw 'End AstroVault first, then uninstall it.' }
        # Only what the installer has put there.
        foreach ($name in 'versions', 'python', 'bin', 'work', 'current.txt', 'uninstall.ps1', 'AstroVault.ico', '.astrovault') {
            $path = Join-Path $program $name
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        }
        if (Test-Path -LiteralPath $shortcut) { Remove-Item -LiteralPath $shortcut -Force }
        if (Test-Path -LiteralPath $registry) { Remove-Item -LiteralPath $registry -Recurse -Force }
        if (-not (Get-ChildItem -LiteralPath $program -Force)) { Remove-Item -LiteralPath $program -Force }
        Write-Host 'AstroVault was removed. Your images were not touched, and the catalog is kept.'
        Write-Host "The catalog is in $(Join-Path $env:LOCALAPPDATA 'AstroVault')"
        return
    }

    if (-not [Environment]::Is64BitOperatingSystem) { throw 'AstroVault needs a 64-bit Windows.' }
    # Never into a folder that holds something else.
    if ((Test-Path -LiteralPath $program) -and -not (Test-Path -LiteralPath $marker) -and (Get-ChildItem -LiteralPath $program -Force)) { throw "$program holds other files. Nothing was changed." }
    $work = Join-Path $program 'work'
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
    foreach ($folder in 'bin', 'versions', 'work') { New-Item -ItemType Directory -Force -Path (Join-Path $program $folder) | Out-Null }
    New-Item -ItemType File -Force -Path $marker | Out-Null
    $saved = @{}
    foreach ($name in 'UV_PYTHON_INSTALL_DIR', 'UV_CACHE_DIR', 'UV_NO_CONFIG', 'UV_PYTHON_INSTALL_BIN', 'UV_PYTHON_INSTALL_REGISTRY', 'VIRTUAL_ENV', 'PYTHONHOME', 'PYTHONPATH') { $saved[$name] = [Environment]::GetEnvironmentVariable($name) }
    try {
        if ($env:ASTROVAULT_SOURCE) {
            $source = $env:ASTROVAULT_SOURCE; $version = 'local'
        } else {
            $version = (Invoke-RestMethod -UseBasicParsing "https://api.github.com/repos/$repository/releases/latest").tag_name.TrimStart('v')
            $source = "https://github.com/$repository/archive/refs/tags/v$version.zip"
        }
        $uv = Join-Path $program 'bin\uv.exe'
        $present = if (Test-Path -LiteralPath $uv) { "$(& $uv --version)".Split(' ')[1] } else { '' }
        if ($present -ne $uvVersion) {
            Write-Host 'Preparing the installation ...'
            $archive = Join-Path $work 'uv.zip'
            Invoke-WebRequest -UseBasicParsing "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-x86_64-pc-windows-msvc.zip" -OutFile $archive
            # .NET instead of Get-FileHash and Expand-Archive, which are missing when PowerShell 7 has started this PowerShell.
            $sum = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($archive))).Replace('-', '')
            if ($sum -ne $uvSum) { throw 'The downloaded installation tool is damaged. Try again.' }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($archive, (Join-Path $work 'uv'))
            Copy-Item -LiteralPath (Join-Path $work 'uv\uv.exe') -Destination $uv -Force
        }
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $program 'python'
        $env:UV_CACHE_DIR = Join-Path $work 'cache'
        $env:UV_NO_CONFIG = '1'
        $env:UV_PYTHON_INSTALL_BIN = '0'
        $env:UV_PYTHON_INSTALL_REGISTRY = '0'
        foreach ($name in 'VIRTUAL_ENV', 'PYTHONHOME', 'PYTHONPATH') { [Environment]::SetEnvironmentVariable($name, $null) }

        Write-Host "Installing AstroVault $version. This can take a few minutes ..."
        # Beside the version in use, which stays as it is until the new one is complete.
        $label = "$version-$(Get-Date -Format yyyyMMddHHmmss)"
        $fresh = Join-Path $versions $label
        $interpreter = Join-Path $fresh 'Scripts\python.exe'
        $done = (Invoke-Program $uv @('venv', '--quiet', '--managed-python', '--python', "cpython-$python-windows-x86_64", $fresh)) -and
            (Invoke-Program $uv @('pip', 'install', '--quiet', '--python', $interpreter, $source)) -and
            (Invoke-Program (Join-Path $fresh 'Scripts\astrovault.exe') @('--version'))
        if (-not $done) {
            if (Test-Path -LiteralPath $fresh) { Remove-Item -LiteralPath $fresh -Recurse -Force }
            throw 'The installation failed. Nothing was changed.'
        }
        if ($running -and -not (Invoke-Program $running @('--quit'))) { Write-Host 'Restart AstroVault to use the new version.' }
        Set-Content -LiteralPath $pointer -Value $label -Encoding ASCII
        foreach ($folder in Get-ChildItem -LiteralPath $versions -Directory) {
            # A version that still runs cannot be deleted; the next update removes it.
            if ($folder.Name -ne $label) { Remove-Item -LiteralPath $folder.FullName -Recurse -Force -ErrorAction SilentlyContinue }
        }
        $package = Join-Path $fresh 'Lib\site-packages\astrovault'
        $icon = Join-Path $program 'AstroVault.ico'
        & $interpreter -c 'import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2])' (Join-Path $package 'static\icon.png') $icon
        Copy-Item -LiteralPath (Join-Path $package 'installer\install.ps1') -Destination (Join-Path $program 'uninstall.ps1') -Force

        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
        $link.TargetPath = Join-Path $fresh 'Scripts\astrovaultw.exe'
        $link.Arguments = '--open'
        $link.WorkingDirectory = $env:USERPROFILE
        $link.IconLocation = $icon
        $link.Description = 'Catalog of your astrophotography archive'
        $link.Save()
        New-Item -Force -Path $registry | Out-Null
        $command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $program 'uninstall.ps1')`" -Uninstall"
        $entries = @{ DisplayName = 'AstroVault'; DisplayVersion = $version; Publisher = 'Henry Leinen'; DisplayIcon = $icon; InstallLocation = $program; UninstallString = $command }
        foreach ($name in $entries.Keys) { New-ItemProperty -Path $registry -Name $name -Value $entries[$name] -PropertyType String -Force | Out-Null }
        foreach ($name in 'NoModify', 'NoRepair') { New-ItemProperty -Path $registry -Name $name -Value 1 -PropertyType DWord -Force | Out-Null }

        Write-Host ''
        if ($running) { Write-Host 'AstroVault was updated. Your catalog is unchanged.' } else { Write-Host 'AstroVault is installed.' }
        Write-Host 'Start it: AstroVault in the Start menu.'
        Write-Host 'Update: run the installation again. Remove: Settings > Apps > AstroVault.'
    } finally {
        foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
        if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

# At the very end, so that an incomplete download does nothing.
Install-AstroVault ([bool]$Uninstall)
