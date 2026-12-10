# 시나리오별 Notebook 구현·로컬 실행 결과

## 사용자 시작 순서

1. `docs/USER_GUIDE.ko.md`의 Windows 환경/커널 선택 확인. 정상 `.venv` 재설치 불필요.
2. `notebooks/scenario_i_gmp_dvr.ipynb` 또는 `notebooks/scenario_ii_gmp_nn.ipynb`에서 공통 DATASET/PLAN_PATH/TEST_INDEX를 선택하고 Run All.
3. 다른 시나리오를 같은 조건으로 Run All.
4. root `comparison.ipynb`에서 최신 또는 명시적 RESULT_PATHS를 선택하고 표/그래프/수렴/비용 비교.
5. 파라미터 수정은 새 Run All → 새 UUID 결과. 저장 셀 단독 반복은 overwrite 차단.

## 구현 파일

- `notebooks/scenario_i_gmp_dvr.ipynb`
- `notebooks/scenario_ii_gmp_nn.ipynb`
- `notebooks/scenario_iii_dvr_nn.ipynb`
- `notebooks/scenario_iv_gmp_dvr_nn.ipynb`
- `notebooks/scenario_v_carrier_gmp_nn.ipynb`
- `notebooks/scenario_vi_gmp_dvr_carrier.ipynb`
- `notebooks/scenario_vii_gmp_dvr_carrier_nn.ipynb`
- `notebooks/scenario_viii_model_a_elm.ipynb`
- `notebooks/scenario_ix_carrier_direct_nn.ipynb`
- `notebooks/scenario_x_dvr_region_nn.ipynb`
- `notebooks/standalone_ilc.ipynb`
- `comparison.ipynb`: 학습/ILC/TX 없는 실제 결과 비교 입구.
- `notebook_common.py`: 작은 공통 경계 함수. 모델 ID dispatch/새 runner/모델 수학 없음.
- `execute_scenario_notebook.py`: 선택 Notebook 한 개를 기존 환경의 독립 kernel에서 실행. source/output 덮어쓰기 금지.
- `execute_comparison_notebook.py`: 설명/제어 안내를 새 비교 화면에 맞춤.
- `docs/USER_GUIDE.ko.md`, `README.md`: 사용자 실행 순서, Notebook별 API/파라미터/입출력/결과 위치, PowerShell/CA/안전 안내.
- `tests/test_scenario_notebooks.py`: 새 경계 표적 검사.
- `tests/test_notebook_workbench.py`: 이전 workbench 회귀를 보존된 archive 대상으로 유지.
- `docs/reports/USER_GUIDE.workbench.previous.ko.md`, `docs/reports/comparison.workbench.previous.ipynb`: 이전 사용/개발 기록 보존. 이전 Notebook은 HEAD와 동일한 Git blob `dc4b316c8ebf3f7cd9857602ccb6b472bff4eb06`.
- `docs/reports/SCENARIO_NOTEBOOK_EVIDENCE.json`: 실제 source 파일 hash, 12개 실행 Notebook 위치, 11개 result 경로, 공통조건/표/mask/검증 한계.

## 직접 조립 매핑

모든 시나리오에서 공통 읽기/전처리 프레임/보호/SG send/SA echo dump/동결교정/새 PA raw 저장/정렬/지표/저장을 같은 경계 함수로 조립한다. 입력과 출력 변수·shape·Hz/TX-index·단위/기준면·파일/TX 부작용은 셀 옆에 명시했다. SG playback은 원 digital-arbitrary IQ의 명시적 numeric copy인 별도 digital_envelope/FICTIONAL frame이며 실제 RF 교정이 아니다. SA echo를 PA/teacher로 사용하지 않는다.

| 대상 | 고정된 직접 모델 API |
|---|---|
| i / vi | `dvr_models.fit` → `phase_models.fit` → `dvr_models.apply(kind='i'/'vi')` |
| ii | `phase_residual.fit` → `phase_residual.apply` |
| iii / iv / vii / x | `dvr_models.fit` → `phase_models.fit` → 각 고정 kind의 `phase_models.apply` |
| v / ix | `carrier_models.fit` → `phase_models.fit` → 각 고정 kind의 `phase_models.apply` |
| viii | `model_a.fit` → `model_a.apply` (고정 envelope ELM + GMP joint LS, Adam 아님) |
| standalone ILC | Notebook에서 직접 편집하는 `observe`/`update` → `ilc.run_ilc` |

DVR/carrier 기존 public API의 family 공동 fit 동작은 숨기지 않았으며, 시간은 family 공유 비용으로 표시한다. 각 Notebook에 큰 MODEL_ID switch나 run_scenario facade가 없다. 공통 경계는 `read_dataset`, `make_frame`, `mock_transport`, `send_mock`, `capture_echo`, `frozen_adapter`, `save_raw`, `save_result`, `load_result`, `compare_results`다. 정렬은 기존 `FrozenObservationAdapter.apply`, 원 support metric은 기존 `metrics.nmse`, 모델 저장은 각 native API를 사용한다.

## 실제 소형 실행 결과

공통 read-only 저장 accepted teacher/고정 4분할/독립 8그룹을 그대로 사용했다. 512 TX 표본, 1 MHz, NN width 4 / 2 epochs. 새 full frame에서 prediction support 밖은 target baseline을 유지하며 그 영역을 모델 예측으로 점수화하지 않는다. 모든 drive마다 새 analytic mock PA/RX raw 592표본/origin -40을 저장했고 동결 fractional plan을 적용했다. 실제 SG/SA/전원/장비 네트워크는 사용하지 않았다.

공통조건 ID: `67898e1d7630532c19d74a4f2d52e4749580dde400aef295e4ffa3157da75c61`.
동결 plan SHA256: `193cf2011a2787099cb0172a66d77c16e3e0d4bf11cf21fbe2648dcddad9f7ab`.
비교할 actual 원 TX index는 `[171, 329)`, 158표본이다.

| Notebook | 기본 실행 | native support 표본 | 공통-index mock PA NMSE dB | 비고 |
|---|---|---:|---:|---|
| i | PASS | 158 | -61.105436 | 새 관측 |
| ii | PASS | 414 | -62.396308 | native -58.487999와 공통 지표 구분 |
| iii | PASS | 158 | -61.134290 | 새 관측 |
| iv | PASS | 158 | -61.199224 | 새 관측 |
| v | PASS | 158 | -61.130164 | 새 관측 |
| vi | PASS | 158 | -61.044545 | 새 관측 |
| vii | PASS | 158 | -61.044545 | 새 관측 |
| viii | PASS | 415 | -61.129610 | native -55.608577와 공통 지표 구분 |
| ix | PASS | 158 | 미평가 | 실제 Hann out-of-band 검사 실패 |
| x | PASS | 158 | 미평가 | 실제 Hann out-of-band 검사 실패, 기존 정식 미평가 보존 |
| standalone ILC | PASS | 416 | -30.506941 | 피드백 3회/비용 3 + fresh 평가 1회 |
| comparison | PASS | 공통 158 | 위 표를 실제 배열에서 계산 | 저장 결과 로딩/표/그래프/수렴/비용 |

**이는 소형 mock 동작 확인이며 성능 우열/수렴 결론이 아니다.** 새 full-frame 실험의 ix도 band gate를 실제 실패하므로 이번 비교는 DPD 8종 + ILC 1종만 PA metric이 있고 ix/x는 미평가다. 과거 cropped-frame 결과의 9종 PA 평가와 혼동하지 않는다. band gate 완화/정규화/gainfit/과거 관측 대체는 하지 않았다.

ILC는 `iteration_budget`, `maximum observation iterations reached`로 끝났으며 `teacher_adopted=False`. accepted MSE는 0.0034938796485886056 → 0.00017339932986013858 → 0.000008582105393664785. 새 모델 fit에 이 3회 trajectory를 teacher로 넣지 않았다. 기존 converged/accepted teacher만 읽기 재사용했다.

### 실제 비교 샘플

- `results/scenario-comparisons/0dc954b4738f442f8e87eae72c808676/table.csv`
- 같은 폴더의 `comparison.json`, `selection.json`, `convergence.png`
- `results/notebooks/scenarios/comparison-8c6f2907441b465b9ed2acbca83a8a39.ipynb`: 실제 표와 지표/파형/비용/수렴 그림 출력.
- 각 시나리오의 실행 Notebook과 result.json 경로 전체는 `SCENARIO_NOTEBOOK_EVIDENCE.json`에 기계가 읽을 수 있게 기록.

## 표적 검사와 보존 범위

명령: `.venv/bin/python -m pytest tests/test_scenario_notebooks.py tests/test_notebook_workbench.py -q` → **25 passed in 1.17s**. `git diff --check` 통과.

검사 범위는 source/rate/단위/기준면/split/test/plan/mode/metric/plant 조건 불일치 거부, actual mask 교집합, 결과/모델 companion overwrite 차단, 실제 저장 payload 변조/외국 drive 관측 거부, NMSE perfect-match/zero-energy 경계, 직접 호출 구조, comparison의 fit/ILC/TX 금지, mock-only gate, 이전 I/O 셀 회귀다. 마지막 native metric/save 검사는 이미 저장된 **동일 drive/동일 raw 관측**만 복제 fixture에서 재정렬/계산했으며 새 fit/PA 취득을 하지 않았다.

기본 Notebook 실행은 12개 모두 완료했다. i 초기 통합 중 metadata 생성 및 mock SG 단위 계약 오류를 수정한 뒤 완료했고, 나머지 기본 실행을 반복 학습하지 않았다. 만료된 승인 요청은 실행되지 않았으며 사용자의 새 명시 응답 후 정확한 같은 명령을 재요청하여 승인받았다. 마지막 추가 native-file guard와 loader 경계는 전체 재학습 대신 위 표적 검사로 검증했다. root와 notebooks cwd 양쪽에서 실제 실행했지만 **Windows VS Code 자체 실행은 이 Linux 환경에서 검증하지 않았다**.

모델/정렬/장비명령/보호 numerical 모듈은 Git diff로 변경 없음을 확인했다. 원신호 hash 버전, 기존 split/teacher/증거/고정 ZIP/배포 manifest는 수정하지 않았다. 새 비교 snapshot은 과거 배포 manifest의 현재 소스 전체 검증이라고 주장하지 않는다. 전체 suite, 장시간 학습, 48 ILC 재실행, seed sweep, 새 패키지 설치, 거대 ZIP 재생성, commit/push/Release는 하지 않았다. 실제 장비/RF/전원 운전과 physical 보호 응답은 미검증이며 별도 승인 전 차단한다.
