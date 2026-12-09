# ii) GMP → NN 구동 잔차보정 구현·합성 검증 보고

## 완료 범위

대상 host `ubuntu-4gb-hell1-6`, 프로젝트 `/home/orca/projects/dpd-comparison`을 확인했다. 기존 `model_a.py`의 GMP basis/fit/apply, `ReferencePair`, `IQRecord`/`grouped_split`, 기존 state 저장 및 공통 `DigitalLimits`/`check_limits`를 읽고 재사용했다. 설계 근거는 `/home/openclaw/.orca/bots/dpd/dpd-joint-0c249175ec09.md:9–11,31,43`이다.

**사용자 확정은 `→`가 앞단의 잔차를 보정한다는 의미라는 점이다.** 아래의 구동 영역 표적 `t−u₀`, real/imag tanh MLP, 특징 정규화, Adam 및 epoch 선택 규칙은 이번 구현의 **명시 설계가정**이다. 원 방식의 유일한 세부식 또는 실측 PA 역모델이라고 주장하지 않는다.

신규 파일:

- `residual.py`: ii 전용 GMP 동결 + 학습 가능한 NN의 독립 API.
- `residual_demo.py`: 제한된 한 구조의 synthetic drive teacher 실험과 실제 저장/재읽기.
- `residual.ipynb`: 작은 전용 notebook.
- `execute_residual_notebook.py`: 해당 notebook만 새 Unix IPC kernel에서 실행.
- `tests/test_residual.py`: 먼저 작성한 표적 회귀.
- 본 보고서와 `artifacts/residual/`의 실제 실행 증거.

기존 Model A/ILC/정렬 및 다른 production은 수정하지 않았다. **viii Model A의 random-fixed/noAdam 계약을 변경하지 않았다.** Model A의 기존 구현을 `hidden_nodes=()`인 **GMP-only 경로로만 재사용**한다. ii NN은 별도 모듈의 trainable NN이며 A의 고정 random-hidden ELM과 다르다. 원래 **10종 전체 완료가 아니다**.

최종 검증은 residual 표적과 GMP basis 접점만 **36 passed in 0.54s**, 새 residual notebook만 fresh IPC kernel에서 **코드 셀 2개 실행 성공**이다. 전체 suite, 기존 ILC/Model A/정렬 notebook, 성능 sweep, 실제 xorg/실PA/교정/CFO/다른 모델/DVR/C/B/새 패키지/설치/git/외부 네트워크/장비/RF/전원 동작 또는 helper worker는 실행하지 않았다.

## 구조와 API — 단 한 번의 보정

- `residual.py:25` `ResidualConfig`: GMP-only config, `inputs` (`x` 또는 `x_u0`), history taps, hidden width, seed, optimizer, 최대 epochs, learning rate, patience, min_delta를 명시한다. activation은 작은 real-valued tanh 한 hidden layer로 고정했다.
- `residual.py:234` `fit(pairs, config, *, split, limits)`: 네 묶음의 명시 split과 공통 digital limit가 필수다.
- `residual.py:221` `basis(target, state)`: 학습 때 저장한 입력 통계와 같은 GMP/feature 순서를 재사용한다.
- `residual.py:338` `apply(target, state, *, residual_enabled=True)`: **teacher나 PA 출력 인자가 없다**. target IQ와 frozen state만 받는다.
- `residual.py:355,377`: non-pickle state save/load.

연산:

1. `train_front`에서 기존 GMP LS/Ridge를 한 번 적합한다: `u₀[n]=GMP_frozen(x history)[n]`.
2. 별도 `train_residual`에서 그 **동일한 동결 GMP**의 u₀를 생성하고 `r[n]=t[n]−u₀[n]`를 NN label로 만든다.
3. NN은 목표 IQ 이력 또는 목표 IQ와 u₀ 이력으로 잔차를 추정한다.
4. 추론은 `u[n]=u₀[n]+delta[n]`를 **한 번만** 계산한다. PA 관측 피드백, 반복 보정, GMP 재적합 또는 teacher 입력이 없다.

실행한 NN 특징 순서는 `[Re x[n], Im x[n], Re x[n−1], Im x[n−1], Re u₀[n], Im u₀[n], Re u₀[n−1], Im u₀[n−1]]`다. `x` 모드의 같은 시간 이력도 API와 메모리 회귀로 지원하지만 **이번 실제 실험은 `x_u0` 한 구조뿐**이며 입력 ablation이나 폭/seed sweep을 하지 않았다. u₀ 추가 입력 자체의 우월성을 따로 입증했다고 주장하지 않는다.

`train_residual` 유효 행에서만 feature별 mean 및 centered RMS를 구한다. RMS가 0인 열은 scale 1과 zero-feature 위치를 저장한다. label scale `s_r=sqrt(mean|t−u₀|²)`도 같은 묶음에서만 계산하며, 영잔차면 1을 쓴다. 이는 내부 특징/label 좌표의 통계이며 **raw IQ나 후보 구동의 물리적 레벨을 자동 변경하는 scaling이 아니다**.

정규화된 실수 특징 z에서 `h=tanh(z W₁+b₁)`, `q=h W₂+b₂`를 계산하고 **명시적인 복소 출력** `delta=s_r*(q[:,0]+j*q[:,1])`로 만든다. 학습 손실은 `mean((q_real−r_real/s_r)²+(q_imag−r_imag/s_r)²)`다. W₁은 seed 고정 Gaussian, b₁/W₂/b₂는 0 초기화로 epoch0의 delta가 정확히 0이다. W₁, b₁, W₂, b₂ 모두 역전파로 학습한다.

## 네 묶음의 목적, 누수 금지 및 최종 선택

`residual.py:140`은 모든 ID를 정확히 한 번 포함하는 `train_front`, `train_residual`, `validation`, `test`를 요구한다. 같은 파형 ID, capture group 또는 **전체 ILC trajectory ID**가 다른 묶음으로 나뉘면 거부한다. 실제 ILC 데이터를 실행하지 않더라도 이 그룹 누수 계약은 검사한다. target/teacher pair의 partition 분리도 거부한다.

- **train_front**: GMP coefficients/column normalization의 유일한 적합 원본.
- **train_residual**: NN feature/label 통계와 NN gradient의 유일한 원본.
- **validation**: 같은 frozen GMP/fit-only 통계에서 epoch0 및 각 epoch의 잔차 손실을 비교하는 **checkpoint 선택/early stopping 전용**. gradient/통계/GMP fit에 넣지 않는다.
- **test**: frozen state로 최종 재현 결과를 기록할 뿐 fit/정규화/선택에 넣지 않는다. 형식/계약/finite 확인과 통계 적합은 구분한다.

선택 규칙을 실행 전 고정했다: validation loss가 저장된 best보다 `min_delta`를 **초과하여 감소**할 때만 갱신하고, 동률/미소 변화에는 이전 checkpoint를 유지한다. epoch0도 선택 가능하며 patience만큼 연속 미갱신이면 정지한다. 최대 epochs를 넘지 않는다. 최종 state는 그 선택된 checkpoint다. 이번 실행은 고정 budget **80 epoch를 모두 실행하고 epoch 80을 선택**했다. 점수 목표를 정하거나 test 결과에 따라 epoch/구조를 반복 조정하지 않았다. 더 좋은 점수를 위해 budget을 연장하지 않았다.

optimizer는 ii에서 허용된 설계가정인 **full-batch Adam**, beta1=0.9, beta2=0.999, epsilon=1e-8, learning rate=0.01이다. minibatch shuffle, weight decay, gradient clipping은 없다. `residual.py:97,115`에 실제 역전파/Adam이 있고, A에는 추가하지 않았다.

## causal memory와 valid intersection

기존 GMP memory guard를 `g`, NN history taps를 `H`라 하면:

- `inputs='x'`: 공통 guard `max(g,H−1)`.
- `inputs='x_u0'`: 공통 guard `max(H−1,g+H−1)`.

u₀의 과거값도 GMP 자체의 과거 문맥이 있어야 하므로, `x_u0`에서 단지 `max(g,H−1)`만 쓰지 않는다. `residual.py:182`는 원 record의 `valid_start+guard` 이후만 읽고 학습 시 teacher valid interval과 교차한다. raw record 앞을 circular하게 읽거나 없는 표본을 0으로 채워 점수화하지 않는다. teacher 이력은 특징으로 쓰지 않으며 label의 현재 행만 교차한다. apply는 target-valid/memory mask만 사용한다. 재현 평가에서는 teacher-valid와 명시 교집합을 다시 기록한다.

이번 GMP는 memory=2, powers=(0,2), causal cross_lags=(1,), ridge=1e-6로, GMP-only guard는 2다. NN의 H=2 및 u₀ history 때문에 공통 guard는 3이다. 모든 성능 대조는 **이 같은 잔차 유효 행**에서 비교한다. GMP 단독을 더 유리한 다른 행에서 계산하여 대조하지 않는다.

## 공통 안전검사와 오류 처리

기존 `dpd_common.DigitalLimits`와 `check_limits`를 그대로 사용한다. 이번 선언한 peak=**3.0**, RMS=**2.0**, 단위는 arbitrary digital complex-envelope amplitude다. RF/PA 안전 인증이 아니다.

train-front/residual/validation teacher의 유효 구간, NN 학습/검증 중 사용한 동결 앞단 u₀와 각 보정 후보, apply의 최종 후보에 명시 한도를 검사한다. 같은 앞단 끔/켬 비교에도 같은 limits를 쓴다. 초과 후보는 오류로 거부하고 **자동 rescale/clipping 또는 조용한 후보 치환을 하지 않는다**. 이번 반환 후보의 한도 위반은 **0**이다.

입력/학습/gradient/optimizer/state에서 NaN/Inf, 수치 overflow, 잘못된 shape/config/rate/unit/reference-plane/target gain/role, partition overlap/누락/교차, unsupported teacher kind 등을 거부한다. 기존 IQRecord의 numpy buffer가 사후 writable로 바뀐 경우도 진입 시 finite를 다시 확인한다. 기존 GMP 수치 overflow는 ii wrapper에서 ValueError로 전달하도록 처리했으며 기존 A 파일은 수정하지 않았다.

## 공통위상 등변성: A와 같은 보장 아님

GMP 앞단 자체는 기존 형태를 그대로 쓴다. 그러나 이 ii의 **real/imag 특징 + 임의 real tanh MLP는 공통위상 등변성이 자동보장되지 않는다**. A의 envelope-feature-times-IQ 구조와 같은 보장이라고 주장하지 않는다.

같은 fitted state에 입력을 0.73 rad 회전한 작은 진단을 남겼다. test w3의 `max|u(rot*x)−rot*u(x)|`는 **0.0045376991239242425**, test w6는 **0.004780624440131017**이었다. 이는 실측 RF 불변성 평가가 아니라 이 구조에 등변성 보장이 없음을 실제로 드러낸 합성 진단이다. 대칭성을 강제하는 새 구조나 다른 모델은 이번에 추가하지 않았다.

## 먼저 작성한 표적 회귀와 실제 실행

1. `tests/test_residual.py`를 먼저 작성하여 실행했다. `residual` 모듈이 없어 **ModuleNotFoundError로 RED**였고 stdout/JUnit을 보존했다.
2. 최초 구현 후 표적 실행에서 **1 failed, 31 passed in 0.63s**였다. 실패는 reused GMP basis에서 유한하지만 큰 IQ를 제곱할 때 발생한 FloatingPointError를 wrapper가 ValueError로 바꾸지 않은 것이었다. front-fit/basis 두 경로를 같은 원인으로 보완했다.
3. hidden trainability, 저장 변조 거부, residual teacher가 GMP를 바꾸지 못함 등의 표적 회귀를 추가하고, 최종 residual 표적 + 영향받은 기존 GMP 접점만 **1회** 실행해 **36 passed in 0.54s**였다.
4. 해당 residual notebook만 **fresh Unix IPC kernel에서 1회**, 코드 셀 2개 실행 성공했다. 다른 notebook은 열거나 실행하지 않았다.

최종 명령:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_residual.py tests/test_model_a.py::test_gmp_linear_units_and_duplicate_basis tests/test_model_a.py::test_joint_solver_singular_zero_duplicates_and_ridge -q --basetemp=artifacts/residual/final-tests --junitxml=artifacts/residual/final.xml`

`OPENBLAS_NUM_THREADS=1 .venv/bin/python execute_residual_notebook.py`

기존 Model A 테스트 파일에서는 **위 두 GMP-only LS/basis 접점만** 선택했다. A의 NN/grid/전체 suite는 실행하지 않았다.

표적 검증 내용:

- 0-output 초기화의 complex-MSE 및 output-bias gradient known answer.
- 비영 W₂에서 모든 W₁/b₁/W₂/b₂ 원소의 중앙 finite difference (`epsilon=1e-6`)와 analytic gradient 일치, 절대 tolerance **1e-9**.
- Adam 첫 update known answer, finite update/shape/NaN 거부. 두 step 후 hidden/output의 모든 parameter block이 실제 갱신됨을 확인.
- seed 재현, GMP byte 동결/계수 및 column RMS 불변, 직접 기존 GMP basis/apply와 끔 출력의 일치.
- 파형/capture/trajectory 누수, pair-cross/overlap/미포함 및 measured/PA substitute 거부.
- test IQ/teacher를 크게 바꿔도 NN 파라미터/통계/선택 epoch가 동일. validation 변경은 fit 통계/front를 바꾸지 않음. residual teacher 변경도 GMP를 재적합하지 않음.
- x/x_u0 각각 memory/teacher-valid intersection, 문맥 부족, apply teacher 없는 signature/경로, raw 보존.
- non-pickle 저장 재읽기와 동일 추론, array 변조 감지.
- NaN/큰 유한값 overflow/잘못된 입력/누락 limits/한도 초과 후보 거부, clipping/scaling 없음.

증거는 `/home/orca/projects/dpd-comparison/artifacts/residual/`의 `red.txt/xml`, `green.txt/xml`(첫 결함 검출), `final.txt/xml`, `notebook.stdout.txt`, `residual.executed.ipynb`에 있다.

## 한 구조의 실제 합성 실행

설정은 `residual_demo.py:14`의 SETTINGS에 모았다. 8개 독립 파형, 각 256 samples, 1 MHz, data seed=101, outer grouped split seed=19, train 내부 bundle split seed=23, NN seed=37이다. `data_contract.grouped_split`으로 전체 파형/capture/trajectory를 보존한 뒤 training bundle만 다시 둘로 나눈다. 여기의 trajectory ID는 **합성 그룹 ID**이며 ILC 결과를 뜻하지 않는다.

synthetic teacher는 독립적으로 정의한 구동 함수다:

`t[n] = 0.8*x[n] + 0.04*x[n]*|x[n]|² + 0.025*(tanh(3*Re x[n−1]) + j*tanh(2*Im x[n−1]))`.

현재 x는 scale 0.15의 독립 Gaussian real/imag 합성 표본이다. n=0은 teacher 문맥이 없어 valid에서 제외한다. 이 식을 특정 PA의 실제 inverse나 ILC로 얻은 drive라고 부르지 않는다.

실제 split/원본 ID는 `split.json`에 그대로 저장했다:

| 목적 | 파형 ID suffix | 실제 학습/평가 reference-index 구간 |
|---|---|---|
| train-front | w2, w5 | 각 `[2,256)` |
| train-residual | w0, w1 | 각 `[3,256)` |
| validation | w4, w7 | 각 `[3,256)` |
| test | w3, w6 | 각 `[3,256)` |

각 ID의 전체 prefix는 `synthetic-ii-`이고 target/teacher record ID는 `-target`, `-teacher` suffix다. validation/test 대조는 각각 **253 samples**다. 모든 GMP 단독/잔차 끔/켬은 같은 frozen GMP, 같은 행, 같은 teacher 및 limits를 사용했다.

실제 결과 — 아래 NMSE는 **구동 참조 재현 오차**이고 PA output NMSE/ACLR이 아니다:

| partition / waveform | GMP 단독 = residual OFF (dB) | residual ON (dB) |
|---|---|---|
| validation w4 | -38.266623372906324 | -50.16873756554605 |
| validation w7 | -38.29858087244263 | -51.1526257559901 |
| test w3 | -38.60171005560605 | -51.282158322873094 |
| test w6 | -38.74633732912904 | -49.47594142920207 |

OFF와 직접 GMP 출력은 실제 array-equality assertion을 통과했다. ON도 저장/로드 후 array-equality를 확인했다. 이번 한 합성 teacher에서 오차가 줄었지만 **성능 우월성을 acceptance 조건으로 강요하지 않았으며**, 이 수치를 목표로 구조/epoch/seed를 반복 조정하지 않았다. 실측 PA 개선을 일반화하지 않는다.

학습/크기/진단:

- GMP coefficients **6 complex**, NN trainable parameters **90 real** (8→8→2).
- 실제 NN W₁/b₁/W₂/b₂ 모두 초기값에서 변경됨.
- fit 전체 **0.29125627000030363 s**, 그중 GMP fit **0.005582228994171601 s**. 이 단일 실행의 wall-clock 기록이지 안정적인 성능 benchmark가 아니다.
- selected epoch **80**, executed epochs **80**.
- normalized validation loss: epoch0 **0.8964061069552482**, epoch80 **0.052217486439862446**. train loss epoch80 **0.07762846025647988**.
- 학습된 numeric array payload **1000 bytes**, 두 state archive 합 **9567 bytes**. Python object/JSON/학습 중 임시행렬 메모리 전체를 뜻하지 않는다.
- test w3 ON peak/RMS/PAPR: **0.36608098473906836 / 0.164860449203582 / 6.9292138430996175 dB**.
- test w6 ON peak/RMS/PAPR: **0.40583532391092414 / 0.18312007449143566 / 6.912277780112764 dB**.
- 각 OFF/ON apply 시간, validation의 peak/RMS/PAPR 및 실제 구간도 verification JSON에 있다. 한도는 모두 공통 peak 3 / RMS 2다.

## 저장/재읽기 및 실제 산출물

실제 실행 디렉터리:

`/home/orca/projects/dpd-comparison/artifacts/residual/notebook-runs/c6b7ec7a938a44958dbdf2bf61ac5a56/`

- `settings.json`, `split.json`, `training-audit.json`: 구조/한도/seed/정확한 split IDs·행/전체 epoch trace/선택 규칙/동결 front digest/미사용 test 선언.
- `state.npz`: 실제 NN arrays/fit-only feature 통계/label scale/config/limits/audit를 가진 versioned non-pickle archive.
- `state.front.npz`: **기존 Model A 저장기를 재사용한 GMP-only state**. 두 파일은 한 세트로 보존해야 한다. residual archive에 companion SHA256, array dtype/shape/content digest를 저장한다.
- `synthetic-ii-w*-raw.npz/json`: 원 target/teacher와 원 metadata 보존. raw bytes/metadata 무변경과 NPZ 재읽기를 실제 확인했다.
- validation/test의 `*-comparison.npz`: 같은 sample_indices, teacher, GMP, residual OFF/ON, delta 저장.
- `verification.json`: 실제 실행 시간/크기/선택 epoch/점수/안전/비등변성/roundtrip/원본 보존 결과.

notebook 실행 중 `allow_pickle=False`로 state와 raw를 실제 재읽고, loaded state를 apply해 같은 prediction을 검증했다. 이 archive는 **배포 추론용 frozen checkpoint**이며, optimizer moments를 저장해 학습을 중단/재개하는 기능은 이번 범위가 아니다. 무작위 상태는 seed와 실제 저장 arrays가 기준이다. checksum은 우발적 손상 감지이지 악의적 작성자의 인증이 아니다.

## 후보 SHA256 및 남은 경계

실제 후보 파일 해시는 `artifacts/residual/candidate.sha256`에 있다. Git 작업은 하지 않았다.

- `residual.py`: `04da658419deea41fcdd4f96e1ab4820b846fa2eb7b2b4685ad54765cfbfe5dc`
- `residual_demo.py`: `0bde45244bc8e0d1607bd6e5d0860db1b0a3334022b340b1a64bff48b01d016d`
- `residual.ipynb`: `3417fe974b4de754788381b03938c2d70b7e582079233ee955b01ec8f5057888`
- `execute_residual_notebook.py`: `dbead21f27ee05a649de67b9ea493de65ed0af077dc7c121a138d97d3d876e54`
- `tests/test_residual.py`: `c4ba4c4e70d499a95663c42c8932fdd05956803627b947943e8964671207fcf6`

기존 production 확인값은 `artifacts/residual/unchanged-production.sha256`에 보존했다. `model_a.py`는 이전 확인값과 같은 `76ac63224eab852caf561c93fedb5bc958c8f86af1af81df5010427af3e70ef8`, 정렬은 `2df625b1b31f767e13ce606ac112c95cd93df96d67dcaf8bd11c45f28b2d33d6`, ILC는 `459ef0f228069189b4ec02332d9a7a9ec50fabd831c05e545a9a6d6e6afec2cb`다.

이번 ii의 제한된 synthetic 구현/실행/회귀/문서화는 완료했다. 실제 measured teacher/PA 성능, ILC 결과 대체, 공통위상 등변성 보장, 다른 모델/입력 ablation/성능 sweep/교정/CFO/장비는 범위 밖이다. 이 결과로 **원래 10종 전체 완료를 표시하지 않는다**.
