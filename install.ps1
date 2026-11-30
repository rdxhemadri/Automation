# Steward installer for Windows 10/11.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1
#
# Creates a virtual environment, installs Steward, and runs the guided setup.
# No administrator rights are needed and nothing is installed machine-wide.

$ErrorActionPreference = "Stop"

$RepoUrl     = if ($env:STEWARD_REPO) { $env:STEWARD_REPO } else { "https://github.com/rdxhemadri/Automation.git" }
$InstallDir  = if ($env:STEWARD_HOME) { $env:STEWARD_HOME } else { Join-Path $HOME ".steward\app" }
$PythonBin   = if ($env:PYTHON) { $env:PYTHON } else { "python" }

function Say($message) { Write-Host $message }

try {
    & $PythonBin --version | Out-Null
} catch {
    Say "Python 3.10+ is required. Install it from https://python.org (tick 'Add to PATH'), then re-run."
    exit 1
}

if (-not (Test-Path (Join-Path $InstallDir ".git"))) {
    Say "-> fetching Steward into $InstallDir"
    New-Item -ItemType Directory -Force -Path (Split-Path $InstallDir) | Out-Null
    git clone --depth 1 $RepoUrl $InstallDir
} else {
    Say "-> updating $InstallDir"
    git -C $InstallDir pull --ff-only
}

Set-Location $InstallDir
Say "-> creating virtual environment"
& $PythonBin -m venv .venv
& ".venv\Scripts\python.exe" -m pip install -U pip | Out-Null

Say "-> installing Steward (voice extras included; set STEWARD_NO_VOICE=1 to skip)"
if ($env:STEWARD_NO_VOICE -eq "1") {
    & ".venv\Scripts\python.exe" -m pip install -e .
} else {
    & ".venv\Scripts\python.exe" -m pip install -e ".[voice]"
}

Say ""
Say "Steward installed. Starting guided setup..."
Say "(needs Hermes Agent: https://hermes-agent.nousresearch.com/docs/getting-started/installation)"
Say ""
& ".venv\Scripts\steward.exe" init
