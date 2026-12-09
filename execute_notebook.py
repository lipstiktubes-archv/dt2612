"""Execute in a fresh project-local kernel, without global kernel registration."""
import json
import os
from pathlib import Path
import sys
import nbformat
from nbclient import NotebookClient


def main():
    root = Path(__file__).resolve().parent
    kernel_root = root / '.runtime' / 'jupyter'
    kernel_dir = kernel_root / 'kernels' / 'dpd-mock'
    kernel_dir.mkdir(parents=True, exist_ok=True)
    (kernel_dir / 'kernel.json').write_text(json.dumps({
        'argv': [sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'],
        'display_name': 'DPD project mock', 'language': 'python',
    }))
    os.environ['JUPYTER_PATH'] = str(kernel_root)
    os.environ['JUPYTER_RUNTIME_DIR'] = str(root / '.runtime' / 'runtime')
    os.environ['IPYTHONDIR'] = str(root / '.runtime' / 'ipython')
    os.environ['JUPYTER_CONFIG_DIR'] = str(root / '.runtime' / 'config')
    os.environ['MPLCONFIGDIR'] = str(root / '.runtime' / 'matplotlib')
    notebook = nbformat.read(root / 'experiment.ipynb', as_version=4)
    nbformat.validate(notebook)
    NotebookClient(notebook, timeout=60, kernel_name='dpd-mock',
                   resources={'metadata': {'path': str(root)}}).execute()
    target = root / 'artifacts' / 'experiment.executed.ipynb'
    nbformat.write(notebook, target)
    errors = [o for c in notebook.cells if c.cell_type == 'code' for o in c.outputs if o.output_type == 'error']
    assert not errors
    plot_cell = next(c for c in notebook.cells if c.id == 'independent-metrics-and-plots')
    image_count = sum('image/png' in o.get('data', {}) for o in plot_cell.outputs)
    assert image_count == 3, f'Expected three inline plot images, got {image_count}'
    print(f'Verified {image_count} inline PNG plot outputs')
    print(f'Executed {sum(c.cell_type == "code" for c in notebook.cells)} code cells; no errors: {target}')
    for cell in notebook.cells:
        for output in cell.get('outputs', []):
            if output.output_type == 'stream':
                print(output.text.strip())
            elif output.output_type == 'execute_result':
                print(output.data.get('text/plain', ''))


if __name__ == '__main__':
    main()
