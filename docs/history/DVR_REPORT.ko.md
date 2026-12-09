# DVR 원리 기반 hinge 후보 — i/iii/iv/vi/vii/x 구현·제한 합성 검증

## 결론과 작업 경계

대상 host `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`을 확인하고 실제 model_a/residual/carrier/record/split/safety/저장 API 및 `/home/openclaw/.orca/bots/dpd/dvr-guide-4480dcbb.md`를 먼저 읽었다.

이번 D는 **«DVR 원리 기반 hinge 후보»**다. 원논문과의 동치, 원 DVR 전체 항 복원 또는 원 DVR 완료를 주장하지 않는다. guide 46행의 판독 기준에 따라 독립 파형 drive-reference 재현, 구간별 오차, rank/한도/비용을 실제 기록했다. `+`의 공동 적합과 `→`의 잔차보정 의미는 사용자 확정이며, 구체 hinge·분위수·expert·filter 구성은 명시 연구가정이다.

**i/iii/iv/vi/vii/x의 후보 구현·저장·제한 실행을 완료했다. 최종 신규 표적+실제 공유 접점 20 passed in 2.92s, 새 DVR notebook만 fresh Unix IPC kernel에서 코드 셀 2개 실행 성공했다.** 개선을 강요하지 않았으며 x는 짧은 학습에서 재현 오차와 대역외 성분이 컸다. 이 사실을 숨기거나 점수 목표까지 재튜닝하지 않았다.

`phase_normalize.py`, `tests/test_phase_normalize.py`, 관련 report/artifacts는 **수정하지 않았고**, PhaseNormalize의 실제 NN 통합도 이번 범위가 아니다. 별도 helper를 시작하지 않았다. 기존 ii/A/v/ix/ILC/정렬 및 다른 production도 변경하지 않았다. C/B, 실제 xorg/PA/ILC teacher, 설치/새 의존성/git/외부 네트워크/장비/RF/전원 작업, 전체 suite/다른 notebook/성능 sweep은 수행하지 않았다.

신규 파일:

- `dvr_basis.py`: delayed hinge, 훈련 전용 knots/RMS, hard-route와 sparse merge.
- `joint_front.py`: G/D/합성 carrier 회귀열, 원본-index 교집합, 공동·양방향 단회 순차 LS.
- `dvr_models.py`: iii/iv/vii의 동결 앞단→잔차 NN, x 독립 expert 및 공통 apply/비pickle 저장.
- `dvr_demo.py`, `dvr.ipynb`, `execute_dvr_notebook.py`.
- `tests/test_dvr.py`, 본 보고서 및 `artifacts/dvr/`의 실제 증거.

## 원래 10종 mapping — 구현 종류/후보 가정/검증을 구분

아래는 **같은 모델 목록의 코드 mapping**이지 10종의 원방식 복원이나 동일 실측 시험 완료 표가 아니다. 기존 항목의 이전 증거는 해당 보고서를 참조하며, 이번에 기존 전체 notebook/suite를 다시 실행하지 않았다.

| 번호 / 명세 조합 | 실제 구현 위치와 종류 | 후보 가정 / 이번 검증 상태 | 아직 입증하지 않은 것 |
|---|---|---|---|
| i GMP+DVR | `joint_front.py`, `dvr_models.apply(kind='i')`: [G D] 단일 복소 LS/Ridge | D는 이 보고서의 hinge 후보; 신규 표적+이번 합성 실행 | 원 DVR 논문 동치, 실측 PA 개선 |
| ii GMP→NN | 기존 `residual.py`: 동결 GMP + trainable 잔차 MLP | 기존 구동 잔차 가정; 이번에는 NN 순수 접점만 검사, 이전 `RESIDUAL_REPORT.ko.md` | PhaseNormalize NN 통합, 실측 teacher/PA 성능 |
| iii DVR→NN | `dvr_models.py`, `kind='iii'` | D-front 동결 후 별도 train-residual에서 한 번 보정; 이번 실행 | 원 DVR/실측 성능 |
| iv GMP+DVR→NN | `kind='iv'` | i-front 동결 후 잔차 NN; 같은 i OFF/ON 대조 실행 | 원 DVR/실측 일반화 |
| v 반송파별 GMP→NN | 기존 `carrier_models.py` | 고정 FIR 후 합성 광대역 잔차 NN; 이번 변경/전체 재실행 없음, 이전 `CARRIER_REPORT.ko.md` | 실제 CC 규격/PA 성능 |
| vi 광대역 GMP+DVR+carrier GMP | `joint_front.py`, `kind='vi'` | [G D C]를 같은 raw 행에서 단일 LS; 이번 실행 | 원 DVR, 반송파 설계의 유일성/실측 유효성 |
| vii vi→NN | `kind='vii'` | vi-front 동결 후 잔차 NN; 같은 vi OFF/ON 대조 실행 | 실측 개선/PhaseNormalize 통합 |
| viii GMP+NN 비반복 공동계수 | 기존 `model_a.py` A | 기존 fixed-random envelope ELM + 공동 complex LS; 이번 변경 없음, solver 접점만 검사 | 원 nb_warp_hgmp/원방식 동치, 실제 전체 비교 |
| ix 반송파별 NN | 기존 `carrier_models.py` | 가중치 미공유 direct NN + 고정 FIR; 이번 전체 재실행 없음, 이전 `CARRIER_REPORT.ko.md` | CC 규격/실측 PA 성능 |
| x DVR 구간별 NN | `dvr_models.py`, `kind='x'` | 현재 envelope hard-route 독립 direct NN; 이번 실행 | 원 DVR 동치, expert blending/연속성/좋은 성능 |

**원래 10종 전체 실측 완료로 표시하지 않는다.** 특히 DVR를 포함하는 항목은 모두 원리 기반 연구 후보이며, 원논문 복원 완료 항목으로 치환하지 않는다.

## D 기저의 수식과 안전한 영 입력 처리

`dvr_basis.py:37`의 `hinge`는 delay m에서 `x_m=x[n−m]`, `r_m=|x_m|`에 대해 다음 열을 만든다.

- 선형 열: `x_m`.
- 양의 내부 knot b의 열: `r_m>b`인 원소에서만 **`x_m*(1−b/r_m)`**, 나머지는 정확한 complex 0.

이는 `q_m*max(r_m−b,0)`와 같지만 **분모 epsilon을 넣지 않고, inactive/zero에서 나누기를 먼저 계산하지 않는다**. b=0의 항등식도 단위 검사했고 fitted knots에서는 0을 제외한다. 경계에서 새 hinge 값은 0으로 연속 시작하며, 위 구간에서는 이미 활성화된 hinge들이 계속 누적된다. 단일 expert 선택과는 다른 구조다.

`DVRConfig.delays=(0,1)`로 현재와 과거를 쓴다. 현재 x[n]=0이어도 x[n−1]가 비영이면 과거 열이 비영일 수 있으며, 현재 0이라는 이유로 전체 memory 출력을 0으로 강제하지 않는다. 모든 이력이 0일 때 D 행은 유한한 0이다. 공통 위상 회전 시 모든 D 열이 같은 각도로 회전함을 실제 검사했다.

추가 cross 후보는 명시된 m≠l pair에 대해서만 `x_m*max(r_l−b,0)/s`다. s는 선택한 훈련 지연 envelope 유효 행들의 RMS다. `q_m*hinge(r_l)`처럼 작은 x_m의 방향만 크게 전달하지 않는다. 이 cross API는 표적 검사했지만 **이번 실제 학습 설정은 cross_pairs=()**로 고정했다. 전체 cross grid를 실행하지 않았다.

`dvr_basis.py:126` `fit_basis(train,config,sample_masks=...)`는 knots/s/delay/원본 훈련 ID·행을 반환한다. `:171` `transform(record,state,sample_mask=...)`는 **복소 행렬, 원본 index, 열별 식·delay·boundary, target ID/context, extrapolation audit**를 반환한다. 요청한 subset이 실제 memory valid 영역 밖이면 조용히 버리지 않고 거부한다.

## train-only 내부 knots, 희소 merge 및 동결

- knots는 **train-front**의 target/teacher 및 carrier 공통 유효 행에서 delay별 envelope 분위수로 구한다.
- 지정 분위수는 (0.33,0.67); repeated quantile, 0, 해당 훈련 최대값 경계는 제외한다. positive internal knots만 유지한다.
- 각 bin의 samples/독립 묶음 수를 train에서 센다. waveform/capture/전체 trajectory가 연결된 record들은 하나의 독립 bundle로 센다. record 수나 다른 waveform 이름만 늘려 독립성을 과대 계산하지 않는다.
- D knots의 최소 samples=8, 독립 묶음=2다. 첫 희소 bin을 찾아 이웃과 deterministic merge한다: 첫 bin은 오른쪽, 나머지는 왼쪽. 전부 합쳐도 부족하면 명시 거부한다.
- x의 초기 current-envelope 경계는 train-front의 delay0 knots다. 별도 train-residual의 실제 label 유효 행에서 최소 samples=12, 독립 bundle=2를 확인하고 **훈련만으로** 추가 sparse merge한다. validation/test를 보고 경계를 다시 정하지 않는다.
- x의 특정 expert에 validation 표본이 하나도 없으면 checkpoint를 평가할 수 없으므로 명시 거부한다. **학습하지 않은 expert를 0으로 대신하는 fallback은 없다.**

knots/RMS/계수/feature 통계는 저장·apply·test에서 동결한다. test IQ/teacher를 20배/30배 바꾸어 fit 호출에 다시 전달해도 knots/경계/front 계수/NN 및 선택 epoch가 불변인 회귀를 통과했다. apply는 훈련 최대 진폭 초과 비율과 최대 초과량을 기록한다. 마지막 조각의 외삽은 성능 보장 구간이 아니다.

실제 fitted knots는 delay0/1 각각 `(0.0676112065299689, 0.10902459803891307)`이었다. 훈련 envelope RMS는 **0.0987165602116534**, maximum은 **0.19130157951163887**이다. x는 이번에 추가 merge가 필요 없어 3 experts를 유지했다. train-residual 구간 samples는 **313,400,307**, 각 독립 bundle 수는 **2,2,2**였다.

## G/D/합성 carrier 열과 원본-index 공동 적합

`joint_front.py:55`는 기존 `model_a._raw_basis`의 GMP-only 열을 그대로 재사용한다. 기본 G는 memory2, powers=(0,2), cross_lags=()다. A의 fixed-hidden 계약을 변경하지 않았다.

`joint_front.py:35`의 C는 기존 carrier 분석과 실제 FIR를 이용한다. 각 분석 baseband carrier에서 GMP 열을 만들고, **각 복소 basis 열 자체를 valid synthesis FIR로 convolution한 뒤 원본 center index의 oscillator로 remodulation**한다. 이렇게 생성한 열을 광대역 복소 회귀열로 적재한다. 이미 합성한 예측 구동만 G/D와 무관하게 더하는 모델이 아니다. 필터 응답/analysis·synthesis delay/memory/원 support도 반환한다.

`joint_front.py:66` `combine`은 block의 target ID, rate/unit/plane/alignment/provenance, waveform/capture/trajectory와 순서 있는 원본 indices를 확인한다. 교사도 같은 context의 별도 drive ID여야 한다. 모든 블록과 teacher의 valid 교집합에서만 회귀한다. 다른 target block, 잘못된 teacher context, 실제 교집합 밖 요청 subset을 거부한다. 누락 teacher 표본 또는 반환 subset을 무시하고 local 행 수만 맞추지 않는다.

이번 비교는 G/D-only도 C의 실제 filter support와 같은 행을 쓴다. 따라서 wrapper 전반은 **설정한 carrier bank가 유효한 synthetic 대역/길이에 제한**된다. standalone D transform 자체와 이 공통 carrier 비교 wrapper의 범위를 혼동하지 않는다.

- 분석 FIR:129 tap, Kaiser8.6, 중심±180 kHz, fs1 MHz, passband±30 kHz, transition30→80 kHz, cutoff55 kHz. 기존 carrier 가정을 그대로 사용한다.
- FIR analysis/synthesis group delay 각각64 samples를 **원본 center index에 명시 보상**한다. 128-sample causal-equivalent latency와 edge context 손실은 남는다.
- C에는 분석64 + GMP memory1 + 합성64가 필요하므로 front 공통 행은 768-sample capture에서 **`[129,640)`**다.
- NN H=2의 u₀ 과거까지 포함한 최종 모든 대조는 **`[130,640)`,510 samples**다.
- 원본 밖을 padding/주기연장/roll하여 평가하지 않으며, 파형 사이 이력을 붙이지 않는다. boundary-invalid teacher는 명시 교차한다. x도 같은 보수적인 공통 행에서 비교한다.

### 공동·단회 순차 및 수치 계약

i는 `[G D]` **단일 복소 LS/Ridge**, vi는 `[G D C]` **단일 복소 LS/Ridge**다. 기존 `model_a.solve_joint`의 zero-column/complex-proportional duplicate 제거, train column RMS, SVD rank 진단, **한 증강 `numpy.linalg.lstsq`**를 그대로 사용한다. inverse/normal-equation inverse는 계산하지 않는다.

열 RMS S로 `Z=Phi/S`를 만들고 scaled coefficient c를 적합한다. 목적은 `||Zc−t||²/N + lambda*||c||²`, raw coefficient w에서 벌점은 **`lambda*||S w||²`**다. raw-coordinate isotropic ridge와 같다고 부르지 않는다. 공통 선형항을 포함하여 **모든 retained 열**에 같은 scaled-coordinate ridge를 적용한다. lambda=1e-6은 실행 전 고정했고, known-answer 단위 검사만 lambda=0으로 출력 복원을 검사했다.

공동 열 소유권은 G→D→C의 first retained column이다. D의 선형 x_m과 G의 x_m은 한 번만 남는다. b=0 knot는 fit 단계에서 제외한다. 원 raw matrix의 rank/zero/비례 열 및 retained matrix의 rank/특잇값/조건수/허용오차를 저장한다. coefficient가 제거 전 원 열 공간에서 비유일함을 표시하고, 중복된 블록의 개별 계수보다 합성 출력을 해석한다.

양방향 순차 대조는 **G fit·동결→D에 남은 t 오차 한 번**, 또는 **D fit·동결→G에 남은 오차 한 번**이다. 두 번째 블록에서 첫 단계와 같은 complex-proportional 열을 제거하고 소유권을 첫 블록에 둔다. 첫 계수에 대한 재적합/반복 교대 최적화는 없다. 첫 stage 계수의 직접 복원과 single-pass audit를 검사했다.

실제 rank:

| front | raw 열 / rank | retained 열 / rank |
|---|---|---|
| G |4 /4|4 /4|
| D |6 /6|6 /6|
| i |10 /8|8 /8, 선형 중복2 제외|
| vi |18 /16|16 /16, 선형 중복2 제외|

순차 G→D는 stage별4/4와4/4, D→G는6/6과2/2이며, cross-block 공유 선형 열은 두 방향 모두 두 개씩 제외했다. 전체 raw coefficient 저장 길이는 중복 위치의 0을 포함한다.

## iii/iv/vii NN과 x hard-route — 다른 구조

`dvr_models.py:74` `fit`은 기존 ii의 `_owners`로 네 묶음 전체의 ID coverage 및 waveform/capture/ILC trajectory 누수를 먼저 거부한다.

- front basis/knots/coefficients/column RMS는 **train_front**만 사용한다.
- iii는 D, iv는 i, vii는 vi를 동결한 뒤 **train_residual**에서 x 이력과 u₀ 이력으로 `t−u₀`를 학습한다.
- NN은 기존 carrier `_fit_nn`/`_predict`/feature API를 실제 재사용한다. 그 routine은 기존 ii의 순수 tanh forward/backprop/Adam을 쓴다. 기존 파일을 refactor하거나 A에 Adam을 넣지 않았다.
- feature mean/centered RMS 및 complex label RMS는 train-residual에서만 fit한다.
- validation은 checkpoint 선택 전용이다. epoch0 허용, `val < best−min_delta`일 때만 갱신, 동률은 이전 checkpoint, patience 고정, test 튜닝 금지다.
- apply는 target와 frozen state만 받으며 교사나 PA 출력 인자가 없다. `u=u₀+delta`를 한 번만 계산한다. OFF는 같은 frozen front와 array-equal했다.

x는 **현재 `|x[n]|`**를 `[0,b1)`, `[b1,b2)`, `[b2,∞)`로 hard-route하여 독립 NN 하나의 **전체 drive t 예측**을 반환한다. exact boundary는 `searchsorted(...,side='right')`로 오른쪽이다. 이력은 x의 현재/과거뿐이고, teacher history나 t−u₀ label을 쓰지 않는다.

따라서 **누적 hinge front는 연속 조각 기저**, **x는 서로 다른 독립 NN의 hard switch**다. x의 경계 연속성/공통위상 등변성은 자동보장되지 않는다. iii/iv/vii의 real/imag tanh NN에도 A와 같은 위상 보장을 붙이지 않는다. expert blending은 계획 후보로 남기고 **미구현**이라고 state/결과에 기록했다. PhaseNormalize NN 통합도 미구현이다.

## 고정 안전한도, provenance 및 비pickle state

공통 기존 `DigitalLimits`/`check_limits`를 사용한다. 모든 비교의 peak=**3.0**, RMS=**2.0**, arbitrary digital complex-envelope 단위다. RF/PA 안전 인증이 아니다. 교사·동결 앞단·NN 학습 후보 및 최종 apply 후보를 검사한다. 한도 초과는 fail-closed이며 **자동 RMS rescale/clipping/조용한 후보 치환은 없다**. 실제 반환 후보의 한도 위반은 **0**이었다.

대역외 진단은 peak/RMS 한도와 별개다. x의 출력 대역외가 큰 경우 이를 좋은 모델로 해석하지 않고 아래 수치로 남겼다. 출력에 새 lowpass를 몰래 걸거나, 나쁜 부분을 제거한 mask로 바꾸지 않았다.

`dvr_models.py:196,215`의 versioned NPZ에는 다음을 **한 비pickle archive**에 저장한다.

- D의 config/knots/RMS/max/훈련 ID·행/provenance.
- G/D/i/양방향 순차/vi의 raw coefficients/column RMS/labels/active-column·rank·SVD diagnostics.
- iii/iv/vii와 모든 x experts의 실제 W/b, feature 통계, label scale, seed/선택 trace.
- 실제 FIR coefficient, bank/phase origin/전체 config, 한도, split/audit.

복소 diagnostics/비유한 조건수는 기존 저장 API의 명시 JSON encoding을 재사용한다. arrays의 dtype/shape/content SHA256, provenance/version/keys, FIR/config 일치를 검사하고 `allow_pickle=False`로 읽는다. 모든 종류의 inference가 저장 전후 **array-equal**했다. NN optimizer moments로 학습을 resume하는 기능은 이번 범위가 아니다. checksum은 우발적 손상 감지이지 악의적 작성자 인증이 아니다.

## 먼저 작성한 표적 테스트와 최종 실행

새 `tests/test_dvr.py`를 먼저 작성·실행하여 module 미구현 collection RED를 보존했다. 최초 구현 후 작은 표적 회귀는 **11 passed in 2.89s**였다. 이어 교집합/known-answer/선택 규칙/연결 bundle 독립성/잘못된 config 검사를 추가했다.

최종 신규 표적과 최소 공유 접점만 **1회** 실행해 **20 passed in 2.92s**였다. 새 DVR notebook도 fresh Unix IPC kernel에서 **1회**, 코드 셀2개 실행 성공했다. 실제 파형 score를 목표로 재실행/tuning하지 않았다.

최종 명령:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_dvr.py tests/test_residual.py::test_gradient_known_answer_and_finite_difference tests/test_residual.py::test_adam_first_update_known_answer_and_nonfinite tests/test_model_a.py::test_joint_solver_singular_zero_duplicates_and_ridge -q --basetemp=artifacts/dvr/final-tests --junitxml=artifacts/dvr/final.xml`

`OPENBLAS_NUM_THREADS=1 .venv/bin/python execute_dvr_notebook.py`

신규 검사는 영/경계 바로 아래·일치·위 hinge known answer, divide-error 모드의 영 입력, 연속성, 위상 회전, 현재0/과거비영, positive-internal/중복/0/max knots와 훈련 동결, cross 후보, exact-boundary 오른쪽, sparse merge/전문가 거부, 연결 capture의 독립 파형 과대계수 거부, G+D 및 G+D+C 동일 행 출력 known answer(lambda0), 공유 열/rank/양방향 첫 계수 동결, teacher ID/context/subset 및 valid 교집합, teacher-free apply/모든 후보 같은 mask/OFF 동일성, test 분포 변경 불변, 선택 epoch trace 재계산, 비pickle 전체 state 동일성/변조/NaN/안전한도 거부를 포함한다.

공유 검사는 NN gradient finite-difference/Adam known answer와 실제 SVD/Ridge solver의 zero/duplicate/rank 접점만 사용했다. 기존 전체 suite나 다른 notebook은 실행하지 않았다.

## 한 설정·짧은 budget의 실제 합성 결과

8개 독립 waveform, 각768 samples, fs1 MHz, data seed73, outer split19, train 내부 bundle split23이다. 기존 carrier 합성 생성기를 **x 생성에만** 재사용했다. 그 x는 ±180 kHz carrier 각각에 offsets [-17,-7,4,13] kHz의 amplitude0.035 random-phase tone들을 올려 합한 파형이다. real xorg를 사용하지 않았다.

known synthetic drive teacher는 독립 polar 직접식으로 생성했다:

`t[n]=0.8*x[n]+0.18*exp(j angle(x[n]))*max(|x[n]|−0.075,0)+0.005*conj(x[n])`

`+(0.04+0.02j)*exp(j angle(x[n−1]))*max(|x[n−1]|−0.06,0)`.

생성기는 `dvr_basis.hinge`를 호출해 inverse를 만드는 방식이 아니다. 과거 항이 없는 첫 teacher 표본은 valid에서 제외한다. 실측 PA inverse/ILC 교사 또는 RF 모델이라고 주장하지 않는다.

실제 묶음:

- train-front: `synthetic-carrier-w2`, `w5`.
- train-residual: `w0`, `w1`.
- validation: `w4`, `w7`.
- test: `w3`, `w6`.

각 record의 전체 ID에는 `-target`, `-teacher`가 붙는다. 원 IDs/valid/단위/기준면/normalization history를 raw metadata에 저장했다. 모든 파형/모델의 최종 score 구간은 **`[130,640)`,510 samples**다.

실행 설정은 width8, H2, 최대12 epochs, lr.01, patience4, min_delta1e-8로 고정했다. iii/iv/vii seeds61/62/63, x experts seeds71/72/73이다. 실제 모든 NN은12 epochs를 실행하고 checkpoint12를 선택했다. width/seed/epoch/ridge/knots grid를 돌리거나 목표 점수까지 반복하지 않았다.

아래는 기존 `model_a.reference_nmse`를 호출한 **drive-reference reproduction** dB다. PA observed output을 가짜로 만들어 PA-output metric을 계산하지 않았고, metric에 gain/phase/delay를 다시 fit하지 않았다.

| 후보 | test w3 | test w6 |
|---|---|---|
| G 단독 | -33.564036501554746 | -25.739528946530772 |
| D 단독 = iii OFF | -43.493505700311836 | -43.509750929798614 |
| i 공동 = iv OFF | -43.78465616185299 | -40.90511110523464 |
| G→D 단회 순차 | -34.96766636587414 | -27.13372903737247 |
| D→G 단회 순차 | -43.50800137597825 | -43.5314208263274 |
| iii ON | -46.804132638093314 | -46.19683040474321 |
| iv ON | -46.73368981211199 | -42.146806705934296 |
| vi 공동 = vii OFF | -43.75080096116481 | -40.9709603612231 |
| vii ON | -47.19364720408218 | -42.43245416301164 |
| x hard-route | -4.873403851090494 | -4.0436962255840525 |

**D가 i보다 좋은 보류 파형도 있고, x는 매우 나쁘다.** 공동/열 추가/NN 또는 hard-route가 항상 우수하다고 강요하지 않는다. 위 수치는 의도한 조각선형 성분을 가진 합성 teacher의 제한된 재현 결과이지 PA 성능·원 모델 우열 또는 실측 일반화가 아니다. validation 전체 결과도 JSON에 보존했다.

### x의 실제 구간 오차·jump·대역외

경계는 b1=0.0676112065299689, b2=0.10902459803891307이다. test w3의 낮은/중간/높은 구간은 각각 **193/142/175 samples**, 재현 NMSE는 **-3.35907221313986 / -3.945442640668482 / -5.35972707705958 dB**였다.

같은 실제 과거 이력을 고정하고 현재 진폭만 각 경계의 양쪽 `b*(1±1e-8)`로 바꾼 검증용 진단에서:

| 경계 | 현재 phase | 양쪽 complex-output 절대 jump |
|---|---|---|
| b1 |0 rad|0.021673953834136565|
| b1 |0.73 rad|0.008036789712501526|
| b2 |0 rad|0.02443997088509195|
| b2 |0.73 rad|0.04267456998172503|

이 값은 counterfactual 경계 진단이며 full waveform score에 피드백하지 않았다. x가 연속이라고 주장할 수 없고, smooth blending은 **미구현**이다.

같은 w3 공통 구간의 finite-Hann declared-carrier-band 밖 energy fraction은 teacher **0.000884366591636993**, i **0.0008740265575132733**, vii **0.000870876509629759**, x **0.07972654863313684**였다. x의 진단은 기존 carrier 입력 허용 threshold0.005에 대해 **accepted=false**로 기록된다. 이는 출력 대역외 진단 실패이며, peak/RMS digital safety와 별개다. 이를 필터로 지워 다시 점수화하지 않았다. 실제 deployment/CC 규격 적합이라고 볼 수 없다.

### 크기/시간과 안전 기록

- front raw complex coefficient 저장 길이: G4, D6, i10, 각 순차10, vi18 (제거 열은0).
- iii/iv/vii NN 각각 **90 real parameters**, x expert 각각 **58 real parameters**.
- fit 전체 **0.47350314700452145 s**, state archive **50453 bytes**.
- test w3 vii peak/RMS/PAPR: **0.20253416401430757 / 0.08627551751350722 / 7.412214373407525 dB**.
- test w3 x peak/RMS/PAPR: **0.09509620636619402 / 0.0434859020810911 / 6.796294170958198 dB**.
- 각 후보/파형의 apply 시간·peak/RMS/PAPR·구간오차를 실제 JSON에 저장했다. 단일 실행 시간이며 안정된 speed benchmark나 전체 Python 메모리 측정이 아니다.

## 실제 산출물과 후보 SHA256

실제 notebook 실행 디렉터리:

`/home/orca/projects/dpd-comparison/artifacts/dvr/notebook-runs/75ec87067dd9477f926283d9d50cd33f/`

- `verification.json`: 실제 score/rank/NN budget/경계 jump/구간오차/대역외/시간/한계.
- `settings.json`, `config.json`, `split.json`, `dvr-basis.json`, `training-audit.json`, `front-audit.json`.
- `state.npz`: 모든 후보·expert의 실제 state를 담은 non-pickle archive.
- 각 waveform의 `*-raw.npz/json`, validation/test `*-comparison.npz`, `*-applications.json`.

notebook에서 state 및 raw/comparison을 실제 재읽고 array 일치를 확인했다. raw bytes/metadata 무변경도 통과했다. 완료 후 verification/split/expert occupancy를 도구로 읽어 실제 선택/행/분할을 확인했다.

원 로그는 `artifacts/dvr/red.txt/xml`, `green.txt/xml`, `final.txt/xml`, `notebook.stdout.txt`, 실행 완료 파일은 `artifacts/dvr/dvr.executed.ipynb`다.

실제 source `sha256sum` 출력은 `artifacts/dvr/candidate.sha256`에 있다:

- `dvr_basis.py`: `eb5ce2833341fabf41ea1fb62cd971a232871fd3d8f3b0cc091156214b4dd9bf`
- `joint_front.py`: `4062e1e67e0e853d98d0407c5e99742c5ebdd561b9006a3c9a795dafb36cf0bc`
- `dvr_models.py`: `cde7eee66ebcc810cbcced324a389a9c936a98e6d3e2e886f5897b517ca13dac`
- `dvr_demo.py`: `233ee73d0421e8c9e3c1a28780ba955d1e662d8227704028f077c3b7790767b6`
- `dvr.ipynb`: `61d8dbd3590102af44c7b794e53a184dd49829e8ce3139d8fce0df85c5a4846b`
- `execute_dvr_notebook.py`: `e0f2dc8d4ac9a919eebd7ac9625537836958310371f14049c57613541745fc7c`
- `tests/test_dvr.py`: `dc6a7b6469d4e4c223cea43f97945dd9579b1784cf724902ada25b0526a423d1`

기존 파일 확인값은 `artifacts/dvr/unchanged-production.sha256`에 있다. A/ii/carrier/record/safety/storage/정렬/ILC는 이전 확인값과 같고 수정하지 않았다. 독립 PhaseNormalize worker의 파일/report/artifacts도 작업 대상으로 삼지 않았다.

**남은 한계:** 원논문 복원·실측 teacher/PA/ILC·xorg/CC 규격, PhaseNormalize NN 통합, expert blending, 실제 동작점 일반화, 다른 후보군/성능 sweep 및 실측 전체10종 비교는 미구현/미검증이다. 이번 완료는 명시한 hinge 연구 후보 여섯 구조의 실제 코드·제한 합성 실행·표적 검증·저장에 한정한다.
