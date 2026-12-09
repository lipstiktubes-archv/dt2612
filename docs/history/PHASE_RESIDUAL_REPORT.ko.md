# Phase Normalize 실제 잔차 NN 통합 보고서

## 완료 범위

**독립 helper에 멈추지 않고, 단일 wideband target의 동결 GMP → 학습 가능한 잔차 MLP 경로에 Phase Normalize를 실제로 통합하고 ON/OFF를 각각 처음부터 학습·실행했다.** 기존 ii OFF와의 결정적 동등성, helper 접점, 실제 학습 모델의 회전·origin·memory·near-tie, 저장/복원 및 한도 검사를 수행했다.

소유 파일은 `phase_residual.py`, `tests/test_phase_residual.py`, `phase_residual.ipynb`, `execute_phase_residual_notebook.py`, 이 보고서 및 `artifacts/phase-residual/`뿐이다. 기존 residual/model_a/carrier/DVR/ILC/alignment/README/helper는 수정하지 않았다. 기존 helper의 파일 checksum 검증도 다시 통과했다. 추가 worker, 설치, git, 네트워크, 전체 suite, 기존 notebook 재실행, 실제 xorg/PA/ILC 교사, 장비/RF/전원 작업은 없었다.

**carrier·DVR·외부 RNN 상태·실측 교사 경로는 미통합이다.** 본 보고서의 수치는 analytic synthetic drive teacher 재현도이며 RF 성능, PA 출력 NMSE 또는 ACLR 개선 결과가 아니다.

## 실제 구현과 재사용 경계

- `PhaseResidualConfig`의 `phase_mode`는 기본 `off`, `tau=0`, `zero_response_assumed=False`이다. 각 모드 fit은 별도 초기화에서 시작한다. 가중치를 유지한 채 mode를 바꾸는 update API는 제공하지 않는다.
- OFF fit/apply는 기존 `residual.fit/apply`에 위임한다. 저장 audit에 trained mode만 추가하고 기존 파라미터·통계·validation trace·선택 epoch·예측은 그대로 유지한다.
- ON은 기존 `residual._owners`의 정확한 4분할/그룹 누수 검사를 재사용한다. `train_front`만 Model A의 GMP-only fit에 연결하고 계수를 동결한다. `train_residual`만 NN 통계와 gradient에 사용한다. validation만 checkpoint 선택에 쓰며 test는 fit 통계, epoch, mode 선택에 쓰지 않는다.
- MLP는 기존 `initialize`, `_forward`, `loss_grad`, `adam_step`을 그대로 호출한다. full-batch Adam beta1=.9, beta2=.999, optimizer epsilon=1e-8, no clipping이며 이 optimizer epsilon은 phase/진폭 나눗셈과 무관하다.
- validation loss가 min_delta보다 크게 개선된 최초 checkpoint를 저장하며 epoch0도 허용한다. patience/최대 epoch는 고정한다. NN hidden/output/bias 모두 학습 가능한 기존 ii의 구조다.

## NN 데이터 경로 및 전체 dependency anchor

1. 기존 `_raw_basis`로 동일한 GMP bypass, u0 history 및 유효 행을 만든다.
2. guard는 기존 `ResidualConfig.memory_guard`를 따른다. 원 target의 `[n,n-1,...,n-guard]` **전체 인과 dependency history**에서 anchor를 정한다. GMP memory/cross-lag와 선택한 u0 history의 추가 지연까지 포함하며 NN에 직접 주는 짧은 x history만 기준으로 삼지 않는다.
3. 예제의 GMP memory=2, cross-lag=1, NN x/u0 history=2에서는 guard=3, raw anchor 지연 순서는 `[0,1,2,3]`이다. 첫 출력 행은 `valid_start+3`이다. x-only 경로에서도 현재 u0 bypass의 GMP dependency를 포함한다.
4. raw target history만으로 teacher-free q를 정한다. x 및 u0의 NN 입력용 모든 복소 탭을 companion으로 모아 **같은 conj(q)**로 회전한다. 교사/관측/loss mask가 anchor를 선택하지 않는다. 교사 valid interval로 학습용 행을 교집합 처리하더라도 남은 동일 행의 q와 입력은 변하지 않음을 검사했다.
5. 실제 NN 특징은 회전된 x 탭 → u0 탭, 각 복소값의 I→Q 순이다. anchor의 추가 dependency 탭은 q를 정하는 데 사용하며 NN input width 자체를 늘리지 않는다.
6. raw 좌표에서 `t-u0`를 만든 뒤 helper `encode_target`으로 conj(q)를 적용한다. feature mean/RMS와 residual RMS는 train_residual의 active 행에서만 fit하여 이후 동결한다. 이것은 기존 NN 학습 통계이며 **raw IQ나 GMP bypass 진폭을 normalize하는 작업이 아니다.**
7. NN의 canonical delta에 q를 한 번만 곱하고, **raw u0에 복원 delta를 정확히 한 번 더한다.** 합 전체나 이미 복원된 출력에 다시 q를 곱하지 않는다.

행 support가 부족하면 padding, circular memory 또는 다른 파형 이력 차용 없이 오류로 중단한다. IQRecord는 하나의 연속 valid 구간을 제공하며 추가적인 내부 결측/filter mask를 이 wrapper가 추측하지 않는다. 그런 데이터는 upstream에서 완전한 연속 valid 구간으로 구성해야 한다.

## helper 정책, 단위, dtype, 상태

- lowenergy는 진단 전용이다. 비영 최대값이 tau 이하라도 active 상태로 q=anchor/abs(anchor)를 계속 사용한다. q1 fallback, phase 분모 epsilon, RMS/진폭에 의한 raw rescaling, 저진폭 일괄 차단은 없다.
- 정확히 영인 전체 raw dependency와 관련 x/u0 context만 origin으로 취급한다. `zero_response_assumed=True`를 명시해야 origin delta가0으로 gate된다. 비영 NN bias를 주어도 최종 output=0을 검사했다. 기본 False에서는 allzero ON context가 invalid여서 apply가 명시적으로 실패한다.
- helper는 history0/관련 구동·등변 상태 nonzero를 invalid로 구분하며 선택한 helper 회귀 표적에서 다시 확인했다. 이 wrapper는 finite causal GMP/MLP라 외부 상태가 없다. 외부 filter/RNN memory를 임의로 생략해 이 선언을 적용해서는 안 된다.
- ON invalid context는 NN/loss/예측에 조용히 투입하지 않고 fail closed한다. valid origin은 NN 평가/학습에서 제외하고 zero delta를 반환한다. training/validation에 active 행이 하나도 없으면 fit을 거절한다.
- raw target anchor의 units/reference_plane과 u0 companion의 units/reference_plane은 각각 manifest에 고정한다. 크기 비교는 raw target 하나의 입력 단위 안에서만 수행한다. u0와 x를 서로 다른 진폭 단위로 섞어 anchor 순위를 비교하지 않는다.
- raw input은 complex64 또는 complex128, GMP는 기존 native dtype 연산을 유지한다. phase helper의 context와 u0/related는 complex128로 명시적으로 widen하며 진폭 gain은 바꾸지 않는다. NN은 float64, 출력은 complex128이다. **순수 complex64 전체 pipeline을 구현했다고 주장하지 않는다.** 같은 fitted ON state로 두 input dtype의 회전을 검사했다.
- channel은 단일 `target`, tap은 현재부터 증가하는 지연 순서다. 다중 carrier의 독립 q 또는 임의 hidden state 변환은 이번 통합 범위 밖이다.
- phase helper 내부 audit의 `model_integration=not_implemented`는 독립 helper 자체의 범위 표식이다. 상위 wrapper manifest 및 본 보고서는 실제 residual NN 통합을 별도로 명시한다.

## mode와 비-pickle 저장 계약

`save_state`는 phase manifest `.npz`, 실제 NN 파라미터/통계 `.nn.npz`, 실제 동결 GMP `.nn.front.npz`를 저장한다. 모두 `allow_pickle=False`로 읽고 object array를 사용하지 않는다. phase archive는 NN companion SHA를, NN archive는 GMP companion SHA 및 배열 SHA를 검사한다. 이는 우발적 손상 검출이며 악의적 작성자에 대한 인증은 아니다.

manifest에 mode와 모델 설정, anchor 정책, 채널/탭 순서, 입력·출력 단위/기준면, tau와 그 단위, diagnostic-only 정책, dtype, zero-response 선언, 한 번 복원 규칙을 고정한다. NN audit에도 trained mode를 둔다. apply의 phase_mode 인자는 **기존 모드를 확인하는 assertion**일 뿐 toggle이 아니다. 다른 mode 요청, config-only 변경, 로드 시 expected mode 충돌은 거절한다. mode를 바꾸려면 새 fit이 필요하다.

저장 후 두 모드의 loaded 예측을 원 예측과 array-exact 비교했다. NN companion 변조를 거절하는 표적도 통과했다. 저장한 가중치에 companion 없이 config만 얹는 식의 가짜 roundtrip은 사용하지 않았다.

## 실제 표적 및 notebook 검증

먼저 작은 표적을 작성·실행했다.

`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase_residual.py -k small`

실제 결과: **2 passed, 13 deselected in 0.35s**.

그 후 신규 표적과 필요한 공유 gradient/helper 접점만 최종 1회 실행했다. 기존 전체 suite는 실행하지 않았다.

`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase_residual.py tests/test_residual.py::test_gradient_known_answer_and_finite_difference tests/test_residual.py::test_adam_first_update_known_answer_and_nonfinite tests/test_phase_normalize.py::test_small_target_current_zero_and_past_anchor tests/test_phase_normalize.py::test_zero_nearzero_threshold_and_no_epsilon_amplitude_shrink tests/test_phase_normalize.py::test_origin_requires_zero_context_and_explicit_zero_response`

실제 결과: **27 passed in 0.98s**. 초기 helper 44개나 앞선 작은 표적을 합산한 숫자가 아니다. 신규 wrapper 표적은21개, 공유 gradient2개, helper 접점4개다.

그와 독립적으로 `.venv/bin/python execute_phase_residual_notebook.py`를 실행했다. **새 전용 notebook만 fresh Unix IPC kernel에서 code cell2개를 실행했고 exit code0, cell error0**이었다. 원 notebook은 미실행 상태로 보존하고 결과를 `artifacts/phase-residual/phase_residual.executed.ipynb`에 저장했다.

## 단일 고정 학습 실험

8개 독립 synthetic waveform, 각96샘플, data seed101, grouped split seed19, train subsplit seed23, NN seed37을 고정했다. 실제 synthetic teacher 생성은 기존 `residual_demo.synthetic_dataset`을 호출했으며 관측 PA/ILC 데이터로 위장하지 않았다. 최대12 epoch, patience6, hidden6, x/u0 각2탭, lr=.01, min_delta=1e-8, 공통 peak3/RMS2 digital 한도다. ON/OFF를 각각 새 초기화에서 학습했으며 모드/epoch를 test로 선택하지 않았다. seed sweep이나 성능 기반 설정 재시도는 없었다.

| 모드 | 실행 epoch | validation 선택 epoch | NN 실수 파라미터 수 |
|---|---:|---:|---:|
| OFF | 12 | 12 | 68 |
| ON | 12 | 11 | 68 |

양쪽 GMP coefficient SHA256은 동일한 `18b28acd4b63b1f2475e7c5e44ba28d087a435d0552940728951551cf6124fa3`이다. 기존 OFF 재학습과 파라미터·통계·trace·예측이 exact 일치했다. 원 IQ bytes는 전부 불변이었다.

### 공정한 공통 행의 synthetic drive 재현도

validation/test 각 파형에서 동일한 `[3,96)` 93행을 사용했다. GMP 단독은 동일 동결 bypass, OFF와 ON은 각 fitted NN이다. 다음 값은 각 분할 전체의 error energy/teacher energy를 모아 계산했으며 dB를 임의 평균하지 않았다.

| 분할 | GMP 단독 NMSE dB | phase OFF NMSE dB | phase ON NMSE dB |
|---|---:|---:|---:|
| validation | -38.556716839837534 | -41.18459604945364 | -38.75484386472212 |
| test | -38.10776687849555 | -40.75441302447913 | -38.31318274576724 |

**이 고정 실험에서 ON의 teacher 재현도는 OFF보다 나빴다.** synthetic teacher가 실수/허수별 비선형에 의존하므로 공통 위상 등변 가정과 일치하지 않을 수 있으며 짧은 학습 예산이라는 한계도 있다. 이 설명을 성능 우월성 주장이나 설정 재선택 근거로 삼지 않았다. ON/OFF 예측의 최대 절대차는 `0.002211311911603625`였다. 입력 좌표와 학습 목표를 바꾸는 ON은 OFF의 같은 가중치를 단순 toggle한 결과와 동등하지 않다.

GMP/OFF/ON 모두 공통 한도 검사를 통과했고 반환된 후보 한도 위반은0이었다. 예를 들어 test w3의 peak는 GMP `0.46559395362737277`, OFF `0.4660593219122054`, ON `0.4663783417746269`이고 RMS는 각각 `0.18343259156134706`, `0.18371295214104308`, `0.18386036542097645`였다. 모든 파형의 safety 수치는 verification.json에 있다. 별도 표적에서 한도를 극소로 낮추면 residual ON/OFF 모두 clip/scale 없이 오류로 차단됨을 확인했다.

## 같은 fitted ON state의 회전·origin·memory와 한계

안정된 anchor에서는 각 dtype에 대해 θ=[0,.31,-1.7,+π,-π,8.3] 공통 회전을 수행했다. 학습 가중치/통계를 재fit하지 않았다.

| 입력 dtype | anchor 변경 수 | ON output 등변 최대 절대오차 | OFF 같은 시험 오차 |
|---|---:|---:|---:|
| complex64 | 0 | 1.699256884713882e-08 | 0.0025553606195865925 |
| complex128 | 0 | 1.1188630228279524e-16 | 0.0025553621403925602 |

ON 허용오차는 각각3e-7/3e-14로 사전 고정했다. 이는 안정된 anchor와 명시된 모델 가정에서의 시험이며 전영역 보장이 아니다.

origin에서 NN output bias를 `[.4,-.3]`으로 주입한 별도 계약검사에서도 최종 출력 최대 진폭은 정확히0이었다. 현재 n=11의 x는0이지만 x[10]=.2j가 남은 경우 anchor index1을 사용했고 delta=`0.00048304579809387883 + 0.00044642592881660037j`로 비영이었다. 이 bias 주입은 학습 성능 결과가 아니라 zero gate를 확인하는 의도적인 시험이다.

### near-tie에서 실제 학습 NN output의 점프

고정 seed20261208로 dtype eps 수준의 크기 차이를 가진128샘플,16각도를 사용했다. guard 제외 후 dtype별2000행-각도 비교이며 다른 학습/성능 sweep이 아니다.

| 입력 dtype | anchor 변경 수 | 실제 fitted NN output 등변 최대 차이 |
|---|---:|---:|
| complex64 | 344 / 2000 | 0.0010988806098574336 |
| complex128 | 635 / 2000 | 0.0010988768233019751 |

한 tap의 작은 진폭 교란 eta=-1e-4→+1e-4로 실제 순위를 교차시킨 별도 입력에서는 anchor `[1,0]`, 실제 NN output 점프 `0.0004589354699522534`를 측정했다. **near-tie 부동소수점 회전과 true switch에서 연속성/전영역 등변성을 보장하지 않는다.** dtype별 eps에 맞춘 서로 다른 perturbation 규모이므로 변경 빈도로 dtype 우열을 비교하지 않는다.

## 실제 산출물과 파일 해시

주 실행 evidence 경로:

`/home/orca/projects/dpd-comparison/artifacts/phase-residual/notebook-runs/0cf34f75470948a89e87d5c998eeec52`

여기에 ON/OFF 각각의 실제 모델3파일, manifest/training audit, settings/split, synthetic raw NPZ, 동일 행 comparison NPZ, verification.json을 저장했다. source 및 실행 결과 SHA256은 다음과 같고 보고서/companion까지의 검증 목록은 `artifacts/phase-residual/SHA256SUMS`에 둔다.

| 파일 | SHA256 |
|---|---|
| phase_residual.py | 310c98e0fbdd1754b7c9f2edaff49b10049a723755259dc21a8d9f21c2efe3b2 |
| tests/test_phase_residual.py | a87ad622bcae57b2bdbce1a2287943d950d781e7af6f8ed13d99fb33a837a5e4 |
| phase_residual.ipynb | ef6eb3439df0b73c3be53f5f64e53cc63b0ca48b89e2560a96919912ac2e31f3 |
| execute_phase_residual_notebook.py | dd93e6d7d79260b2f2e57da83bb9ea1ec2224850b327f51e50cbceeb9209a77d |
| artifacts/phase-residual/demo.py | 77de77439f31b2b53445cbafb6f8bca53adbe0547db4edb7a5b6099ef0dd640a |
| executed notebook | 231a2647306942bc7e4039d1c187a91b7358b4c26a0689ce40c49721e09b056e |
| run/off.npz | 7ce20679472f8d1f2ce90cbd629e6f9555bc0b99785e22ed6ace03a16401fcee |
| run/on.npz | 2b4d38b38b5caa031940d373b606690135d2ea55eae09f30c9c10072489788e4 |
| run/verification.json | cb59098b30cbaca0399025f7bccc8f32332d19d712fbd3ee29a81018f605c492 |

## 남은 통합과 해석 제한

완료는 **독립 wideband GMP 잔차 NN의 실제 Phase Normalize 통합·별도 ON/OFF 학습·배포형 teacher-free apply·비pickle 저장 복원·제한된 수치 검증**이다. carrier별/교차 carrier, DVR 앞단, 임의 외부 상태, 실측 PA/ILC teacher, 새 모드의 기존 모델 가중치 마이그레이션, 전체 파이프라인 회귀검증은 하지 않았다. 같은 예산·같은 분할의 단일 짧은 synthetic 실험이므로 일반화/잡음강건성/PA성능 결론을 내리지 않는다. 실제 역특성의 절대 위상 의존성을 등변 모델이 표현할 수 있다는 보장도 없다.
