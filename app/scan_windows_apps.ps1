$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$found = [Collections.Generic.List[object]]::new()
$system = [Environment]::GetFolderPath('System')
$installer = '(?i)安装|卸载|卸除|(?:^|[^a-z])(?:setup|install(?:er)?|uninstall(?:er)?|unins\d*|uninst|updater)(?:[^a-z]|$)'

function Add-Executable($name, $target, $source, $origin, $arguments = '', $working = '') {
    $target = [Environment]::ExpandEnvironmentVariables([string]$target).Trim().Trim('"')
    if ($target.StartsWith('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\', [StringComparison]::OrdinalIgnoreCase)) {
        $target = Join-Path $system $target.Substring(39)
    }
    if ($target -notmatch '^[a-zA-Z]:\\' -or [IO.Path]::GetExtension($target) -ne '.exe') { return }
    if (-not [IO.File]::Exists($target)) { return }
    if ("$name $([IO.Path]::GetFileNameWithoutExtension($target))" -match $installer) { return }
    $item = Get-Item -LiteralPath $target -ErrorAction SilentlyContinue
    if (-not $item) { return }
    $version = $item.VersionInfo
    if ($origin -eq '下载' -and "$($version.ProductName) $($version.FileDescription)" -match $installer) { return }

    # For shared launchers (e.g. a browser shortcut with arguments), the label
    # describes the shortcut rather than the launcher executable.
    $aliases = @()
    if (-not $arguments) {
        $aliases = @($version.ProductName, $version.FileDescription, $item.BaseName)
    }
    $found.Add([pscustomobject]@{
        name = $name; kind = 'exe'; target = $item.FullName; source = $source
        origin = $origin; arguments = [string]$arguments; working = [string]$working
        publisher = [string]$version.CompanyName; aliases = $aliases
    })
}

$families = @{}
Get-AppxPackage | ForEach-Object { $families[$_.PackageFamilyName] = $true }
foreach ($app in Get-StartApps) {
    $id = [string]$app.AppID
    if ($id -match '^([\w.-]+_[a-zA-Z0-9]+)![\w.-]+$' -and $families.ContainsKey($Matches[1])) {
        $found.Add([pscustomobject]@{
            name = [string]$app.Name; kind = 'aumid'; target = $id; source = ''
            origin = '开始菜单'; arguments = ''; working = ''; publisher = ''; aliases = @()
        })
    } else {
        Add-Executable $app.Name $id '' '开始菜单'
    }
}

$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @('StartMenu', 'CommonStartMenu', 'DesktopDirectory', 'CommonDesktopDirectory')) {
    $root = [Environment]::GetFolderPath($folder)
    if (-not $root -or -not [IO.Directory]::Exists($root)) { continue }
    $links = Get-ChildItem -LiteralPath $root -Filter '*.lnk' -File -Recurse:($folder -like '*StartMenu') -ErrorAction SilentlyContinue
    foreach ($file in $links) {
        try {
            $link = $shell.CreateShortcut($file.FullName)
            Add-Executable $file.BaseName $link.TargetPath $file.FullName '程序快捷方式' $link.Arguments $link.WorkingDirectory
        } catch [System.Runtime.InteropServices.COMException] {
            continue
        }
    }
}

foreach ($key in @(
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths',
    'HKLM:\Software\Microsoft\Windows\CurrentVersion\App Paths',
    'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths'
)) {
    foreach ($entry in Get-ChildItem -LiteralPath $key -ErrorAction SilentlyContinue) {
        $target = $entry.GetValue('')
        if (-not $target) { continue }
        $exe = [Environment]::ExpandEnvironmentVariables($target).Trim().Trim('"')
        if (-not [IO.File]::Exists($exe)) { continue }
        $label = [Diagnostics.FileVersionInfo]::GetVersionInfo($exe).ProductName
        if (-not $label) { $label = [IO.Path]::GetFileNameWithoutExtension($exe) }
        Add-Executable $label $exe '' 'Windows 注册程序'
    }
}

$downloadKey = '{374DE290-123F-4565-9164-39C4925E467B}'
$folders = Get-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders'
$downloads = $folders.GetValue($downloadKey, (Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads'))
$downloads = [Environment]::ExpandEnvironmentVariables($downloads)
$directories = @($downloads, (Join-Path $downloads '便携软件'))
foreach ($directory in $directories) {
    foreach ($file in Get-ChildItem -LiteralPath $directory -Filter '*.exe' -File -ErrorAction SilentlyContinue) {
        if ($file.Length -lt 64 -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
        $label = $file.VersionInfo.ProductName
        if (-not $label) { $label = $file.BaseName }
        Add-Executable $label $file.FullName '' '下载'
    }
}

ConvertTo-Json -InputObject @($found.ToArray()) -Depth 4 -Compress
