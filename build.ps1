$ErrorActionPreference="Stop"
Set-Location -LiteralPath $PSScriptRoot
python -c "from comtypes.client import GetModule; GetModule('UIAutomationCore.dll')"
if ($LASTEXITCODE) { throw 'Could not prepare UI Automation bindings' }
python -m PyInstaller --noconfirm --onedir --console --name GeminiDelegate --hidden-import comtypes.gen.UIAutomationClient --hidden-import comtypes.gen.stdole --collect-data uiautomation --copy-metadata mcp --exclude-module numpy --exclude-module matplotlib --exclude-module IPython --exclude-module tkinter --exclude-module pytest --exclude-module PIL --exclude-module pandas bridge.py
if ($LASTEXITCODE) { throw 'Build failed' }
