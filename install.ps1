param([switch]$SkipSetup, [switch]$IfNeeded)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$venvPath = Join-Path $root ".venv"
$venvPython = Join-Path $venvPath "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    $requiredPython = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
    $launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $supportsPython = $false
    if ($launcher) {
        & $launcher.Source -3 -c $requiredPython 2>$null
        $supportsPython = $LASTEXITCODE -eq 0
    }
    if ($supportsPython) {
        & $launcher.Source -3 -m venv $venvPath
    } else {
        $python = Get-Command python -CommandType Application -ErrorAction SilentlyContinue |
            Where-Object Source -NotLike '*\Microsoft\WindowsApps\python.exe' | Select-Object -First 1
        if (-not $python) { throw "Instala Python 3.10 o superior desde python.org para abrir el panel auxiliar." }
        & $python.Source -c $requiredPython
        if ($LASTEXITCODE -ne 0) { throw "Instala Python 3.10 o superior desde python.org." }
        & $python.Source -m venv $venvPath
    }
    if ($LASTEXITCODE -ne 0) { throw "Python no pudo crear el entorno local." }
}

Push-Location -LiteralPath $root
try {
    $install = $true
    if ($IfNeeded) {
        $release = Select-String -LiteralPath (Join-Path $root 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' |
            Select-Object -First 1
        if (-not $release) { throw "No se encontró la versión de Demiurge." }
        $expectedVersion = $release.Matches[0].Groups[1].Value
        & $venvPython -c "import sys; from importlib.metadata import distributions; from importlib.util import find_spec; installed = next(distributions(name='demiurge-mcp'), None); sys.exit(getattr(installed, 'version', None) != sys.argv[1] or any(find_spec(name) is None for name in ('mcp', 'keyring')))" $expectedVersion 2>$null
        $install = $LASTEXITCODE -ne 0
        if (-not $install) {
            $sourceCheck = @'
import hashlib
import sys
from importlib.util import find_spec
from pathlib import Path

source = Path(sys.argv[1]) / "src" / "demiurge"
spec = find_spec("demiurge")
if spec is None or spec.origin is None or not source.is_dir():
    raise SystemExit(1)
installed = Path(spec.origin).parent

def digest(folder):
    value = hashlib.sha256()
    for item in sorted(
        path for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    ):
        value.update(item.relative_to(folder).as_posix().encode("utf-8"))
        value.update(b"\0")
        value.update(item.read_bytes())
    return value.digest()

raise SystemExit(0 if digest(source) == digest(installed) else 1)
'@
            & $venvPython -c $sourceCheck $root 2>$null
            $install = $LASTEXITCODE -ne 0
        }
    }
    if ($install) {
        Write-Host "Preparando Demiurge en este equipo..."
        & $venvPython -m pip install --disable-pip-version-check '.[mcp,secure]'
        if ($LASTEXITCODE -ne 0) { throw "La instalación de Demiurge falló." }
    }

    if (-not $SkipSetup) {
        & $venvPython -m demiurge start
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}
