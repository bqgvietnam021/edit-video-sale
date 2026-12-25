$ErrorActionPreference = "Stop"
$src = $PSScriptRoot
$dest = "C:\Users\H SKY\.gemini\config\skills\edit-video-sale"

New-Item -ItemType Directory -Force -Path $dest | Out-Null

# Copy SKILL.md
Copy-Item -Path (Join-Path $src "SKILL.md") -Destination (Join-Path $dest "SKILL.md") -Force

# Sync subdirectories cleanly
foreach ($sub in @("scripts", "references", "examples")) {
    $srcSub = Join-Path $src $sub
    $destSub = Join-Path $dest $sub
    if (Test-Path $destSub) {
        Remove-Item -Path $destSub -Recurse -Force
    }
    if (Test-Path $srcSub) {
        New-Item -ItemType Directory -Force -Path $destSub | Out-Null
        Get-ChildItem -Path $srcSub -Recurse -File | Where-Object {
            $_.FullName -notmatch "__pycache__" -and $_.Extension -notin @(".pyc", ".tmp")
        } | ForEach-Object {
            $rel = $_.FullName.Substring($srcSub.Length).TrimStart("\")
            $target = Join-Path $destSub $rel
            New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
            Copy-Item -Path $_.FullName -Destination $target -Force
        }
    }
}

$count = (Get-ChildItem -Path $dest -Recurse -File).Count
Write-Output "SYNCED $count files -> $dest"
