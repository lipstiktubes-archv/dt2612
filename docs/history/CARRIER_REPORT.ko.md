# v 반송파별 GMP → NN / ix 반송파별 NN 구현·합성 검증 보고

## 범위와 구조별 완료 상태

확인 대상은 host `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 실제 기존 residual/model_a basis·fit·apply, IQRecord/grouped_split, drive-reference metric, safety 및 non-pickle 저장 경로를 먼저 읽었다. 연구 근거는 `/home/openclaw/.orca/bots/dpd/dpd-joint-0c249175ec09.md:26,34,38,43`이다.

**고정 full-rate FIR 분석/합성, 채널별 가중치 미공유, v의 합성 후 광대역 잔차 NN은 연구 작업가정**이다. 사용자가 반송파 처리 세부방식을 확정했다고 주장하지 않는다. xorg의 ±150 MHz 각 100 MHz 조건은 참고일 뿐 **이번 데이터/학습에 사용하지 않았다**. 아래 1 MHz 합성 실험은 그 파형이나 물리 PA, 실제 ILC, CC 규격의 재현이 아니다.

| 구조 | 이번 완료 상태 | 실제 관측한 한계 |
|---|---|---|
| 고정 carrier 분석/합성 | full-rate mixing, explicit FIR, original-index mask, 대역 진단 및 왕복 기준 구현·검증 | perfect reconstruction bank가 아니며 유한 filter 응답/edge 손실이 있음 |
| v 반송파별 GMP → NN | train-front carrier GMP fit/동결 → 합성 u₀ → 별도 train-residual 광대역 t−u₀ NN → 단회 덧셈 구현·실행 | 이번 validation은 **epoch0**을 선택했으므로 residual ON이 OFF를 개선하지 않음 |
| ix 반송파별 NN | 각 carrier x 이력→carrier teacher t의 독립 trainable NN 후 합성 구현·실행 | 고정 20 epoch에서 GMP보다 재현 오차가 큼; 추가 tuning하지 않음 |

**원래 10종 전체 완료가 아니다.** DVR 관련 i/iii/iv/vi/vii/x와 C/B는 손대지 않았다. 기존 ii/A/ILC/정렬 및 다른 production은 수정하지 않았다. 기존 프로젝트 변경, 새 의존성/설치/git/외부 네트워크/PDF/장비/RF/전원 동작 또는 helper worker는 없었다. 전체 suite/다른 notebook/성능 sweep도 실행하지 않았다.

신규 파일은 `carrier.py`, `carrier_models.py`, `carrier_demo.py`, `carrier.ipynb`, `execute_carrier_notebook.py`, `tests/test_carrier.py`, 본 보고서다. 실제 증거는 `artifacts/carrier/`에 있다.

## 분석/합성의 정확한 규칙과 FIR 설정

주요 API는 `carrier.py:18,28`의 `Band`/`FilterBank`, `:127`의 `analyze`, `:161`의 `synthesize`, `:204`의 `roundtrip`이다.

- full-rate complex mixing으로 carrier b를 baseband로 내린다. 분석 oscillator는 `exp(-j*2*pi*f_b/fs*(raw_index−phase_origin_sample))`, 합성 oscillator는 같은 원점에서 반대 부호다.
- baseband의 분석 및 합성에 **같은 실제 lowpass FIR**을 각각 한 번 적용한다. `numpy.convolve(..., mode='valid')`만 쓰며 **zero padding, circular wrap, implicit decimation/resampling이 없다**. 두 filter의 제곱 응답이므로 완전복원이라고 가정하지 않는다.
- carrier ID 순서를 canonical하게 정렬한다. 채널 tuple 전달 순서가 모델/seed/합성 출력의 소유권을 바꾸지 않는다. 다른 bank/phase-origin의 channel을 섞어 합성하면 거부한다.
- 원본 raw index를 기준으로 mixing과 모델 행을 기록한다. crop 뒤의 local index를 oscillator phase 원점으로 재사용하지 않는다.

고정 실행 설정:

| 항목 | 값 |
|---|---|
| sample rate | 1 MHz, 전 구간 full rate |
| carrier centers | -180 kHz, +180 kHz |
| carrier별 선언 passband | 중심에서 ±30 kHz |
| lowpass transition | 30→80 kHz, 폭 50 kHz |
| sinc cutoff | 55 kHz |
| FIR | 129 tap, Kaiser beta=8.6, DC 정규화 |
| 분석/합성 group delay | 각각 64 samples |
| causal-equivalent filter latency | 총 128 samples |
| oscillator phase origin | raw sample 0 |
| band 밖 허용 energy fraction | 0.005 (finite-record Hann 진단) |

FIR의 수식은 `h[k]=2*fc*sinc(2*fc*(k−64))*Kaiser129_beta8.6[k]`, 합이 1이 되도록 정규화한다. 여기서 fc는 cutoff/fs다. 위 정규화는 고정 filter의 DC 응답 설정이지 후보 구동의 RMS를 목표 레벨로 자동 rescale하는 조작이 아니다.

지원하지 않는 overlapping transition bands, Nyquist에 닿는 대역, nonfinite center/rate, 비양수 대역/transition, 짝수 tap, 중복 carrier ID 등을 거부한다. 선언한 filter의 실제 grid 응답이 roundtrip passband amplitude error 1e-3 또는 stopband amplitude 1e-3를 초과하면 분석을 거부한다.

## group delay, 모델 memory, 실제 유효마스크

각 odd FIR의 반길이를 D라 하면 분석의 유효 raw-center 구간은 원 valid `[s,e)`에서 `[s+D,e−D)`다. 분석 출력은 **원본 center index**로 label하고, causal FIR에서 필요한 D-sample emission delay는 audit에 별도로 저장한다. 합성도 동일하게 중심 label을 유지하고 양끝 D를 추가 제외한다. 보정된 center label과 causal latency를 혼동하지 않는다.

- filters-only 왕복: `[s+2D,e−2D)`.
- carrier GMP guard g 이후 합성: `[s+2D+g,e−2D)`.
- ix의 H-tap NN 이후 합성: `[s+2D+H−1,e−2D)`.
- v의 합성 u₀에 H-tap 광대역 NN: `[s+2D+g+H−1,e−2D)`.
- 비교 공통 mask는 위 모든 실제 구간의 교집합이다. 이번 g=1, H=2여서 **`[s+130,e−128)`**로 고정된다.

학습 target/teacher의 원 valid 시작점이 다른 경우에는 **분석 channel 두 배열을 같은 raw-center 교집합에 먼저 맞춘 뒤** 기존 GMP의 local-row API에 전달한다. 서로 다른 local index 0을 같은 시간이라고 오인하지 않는다. NN의 label도 원본 raw index로 교차하고 teacher 이력은 특징에 넣지 않는다.

audit에 raw support interval, 분석/합성 group delay, causal filter latency, 합성 전 model guard, 최종 common model guard, 공통 원본 구간, 제외 양끝, 출력 valid interval, phase origin, band 순서 및 padding/decimation/resampling 부재를 남긴다. 예를 들어 v audit의 `model_memory_guard_samples=1`은 **합성 전 GMP memory**, `common_model_memory_guard=2`는 **광대역 NN 이력까지 포함한 최종 공통 memory**다.

이번 768-sample capture에서 filters-only 본래 valid는 `[128,640)`이지만, 모든 대조는 NN memory까지 공통으로 제외한 **`[130,640)`, 510 samples**를 사용했다. 앞 `[0,130)`, 뒤 `[640,768)`는 평가에서 제외했다. raw 밖 표본을 생성/연장해 이 손실을 채우지 않았다.

## 실제 filters-only 응답·외곽 누설·채널화 오차

`carrier.py:78`은 0부터 Nyquist까지 **8193 frequencies**에서 실제 FIR 응답을 계산한다. 각 filter의 causal group delay를 명시 제거한 centered response로 amplitude/phase를 측정했다. 이는 해당 grid의 측정값이며 연속주파수 최악오차에 대한 수학적 보증이나 RF 규격 적합 판정이 아니다.

실제 결과:

- roundtrip passband amplitude error: **8.596109856340295e-05** (linear ratio).
- roundtrip passband phase error: **4.470441829651277e-17 rad**, delay 제거 후.
- 단일 FIR stopband amplitude: **4.51733453558142e-05**, **-86.90235492298866 dB**.
- 독립 해석 tone -163 kHz / +161 kHz 왕복의 최대 amplitude error: **2.5357756057831082e-05**, phase error **7.91464696531541e-16 rad**.
- 분석된 negative channel의 other-carrier leakage amplitude: **3.0633813029476385e-09**.
- 분석된 positive channel의 other-carrier leakage amplitude: **1.5045215240072738e-06**.

tone 진단은 알려진 analytic sinusoid basis의 계수를 검증용 LS로 읽은 것이며, 모델/필터 출력에 fitted gain/phase/delay를 다시 적용하지 않았다. 양·음 carrier mixing 부호, 별도 ±offset tone, phase-origin=37로 바꾼 왕복, 반대 채널 전달 순서도 회귀를 통과했다.

**filters-only x→x 재구성 오차와 x→teacher 모델 오차를 구분했다.** 같은 공통 `[130,640)`에서 test w3의 filters-only x reconstruction NMSE는 **-95.74802248866142 dB**, test w6는 **-95.90554705957649 dB**다. validation 값과 input/teacher band energy도 verification JSON에 있다. 아래 모델 점수는 다른 목표 t에 대한 drive 재현 오차이므로 이 filters-only x→x 값과 직접 같은 지표인 척 비교하지 않는다.

## 대역 밖 에너지 — 조용히 지우지 않음

`carrier.py:101`의 `band_energy`는 원 valid 구간의 finite-record Hann FFT에서 선언한 두 passband **밖** energy fraction을 보고한다. FFT는 이 진단에만 사용하며 IQ를 shift/생성하지 않는다. overflow를 막는 diagnostic peak normalization은 해당 FFT 계산 내부에만 있고 반환/평가 IQ에는 적용하지 않는다.

fit에서 사용한 target과 teacher, apply의 target에 이 진단을 수행한다. 0.005를 넘으면 분석을 **fail-closed**로 거부한다. 입력 정보가 빠진 채로 채널화 결과의 점수가 좋아졌다고 보고하지 않는다. finite-record leakage 때문에 이것은 strict bandwidth 증명이 아니며, 경계 가까운 실제 bandlimited 신호도 거부될 수 있다. 이번 tone들은 passband 안쪽 guard를 두었다.

실제 test w3 target의 outside fraction은 **3.349145688455717e-08**, teacher는 **3.547188556445392e-08**였다. 별도 400 kHz 성분을 넣은 음성 대조는 outside fraction **0.5050491546156959**를 보고하고 실제 거부했다. 이 누락 신호 대조를 lowpass로 지운 결과의 성능으로 대신 평가하지 않았다.

## v 및 ix 학습·추론과 기존 ii/A의 경계

주요 API는 `carrier_models.py:25`의 `CarrierConfig`, `:178`의 `fit`, `:271`의 teacher-free `apply`다. `apply(target,state,kind=...)`의 종류는 `filters`, `gmp`, `v_off`, `v`, `ix`다. teacher나 PA 출력 인자는 없다.

### v

1. `train_front`에서 각각의 분석 target carrier를 그 carrier의 분석 drive teacher에 GMP-only LS/Ridge로 적합한다.
2. carrier GMP coefficient/statistics를 동결하고 같은 합성 filter로 합쳐 광대역 u₀를 만든다.
3. 별도 `train_residual`에서 원 target x 이력과 **합성 후 u₀ 이력**을 특징으로 `t−u₀`를 학습한다.
4. apply는 `u=u₀+delta`를 **한 번만** 계산한다. residual OFF는 같은 frozen GMP 합성 출력이며 별도 재적합하지 않는다.

### ix

각 carrier에서 목표 baseband x 이력으로 **그 carrier의 직접 drive teacher t**를 학습한다. NN 출력은 2 real channels에서 명시 complex IQ로 변환한 뒤 동일 합성 FIR/mixing으로 합친다. 채널 사이에 W/b나 normalization 통계를 공유하지 않는다. canonical band ID 순서에 따라 NN seed 42/43을 배정하고 실제 arrays를 저장한다. 동일 architecture를 쓰더라도 공유 가중치 모델이 아니다.

### 실제 reuse와 checkpoint 정책

기존 `residual.initialize`, `loss_grad`, `adam_step`, `_forward`, `_owners`의 **실제 순수 routines**를 그대로 import했다. 기존 ii 파일의 인터페이스/동작을 바꾸거나 새 trainable NN을 A 내부로 옮기지 않았다. A는 기존 random-fixed/noAdam 계약을 유지하며 여기서는 GMP-only fit/apply만 사용한다.

새 carrier `_fit_nn`은 carrier 데이터 준비/통계/검증 checkpoint orchestration만 담당한다. full-batch Adam(beta1=.9, beta2=.999, eps=1e-8), real tanh 한 hidden layer, complex-output 변환은 ii와 같다. feature mean/centered RMS 및 complex label RMS는 **train_residual에만** fit한다. v와 ix 모두 같은 NN 학습 원본 bundle을 사용한다.

validation은 통계나 gradient를 fit하지 않고 checkpoint 선택에만 쓴다. epoch0 포함, `validation_loss < best_loss−min_delta`일 때만 갱신, 동률/미소 변화에는 이전 checkpoint 유지, 고정 patience로 early-stop, 고정 최대 epochs를 지킨다. test는 선택/정규화/gradient에 사용하지 않는다. seed 재현과 test target/teacher를 크게 바꿔도 state/선택이 불변인 회귀를 통과했다.

`_owners`가 정확한 네 묶음 ID coverage와 waveform/capture/전체 ILC trajectory 누수를 거부한다. 기존 GMP fit의 세 partition 형식을 만족시키는 내부 mapping에서는 front/residual/validation을 각각 그 API의 train/validation/test 자리로 전달하지만 **GMP-only fitter는 validation 선택을 하지 않으며 오직 train-front만 fit**한다. 실제 held-out test IQ는 분석/적합에 넣지 않는다. 합성 trajectory ID는 묶음 테스트용이지 실제 ILC 결과가 아니다.

real/imag tanh NN의 공통위상 등변성은 자동보장되지 않는다. 모델을 refit하지 않고 phase origin 자체를 바꾸어도 같은 NN이라고 주장하지 않으며, 입출력 bank rule을 고정한다. xorg 또는 실제 RF 조건으로 일반화하는 결론도 없다.

## 공통 안전검사와 저장

기존 `DigitalLimits`/`check_limits`를 재사용했고 모든 대조의 명시 한도는 peak **3.0**, RMS **2.0**, arbitrary digital amplitude다. RF/PA 안전 인증이 아니다.

- 학습 teacher, v의 baseline/각 residual 후보, ix의 carrier 후보에 한도를 확인한다.
- carrier별 통과만으로 합성 출력을 안전하다고 간주하지 않고, **독립 NN의 선택 checkpoint를 합친 최종 train-residual/validation 후보도 다시 검사**한다.
- apply는 반환하는 최종 공통 mask 후보의 한도를 검사한다. 초과는 오류로 거부하고 **자동 RMS rescale/clipping/조용한 후보 치환은 없다**.
- 이번 반환 후보의 한도 위반은 **0**이다. test w3 v peak/RMS는 **0.15209586663231334 / 0.07917497555067825**, ix는 **0.13389919456614371 / 0.07581855917179364**였다.

`carrier_models.py:318,338`은 versioned non-pickle NPZ 저장/로드다. 실제 NN W/b, feature mean/RMS, label scale, **실제 FIR coefficients**, bank/rate/origin/config/limits/선택 trace/원본 split·행/audit를 저장한다. GMP는 기존 저장 API의 `.gmp0.npz`, `.gmp1.npz` companions에 실제 배열을 저장한다. 이 세 파일을 한 세트로 보존해야 한다. arrays의 dtype/shape/content 및 companion SHA256, FIR/config 일치를 검사한다. `allow_pickle=False`로 실제 재읽기한 후 모든 후보의 prediction이 array-equal했다.

배포 추론용 frozen checkpoint이며 optimizer moments를 저장한 학습 resume 기능은 이번 범위가 아니다. checksum은 우발적 손상 감지이지 악의적 archive 작성자의 인증은 아니다.

## TDD 및 제한한 실제 검증 기록

`tests/test_carrier.py`를 먼저 작성하여 구현 전 collection 실패 RED를 보존했다. 첫 구현 표적 실행은 **1 failed, 22 passed in 1.28s**였으며, 실패는 잘못된 unit 거부 테스트에서 필수 `kind` 인자를 누락한 테스트 호출이었다. 이후 원 valid 시작점이 다른 target/teacher의 alignment known-answer와 nonfinite center 검사를 추가했다.

계획한 최종 실행에서도 known-answer의 ridge bias를 exact 복원으로 간주한 테스트 fixture 문제가 **1 failed, 27 passed in 1.38s**로 드러났다. 최대 차이는 3.45310277e-06이었다. 이를 실제 notebook의 학습/점수를 바꾸거나 tolerance를 완화하여 숨기지 않고, **정확한 선형 alignment known-answer에만 ridge=0을 명시하고 tolerance를 1e-10으로 더 엄격하게 수정**했다. notebook의 GMP ridge=1e-6 및 실제 실행 결과는 변경하지 않았다.

같은 제한 범위로 수정 후 최종 실행 **1회**를 다시 수행하여 **28 passed in 1.43s**였다. 예정한 최종 호출의 fixture 실패와 재실행을 숨기지 않으며, 그 밖에 재검증 범위를 넓히지 않았다. 해당 carrier notebook은 production 코드가 동일한 상태에서 fresh Unix IPC kernel로 **1회**, 코드 셀 **2개** 실행 성공했고 반복 실행하지 않았다.

최종 명령:

`OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_carrier.py tests/test_residual.py::test_gradient_known_answer_and_finite_difference tests/test_residual.py::test_adam_first_update_known_answer_and_nonfinite tests/test_model_a.py::test_gmp_linear_units_and_duplicate_basis -q --basetemp=artifacts/carrier/final-corrected-tests --junitxml=artifacts/carrier/final.xml`

`OPENBLAS_NUM_THREADS=1 .venv/bin/python execute_carrier_notebook.py`

실행한 기존 접점은 ii의 gradient/Adam 두 순수 routine 검사와 GMP-only basis/LS 한 검사뿐이다. 기존 ii/A/ILC/정렬 전체 테스트나 notebook은 실행하지 않았다.

새 표적은 다음을 확인한다:

- 양/음 carrier 및 offset tone의 mixing 부호, group delay와 phase origin, canonical channel 순서.
- 필터 passband amplitude/phase·stop 응답, 실제 finite support와 poisoned invalid edge 제외, 짧은 문맥 거부.
- 잘못된 band/rate/NaN, out-of-band 보고/거부.
- raw index가 다른 target/teacher 교집합, 모든 후보의 동일 mask, GMP 단독=잔차 OFF.
- waveform/capture/ILC trajectory 누수 거부, fit-only 통계, test가 checkpoint를 선택하지 못함.
- teacher-free apply, front/NN 배열이 추론 중 바뀌지 않음, 채널 weights storage 미공유, readonly arrays.
- 선택 epoch 규칙의 trace 재계산, seed 재현, non-pickle 동일성/변조 거부.
- finite 학습 입력, 공통 safety 한도 초과 fail-closed, 자동 scaling 없음.

원 로그는 `artifacts/carrier/red.txt/xml`, `green.txt/xml`, `final-fixture-failure.txt/xml`, `final.txt/xml`, `notebook.stdout.txt`에 있다. 실행 완료 notebook은 `artifacts/carrier/carrier.executed.ipynb`다.

## 한 구조·짧은 budget의 실제 실행 결과

8개 독립 synthetic waveform, 각각 768 samples, data seed=51, outer grouped split seed=19, train 내부 bundle split seed=23이다. `data_contract.grouped_split`으로 전체 bundle을 보존한 뒤 training bundle만 둘로 나눴다. 모든 raw record/metadata를 저장하고 bytes/metadata 무변경과 재읽기를 검사했다.

- train-front: w2, w5.
- train-residual: w0, w1.
- validation: w4, w7.
- test: w3, w6.

전체 ID prefix는 `synthetic-carrier-`이며 target/teacher suffix가 붙는다. 정확한 IDs는 `split.json`, 학습 raw row intervals와 checkpoint trace는 `training-audit.json`에 있다. v의 NN label rows는 `[130,640)`, ix의 분석 carrier NN label rows는 `[65,704)`다. 후자는 합성 전에 학습하는 공간이며 최종 점수는 모두 `[130,640)`로 교차한다.

carrier baseband z는 offsets **[-17,-7,4,13] kHz**의 독립 random-phase analytic multitones, 각 tone amplitude 0.035다. wideband x는 각 z를 ±180 kHz에 올려 더한 것이다. known synthetic drive teacher는 carrier k에서

`t_k = (0.8 + j*0.08*(2k−1))*z_k + 0.02*z_k*|z_k|² + 0.008*conj(z_k)`

를 직접 계산해 carrier에 올려 합친 것이다. n은 캡처 내부의 정수 표본만 사용하며 생성에 raw 밖 표본이 필요하지 않았다. 이 teacher는 실제 PA inverse나 실측/ILC teacher가 아니다.

한 고정 구조: GMP memory=2, powers=(0,2), cross_lags=(), ridge=1e-6. v NN은 x/u₀ history H=2, width8, seed41. ix NN은 각 x history H=2, width8, seeds42/43. 최대20 epoch, lr=.01, patience6, min_delta1e-8이다. 다른 폭/seed/epoch 후보를 sweep하거나 목표 점수까지 반복하지 않았다.

실제 **drive-reference reproduction** NMSE (dB):

| partition / waveform | filters-only → t | percarrier GMP = v OFF | v ON | ix |
|---|---|---|---|---|
| validation w4 | -11.475827338361679 | -39.98597571546423 | -39.98597571546423 | -10.313883553942231 |
| validation w7 | -11.468712628727424 | -40.036195261663 | -40.036195261663 | -10.45921223592112 |
| test w3 | -11.452875555332591 | -40.04933613182685 | -40.04933613182685 | -10.782535144781182 |
| test w6 | -11.472744567733479 | -40.07031559363809 | -40.07031559363809 | -10.701996770683277 |

기존 `model_a.reference_nmse`를 호출해 metric을 명시적으로 `drive_reference_reproduction_not_PA_output`으로 남겼다. PA observed output이 없는 상태에서 `metrics.nmse`의 PA-output provenance를 가짜로 만들지 않았다. gain/phase/delay를 점수에 맞춰 재fitting하지 않았다.

**v는 6 epoch를 실제 학습했으나 validation 규칙이 epoch0을 선택했다.** 따라서 ON/OFF가 실제 동일하며 이번 실행에서 개선을 입증하지 못했다. ix는 두 carrier 모두 epoch20을 선택했으나 위와 같이 GMP보다 나빴다. 결과를 좋게 만들기 위한 추가 tuning은 하지 않았다. 이 결과는 구현 실패 또는 전체 모델 순위 확정이 아니라, 고정 작은 합성 구성의 결과다.

크기/시간:

- carrier GMP: 각 **4 complex coefficients**.
- v NN: **90 real parameters**; ix NN: carrier별 **58 real parameters**.
- 실제 fit 전체: **0.3861951300059445 s**.
- NN numeric arrays payload: **1904 bytes**.
- 전체 state archive 3개 합: **18480 bytes**.
- apply 시간/peak/RMS/PAPR는 각 waveform·구조별 verification JSON에 저장했다. 단일 실행 시간이며 안정된 속도 benchmark나 전체 Python 메모리 측정이 아니다.

## 실제 산출물과 후보 파일 해시

실제 notebook 실행 디렉터리:

`/home/orca/projects/dpd-comparison/artifacts/carrier/notebook-runs/df5f81dd414a4f1e83d95293fbe4b207/`

- `settings.json`, `config.json`, `split.json`, `training-audit.json`, `response.json`.
- `state.npz`, `state.npz.gmp0.npz`, `state.npz.gmp1.npz`.
- 각 waveform의 `*-raw.npz/json` 및 validation/test의 `*-comparison.npz`.
- 각 waveform/구조의 `*-audit.json`: raw support/phase/delay/common mask/대역 진단.
- `verification.json`: 실제 결과·응답·누설·안전·크기/시간·roundtrip·한계.

notebook에서 non-pickle state와 raw/comparison을 실제 재읽고 array 일치를 확인했다. 완료 후 split, v audit, selection 기록도 도구로 읽어 실제 구간/선택을 확인했다.

실제 `sha256sum` 출력은 `artifacts/carrier/candidate.sha256`이다:

- `carrier.py`: `feb8d3d4af0fd235dd6fd46ffc30d54d0125551dd9a5ed7e519c25d781546001`
- `carrier_models.py`: `f570318c9157c30ec2790b65ad8ecb57fe600c70f3585c2d079d3f7b65e94f8e`
- `carrier_demo.py`: `6b0d2213e2655bcc6725a58fdf1913688cc61287b9fd9621dd57dba46fcf0323`
- `carrier.ipynb`: `1985f68d293d60ec7746e89f66e5bcdc33b48747c041b74cb0f0d37855f8bcb5`
- `execute_carrier_notebook.py`: `a09a072a3858461bd8a76adaabc214fdd4454b43718c066bfaf1899e87c4491d`
- `tests/test_carrier.py`: `84fd5dc072791c6a64c4ae02f406538519489319ab94569eedb4d816f741d729`

기존 production 확인값은 `artifacts/carrier/unchanged-production.sha256`에 있다. 특히 ii `residual.py`는 이전과 같은 `04da658419deea41fcdd4f96e1ab4820b846fa2eb7b2b4685ad54765cfbfe5dc`, A는 `76ac63224eab852caf561c93fedb5bc958c8f86af1af81df5010427af3e70ef8`이다. 기존 storage/IQRecord/safety/metrics/정렬/ILC도 변경하지 않았다.

**남은 경계:** 실제 xorg/실측 PA·teacher/ILC·CC 규격, perfect-reconstruction/실시간 filter bank, decimation/resampling, 공통위상 등변 NN, 입력/공유가중치/부하 ablation, DVR/C/B 및 나머지 모델은 이번 범위 밖이다. v의 nonzero checkpoint 개선과 ix의 더 나은 학습 결과도 입증되지 않았다. 이번 v/ix의 코드·제한 실행·표적 검증·저장은 완료했지만 **원래 10종 전체 완료는 아니다**.
