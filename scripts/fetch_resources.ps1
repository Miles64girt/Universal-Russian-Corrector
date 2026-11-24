param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$ltZip = Join-Path $root "downloads\LanguageTool-stable.zip"
$ltDir = Join-Path $root "resources\languagetool"
$jreDir = Join-Path $root "resources\jre"

New-Item -ItemType Directory -Force -Path (Join-Path $root "downloads") | Out-Null
New-Item -ItemType Directory -Force -Path $ltDir | Out-Null

if ($Force -or -not (Test-Path $ltZip) -or (Get-Item $ltZip).Length -lt 100MB) {
    Write-Host "Downloading LanguageTool stable distribution..."
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest -Uri "https://languagetool.org/download/LanguageTool-stable.zip" `
        -OutFile $ltZip -UseBasicParsing
}
$ltVersionDir = Get-ChildItem $ltDir -Directory -Filter "LanguageTool-*" -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1
if ($Force -or -not $ltVersionDir -or -not (Test-Path (Join-Path $ltVersionDir.FullName "languagetool-server.jar"))) {
    Write-Host "Extracting LanguageTool..."
    Expand-Archive -Path $ltZip -DestinationPath $ltDir -Force
    $ltVersionDir = Get-ChildItem $ltDir -Directory -Filter "LanguageTool-*" |
        Sort-Object Name -Descending | Select-Object -First 1
}
if (-not $ltVersionDir) { throw "LanguageTool distribution was not extracted." }
Write-Host "LanguageTool: $($ltVersionDir.Name)"

$frequency = Join-Path $root "resources\ru_frequency.tsv.gz"
if (-not (Test-Path $frequency)) {
    throw "resources\ru_frequency.tsv.gz is missing. Run scripts/build_frequency.py with requirements-data.txt installed."
}

if ($Force -or -not (Test-Path (Join-Path $jreDir "bin\javaw.exe"))) {
    $jlink = $null
    if ($env:JAVA_HOME) {
        $candidate = Join-Path $env:JAVA_HOME "bin\jlink.exe"
        if (Test-Path $candidate) { $jlink = $candidate }
    }
    if (-not $jlink) {
        $jlink = Get-ChildItem "C:\Program Files\Eclipse Adoptium" -Directory -Filter "jdk-*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "bin\jlink.exe" } |
            Where-Object { Test-Path $_ } |
            Select-Object -First 1
    }
    if (-not $jlink) {
        throw "jlink.exe not found. Install a JDK 17+ (Temurin) or set JAVA_HOME."
    }
    Write-Host "Building bundled JRE with $jlink"
    if (Test-Path $jreDir) { Remove-Item -Recurse -Force $jreDir }
    $oldPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $jlink --add-modules ALL-MODULE-PATH --strip-debug --no-header-files --no-man-pages `
        --compress=2 --output $jreDir 2>&1 | Out-Host
    $jlinkExit = $LASTEXITCODE
    $ErrorActionPreference = $oldPreference
    if ($jlinkExit -ne 0) { throw "jlink failed with exit code $jlinkExit" }
}
Write-Host "Bundled JRE: $jreDir"
Get-FileHash $ltZip -Algorithm SHA256 | Format-List
