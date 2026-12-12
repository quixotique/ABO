import os
from pathlib import Path
import subprocess
import sys
import venv

def bootstrap(name: str, packages: [str]):
    venv_dir = Path.home() / '.abo' / f'python3-venv-{name}'
    if Path(sys.prefix).resolve() == venv_dir:
        return
    venv_python = venv_dir / 'bin' / 'python'
    if not venv_dir.exists():
        print(f'Create virtual environment: {venv_dir}', file=sys.stderr)
        venv.create(venv_dir, with_pip=True)
        if packages:
            subprocess.check_call([str(venv_python), '-m', 'pip', 'install'] + packages)
    os.execv(str(venv_python), [str(venv_python), *sys.argv])

bootstrap('acs', ['requests', 'pydantic'])
