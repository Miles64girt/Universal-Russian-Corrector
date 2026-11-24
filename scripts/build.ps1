param(
    [switch]$SkipTests,
    [switch]$SkipInstaller,
    [switch]$SkipResourcesCopy
)

# Native tools (PyInstaller, Inno Setup) write progress to stderr.  Windows
# PowerShell 5.1 with ErrorActionPreference=Stop treats that as a failure, so
# native commands are checked explicitly via $LASTEXITCODE below.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Create .venv and install requirements-dev.txt first." }

if (-not (Test-Path "resources\languagetool") -or -not (Test-Path "resources\jre\bin\javaw.exe")) {
    & (Join-Path $PSScriptRoot "fetch_resources.ps1")
}

if (-not $SkipTests) {
    Write-Host "Running tests..."
    & $python -m pytest tests -q 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
}

Write-Host "Building EXE..."
$pyiLog = Join-Path $root "build\pyinstaller.log"
New-Item -ItemType Directory -Force -Path (Join-Path $root "build") | Out-Null
& $python -m PyInstaller --noconfirm --clean UniversalRussianCorrector.spec *> $pyiLog
$pyiExit = $LASTEXITCODE
if ($pyiExit -ne 0) {
    Get-Content $pyiLog -Tail 80
    throw "PyInstaller failed with exit code $pyiExit"
}

$app = Join-Path $root "dist\UniversalRussianCorrector"
if (-not (Test-Path (Join-Path $app "UniversalRussianCorrector.exe"))) {
    throw "PyInstaller output is missing the EXE"
}

if (-not $SkipResourcesCopy) {
    Write-Host "Copying local LanguageTool and JRE (large)..."
    $resources = Join-Path $app "resources"
    New-Item -ItemType Directory -Force -Path $resources | Out-Null
    robocopy "resources\languagetool" (Join-Path $resources "languagetool") /E /NFL /NDL /NJH /NJS /NP | Out-Null
    robocopy "resources\jre" (Join-Path $resources "jre") /E /NFL /NDL /NJH /NJS /NP | Out-Null
    Copy-Item "resources\ru_frequency.tsv.gz" $resources -Force
    Write-Host "Copying documentation..."
    robocopy "docs" (Join-Path $app "docs") /E /NFL /NDL /NJH /NJS /NP | Out-Null
    Copy-Item "README.md","LICENSE","THIRD_PARTY_NOTICES.md" (Join-Path $app "docs") -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $app "docs\THIRD_PARTY_LICENSES") | Out-Null
    robocopy "THIRD_PARTY_LICENSES" (Join-Path $app "docs\THIRD_PARTY_LICENSES") /E /NFL /NDL /NJH /NJS /NP | Out-Null
}

Write-Host "Self-test of the frozen application..."
$diag = Join-Path $root "release\diagnostics-frozen.json"
$selftestData = Join-Path $root "build\selftest-data"
New-Item -ItemType Directory -Force -Path (Join-Path $root "release") | Out-Null
if (Test-Path $selftestData) { Remove-Item -Recurse -Force $selftestData }
$proc = Start-Process -FilePath (Join-Path $app "UniversalRussianCorrector.exe") `
    -ArgumentList "--self-test `"$diag`" --data-dir `"$selftestData`"" -PassThru -Wait `
    -RedirectStandardOutput (Join-Path $root "release\selftest-out.log") `
    -RedirectStandardError (Join-Path $root "release\selftest-err.log")
if (-not (Test-Path $diag)) { throw "Frozen self-test did not produce a report" }
$report = Get-Content $diag -Raw | ConvertFrom-Json
if (-not $report.checks.uiautomation.ok) { throw "Frozen UI Automation self-test failed" }
if (-not $report.checks.languagetool.ok) { throw "Frozen LanguageTool/JRE self-test failed" }
if (-not $report.checks.correction_rules.ok) { throw "Frozen correction engine self-test failed" }
Write-Host "Frozen self-test OK."

if (-not $SkipInstaller) {
    $iscc = Get-ChildItem "C:\Users\$env:USERNAME\AppData\Local\Programs\Inno Setup 6\ISCC.exe" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $iscc) {
        $iscc = Get-ChildItem "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" -ErrorAction SilentlyContinue |
            Select-Object -First 1
    }
    if (-not $iscc) { $iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue }
    if (-not $iscc) {
        Write-Warning "Inno Setup not found. Install it or pass -SkipInstaller."
    } else {
        $isccPath = if ($iscc -is [System.IO.FileInfo]) { $iscc.FullName } else { $iscc.Source }
        Write-Host "Building installer with $isccPath"
        $innoLog = Join-Path $root "build\inno.log"
        & $isccPath (Join-Path $root "installer\UniversalRussianCorrector.iss") *> $innoLog
        $innoExit = $LASTEXITCODE
        if ($innoExit -ne 0) {
            Get-Content $innoLog -Tail 80
            throw "Inno Setup failed with exit code $innoExit"
        }
    }
}

Write-Host "Hashing release artifacts..."
$installer = Get-ChildItem "release\UniversalRussianCorrector-Setup-*.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($installer) {
    (Get-FileHash $installer.FullName -Algorithm SHA256).Hash + "  " + $installer.Name |
        Set-Content (Join-Path $root "release\SHA256SUMS.txt") -Encoding ascii
}
Write-Host "Build completed. Output: dist\UniversalRussianCorrector and release"
