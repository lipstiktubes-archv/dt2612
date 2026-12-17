# PA 전용 최신 tree 검증

## 범위와 구성

- 대상: `lipstiktubes-archv/dt2612`, `feat/pa-surrogate`.
- 이전 게시: `66eaa2be190d6e048e6bc0fa6393e579d17c31af`; 그 위에 일반 commit을 추가하며 과거 이력을 바꾸지 않습니다.
- 최신 추적 파일은 **27개**이며 `PA_ONLY_FILES.json`에 빠짐없이 목적별 열거했습니다: PA 코드 3, 최소 순수 runtime 4, Notebook/runner 2, 설정 3, 사용자 문서/예제 3, 표적 테스트 2, 역사적 PA 근거 5, 이번 clean-tree 근거 4, 목록 manifest 1.
- 기존 추적 파일 **2,930개**를 `git rm --cached`로 index에서만 제외했습니다. DPD/ILC/장비/RF/전원/다른 Notebook/대량 결과/원신호/전역 배포 metadata는 최신 tree에 없습니다. 원본 파일은 디스크에서 삭제하지 않았습니다.
- 제외 파일과 기존 unrelated untracked 파일 **9,813개**에 대해 inode/size/mtime 보존 snapshot을 남겼으며 index-only 작업 직후 일치했습니다. 최종 commit 전에도 같은 snapshot으로 대조합니다. 이 숫자는 파일 보존 검사 수이며 byte 용량 집계가 아닙니다.

## 최소 의존성 경계

- `pa_common.py`: IQ/정수/양수 검사, 명시 raw BIN primitive, SHA256.
- `pa_waveform_io.py`: 제한 검사·독점 저장·BIN 및 단일 SMU-WV,0 reader/writer만 추출. MAT 지원/CLI/장비 의존성은 제외했습니다. WV subset과 범위/길이/unknown tag 거부를 유지합니다.
- `pa_interpolation.py`: 기존 65-tap Kaiser sinc의 응답 품질 계약만 추출했습니다. 정렬 gain fit/DPD estimator를 가져오지 않습니다.
- `data_contract.py`: immutable IQ record와 연결된 waveform/capture/trajectory 누수 방지 그룹 분할만 유지합니다. PA 데이터 split의 trajectory 필드를 없애지 않았습니다.
- 이전 commit의 정의와 AST로 대조했습니다: common 6, waveform I/O 18, interpolation 3, data contract 2개의 실행 정의가 동일합니다. 문서 문자열 차이와 사용되지 않는 `max_mat_variables` 필드 제거만 대조에서 명시적으로 제외했습니다. 모델 수학/형식/안전 조건은 변경하지 않았습니다.
- `pyproject.toml` runtime은 `numpy==2.5.5`만 선언합니다. Notebook/검사 직접 의존성은 별도이며 `requirements-pa.txt`와 일치합니다. 이는 transitive lock이 아닙니다. 기존 `.venv` Python 3.12.16을 재사용했으며 새 설치를 하지 않았습니다.

## 실제 clean-tree 검사

원본 작업 폴더의 untracked 모듈이 import 오류를 숨기지 않도록 **Git index의 tree만 `git archive`로 scratch에 export**했습니다. 원본 프로젝트를 PYTHONPATH에 추가하지 않았고 PYTHONPATH를 unset했습니다. 원본 `.venv` interpreter만 재사용했습니다.

Export: `/home/openclaw/.hermes/cache/scratch/pa-only-export.nCVuqh`

표적 명령:

```text
/home/orca/projects/dpd-comparison/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pa_surrogate.py tests/test_pa_boundary.py
30 passed in 2.04s
```

기존 PA 검사 11개와 새 경계 검사 19개입니다. 새 검사는 모든 float32/64 × endian × IQ/QI/planar 조합, 명시 byte count, 독점 출력/원본 보호/limit, WV 손상·unknown·trailing·hash·무 clipping 및 fractional 응답 계약을 포함합니다. 모든 프로젝트 모듈의 `__file__`이 clean export 안에 있으며 DPD/장비 모듈이 로드되지 않음을 검사합니다. 전체 DPD suite/성능 grid/장비 접근은 실행하지 않았습니다.

## 합성 Notebook 실제 실행 1회

Notebook 커널은 `notebooks`를 cwd로 시작했습니다. 첫 launch는 긴 export 경로로 Unix IPC socket 한도를 초과하여 **어떤 코드 셀도 실행되기 전** 실패했습니다. runner의 IPC 임시 디렉터리를 TMPDIR 아래 짧은 독립 경로로 바꾼 뒤, 합성 workbench 전체를 **1회** 성공 실행했습니다. 실패 launch와 성공 근거를 혼동하지 않습니다.

```text
/home/orca/projects/dpd-comparison/.venv/bin/python execute_scenario_notebook.py notebooks/pa_surrogate.ipynb --cwd notebooks --output <scratch>/pa-only.synthetic.success.executed.ipynb
exit 0
```

- 전체 code cell 성공: `pa-only.synthetic.executed.ipynb`에 실행 횟수와 출력 보존.
- 등록 → 고정 정렬/holdout → MP fit/evaluate → native save/reload → 추가 데이터 → 후보 회귀 검사 → 승격 → 열화 후보 거부/이전 current 유지까지 실행했습니다.
- `native_reload_exact=True`, `holdout_unchanged=True`, `evaluation_kind=independent_group_holdout`, `equipment_calls=0`, `measured_training=NOT RUN`.
- baseline: `e079adca672f581000740ab02fc86aeca616ad60971cb64484194aade6e6e89c`.
- candidate/current: `65812a9ab557fdc27aa2976802525ecf3039c710a6c7f7902a927e149979c20d`.
- `pa-only.summary.json`은 해당 실제 run의 summary 사본입니다. bulk 입력·aligned IQ·weights·registry는 source tree에 넣지 않았습니다.
- 마지막 provenance cell에서 7개 프로젝트 모듈의 `__file__`이 모두 clean export 바로 아래임을 assert하고 출력했습니다. 이전 `dpd_common/waveform_io/alignment/signal_catalog/comparison/instruments` 모듈은 로드하지 않았습니다.

## 역사적 근거와 게시 확인

`PA_SURROGATE_VERIFICATION.ko.md`, `PA_SURROGATE_PUBLICATION.json`, `PA_SURROGATE_SHA256SUMS`, 기존 `results/notebooks/pa_surrogate.synthetic.executed.ipynb` 및 기존 summary는 **66eaa2b 게시 당시의 byte-preserved 역사적 근거**입니다. 그 안의 옛 경로·파일 목록·11 passed·해시는 당시 commit을 설명하며 현재 tree의 검사/manifest로 사용하지 않습니다. 이전 source는 해당 commit의 GitHub 이력에서 열 수 있습니다.

이 보고서는 로컬 clean-tree 실행 근거입니다. 게시 완료는 별도로 일반 push 후 실제 원격 SHA/recursive tree 전체 blob ID/핵심 contents를 local committed tree와 비교하고 main·기존 태그·Release 기준값 보존을 읽어 확인해야 합니다. 그 결과는 최종 작업 보고에 기록합니다.

## 한계

회사 실측 파일을 제공받거나 실측 모델을 학습하지 않았습니다. 합성 NMSE는 같은 수학 형태의 generator 재현에 대한 결과이지 실제 PA 일반화 정확도가 아닙니다. Windows 명령·커널 선택·회사 CA/TLS 검증 유지 절차는 가이드에 있지만 Windows native end-to-end 실행은 Linux 호스트에서 검증하지 않았습니다. OpenDPD 연동, NN, DPD inverse/teacher 학습, 장비 제어/전력 교정은 범위 밖입니다.
