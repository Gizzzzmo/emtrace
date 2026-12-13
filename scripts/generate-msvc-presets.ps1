#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Generates a CMake presets file with MSVC build environment variables for all detected Visual Studio / Build Tools installations.

.DESCRIPTION
    Locates installed Visual Studio and Visual Studio Build Tools instances that include C++ tools
    (via vswhere.exe, standard installation paths, and optional -CustomInstallations), runs each
    architecture's vcvars script to capture the build environment, and writes a CMake presets JSON
    file (default: msvc_environments.json in the current working directory) containing hidden
    configurePresets that project presets can inherit from.

.PARAMETER OutputPath
    Path to the generated CMake presets JSON file. Defaults to .\msvc_environments.json.

.PARAMETER Architecture
    One or more target architectures: x86, x64, arm, arm64, x86_amd64, x86_arm, x86_arm64,
    amd64_x86, amd64_arm, amd64_arm64. Defaults to x86, x64, arm, arm64 (skipping unavailable ones).

.PARAMETER CustomInstallations
    Optional custom Visual Studio / Build Tools paths in "name=path" format.

.PARAMETER ToolchainPath
    Path to the generated toolchain fragment. Defaults to msvc.json next to OutputPath.

.PARAMETER WrapperPath
    Path to the user-editable msvc.cc.json wrapper. Defaults to the parent directory of
    OutputPath.

.PARAMETER Preset
    Name of the generated MSVC environment preset to base the cc profile on.

.PARAMETER Interactive
    Ask which generated environment preset to base the cc profile on.

.PARAMETER NoCcProfile
    Do not generate a cc profile.

.PARAMETER List
    List all detected Visual Studio / Build Tools installations with C++ tools and exit without
    generating a presets file.
#>

param(
    [string]$OutputPath = (Join-Path (Get-Location).Path "msvc_environments.json"),
    [ValidateSet('x86', 'x64', 'arm', 'arm64', 'x86_amd64', 'x86_arm', 'x86_arm64', 'amd64_x86', 'amd64_arm', 'amd64_arm64')]
    [string[]]$Architecture = @(),
    [string[]]$CustomInstallations = @(),
    [string]$ToolchainPath = "",
    [string]$WrapperPath = "",
    [string]$Preset = "",
    [switch]$Interactive,
    [switch]$NoCcProfile,
    [switch]$List
)

$ErrorActionPreference = "Stop"
$outputDirectory = Split-Path -Parent $OutputPath
if (-not $outputDirectory) {
    $outputDirectory = "."
}
$profilesDirectory = Split-Path -Parent $outputDirectory
if (-not $profilesDirectory) {
    $profilesDirectory = "."
}
if (-not $ToolchainPath) {
    $ToolchainPath = Join-Path $outputDirectory "msvc.json"
}
if (-not $WrapperPath) {
    $WrapperPath = Join-Path $profilesDirectory "msvc.cc.json"
}

function Test-VSInstallation {
    param([string]$Path)
    if (-not $Path -or -not (Test-Path $Path)) {
        return $false
    }
    $vcvarsPath = Join-Path $Path "VC\Auxiliary\Build\vcvarsall.bat"
    $alternatePath = Join-Path $Path "VC\vcvarsall.bat"
    return (Test-Path $vcvarsPath) -or (Test-Path $alternatePath)
}

function New-InstallationInfo {
    param(
        [string]$Path,
        [string]$DisplayName,
        [string]$Version = "Unknown"
    )
    return [PSCustomObject]@{
        installationPath    = $Path
        displayName         = $DisplayName
        installationVersion = $Version
    }
}

$installations = @()

# 1. Query vswhere.exe if present.
$vswherePath = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (Test-Path $vswherePath) {
    $queries = @(
        @("-prerelease", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-format", "json"),
        @("-prerelease", "-products", "*", "-format", "json")
    )
    foreach ($q in $queries) {
        try {
            $raw = & $vswherePath @q 2>$null
            if (-not $raw) { continue }
            $parsed = $raw | ConvertFrom-Json
            foreach ($install in @($parsed)) {
                if ($install -and (Test-VSInstallation -Path $install.installationPath)) {
                    if (-not ($installations | Where-Object { $_.installationPath -eq $install.installationPath })) {
                        $installations += $install
                    }
                }
            }
        }
        catch {
            # Ignore vswhere parse failures and continue with fallback paths.
        }
    }
}

# 2. Dynamically scan standard Microsoft Visual Studio installation roots.
$candidatePaths = @()
foreach ($root in @(
    (Join-Path $env:ProgramFiles "Microsoft Visual Studio"),
    (Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio")
)) {
    if ($root -and (Test-Path $root)) {
        $candidatePaths += @(Get-ChildItem -Path $root -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ChildItem -Path $_.FullName -Directory -ErrorAction SilentlyContinue } |
            ForEach-Object { $_.FullName })
    }
}
if (${env:ProgramFiles(x86)} -and (Test-Path ${env:ProgramFiles(x86)})) {
    $candidatePaths += @(Get-ChildItem -Path ${env:ProgramFiles(x86)} -Directory -Filter "Microsoft Visual Studio *" -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName })
}

foreach ($path in $candidatePaths) {
    if (-not (Test-VSInstallation -Path $path)) { continue }
    if ($installations | Where-Object { $_.installationPath -ieq $path }) { continue }

    $displayName = $path
    $version = "Unknown"
    $vcVerFile = Join-Path $path "VC\Auxiliary\Build\Microsoft.VCToolsVersion.default.txt"
    if (Test-Path $vcVerFile) {
        $vcVer = (Get-Content -Path $vcVerFile -Raw -ErrorAction SilentlyContinue).Trim()
        if ($vcVer) { $version = "VC $vcVer" }
    }
    if ($path -match '\\Microsoft Visual Studio\\([^\\]+)\\([^\\]+)$') {
        $displayName = "Visual Studio $($matches[2]) $($matches[1])"
    }
    elseif ($path -match '\\Microsoft Visual Studio (\d+\.\d+)$') {
        $displayName = "Visual Studio $($matches[1])"
    }
    $installations += New-InstallationInfo -Path $path -DisplayName $displayName -Version $version
}

# 3. Process explicit -CustomInstallations ("name=path").
foreach ($customInstall in $CustomInstallations) {
    if ($customInstall -match '^([^=]+)=(.+)$') {
        $customName = $matches[1].Trim()
        $customPath = $matches[2].Trim()
        if (-not (Test-VSInstallation -Path $customPath)) {
            Write-Error "Custom installation '$customName' at path '$customPath' does not contain VC vcvarsall.bat."
            exit 1
        }
        if (-not ($installations | Where-Object { $_.installationPath -eq $customPath })) {
            $installations += New-InstallationInfo -Path $customPath -DisplayName $customName -Version "Custom"
        }
    }
    else {
        Write-Error "Invalid -CustomInstallations entry '$customInstall'. Expected 'name=path'."
        exit 1
    }
}

$installations = @($installations)

if ($List) {
    Write-Host "Available Visual Studio / Build Tools installations with C++ tools:"
    if ($installations.Count -eq 0) {
        Write-Host "  (none found)"
    }
    else {
        foreach ($install in $installations) {
            Write-Host "  $($install.displayName)"
            Write-Host "    Version: $($install.installationVersion)"
            Write-Host "    Path:    $($install.installationPath)"
        }
    }
    exit 0
}

if ($installations.Count -eq 0) {
    Write-Error "No Visual Studio or Build Tools installations with C++ tools found. Install VS C++ Build Tools or pass -CustomInstallations 'name=path'."
    exit 1
}

$architecturesToGenerate = if ($Architecture.Count -gt 0) { $Architecture } else { @("x86", "x64", "arm", "arm64") }

function Get-VCVarsScript {
    param([string]$Arch)
    switch ($Arch) {
        "x86" { return "vcvars32.bat" }
        "x64" { return "vcvars64.bat" }
        "arm" { return "vcvarsamd64_arm.bat" }
        "arm64" { return "vcvarsamd64_arm64.bat" }
        "x86_amd64" { return "vcvarsx86_amd64.bat" }
        "x86_arm" { return "vcvarsx86_arm.bat" }
        "x86_arm64" { return "vcvarsx86_arm64.bat" }
        "amd64_x86" { return "vcvarsamd64_x86.bat" }
        "amd64_arm" { return "vcvarsamd64_arm.bat" }
        "amd64_arm64" { return "vcvarsamd64_arm64.bat" }
        default { return "vcvars64.bat" }
    }
}

function Get-VCVarsEnvironment {
    param([string]$VCVarsPath)
    $tempBat = [System.IO.Path]::GetTempFileName() + ".bat"
    try {
        @"
@echo off
call "$VCVarsPath" >nul 2>&1
if errorlevel 1 exit /b 1
set
"@ | Out-File -FilePath $tempBat -Encoding ASCII

        $output = & cmd.exe /d /c $tempBat 2>&1
        if ($LASTEXITCODE -ne 0) {
            return $null
        }
    }
    finally {
        if (Test-Path $tempBat) {
            Remove-Item -Force $tempBat -ErrorAction SilentlyContinue
        }
    }

    $relevantVars = @(
        'PATH',
        'INCLUDE',
        'LIB',
        'LIBPATH',
        'VCINSTALLDIR',
        'VCTOOLSINSTALLDIR',
        'VCTOOLSREDISTDIR',
        'VCTOOLSVERSION',
        'VSINSTALLDIR',
        'WindowsSDKDir',
        'WindowsSDKVersion',
        'WindowsLibPath',
        'UCRTVersion',
        'UniversalCRTSdkDir'
    )

    $environment = [ordered]@{}
    foreach ($line in $output) {
        if ($line -match '^([^=]+)=(.*)$') {
            $name = $matches[1]
            $val = $matches[2]
            $matched = $relevantVars | Where-Object { $_ -ieq $name } | Select-Object -First 1
            if ($matched) {
                $normalized = $val -replace '\\', '/'
                if ($matched -eq 'PATH') {
                    $normalized = "$normalized;`$penv{PATH}"
                }
                $environment[$matched] = $normalized
            }
        }
    }
    return $environment
}

function Get-PresetName {
    param([string]$DisplayName, [string]$Arch)
    $slug = $DisplayName.ToLower() -replace '[^a-z0-9]+', '-' -replace '^-+|-+$', ''
    return "msvc-$slug-$Arch"
}

$allPresets = @()
$presetChoices = @()
foreach ($install in $installations) {
    Write-Host "Processing: $($install.displayName)"
    $capturedAny = $false
    foreach ($arch in $architecturesToGenerate) {
        $scriptName = Get-VCVarsScript -Arch $arch
        $vcvarsPath = Join-Path $install.installationPath "VC\Auxiliary\Build\$scriptName"
        if (-not (Test-Path $vcvarsPath)) {
            $vcvarsPath = Join-Path $install.installationPath "VC\$scriptName"
        }
        if (-not (Test-Path $vcvarsPath)) {
            continue
        }
        $envMap = Get-VCVarsEnvironment -VCVarsPath $vcvarsPath
        if (-not $envMap) {
            Write-Warning "Failed to capture $arch environment from $vcvarsPath"
            continue
        }
        $presetName = Get-PresetName -DisplayName $install.displayName -Arch $arch
        $description = "Auto-generated MSVC environment for $($install.displayName) ($arch)"
        $allPresets += [ordered]@{
            name        = $presetName
            hidden      = $true
            description = $description
            environment = $envMap
        }
        $presetChoices += [PSCustomObject]@{
            Name        = $presetName
            Arch        = $arch
            Version     = $install.installationVersion
            DisplayName = $install.displayName
            Description = $description
        }
        Write-Host "  + $presetName"
        $capturedAny = $true
    }
    if (-not $capturedAny) {
        $vcvarsall = Join-Path $install.installationPath "VC\Auxiliary\Build\vcvarsall.bat"
        if (-not (Test-Path $vcvarsall)) {
            $vcvarsall = Join-Path $install.installationPath "VC\vcvarsall.bat"
        }
        if (Test-Path $vcvarsall) {
            $envMap = Get-VCVarsEnvironment -VCVarsPath $vcvarsall
            if ($envMap) {
                $presetName = Get-PresetName -DisplayName $install.displayName -Arch "generic"
                $description = "Auto-generated MSVC environment for $($install.displayName)"
                $allPresets += [ordered]@{
                    name        = $presetName
                    hidden      = $true
                    description = $description
                    environment = $envMap
                }
                $presetChoices += [PSCustomObject]@{
                    Name        = $presetName
                    Arch        = "generic"
                    Version     = $install.installationVersion
                    DisplayName = $install.displayName
                    Description = $description
                }
                Write-Host "  + $presetName"
            }
        }
    }
}

if ($allPresets.Count -eq 0) {
    Write-Error "Failed to capture any MSVC environment presets."
    exit 1
}

$selectedPreset = $null
if ($Preset) {
    $selectedPreset = $presetChoices | Where-Object { $_.Name -eq $Preset } | Select-Object -First 1
    if (-not $selectedPreset) {
        $available = ($presetChoices | ForEach-Object { $_.Name }) -join ", "
        Write-Error "MSVC preset '$Preset' was not generated. Available: $available"
        exit 1
    }
}
elseif ($Interactive) {
    Write-Host ""
    Write-Host "Available MSVC environment presets:"
    for ($i = 0; $i -lt $presetChoices.Count; $i++) {
        Write-Host ("  {0,2}) {1}" -f ($i + 1), $presetChoices[$i].Name)
        Write-Host ("      {0}" -f $presetChoices[$i].Description)
    }
    $answer = Read-Host "Select preset [1]"
    if (-not $answer) {
        $answer = "1"
    }
    $index = 0
    if (-not ([int]::TryParse($answer, [ref]$index)) -or $index -lt 1 -or $index -gt $presetChoices.Count) {
        Write-Error "Invalid selection '$answer'."
        exit 1
    }
    $selectedPreset = $presetChoices[$index - 1]
}
else {
    $selectedPreset = $presetChoices | Where-Object { $_.Arch -eq "x64" } | Select-Object -First 1
    if (-not $selectedPreset) {
        $selectedPreset = $presetChoices | Where-Object { $_.Arch -eq "generic" } | Select-Object -First 1
    }
    if (-not $selectedPreset) {
        $selectedPreset = $presetChoices | Select-Object -First 1
    }
}

if (-not $selectedPreset) {
    Write-Error "No MSVC environment preset selected."
    exit 1
}

if (-not (Test-Path $outputDirectory)) {
    New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
}

$presetDoc = [ordered]@{
    version          = 3
    configurePresets = $allPresets
}
$presetDoc | ConvertTo-Json -Depth 10 | Out-File -FilePath $OutputPath -Encoding UTF8
Write-Host "Wrote $($allPresets.Count) preset(s) to $OutputPath"

$toolchainDirectory = Split-Path -Parent $ToolchainPath
if ($toolchainDirectory -and -not (Test-Path $toolchainDirectory)) {
    New-Item -ItemType Directory -Path $toolchainDirectory -Force | Out-Null
}

$outputFullPath = [System.IO.Path]::GetFullPath($OutputPath)
$toolchainFullPath = [System.IO.Path]::GetFullPath($ToolchainPath)
if ([System.IO.Path]::GetDirectoryName($outputFullPath) -eq [System.IO.Path]::GetDirectoryName($toolchainFullPath)) {
    $environmentsInclude = [System.IO.Path]::GetFileName($outputFullPath)
}
else {
    $environmentsInclude = $outputFullPath -replace '\\', '/'
}

$toolchainDoc = [ordered]@{
    version          = 8
    include          = @($environmentsInclude)
    configurePresets = @(
        [ordered]@{
            name           = "cc_toolchain"
            hidden         = $true
            inherits       = @($selectedPreset.Name)
            cacheVariables = [ordered]@{
                CMAKE_C_COMPILER   = "cl"
                CMAKE_CXX_COMPILER = "cl"
            }
        }
    )
}
$toolchainDoc | ConvertTo-Json -Depth 10 | Out-File -FilePath $ToolchainPath -Encoding UTF8
Write-Host "Wrote MSVC toolchain (based on '$($selectedPreset.Name)') to $ToolchainPath"

if (-not $NoCcProfile) {
    if (-not (Test-Path $WrapperPath)) {
        $wrapperDirectory = Split-Path -Parent $WrapperPath
        if ($wrapperDirectory -and -not (Test-Path $wrapperDirectory)) {
            New-Item -ItemType Directory -Path $wrapperDirectory -Force | Out-Null
        }
        $wrapperDoc = [ordered]@{
            '$schema'        = "https://cmake.org/cmake/help/v3.28/_downloads/3e2d73bff478d88a7de0de736ba5e361/schema.json"
            version          = 8
            include          = @("common.json", "generated/msvc.json")
            configurePresets = @(
                [ordered]@{
                    name      = "cc"
                    hidden    = $true
                    inherits  = @("msvc-flags", "cc_toolchain")
                    binaryDir = 'build/@BUILD_DIR@/msvc/${presetName}'
                }
            )
        }
        $wrapperDoc | ConvertTo-Json -Depth 10 | Out-File -FilePath $WrapperPath -Encoding UTF8
        Write-Host "Wrote default MSVC wrapper to $WrapperPath"
    }
    else {
        Write-Host "Keeping existing MSVC wrapper at $WrapperPath"
    }
}
