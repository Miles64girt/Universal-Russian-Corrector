param(
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$staging = Join-Path $root "build\source-staging\UniversalRussianCorrector-$Version"
if (Test-Path (Split-Path -Parent $staging)) { Remove-Item -Recurse -Force (Split-Path -Parent $staging) }
New-Item -ItemType Directory -Force -Path $staging | Out-Null
$items = @(
    "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_LICENSES",
    "requirements.txt", "requirements-dev.txt", "requirements-data.txt",
    "pyproject.toml", "main.py", "version_info.txt",
    "UniversalRussianCorrector.spec", "src", "tests", "scripts", "installer", "docs", "assets",
    "resources\ru_frequency.tsv.gz"
)
foreach ($item in $items) {
    $source = Join-Path $root $item
    if (-not (Test-Path $source)) { throw "Missing source item: $item" }
    $destination = Join-Path $staging $item
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
    if ((Get-Item $source).PSIsContainer) {
        robocopy $source $destination /E /NFL /NDL /NJH /NJS /NP | Out-Null
    } else {
        Copy-Item $source $destination -Force
    }
}
New-Item -ItemType Directory -Force -Path (Join-Path $root "release") | Out-Null
$zip = Join-Path $root "release\UniversalRussianCorrector-$Version-source.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $staging "*") -DestinationPath $zip -CompressionLevel Optimal
Write-Host "Source archive: $zip"
