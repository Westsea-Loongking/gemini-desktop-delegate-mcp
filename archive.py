from pathlib import Path
import zipfile
base=Path('dist/GeminiDelegate')
name='GeminiDelegate-MCP-3.2-Windows-x64.zip'
with zipfile.ZipFile(name,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
    for f in base.rglob('*'):
        if f.is_file() and not (f.parent==base and f.suffix in ('.json','.toml')):
            archive.write(f,f.relative_to('dist'))
with zipfile.ZipFile(name) as archive:
    assert archive.testzip() is None
    print(len(archive.namelist()),'verified files')
