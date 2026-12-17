"""Execute the PA surrogate notebook in an existing environment; no overwrite.

Windows users normally use VS Code Run All. Headless uses a private kernel
spec, with local Unix IPC on POSIX and ordinary local Jupyter transport on Windows.
No physical instrument session is created here.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

import nbformat
from nbclient import NotebookClient
from jupyter_client import AsyncKernelManager


def execute(notebook_path, *, cwd=None, output=None):
    root = Path(__file__).resolve().parent
    path = (root / notebook_path).resolve()
    if path != root / 'notebooks' / 'pa_surrogate.ipynb':
        raise ValueError('Choose notebooks/pa_surrogate.ipynb')
    runtime = root / '.runtime' / 'pa-surrogate'
    kernel_root = runtime / 'jupyter'
    kernel = kernel_root / 'kernels' / 'pa-surrogate'
    kernel.mkdir(parents=True, exist_ok=True)
    (kernel / 'kernel.json').write_text(json.dumps(dict(argv=[sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'], display_name='PA surrogate', language='python')))
    os.environ.update(JUPYTER_PATH=str(kernel_root), JUPYTER_RUNTIME_DIR=str(runtime / 'runtime'),
                      IPYTHONDIR=str(runtime / 'ipython'), JUPYTER_CONFIG_DIR=str(runtime / 'config'), MPLBACKEND='Agg')
    target = Path(output) if output else root / 'results' / 'notebooks' / (path.stem + '-' + uuid.uuid4().hex + '.ipynb')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    notebook = nbformat.read(path, 4)
    nbformat.validate(notebook)
    for cell in notebook.cells:
        if cell.cell_type == 'code':
            compile(cell.source, str(path), 'exec')
    notebook.cells.append(nbformat.v4.new_code_cell(
        "modules = ('pa_surrogate', 'pa_surrogate_data', 'pa_surrogate_fixture', "
        "'pa_common', 'pa_waveform_io', 'pa_interpolation', 'data_contract')\n"
        "module_origins = {name: str(Path(sys.modules[name].__file__).resolve()) for name in modules}\n"
        "assert all(Path(p).parent == ROOT for p in module_origins.values())\n"
        "assert not any(name in sys.modules for name in "
        "('dpd_common', 'waveform_io', 'alignment', 'signal_catalog', 'comparison', 'instruments'))\n"
        "print({'verified_project_module_origins': module_origins})",
        id='pa-module-provenance'))
    try:
        # Unix sockets have a short pathname limit. Keep IPC under TMPDIR,
        # independent of the checkout/export depth; never use system /tmp.
        with tempfile.TemporaryDirectory(prefix='pa-ipc-') as ipc:
            kwargs = dict(kernel_name='pa-surrogate')
            if os.name != 'nt':
                kwargs.update(transport='ipc', ip=str(Path(ipc) / 'kernel'))
            manager = AsyncKernelManager(**kwargs)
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
