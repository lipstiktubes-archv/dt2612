"""Execute editable comparison.ipynb once in a fresh existing-venv Unix IPC kernel.

Default workload is one small selected-model fit and one bounded mock ILC,
not the historical 48-ILC/ten-model runner. VS Code Windows uses its own kernel.
"""
import json
import os
from pathlib import Path
import sys
import argparse
import nbformat
from nbclient import NotebookClient
from jupyter_client import AsyncKernelManager


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume-from',default=None,help='Explicit validated ILC/model checkpoint; do not refit')
    parser.add_argument('--reuse-comparison',default=None,help='Explicit completed comparison for NEW mock workflow section only')
    parser.add_argument('--output-notebook',default='comparison.workbench.executed.ipynb')
    args=parser.parse_args()
    if args.resume_from is not None or args.reuse_comparison is not None:
        parser.error('Historical runner flags are not workbench controls; edit SAVED_RUN/DO_FIT in the notebook')
    root=Path(__file__).resolve().parent
    runtime=root/'.runtime'/'comparison-notebook'
    kernel_root=runtime/'jupyter'
    kernel=kernel_root/'kernels'/'dpd-comparison-mock'
    kernel.mkdir(parents=True,exist_ok=True)
    (kernel/'kernel.json').write_text(json.dumps({
        'argv':[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],
        'display_name':'DPD editable mock workbench','language':'python'}))
    os.environ.update(JUPYTER_PATH=str(kernel_root),JUPYTER_RUNTIME_DIR=str(runtime/'runtime'),
        IPYTHONDIR=str(runtime/'ipython'),JUPYTER_CONFIG_DIR=str(runtime/'config'),MPLBACKEND='Agg')
    if args.resume_from is not None:os.environ['DPD_COMPARISON_RESUME_FROM']=str(Path(args.resume_from).resolve())
    else:os.environ.pop('DPD_COMPARISON_RESUME_FROM',None)
    if args.reuse_comparison is not None:os.environ['DPD_COMPARISON_REUSE']=str(Path(args.reuse_comparison).resolve())
    else:os.environ.pop('DPD_COMPARISON_REUSE',None)
    target=root/'results'/'notebooks'/args.output_notebook
    if Path(args.output_notebook).name!=args.output_notebook:
        raise ValueError('Output notebook must be a filename, not a path')
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise FileExistsError(f'No overwrite allowed: {target}')
    notebook=nbformat.read(root/'comparison.ipynb',as_version=4)
    nbformat.validate(notebook)
    manager=AsyncKernelManager(kernel_name='dpd-comparison-mock',transport='ipc',ip=str(runtime/'ipc'))
    NotebookClient(notebook,timeout=180,km=manager,resources={'metadata':{'path':str(root)}}).execute(cleanup_kc=True)
    assert manager.transport=='ipc'
    nbformat.write(notebook,target)
    errors=[out for cell in notebook.cells if cell.cell_type=='code' for out in cell.outputs if out.output_type=='error']
    assert not errors
    for cell in notebook.cells:
        for out in cell.get('outputs',[]):
            if out.output_type=='stream':print(out.text.strip())
    print(f'Fresh IPC kernel verified; {sum(c.cell_type == "code" for c in notebook.cells)} code cells: {target}')


if __name__=='__main__':main()
