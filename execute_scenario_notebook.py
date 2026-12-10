"""Execute one chosen notebook in an existing environment; never overwrite output.

Windows users normally use VS Code Run All. Headless uses a private kernel
spec, with local Unix IPC on POSIX and ordinary local Jupyter transport on Windows.
No physical instrument session is created here.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import uuid

import nbformat
from nbclient import NotebookClient
from jupyter_client import AsyncKernelManager


def execute(notebook_path, *, cwd=None, output=None):
    root = Path(__file__).resolve().parent
    path = (root / notebook_path).resolve()
    if not path.is_relative_to(root) or path.suffix != '.ipynb':
        raise ValueError('Choose a project notebook')
    runtime = root / '.runtime' / 'scenario-notebooks'
    kernel_root = runtime / 'jupyter'
    kernel = kernel_root / 'kernels' / 'dpd-scenario-mock'
    kernel.mkdir(parents=True, exist_ok=True)
    (kernel / 'kernel.json').write_text(json.dumps(dict(argv=[sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'], display_name='DPD scenario mock', language='python')))
    os.environ.update(JUPYTER_PATH=str(kernel_root), JUPYTER_RUNTIME_DIR=str(runtime / 'runtime'),
                      IPYTHONDIR=str(runtime / 'ipython'), JUPYTER_CONFIG_DIR=str(runtime / 'config'), MPLBACKEND='Agg')
    target = Path(output) if output else root / 'results' / 'notebooks' / 'scenarios' / (path.stem + '-' + uuid.uuid4().hex + '.ipynb')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    notebook = nbformat.read(path, 4)
    nbformat.validate(notebook)
    for cell in notebook.cells:
        if cell.cell_type == 'code':
            compile(cell.source, str(path), 'exec')
    kwargs = dict(kernel_name='dpd-scenario-mock')
    if os.name != 'nt':
        kwargs.update(transport='ipc', ip=str(runtime / ('ipc-' + uuid.uuid4().hex)))
    manager = AsyncKernelManager(**kwargs)
    try:
        NotebookClient(notebook, timeout=300, km=manager, resources={'metadata': {'path': str(cwd or root)}}).execute(cleanup_kc=True)
    finally:
        with target.open('x', encoding='utf-8') as stream:
            nbformat.write(notebook, stream)
    for cell in notebook.cells:
        for out in cell.get('outputs', []):
            if out.output_type == 'stream':
                print(out.text.strip())
    print('Executed notebook:', target)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('notebook')
    parser.add_argument('--cwd', choices=['root', 'notebooks'], default='root')
    parser.add_argument('--output')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    execute(args.notebook, cwd=root if args.cwd == 'root' else root / 'notebooks', output=args.output)
