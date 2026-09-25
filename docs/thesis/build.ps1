param([switch]$Clean, [switch]$Watch)

$src = Join-Path $PSScriptRoot "src"

if ($Clean) {
    latexmk -C -cd -outdir=build (Join-Path $src "thesis.tex")
    Remove-Item -Recurse -Force (Join-Path $src "build") -ErrorAction SilentlyContinue
    Write-Host "Build mappa törölve." -ForegroundColor Green
    return
}

$args = @("-pdf", "-interaction=nonstopmode", "-synctex=1", "-file-line-error", "-cd", "-outdir=build")
if ($Watch) { $args += "-pvc" }
latexmk @args (Join-Path $src "thesis.tex")
