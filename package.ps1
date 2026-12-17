$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$pkg='dist\GeminiDelegate'
New-Item -ItemType Directory -Path "$pkg\source" -Force | Out-Null
Copy-Item -LiteralPath README.md,RULES.md,LICENSE -Destination $pkg
Copy-Item -LiteralPath README.md,RULES.md,LICENSE -Destination "$pkg\source"
Copy-Item -LiteralPath hub.py,routing.py,accounts.py,management.py,quota.py,bridge.py,desktop.py,dispatch.py,local_tools.py,quiet.py,modes.py,runtime.py,setup_config.py,startup.py,test_bridge.py,smoke.py,requirements.txt,build.ps1,package.ps1,archive.py -Destination "$pkg\source"
$commands=@{'安装与账号设置'='install';'查看额度'='quota';'双实例实测'='verify-pair';'检查状态'='status';'启用共享服务'='service-enable';'共享服务状态'='service-status';'停止共享服务'='service-stop'}
foreach($name in $commands.Keys) {
    $cmd=$commands[$name]
    @("@echo off","chcp 65001 >nul",'cd /d "%~dp0"',('"%~dp0GeminiDelegate.exe" '+$cmd),'pause') | Set-Content -Encoding ascii -LiteralPath "$pkg\$name.cmd"
}
$lib=python -c "import sysconfig;print(sysconfig.get_path('purelib'))"
$licenseRoots=@($lib)+($env:PYTHONPATH -split ';')
$packages=@(Get-Content requirements.txt | ForEach-Object {($_ -split '==')[0].ToLower().Replace('-','_')})
foreach($root in $licenseRoots) {
    if (!$root -or !(Test-Path -LiteralPath $root)) {continue}
    Get-ChildItem -LiteralPath $root -Directory -Filter "*.dist-info" | Where-Object { $packages -contains ($_.Name.Split('-')[0].ToLower()) } | ForEach-Object {
        $meta=$_
        Get-ChildItem -LiteralPath $meta.FullName -Recurse -File | Where-Object Name -Match '^(LICENSE|COPYING|NOTICE)' | ForEach-Object {
            $dest=Join-Path "$pkg\licenses" $meta.BaseName
            New-Item -ItemType Directory -Path $dest -Force | Out-Null
            Copy-Item -LiteralPath $_.FullName -Destination $dest
        }
    }
}
$license=python -c "import sys;print(sys.base_prefix)"
Copy-Item -LiteralPath "$license\LICENSE.txt" -Destination "$pkg\licenses\python-LICENSE.txt"
python -X utf8 archive.py
if ($LASTEXITCODE) {throw "ZIP failure"}
