param(
    [string]$Python = "python",
    [switch]$SkipInstall,
    [string]$BuildPython = ""
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot
try {
    if ($BuildPython) {
        if (!(Test-Path -LiteralPath $BuildPython)) { throw "Specified build Python does not exist: $BuildPython" }
    } else {
        $BuildPython = Join-Path $ProjectRoot ".build-venv\Scripts\python.exe"
        if (!(Test-Path -LiteralPath $BuildPython)) {
            & $Python -m venv (Join-Path $ProjectRoot ".build-venv")
            if ($LASTEXITCODE -ne 0) { throw "Could not create build environment" }
        }
    }
    if (!$SkipInstall) {
        & $BuildPython -m pip install -r (Join-Path $ProjectRoot "desktop\requirements-build.txt")
        if ($LASTEXITCODE -ne 0) { throw "Build dependency installation failed" }
    }
    $Vendor = Join-Path $ProjectRoot "desktop\vendor"
    New-Item -ItemType Directory -Force -Path $Vendor | Out-Null
    $Components = @("Freddeazy bundled runtime inventory", "Built: " + (Get-Date -Format o), "")
    foreach ($Tool in @("ffmpeg", "ffprobe", "node")) {
        $Command = Get-Command ($Tool + ".exe") -ErrorAction Stop
        Copy-Item -LiteralPath $Command.Source -Destination (Join-Path $Vendor ($Tool + ".exe")) -Force
        $VersionArgs = if ($Tool -eq "node") { @("--version") } else { @("-version") }
        $Components += "=== $Tool ==="
        $Components += (& $BuildPython -c "import subprocess,sys; p=subprocess.run(sys.argv[1:],capture_output=True,text=True); print(p.stdout+p.stderr); sys.exit(p.returncode)" $Command.Source @VersionArgs)
        $Components += "SHA256: " + (Get-FileHash -LiteralPath $Command.Source -Algorithm SHA256).Hash
    }
    $Ffmpeg = Join-Path $Vendor "ffmpeg.exe"
    $Components += "=== FFmpeg license ==="
    $Components += (& $BuildPython -c "import subprocess,sys; p=subprocess.run([sys.argv[1],'-L'],capture_output=True,text=True); print(p.stdout+p.stderr); sys.exit(p.returncode)" $Ffmpeg)
    $Components += "Node.js bundled license is in licenses/Node-LICENSE.txt."
    $Components += "Release review: provide complete corresponding FFmpeg source for this exact build before public distribution."
    function Copy-LicenseIfChanged([string]$Source, [string]$Destination) {
        if ((Test-Path -LiteralPath $Destination) -and
            ([IO.File]::ReadAllText($Source).Replace("`r`n", "`n") -eq [IO.File]::ReadAllText($Destination).Replace("`r`n", "`n"))) { return }
        Copy-Item -LiteralPath $Source -Destination $Destination -Force
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'build') | Out-Null
    $NodeLicense = Join-Path (Split-Path -Parent (Get-Command node.exe).Source) "LICENSE"
    if (Test-Path -LiteralPath $NodeLicense) {
        Copy-LicenseIfChanged $NodeLicense (Join-Path $ProjectRoot "licenses\Node-LICENSE.txt")
    } else {
        $NodeVersion = (& node --version).Trim()
        if ($NodeVersion -notmatch '^v[0-9]+\.[0-9]+\.[0-9]+$') { throw "Unexpected Node.js version" }
        Invoke-WebRequest -UseBasicParsing -Uri ("https://raw.githubusercontent.com/nodejs/node/" + $NodeVersion + "/LICENSE") -OutFile (Join-Path $ProjectRoot "build\Node-LICENSE.txt")
        Copy-LicenseIfChanged (Join-Path $ProjectRoot "build\Node-LICENSE.txt") (Join-Path $ProjectRoot "licenses\Node-LICENSE.txt")
    }
    & $BuildPython -c "import pathlib,shutil,sys; source=pathlib.Path(sys.base_prefix)/'LICENSE.txt'; dest=pathlib.Path('licenses')/'Python-LICENSE.txt'; shutil.copy2(source,dest) if not dest.exists() or source.read_text(encoding='utf-8')!=dest.read_text(encoding='utf-8') else None"
    if ($LASTEXITCODE -ne 0) { throw "Python runtime license collection failed" }
    New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'build') | Out-Null
    & $BuildPython -c "import json,pathlib; from app.version import build_info; pathlib.Path('build/build-info.json').write_text(json.dumps(build_info()),encoding='utf-8')"
    if ($LASTEXITCODE -ne 0) { throw 'Build revision collection failed' }
    & $BuildPython -m PyInstaller --noconfirm --clean desktop/Freddeazy.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
    $Bundle = Join-Path $ProjectRoot "dist\Freddeazy"
    Copy-Item -LiteralPath "desktop\README-Windows.txt" -Destination (Join-Path $Bundle "README-Windows.txt") -Force
    $Components | Set-Content -LiteralPath (Join-Path $Bundle "COMPONENTS.txt") -Encoding UTF8
    Copy-Item -LiteralPath "docs\DISTRIBUTION.md" -Destination (Join-Path $Bundle "DISTRIBUTION.md") -Force
    & $BuildPython scripts/package_windows.py
    if ($LASTEXITCODE -ne 0) { throw "ZIP packaging failed" }
} finally { Pop-Location }
