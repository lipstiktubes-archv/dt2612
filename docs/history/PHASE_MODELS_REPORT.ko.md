# Phase Normalize 나머지 NN 6경로 실제 통합 보고서

## 완료 범위와 보존 범위

**v, ix, iii, iv, vii, x의 실제 NN fit/apply/저장 경로에 기본 OFF의 Phase Normalize 옵션을 연결했다.** 기존 ii 통합에 이어 신규 `phase_models.py` wrapper를 제공하며, native carrier/DVR 모델의 front·상태를 재사용하고 ON NN은 초기화부터 별도로 학습한다. 단순 helper나 모드 표식만 추가한 것이 아니다.

소유 파일은 `phase_models.py`, `tests/test_phase_models.py`, `phase_models.ipynb`, `execute_phase_models_notebook.py`, 이 보고서 및 `artifacts/phase-models/`뿐이다. **carrier_models.py/dvr_models.py를 포함해 기존 공용 코드는 수정하지 않았다.** model_a/residual/ILC/alignment/phase helper 및 기존 ii OFF도 변경하지 않았다. 기존 helper/ii 통합의 SHA 목록을 다시 검증해 모두 OK였다.

설치, git, 네트워크, 추가 worker, 전체 suite, 기존 notebook 재실행, 원래 모든 모델 tuning/grid, 실제 xorg/PA/ILC 교사, 장비/RF/전원 작업은 없었다. DVR는 기존의 **DVR-principle hinge candidate이며 원 논문 DVR 동등 구현이라는 주장이 아니다.**

## 실제 API 연결

먼저 carrier_models의 `_wide_features`, `_direct_features`, `_front_output`, `_fit_nn`, `_predict`, native fit/apply와 archive v1, dvr_models의 `_common_rows`, RESIDUAL_FRONT, experts/route 및 archive v1, joint_front의 shared_design/predict_front 원 index 계약을 읽었다. 기존 phase_residual/helper의 회전·zero·mode 저장 계약도 읽고 재사용했다.

- `PhaseModelsConfig`: `phase_mode='off'`, `tau=0`, `zero_response_assumed=False`가 기본이다.
- `fit(pairs, native_off_state, *, split, config=None)`: 이미 별도로 fit한 native OFF state를 명시적으로 받는다. 요청한 4분할이 base state의 split과 같아야 한다. 기존 `_owners`로 waveform/capture/trajectory 누수와 synthetic teacher 계약을 다시 검사한다.
- OFF는 native state와 native apply를 그대로 감싼다. 파라미터·통계·checkpoint를 변환하지 않는다. 모든 6경로의 원 native OFF 예측과 array-exact 비교했다.
- ON은 동결 front 계수, DVR knots/통계, expert route boundaries를 재fit하지 않는다. 기존 `_fit_nn`의 train-only 통계, 초기화, MLP gradient, full-batch Adam, validation checkpoint와 limits를 호출해 **모든 NN을 새로 학습**한다.
- NN fit은 train_residual, checkpoint는 validation, front는 이미 train_front에 fit된 상태다. test는 NN 통계/학습/선택에 쓰지 않는다. test IQ/teacher를 크게 바꾸어도 재fit ON의 통계·실제 가중치·trace가 exact임을 검증했다. validation teacher 변경도 train 통계와 anchor에 영향을 주지 않았다.
- `apply(target,state,kind=...,phase_mode=...)`: teacher-free다. phase_mode 인자는 trained mode 확인용이며 toggle이 아니다. mode/config 변경과 ON state를 새 OFF base인 것처럼 재사용하는 동작을 거절한다.

## 경로별 복소 좌표계와 원 index

### v / iii / iv / vii: 공통 q 하나

앞단은 각각 per-carrier GMP 합성(v), d(iii), g+d joint i(iv), g+d+carrier joint vi(vii)이며 원래 wideband front를 그대로 사용한다. raw target의 NN x history와 raw u0 history 전체를 **같은 q 하나**로 회전한다. 원 좌표 `t-u0`를 만든 다음 canonical label로 회전해 학습하고, 복원 delta만 원 좌표 u0에 정확히 한 번 더한다. raw target 진폭이나 bypass를 rescale하지 않는다.

중심 raw index로 delay를 보상한 기존 FIR가 있기 때문에 **raw 기준 zero-lookahead 인과 모델이라고 주장하지 않는다.** 전체 유한 dependency support를 명시적으로 anchor에 포함한다. D=FIR radius, g=GMP memory guard(또는 DVR/GMP 최대 guard), H=NN history라 할 때 conservative raw offsets는:

- 순서: 현재0 → 과거 -1부터 `-(2D+g+H-1)` → 고정 latency 내의 미래 +1부터 +2D.
- 이력 중 magnitude 최대, 계산상 정확동률은 이 고정 순서의 첫 원소를 선택한다.
- 양 FIR와 앞단 기억 및 u0 history의 support를 모두 포함한다. selected front에 사용되지 않는 일부 support도 보수적으로 포함될 수 있다.
- 예제 D=64/g=1/H=2에서는 offsets 최소 -130, 최대 +128이며 **128샘플의 raw-center lookahead/고정 filter latency**를 명시한다. 원래 centered filter의 emit 시점과 raw center를 혼동하지 않는다.
- support 밖의 행은 padding/다른 파형 이력 차용/과거 state=0 가정 없이 거절한다. teacher valid와 원 support 교집합만 사용한다.

### ix: 채널 출력 기준 독립 q

각 direct NN은 자신의 analyzed channel의 `[현재, 과거 H-1개]`만 본다. 동일 mixer/필터 기준의 **완전한 NN 기억**에서 q를 개별 선택한다. 분석 FIR 전체 support는 native analyze에서 이미 실제 raw samples로 계산하며, 여기서 다루는 상태는 그 채널 출력의 stateless finite NN이다. raw cross-carrier 복소 context는 보지 않는다.

각 채널의 canonical teacher를 각각 새로 학습하고 채널 출력을 q로 개별 복원한 뒤 **기존 synthesize**를 적용한다. band ID 순서, 원 raw centers, mixer 부호·주파수·phase origin37, analysis/synthesis delay64 및 native synthesis audit는 보존한다. 각 출력 채널의 독립 U(1) 회전 가정 아래에서만 이 좌표계가 유효하다. 나중에 cross-carrier 복소 context를 넣으면 이 개별 q 경로를 그대로 사용할 수 없고 공통 q 또는 상대위상 보존 계약이 필요하다.

### x: route를 바꾸지 않는 direct experts

raw current envelope의 기존 hard route와 train-front knots/train-residual sparse merge boundaries를 변경하지 않는다. exact boundary는 기존처럼 오른쪽 expert다. 같은 raw NN history로 q를 정하고, 각 expert를 자기 route의 **canonical direct teacher**로 새로 학습한다. inference에서는 raw envelope로 고른 expert만 평가한 뒤 q로 출력을 복원한다. canonical envelope로 route를 재추정하거나 expert를 blend하지 않는다. hard boundary 자체와 anchor switching의 연속성을 보장하지 않는다.

## lowenergy / origin / dtype / 숨은 상태

- tau는 입력 IQ 진폭 단위의 **진단만**이다. 비영 최대값이 tau 이하라도 q를 계속 사용한다. epsilon/RMS/anchor magnitude로 raw IQ를 나누거나 q=1 저진폭 fallback 후 NN을 실행하지 않는다.
- normalize helper의 allzero/관련 u0·context nonzero invalid 구별을 그대로 사용한다. valid 전체 dependency와 관련 구동이0이고 영응답을 명시할 때만 origin 출력/delta를0으로 강제한다. 모든 경로의 NN output bias를 `[.5,-.4]`로 주입해도 완전 origin output=0임을 확인했다.
- native carrier 분석은 전체0 record를 zero-energy로 거절한다. ON wrapper의 완전한 finite-state origin 분기는 명시된 zero_response 가정하에 NN/필터를 실행하지 않고0을 반환한다. 이것은 가짜 analyzed history를 생성하거나 미지의 hidden state를0으로 간주하는 분기가 아니다. 기본 가정 False이면 원점 ON은 오류다.
- 이 wrapper는 finite FIR/GMP/hinge/MLP만 지원하고 외부 filter/RNN 상태를 받지 않는다. 그런 상태가 있는 배포 시스템은 별도 변환·reset·유효 기억 계약을 연결해야 한다. 현재0만 보고 상태0을 추정하지 않는다.
- NN 학습/통계는 active 비영 행에만 fit하며 allzero rows를 loss에서 제외한다. 무효 context, active training/validation 행이 없는 partition, 비유한값, 불완전 support는 fail closed다.
- raw complex64/128를 받고 native front arithmetic은 유지한다. phase context 및 복소 companion은 complex128, NN 통계/가중치는 float64, 출력은 complex128이다. **전체 경로가 순수 complex64 연산이라고 주장하지 않는다.** 단위·기준면·dtype·채널/탭 순서·tau·zero-response 선언은 manifest에 고정한다.

## 저장, trained mode, legacy 호환

새 outer archive schema는 `phase-models-archive-v1`, contract는 `phase-models-v1`이다. 실제 모델을 `.model.npz` companion에 native serializer로 저장한다. carrier family는 각 GMP companion까지 실제 계수를 저장하며 DVR family는 모든 front 계수/knots/전문가와 NN 파라미터를 한 native archive에 저장한다. 기존 archive v1의 배열 checksum/shape/dtype 검사를 재사용하고 outer archive에서 native companion SHA를 추가로 검사한다. 모든 읽기는 `allow_pickle=False`이고 object arrays가 없다.

ON/OFF 각각의 실제 state를 저장·로드해 여섯 경로 예측이 array-exact임을 확인했다. mode 충돌, config-only mode 변경, native companion 손상을 거절한다. 새 wrapper의 저장은 outer/native/GMP companion 중 하나라도 이미 있으면 **덮어쓰기를 거절한다.** 기존 저장 파일은 건드리지 않았다.

모드가 없는 원래 native archive v1은 **명시적으로 OFF 모델**이다. phase loader가 이를 조용히 ON으로 해석하거나 자동 migration하지 않는다. 원 native loader로 읽은 뒤 OFF로 명시 wrapping해야 하며, ON은 원 데이터/분할에서 NN을 새로 fit해야 한다. 새 wrapper의 바깥 mode 계약과 ON NN audit trained mode가 다르면 apply/load를 거절한다. checksum은 우발적 손상 검사이지 악의적 작성자 인증은 아니다.

## 실제 실행과 표적 결과

작은 표적 선행:

`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase_models.py -k small`

실제 **2 passed, 22 deselected in 2.31s**.

신규 표적과 필요한 native OFF 저장/추론 접점만 최종 1회:

`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase_models.py tests/test_carrier.py::test_v_ix_frozen_apply_common_mask_and_nonpickle_roundtrip tests/test_dvr.py::test_six_models_frozen_teacher_free_common_mask_archive`

실제 **28 passed in 5.56s**. 기존 helper/ii 테스트 수나 선행 표적을 합산하지 않았다. 새 wrapper 표적26개와 native OFF 접점2개이며 전체 suite는 아니다. 모드/저장/누수/통계 동결/원점 bias/현재0 기억비영/상대복소 좌표/두 dtype 회전/원 raw memory와 filter support/기존 hard route/한도 failclosed를 포함했다.

`.venv/bin/python execute_phase_models_notebook.py`는 **새 전용 notebook만 fresh Unix IPC kernel에서 code cell2개 실행, exit0, cell error0**였다. 실행 결과 notebook은 `artifacts/phase-models/phase_models.executed.ipynb`에 있다. 기존 notebook은 실행하지 않았다.

## 고정 작은 실험의 실제 수치

8개 synthetic waveform, 각512샘플, data seed73, 기존 grouped split19/train subsplit23, carrier NN seed41/DVR NN seed61, hidden4, 최대3 epoch, patience2, 기존 lr=.01을 고정했다. ON/OFF별 새 NN 학습 외에 성능 기반 설정 재시도/seed sweep/grid는 없다. 학습 mode/epoch는 test로 선택하지 않았다. 짧은 예산이라 direct NN들의 teacher 재현도가 낮은 결과도 그대로 보존했다.

모든 비교는 각 validation/test 파형의 **동일한 원 index `[130,384)` 254행**, 같은 teacher, 같은 동결 front/route를 사용했다. 아래는 test 분할의 error/teacher energy를 모아 계산한 synthetic drive 재현 NMSE이며 dB 평균이 아니다.

| 경로 | baseline 종류 | baseline dB | OFF dB | ON dB |
|---|---|---:|---:|---:|
| v | 동일 per-carrier GMP 합성 | -27.683672167158612 | -27.683672167158612 | -27.673390563296657 |
| ix | filters-only | -16.959538554494845 | -0.5168918707478084 | -0.45408049762201247 |
| iii | 동일 d front | -43.00498469961887 | -43.320465805822735 | -43.037601528701764 |
| iv | 동일 i front | -37.250990743066545 | -37.349964141566744 | -37.28848998791745 |
| vii | 동일 vi front | -37.07996740010645 | -37.223000114858834 | -37.1533563724859 |
| x | raw x identity, direct expert 경로라 bypass 없음 | -16.95954999217625 | -0.44944237408640464 | -0.33169272502741776 |

**이번 고정 test에서 ON은 여섯 경로 모두 OFF보다 나빴다.** ix/x는 짧은3 epoch에서 baseline보다도 훨씬 낮은 재현도를 보였으며 완전 학습된 성능이라고 포장하지 않는다. 위상 좌표계의 수치 계약 검증과 teacher 재현 개선은 별개다. teacher에 conj 항 등이 있어 물리적 U(1) 가정과 일치하지 않을 수도 있다. 결과를 보고 mode/epoch/구조를 test 기반으로 바꾸지 않았다.

Validation 선택 epoch: carrier OFF v=0, ix 각3; ON v=1, ix 각3. DVR OFF iii/iv/vii 및 expert0/1/2 모두3; ON iii=1, iv/vii 및 expert0/1/2 모두3이다. OFF v는 epoch0 zero delta를 선택했으므로 해당 OFF 출력이 등변적이지 않아야 한다는 식의 주장을 하지 않는다.

원 raw IQ bytes 불변, ON/OFF front 계수 hash 동일, DVR knots/route boundary 불변, nonpickle 저장/복원 exact를 확인했다. 공통 peak3/RMS2 digital 한도로 반환 비교 후보의 한도 위반은0이었다. 각 파형/모델의 peak·RMS·PAPR는 verification.json의 safety 필드에 실제 값으로 저장했다. 이 한도는 RF volts/watts/dBm 검증이 아니다.

### 같은 fitted ON state, stable anchor 공통 회전

θ=.73,-1.7,+π를 두 raw input dtype에서 검사했다. 이 표의 모든 경로에서 anchor 변경은0이었다. complex64 허용오차3e-7, complex128 허용오차1e-12를 사용했다.

| 경로 | complex64 최대 output 등변 절대오차 | complex128 최대 output 등변 절대오차 |
|---|---:|---:|
| v | 5.3410630516504916e-09 | 6.834017936133213e-17 |
| ix | 7.974873836098292e-10 | 8.182674270850422e-18 |
| iii | 1.1776904981501827e-08 | 6.206335383118183e-17 |
| iv | 1.1449873920466962e-08 | 6.206335383118183e-17 |
| vii | 7.971201180347628e-09 | 6.912960113878106e-17 |
| x | 1.455834761979852e-09 | 7.672597805774792e-18 |

같은 시험의 OFF complex128 오차는 v의 zero-delta 예외를 제외하면 ix `0.009170158314988002`, iii `0.00010884187952984243`, iv `0.0001404300127445604`, vii `0.00017702228174044858`, x `0.019430152527225606`이었다. OFF가 항상 비등변이라는 일반 주장 대신 이 실제 checkpoint의 결과만 보고한다.

### 현재0/기억비영과 origin

원 raw n=285를0으로 바꾸고 나머지 완전 유효 기억은 유지했다. v/iii/iv/vii의 full-support anchor index는55, x는 과거 index1이었다. ix는 analyzed channel 기준 index `[0,1]`이었으며 raw 현재0과 필터 출력 현재0은 같은 조건이 아님을 구분한다. 모든 경로의 실제 출력은 비영이었다. 예를 들어 x 출력은 `-0.002065488842024575 - 1.1957178595558231e-05j`였다. 단일 채널 현재0/과거nonzero companion 시험에서도 과거 q와 비영 복원을 확인했다.

각 모델에 비영 NN bias를 주입한 complete origin의 최대 output은 모두 정확히0이었다. 이 origin branch는 외부 미지 상태가 없는 현재 finite 모델에만 적용된다.

### near-tie에서 실제 학습 output의 차이

고정 진폭.09의 in-band +180kHz tone에 θ=.31,.73,-1.7,+π를 적용해 크기 동률/근접동률로 잘못 조건화된 anchor를 별도 스트레스 측정했다. 새로운 학습/성능 sweep이 아니다. 아래는 complex128의 실제 결과이며 complex64 전체 결과도 verification.json에 있다.

| 경로 | anchor 변경 / context-row-angle 비교 | 실제 fitted output 등변 최대 차이 |
|---|---:|---:|
| v | 817 / 1016 | 0.000143828744723313 |
| ix | 551 / 3064 | 0.001708652804062657 |
| iii | 817 / 1016 | 3.567655897748727e-05 |
| iv | 817 / 1016 | 7.491378349731118e-05 |
| vii | 817 / 1016 | 0.00013713817792808738 |
| x | 263 / 1016 | 0.007347997669596411 |

ix는 합성 전 두 채널의 더 넓은 유효 행을 센 값이라 다른 경로와 분모가 다르다. 낮은 에너지의 다른 채널 누설/반올림 방향도 NN 좌표에 영향을 줄 수 있다. lowenergy 진단은 이런 한계를 알리며 자동 억제하지 않는다.

같은 실제 checkpoint에서 한 raw tap의 진폭 eta=-1e-4→+1e-4를 교차시키자 v/iii/iv/vii/x anchor는 `[1→0]`, ix 두 채널도 `[1,1]→[0,0]`으로 바뀌었다. output jump는 v `8.128767585305845e-05`, ix `3.3763494697353335e-05`, iii `3.09830024127904e-05`, iv `5.86015054863048e-05`, vii `0.00011395477299933446`, x `0.007347755568598665`였다. 실제 input perturbation과 front 변화도 포함한 진단이지 순수한 anchor-only 모델 오차라고 분리 주장하지 않는다.

**정확동률 결정성은 연속성이나 유한정밀도 전영역 등변성을 보장하지 않는다.** stable anchor의 작은 오차를 이 스트레스로 일반화하지 않는다. x의 hard route 경계도 별도 불연속 원인이며 smoothing/route 변경으로 숨기지 않았다.

## 실행 evidence와 candidate SHA

실제 evidence 디렉터리:

`/home/orca/projects/dpd-comparison/artifacts/phase-models/notebook-runs/a3c8d1aabddd4b70b5907315e4997265`

여기에 carrier/dvr × ON/OFF 각각의 outer/model archives, carrier GMP companions, manifest/training audit, settings/split, synthetic raw NPZ, 동일 행 comparison NPZ, verification.json이 있다. 모든 실제 가중치/통계/앞단을 저장했으며 config-only 대체물이 아니다. 신규 source, 실행 notebook, 모든 candidate/weight companion, verification 및 이 보고서 checksum은 `artifacts/phase-models/SHA256SUMS`에 기록하고 실제 검증한다.

주요 실제 SHA256:

| 파일 | SHA256 |
|---|---|
| phase_models.py | 9b50f4b0fd8d5fd27dff800b351f747e47655103a164d074f9bec543213c822e |
| tests/test_phase_models.py | ea017bd72d28a8def68e746d7564f5deb68cbc958aeb9d1e45f04a52917041ef |
| carrier ON outer archive | 779a78e8b7bee9080215b613dddac4c88015d115a5f73aa27362a3cebd992d55 |
| carrier ON actual NN archive | 9d9e75ae758f348a27b13e6acd3371adad78d3818d5054593cc17837dffc01f0 |
| DVR ON outer archive | 9667384c3f57e7089ac70f6df22ee1849bde064d6a59c797397cade9a309c4a1 |
| DVR ON actual NN/front archive | 5c3ba6f971b8e0f8dacc1d660f1e0ee5535138c8a177029934212f7aba665888 |
| verification.json | de5f1b052bfe96cb1278d9ae709c74881bccd81113dec897a9fc1a02b2a08c62 |

## 아직 통합하지 않은 경계

이번 완료는 기존 finite synthetic v/ix/iii/iv/vii/x NN에 대한 실제 phase fit/apply/archive 옵션과 제한된 검증이다. 기존 ii 통합도 별도 파일로 보존했다. 원 논문 DVR 재구성, 실제 xorg/PA/ILC teacher, RF 실증, 외부 recurrent/filter state의 좌표 전이, cross-carrier complex NN context의 개별 q 확장, zero-lookahead streaming 변환, 학습 성능 보장, 사용자 기존 archive 자동 migration, 모든 notebook/모델 전체 회귀검증은 하지 않았다. 이 경계를 실제 NN 통합 완료와 혼동하지 않는다.
