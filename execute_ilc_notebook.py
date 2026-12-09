"""Execute only ilc.ipynb in a fresh project-local kernel; no Model A/grid."""
import json
import os
from pathlib import Path
import sys
import nbformat
from nbclient import NotebookClient
from jupyter_client import AsyncKernelManager


def main():
    root = Path(__file__).resolve().parent
    runtime = root / 'artifacts' / 'ilc' / 'notebook-runtime'
    kernel_root = runtime / 'jupyter'
    kernel = kernel_root / 'kernels' / 'dpd-ilc-mock'
    kernel.mkdir(parents=True, exist_ok=True)
    (kernel / 'kernel.json').write_text(json.dumps({
        'argv': [sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'],
        'display_name': 'DPD ILC mock', 'language': 'python'}))
    os.environ.update(JUPYTER_PATH=str(kernel_root), JUPYTER_RUNTIME_DIR=str(runtime / 'runtime'),
                      IPYTHONDIR=str(runtime / 'ipython'), JUPYTER_CONFIG_DIR=str(runtime / 'config'))
    notebook = nbformat.read(root / 'ilc.ipynb', as_version=4)
    nbformat.validate(notebook)
    # Unix IPC only: no TCP sockets or external network for notebook execution.
    manager = AsyncKernelManager(kernel_name='dpd-ilc-mock', transport='ipc',
                                 ip=str(runtime / 'ipc'))
    NotebookClient(notebook, timeout=60, km=manager,
                   resources={'metadata': {'path': str(root)}}).execute(cleanup_kc=True)
    assert manager.transport == 'ipc'
    target = root / 'artifacts' / 'ilc' / 'ilc.executed.ipynb'
    nbformat.write(notebook, target)
    errors = [out for cell in notebook.cells if cell.cell_type == 'code'
              for out in cell.outputs if out.output_type == 'error']
    assert not errors
    for cell in notebook.cells:
        for out in cell.get('outputs', []):
            if out.output_type == 'stream':
                print(out.text.strip())
    print(f'Fresh IPC kernel verified; {sum(c.cell_type == "code" for c in notebook.cells)} code cells: {target}')


if __name__ == '__main__':
    main()
