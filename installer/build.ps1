param(
    [Parameter(Mandatory)][string]$PythonHome,
    [Parameter(Mandatory)][string]$MakeNsis,
    [string]$Version = '0.2.0-alpha.1',
    [string]$Output = (Join-Path $PSScriptRoot '..\dist\LingYan-Setup-Windows-x64.exe')
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$PythonHome = (Resolve-Path -LiteralPath $PythonHome).Path
$MakeNsis = (Resolve-Path -LiteralPath $MakeNsis).Path
$Output = [IO.Path]::GetFullPath($Output)
$python = Join-Path $PythonHome 'python.exe'
& $python -I -B -c 'import sys, tkinter, ensurepip; assert sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32'
if ($LASTEXITCODE -ne 0) { throw 'Provide a full Python 3.13 x64 installation with Tcl/Tk and ensurepip.' }
$stage = Join-Path (Split-Path $Output) ('LingYan-build-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage -Force | Out-Null
try {
    $runtime = Join-Path $stage 'runtime\python'
    New-Item -ItemType Directory -Path $runtime, "$stage\app", "$stage\assets" -Force | Out-Null
    foreach ($name in @('python.exe','pythonw.exe','python3.dll','python313.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt')) {
        Copy-Item -LiteralPath (Join-Path $PythonHome $name) -Destination $runtime
    }
    foreach ($name in @('DLLs','tcl','Lib')) {
        $src = Join-Path $PythonHome $name
        & robocopy $src (Join-Path $runtime $name) /E /XJ /XD 'site-packages' 'test' 'tests' '__pycache__' /XF '*.pyc' /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) {throw "Python runtime copy failed for $name."}
    }
    $wheel = @(Get-ChildItem -LiteralPath "$runtime\Lib\ensurepip\_bundled" -Filter 'pip-*.whl')
    if ($wheel.Count -ne 1) {throw 'Python must include one ensurepip wheel.'}
    & "$runtime\python.exe" -I -B -m zipfile -e $wheel[0].FullName "$runtime\Lib\site-packages"
    if ($LASTEXITCODE -ne 0) {throw 'Could not prepare pip in the packaged Python runtime.'}
    foreach ($name in @('bootstrap.py','setup_lingyan.py','requirements.txt','NOTICE.md')) {
        Copy-Item -LiteralPath (Join-Path $repo $name) -Destination $stage
    }
    Get-ChildItem -LiteralPath "$repo\app" -File | Where-Object Extension -in '.py','.ps1','.json' | Copy-Item -Destination "$stage\app"
    foreach ($name in @('lingyan.ico','听写声波.mp4','qwen3-4b.manifest.json')) {
        Copy-Item -LiteralPath "$repo\assets\$name" -Destination "$stage\assets"
    }

    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /target:winexe /platform:x64 "/win32icon:$stage\assets\lingyan.ico" "/out:$stage\LingYan.exe" "$PSScriptRoot\Launcher.cs"
    if ($LASTEXITCODE -ne 0) {throw 'Launcher compilation failed.'}
    New-Item -ItemType Directory -Path (Split-Path $Output) -Force | Out-Null
    & $MakeNsis "/DPAYLOAD=$stage" "/DOUTPUT=$Output" "/DVERSION=$Version" "$PSScriptRoot\LingYan.nsi"
    if ($LASTEXITCODE -ne 0) {throw 'NSIS compilation failed.'}
    Get-FileHash -LiteralPath $Output
} finally {
    $resolved = (Resolve-Path -LiteralPath $stage).Path
    if ($resolved -eq [IO.Path]::GetFullPath($stage) -and (Split-Path $resolved -Leaf) -match '^LingYan-build-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
