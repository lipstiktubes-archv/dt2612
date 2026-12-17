# PA surrogate 코드 납품 / 기능 검증 보고서

## 범위와 최종 목적

대상 host `ubuntu-4gb-hell1-6`, root `/home/orca/projects/dpd-comparison`, branch `main`, origin `https://github.com/lipstiktubes-archv/dt2612.git`를 실제 확인했다. 다른 프로젝트/clone/worker를 만들지 않았다. 기존 dirty/untracked 결과, 원본 catalog, 과거 고정 ZIP와 저장 실험을 유지했다.

사용자 정정 후 완료 기준은 **사용자 로컬 PA 입출력 파일을 명시 설정으로 등록·진단·정렬하고 누수 방지 고정 분할로 forward baseline을 학습·평가·저장/재로딩하며, 추가 데이터 후보학습·회귀검사·승격/이전모델 유지를 수행하는 실제 코드와 독립 Notebook·Windows 사용자 가이드를 제공하고 합성 fixture로 기능 검증; 실측 데이터/모델 납품은 불필요**다. 회사 원파일 업로드/제공을 요구하거나 실측 모델이 없다는 것을 완료 blocker로 삼지 않는다.

초기 좁은 자료 조사에서는 승인 `signals/CATALOG.json`의 xorg/known WV가 역할 미지정 입력 후보이고 기존 synthetic_tx는 합성이었다. 기존 Notebook의 기본 dataset `results/b0582edc0ead464c83b2d957fe0f3f46/SOURCE_PROVENANCE.json`과 `notebook_common.read_dataset`도 synthetic mock DPD target/accepted-teacher 자료임을 확인했다. 이들을 실제 PA iter0~30 쌍으로 오인하거나 재등록하지 않았다. 전체 home/다른 프로젝트를 검색하지 않았다.

## 실제 제공 파일과 API

- `pa_surrogate_data.py`: `read_source`(54), `diagnose_bin`(99), `register_pair`(180), `load_pair`(222), `align_pair`(247), `freeze_split`(314), `validate_split`(361), `extend_training`(377).
- `pa_surrogate.py`: `memory_features`(19), `ForwardModel.predict`(클래스 45), `fit_forward`(84), `evaluate`(157), `save_model`(196), `load_model`(207), `promotion_decision`(228), `load_current`(297), `promote`(308).
- `pa_surrogate_fixture.py`: 명확히 SYNTHETIC인 독립 seed u/y source generator. 측정 응답/장비 기록 생성기가 아니다.
- `notebooks/pa_surrogate.ipynb`: 공개 API를 단계별 직접 조립하는 독립 편집형 Notebook. bigrun/GUI/plugin이 아니다.
- `docs/examples/pa_surrogate_pair.template.json`: 사용자 로컬 절대경로·format·identity/조건·동결정렬 입력 template. `null/EDIT/unknown`은 실제 값이 아니며 편집 전 학습을 차단한다.
- `docs/PA_SURROGATE_GUIDE.ko.md`: Windows VS Code 커널, 원파일 넣는 곳, JSON 필드, 각 셀/API, split/단일 trajectory, 저장·추가 data·기존 상태 재사용, 오류 처리 설명서.
- `docs/USER_GUIDE.ko.md`: 관련 entry만 추가.
- `tests/test_pa_surrogate.py`: 이 경계만 검사하는 표적 회귀.

기존 `waveform_io`의 BIN/WV reader, `dpd_common.BinFormat`/IQ 검증, `data_contract.IQRecord/grouped_split`, `alignment.interpolation_response`, `signal_catalog.digest`를 재사용했다. 기존 `alignment`의 target/mock 전용 gain-removal 경로를 측정 forward u→y에 억지로 적용하거나 실험/장비 모듈을 리팩터하지 않았다. BIN header는 private temporary payload로 기존 reader에 전달하며 원본 전체 hash와 해석 설정은 보존한다. WV는 기존 문서에 근거한 좁은 SMU-WV,0 signed16 little-endian IQ subset만 지원한다. LEVEL OFFS는 RF calibration으로 적용하지 않는다.

등록 결과는 STORE의 `signals/originals/<sha256>/`와 `signals/processed/pa-surrogate/<pair-version>/`에 있다. 기존 CATALOG 역할을 덮어쓰지 않는 별도 pair manifest다. 원본 hash/reader schema/metadata/alignment를 version identity에 포함하고, load 시 원본 재해석 결과와 processed IQ까지 일치 검증한다.

평가는 출력 power로만 NMSE를 정규화한다. 출력 RMS/peak 정규화·holdout gainfit/정렬 재추정은 없다. 고정 단일 common scale을 u/y 모두에 적용하고, train-only feature scale만 사용한다. fractional 정렬은 실제 FIR context/index 대응을 남긴다. causal memory prefix는 NaN invalid이며 평가에서는 제외한다.

같은 waveform/trajectory/capture/source hash는 연결 group이다. 현재 보수적 split은 3개 이상 독립 group에서 기존 three-way splitter를 재사용하고 validation+test를 한 고정 regression holdout으로 예약한다. 이는 모든 평가의 보편적 최소 3그룹이 아니다. 부족하면 정합 가능한 공통 timeorigin/길이/delay의 내부 시간 block + memory/정렬 context embargo로 전환한다. 단일 pair 로딩/훈련/내부 평가는 작동하며 독립 waveform 일반화 라벨을 만들지 않는다. 추가 data가 기존 holdout과 관련되면 거부하며, 신규 조건의 무근거 혼합은 지원하지 않고 조건별 별도 model/registry를 요구한다.

승격은 explicit raw-output normalization/absolute NMSE/per-pair regression/evaluation availability/condition confirmation/synthetic policy를 검사한다. native finite JSON coefficients/scales와 append-only pointer chain/decision/model hash를 다시 읽는다. 기존 current/model은 덮어쓰지 않는다. Windows에서 열린 lock 파일 삭제가 실패하지 않도록 close 후 unlink하며 이 순서는 표적 테스트로 검사했다.

## 실제 실행 증거

### 테스트 우선 경계

최초 `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pa_surrogate.py`는 새 모듈 구현 전 `ModuleNotFoundError: pa_surrogate_data`로 실패했다. 최초 구현 후 같은 파일의 기본 5개 검사는 `5 passed in 1.36s`였고 후보 format 진단 시 cast warning 하나가 있었다. 진단의 기대되는 invalid cast를 명시적 `np.errstate`로 처리했다.

### fresh Notebook — 합성 1회만 실행

실제 명령:

```text
.venv/bin/python execute_scenario_notebook.py notebooks/pa_surrogate.ipynb --cwd notebooks --output results/notebooks/pa_surrogate.synthetic.executed.ipynb
```

exit 0으로 끝까지 실행됐다. 6개 독립 synthetic group, 각 512 samples/1 MHz, 알려진 nonlinear memory PA, MP orders=(1,3), memory=2, ridge=1e-10을 사용했다. 신규 seed99 pair 1개를 추가 등록했다. 실제 산출물:

- 실행 Notebook: `results/notebooks/pa_surrogate.synthetic.executed.ipynb`
- run: `results/pa-surrogate-c0df0969eb314ab380c6a944d2f09be5/`
- 해당 run의 `registered-versions.json`, `bin-diagnostic.json`, `aligned/`, `fixed-split.json`, `extended-split.json`, `baseline-evaluation.json`, `candidate-evaluation.json`, `bootstrap-decision.json`, `candidate-decision.json`, `rejected-decision.json`, `summary.json`.
- 저장 baseline version: `e079adca672f581000740ab02fc86aeca616ad60971cb64484194aade6e6e89c`
- 실제 candidate/current version: `65812a9ab557fdc27aa2976802525ecf3039c710a6c7f7902a927e149979c20d`
- `summary.json`: `native_reload_exact=true`, `holdout_unchanged=true`, `evaluation_kind=independent_group_holdout`, `synthetic=true`, `measured_training=NOT RUN`, `equipment_calls=0`.
- 초기 current와 candidate current는 `registry/current-history/00000000.json` / `00000001.json` 및 각각의 보존 model/decision으로 실제 저장됐다. 2배 gain 오류 synthetic 후보의 promotion은 절대/회귀 기준으로 거부되고 current가 유지됐다.

합성 basis와 생성 PA가 일치하므로 이 demo의 아주 낮은 NMSE는 수치 재현성 확인일 뿐 PA 정확도/성능 순위의 증거로 사용하지 않는다. 후속 사용자 목적 정정에 따라 원 Notebook의 소개 Markdown만 로컬 코드 납품 용도로 수정했고, code cell은 실행본과 동일함을 최종 표적 테스트에서 확인했다. fresh Notebook을 추가 실행/재학습하지 않았다. 최종 코드의 lock close/설정 진단 보완은 아래 표적 테스트로 검증했다.

### 최종 표적 회귀

실제 명령:

```text
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pa_surrogate.py
```

보완 전 결과는 **11 passed in 2.94s**였다. 마지막 무결성 점검에서 동일 version의 holdout IQ를 바꾸고 split fingerprint/hash까지 새로 계산하면 model의 원래 holdout fingerprint와 연결을 검사하지 않는 경계를 발견했고, 표적 `test_holdout_mutation_cannot_change_training_or_evaluation`에서 `DID NOT RAISE` 실패를 실제 재현했다. `evaluate`가 model audit에 동결된 원 holdout fingerprint와 새 split fingerprint를 비교하도록 2행 보완했다. source-only checkout에서도 표적 테스트가 선택적 실행 Notebook 증거 파일에 의존하지 않게 했다.

그 보완까지 포함한 실제 **최종 결과는 11 passed in 1.54s**, exit 0, warning 없음이며 `git diff --check`도 다시 통과했다. 추가 Notebook 실행은 하지 않았다.

확인 경계:

- 실제 fit/predict, raw-y power NMSE/MSE/peak/complex gain diagnostics, native save/load 예측 동일.
- 추가 pair version 등록, 기존 holdout index/hash 불변, 후보 학습/평가/실제 승격과 이전 model 보존.
- 열화 후보 promotion 거부/current 유지.
- 모호 BIN format은 후보만 반환, unknown rate/read schema 실패.
- target 역할과 잘못된 corresponding drive 거부.
- 같은 trajectory는 하나의 group, 내부 block embargo, holdout 관련 추가 waveform 거부.
- 원본/manifest/processed IQ/fixed split/holdout fingerprint 변조 검출.
- 조건 불일치 혼합학습 거부, 조건 미확정·synthetic 금지·독립평가 미가용 policy 거부.
- 단일 pair fit/내부 평가 가능, 사용자 명시 internal-only policy 선택 가능.
- explicit header + big-endian float32 planar_QI 해석, WV subset와 CLOCK mismatch/unsupported TYPE, nonfinite source 거부.
- fractional frozen alignment가 알려진 복소 PA gain을 제거하지 않고 보존.
- stale current binding 거부, decision hash 변조 검출, Windows lock-close-before-unlink 경계.
- JSON local declaration 실제 public 등록/재로딩, Notebook nbformat validation/전체 code compile, 기존 실행본의 code-cell 동일/오류 없음.

`git diff --check`도 통과했다. 전체 suite/DPD10종 재학습/ILC 재실행/성능 grid는 실행하지 않았다.

## 제한과 제외

실제 회사 측정 파일/실측 PA 모델/실측 성능 납품은 요구하지 않으며 실행하지 않았다. 사용자가 자기 PC에서 자기 파일을 넣어 실행하는 코드가 납품물이다. 실제 PA 정확도, 물리 기준면 calibration, 조건 밖 진폭/주파수/온도 일반화는 합성 검증으로 보장하지 않는다. pair metadata의 물리적 타당성과 실제 인가 대응은 사용자 측정 절차가 결정한다. 코드의 `physical_measurement_verified` report flag는 입력의 measured provenance 선언 여부에 따른 분류이며 외부 독립 실측 인증을 뜻하지 않는다.

새 조건의 합동 neural model/OpenDPD adapter/NN 연구는 구현하지 않았다. OpenDPD 환경조회 명령은 승인 만료로 실행되지 않았으며 같은 결과를 다른 명령으로 우회 조회하지 않았다. 그 조회는 이후 별도 읽기전용 작업으로 분리됐고 본 작업에서는 설치 상태를 **unknown**으로 유지한다. 회사 Windows PC 설치 상태를 이 서버의 상태로 추정하지 않는다.

Windows native 실행 자체는 이 Linux host에서 수행하지 않았다. Windows 사용 경로/JSON 절차를 문서화하고 열린 lock 삭제 순서를 회귀로 검사했지만 Windows 전체 end-to-end 실험을 했다고 주장하지 않는다. unsigned hash는 로컬 무결성 검사이지 전체 파일/hash를 함께 바꾸는 공격자에 대한 서명이 아니다. crash 중 남은 lock/불완전 artifact의 자동 복구는 없으며 기존 current를 변경하지 않고 실패를 노출한다.

설치/환경교체/torch 변경, commit/push/Release, RF/SG/SA/전원/장비 네트워크 작업은 하지 않았다. SG 안전한계/사람 승인/실장비 calibration은 별도이며 surrogate score로 대체하지 않는다. 남은 측정자료 요청이나 다른 worker 완료를 본 코드 납품의 선행조건으로 두지 않는다.
