# Phase Normalize 독립 helper 구현 보고서

## 완료 범위와 미완료 범위

**독립 helper 구현 및 표적 검증 완료. 실제 NN 모델 통합은 미완료이며 이번 작업 범위 밖이다.**

연구 계약 `/home/openclaw/.orca/bots/dpd/dpd-phase-normalize-contract.md` 58행 전체를 검토하고 구현을 수정했다. **초기 후보의 nearzero inactive/zero 정책과 tolerance 동률 정책은 폐기했다.** 아래는 수정 후 계약과 실제 재검증 결과다. 문서 검토 자체를 수치 검증으로 세지 않았다.

작성한 파일은 `phase_normalize.py`, `tests/test_phase_normalize.py`, 이 보고서 및 `artifacts/phase-normalize/` 아래뿐이다. 기존 residual/carrier/model_a/ILC/alignment/노트북/manifest/README/공용코드는 변경하지 않았다. 다른 worker의 v/ix 구현과 결합하지 않았다. 패키지 설치, git, 네트워크, 전체 suite, 기존 notebook 재실행, RF/장비/전원 작업을 하지 않았다.

## 수학 및 인터페이스 계약

- `PhaseNormalizeConfig`: 기본 `enabled=False`, `zero_threshold=0`, `zero_response_assumed=False`; `amplitude_units`를 명시한다. config와 결과의 `audit()`는 JSON serializable이다.
- `normalize_phase(history, *, config, u0=None, label=None, related=None, state=None, valid_mask=None)`: complex64/128 `[B,L]` 또는 `[B,C,L]` 입력이며 B=0은 허용한다. 채널 축과 탭 축은 비어 있으면 안 된다. C flatten 순서는 호출자가 고정한 채널 순서, 각 채널 안에서 지연0부터 증가하는 순이다. 채널 ID manifest 작성 자체는 이번 범위 밖이다.
- anchor는 **raw 입력 history만** 보고 선택한다. u0/label/teacher/관측/loss mask/다른 행/미래 입력은 anchor 선택에 참여하지 않는다. u0/related/state는 allzero-history ON 유효성 판정에만 추가로 관여한다. 교사 결측의 loss mask는 이 함수 인자가 아니며 호출자가 학습 시 별도로 처리해야 한다.
- 각 행의 최대 진폭 비영점 anchor에서 수학적으로 `q=anchor/abs(anchor)`를 계산한다. 모든 history 채널·탭과 동반 u0/label/related/state에 **동일한** `conj(q)`를 곱한다. 동반 배열은 `[B]` 또는 `[B,...]`이고 history와 같은 complex dtype이어야 한다.
- `state`는 **공통 위상에서 한 번 회전하는 복소 등변 상태**만 뜻한다. 일반 RNN hidden의 변환 법칙, 상태 유지/전이/리셋은 구현하지 않았다. 누락된 관련 상태를 자동 발견할 수 없으므로 호출자가 전체 유효 기억·관련 구동·상태를 빠짐없이 제공해야 한다.
- `encode_target(t,u0_raw,context)`는 원 좌표에서 `r=t-u0_raw`를 만든 뒤 같은 conj(q)로 회전한다. u0는 normalize 시 선언한 값과 일치해야 한다. `restore_phase(delta,context)`는 **복원 delta만** 반환한다. 호출자는 `u0_raw + restored_delta`를 정확히 한 번 계산한다. 합 전체에 q를 다시 곱하지 않는다. label 인자는 단순 복소 동반값 회전이며 잔차 생성은 encode_target의 책임이다.
- `pack_iq`/`unpack_iq`는 경계에서만 `[...,2]=(I,Q)`를 만든다. complex64↔float32, complex128↔float64이며 dtype/shape 혼용은 거절한다. history/u0/label/related/state/q/복원 delta의 dtype은 보존하고 anchor_mag 진단만 float64다. phasor와 회전 내부 계산은 complex128로 수행한 뒤 원 dtype으로 반환한다.
- raw IQRecord, 원본 배열, 진폭을 normalize하지 않는다. 탭마다 다른 위상을 제거하지 않는다. 수치적으로 안정적인 anchor 비교 및 phasor 계산을 위한 내부 행별 scale만 사용하며 반환 history의 진폭에는 적용하지 않는다. 분모 epsilon, clipping, 임의 gain 변경은 없다.
- 시간 정렬, record 전체 상수 phase 정렬, CFO 보정, phase unwrap과는 다른 **행별 복소 좌표계 변경**이다.

## 0 / lowenergy / invalid / off 정책

1. 현재 샘플이 0이어도 과거 최대 탭이 비영이면 그 탭을 anchor로 사용한다. 낮은 진폭이라는 이유로 지연 잔차를 차단하지 않는다.
2. `lowenergy = valid & (maximum <= zero_threshold)`는 **진단만**이다. 비영 최대값은 threshold 이하라도 계속 비영 anchor로 q를 계산한다. q=1 저진폭 fallback, lowenergy zero gate, epsilon/RMS/진폭 나눗셈은 없다.
3. threshold는 입력 IQ와 같은 **진폭 단위**이며 전력/dB/RMS 비율이 아니다. 양의 값을 쓰려면 훈련 분할에서 근거를 정하고 동결하는 것이 호출자 책임이다. helper는 추정하지 않는다. 예제는 digital_arbitrary 단위에서 1e-12를 사용한다. IQRecord 단위/기준면 및 채널간 비교 가능성도 호출자가 확인해야 한다.
4. 유효 history가 정확히 모두0이고 관련 u0/related/state도 모두0이며 **zero_response_assumed=True**일 때만 복원 delta를 정확히0으로 강제한다. q=1, anchor_index=-1은 저장용 표식이다. 비영 NN bias도 이 분기에서 차단한다. 기본 zero_response_assumed=False에서 원점은 ON 무효다. 이 가정은 완전한 유효 기억과 영입력 영응답을 호출자가 확인했다는 선언이다.
5. history0인데 u0/related/state 중 하나라도 비영이면 ON `valid_mask=False`, 사유 `zero_history_with_nonzero_related_context`이다. 단순 q1 NN 계산이나 delta0으로 대체하지 않는다. 복원 함수는 invalid 행을 포함한 ON context를 명시적으로 거절한다.
6. supplied valid_mask=False는 전체 의존성 support 무효를 뜻한다. invalid 행은 q=1/index=-1/anchor_mag=NaN, JSON에서는 null이며 NN/loss/예측 사용에서 제외해야 한다. `allzero`는 support가 확인된 raw history 자체의 정확한 영 진단이라 hidden-context conflict로 최종 invalid가 되어도 True를 유지할 수 있다. lowenergy는 최종 valid 행에만 True다.
7. `active_mask`는 ON의 valid 비영 anchor 행이다. valid allzero 행은 active=False지만 위의 가정하에 delta0 복원이 가능하다. invalid 행은 반드시 제외하고 NN 실행용 배치를 다시 구성해야 한다. 현재 함수는 invalid 행들을 자동 slice하여 학습하지 않는다.
8. OFF는 입력/복소 동반값/역변환을 산술 없이 복사하여 dtype과 byte를 보존하고 q=1/index=-1이다. shape/dtype/유한값 및 support 진단은 유지한다. valid_mask가 False여도 기존 값의 exact identity를 깨지 않으며 zero gate를 하지 않는다. 반환 버퍼는 원본과 분리되고 normalize 결과는 read-only다.

## 동률 및 수치적 한계

- **계산된 최대 진폭의 정확동률은 첫 고정 flatten index**를 선택한다. tolerance로 near-tie를 병합하지 않는다. 내부 float64 scale/hypot 진폭 비교 자체도 유한 정밀도이므로 정확산술의 실수 진폭 순위와 달라질 수 있다.
- 안정된 anchor 테스트 허용오차: complex128은 3e-14, complex64 다채널/잔차/상대위상은 2e-6. 극소/극대 진폭은 abs=0, relative=2e-13(complex128), 2e-5(complex64)이다. 이는 출력 수치 허용오차이지 anchor 동률 허용구간이 아니다.
- 정확산술의 공통 U(1) 회전 증명과 달리, 부동소수점 near-tie에서는 회전 후 anchor가 달라질 수 있다. 실제 근접 동률 스트레스에서 큰 canonical 좌표/복원 bias 차이를 측정했다. **전영역 입력 불변성·출력 등변성·무조건 연속성을 보장하지 않는다.** 안정된 anchor 시험의 작은 오차를 near-tie로 일반화하지 않는다.
- 한 탭에만 작은 진폭 교란을 주어 순위를 뒤집으면 q가 1에서 j로 전환되고 고정 canonical bias의 원좌표 출력이 점프하는 것을 두 dtype에서 검사했다. 이 방식은 phase 추적기/잡음 제거기가 아니며 lowenergy에서 방향 잡음에 민감하다. lowenergy 진단은 그 한계를 알릴 뿐 억제 정책이 아니다.
- 모든 입력/동반값/예측은 유한 복소값이어야 한다. 비유한값은 명시적 ValueError이며 누락을 0으로 채우지 않는다. float64 진폭 표현 범위 밖은 invalid 사유를 남기며 dtype 표현 범위를 넘는 회전은 clipping 없이 ValueError이다. ±π는 angle/unwrap 없이 복소 phasor로 처리한다.

## 실제 IQRecord / valid / memory 계약

읽기만 한 실제 인터페이스는 `data_contract.py`의 IQRecord와 `dpd_common.py`의 validate_iq, `residual.py`의 causal history 구성이다. IQRecord는 1차원 유한 복소 IQ와 exclusive `valid_stop`, immutable snapshot을 가진다.

`record_history(record, *, taps, sample_mask=None)`는 순수하게 새 `HistoryBatch(history, sample_indices)`를 만든다. 첫 가능한 행은 `valid_start+taps-1`, 마지막은 `valid_stop-1`이다. 모든 탭이 유효 영역 안에 있어야 하며 circular indexing이나 zero padding을 하지 않는다. full-record boolean sample_mask가 있으면 모든 탭의 mask가 True인 행만 남긴다. 예를 들어 유효구간 `[2,11)`, taps=3, 샘플 6이 mask=False이면 출력 행은 `[4,5,9,10]`이다.

이 helper는 GMP/filter의 추가 memory나 split 누수 방지 guard를 추측하지 않는다. 호출자가 그 support mask를 제공하거나 이후 행 교집합을 만들어야 한다. 동반 u0/label도 동일한 sample_indices로 gather해야 한다. history가 지원하지 않는 행의 synthetic padding을 anchor로 사용해서는 안 된다.

## 실제 검증

1. 최초 후보 검증은 33 passed였으나 폐기된 정책의 결과이며 현재 계약 검증으로 간주하지 않는다.
2. 계약 수정 후 작은 핵심 표적을 먼저 실행했다: `-k 'zero_nearzero or origin_requires or multichannel or two_dtype_extreme'` → `7 passed, 35 deselected in 0.24s`.
3. threshold/교차채널/switch-noise 표적 추가 후 **수정판 새 모듈 전체 최종 실행은 1회** 수행했다.
   - 명령: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase_normalize.py`
   - 실제 결과: **`44 passed in 0.39s`**.
4. 작은 예제 및 near-tie 스트레스: `.venv/bin/python artifacts/phase-normalize/example.py`
   - 실제 exit code 0; `example_result.json` 생성 내용을 읽어 확인했다.

표적에는 두 dtype의 OFF byte identity, 진폭·탭/교차채널 상대위상 보존, active roundtrip, 안정된 anchor의 여러 θ 및 행별 θ 불변성/등변성, 현재0·과거nonzero, 원점 영응답 가정 및 관련 구동·상태 nonzero invalid 구별, nearzero 진단과 threshold 아래/일치/위, ±π, 정확동률 및 switch/noise, shape/dtype/NaN/Inf/config 오류, 원본 무변경, valid/memory/mask 구멍, teacher 독립성, raw bypass+복원 delta=t, 실수 IQ pack/unpack을 포함했다.

### 작은 실행 예제의 실제 값

- 첫 행 history `[0, 2j, 1]` → anchor index 1, q=j, canonical `[0, 2, -j]`.
- 첫 행 u0=3j → 3; label=-4j → -4; 복원 label=-4j.
- 두 번째 전체0 행은 u0도0이고 영응답 가정을 명시했으므로 q=1, 복원 delta=0이다. 반대로 history0/state=j 예제는 invalid이며 복원 호출에서 ValueError를 확인했다.
- history `[0,1e-20j]`, tau=1e-12는 lowenergy=True지만 **active=True, q=j**다.
- active roundtrip 최대 절대오차: `1.1443916996305594e-16`.
- 여러 θ 입력 불변성 최대 절대오차: `4.493761726848951e-16`.
- 복원 예측 등변성 최대 절대오차: `1.2412670766236366e-16`.
- 진폭 보존 최대 절대오차: `2.220446049250313e-16`.
- 원좌표 bypass+복원 delta의 target 오차: `2.7755575615628914e-17`.

### near-tie 회전 부동소수점 스트레스 실제 결과

고정 seed=20261208, dtype별 128행 × 64각도, 각 탭의 크기 차이는 해당 dtype eps 수준으로 구성했다. 안정 anchor 합격 기준과 **별도 진단**이다.

| dtype | 비교 수 | 회전 뒤 anchor 변경 수 | 최대 canonical 차이 | 복원 canonical bias 등변 오차 최대 |
|---|---:|---:|---:|---:|
| complex64 | 8192 | 687 | 1.9873746633529663 | 1.9873746633529663 |
| complex128 | 8192 | 1276 | 1.9999598786664752 | 1.9999598786664747 |

이 차이는 실제 유한정밀도 near-tie 한계이며 숨기지 않았다. 각 dtype의 eps에 맞춘 서로 다른 교란 규모이므로 두 변경 횟수만으로 dtype 우열을 비교하지 않는다. 측정된 고정 canonical bias는 NN 학습 결과가 아니다.

위 값은 synthetic helper 실행 결과이며 학습 성능/NMSE/ACLR/RF 개선 결과가 아니다.

## 파일 SHA-256

수정판 실제 `sha256sum` 값은 `artifacts/phase-normalize/SHA256SUMS`에 기록한다. helper, 테스트, 실행 예제, 실제 JSON 결과, validation 로그, 이 보고서까지 포함한다. 자기참조 방지를 위해 SHA256SUMS 자체는 제외한다. `sha256sum -c artifacts/phase-normalize/SHA256SUMS`로 검증한다.

## 남은 일

후속 모델 통합에서는 history gather→공통 q 적용→실수 IQ 경계 변환→NN→delta 복원→raw u0 합산 순서, active/valid mask 소비, 완전한 기억/상태와 영응답 가정, 저장 config와 채널 순서를 연결해야 한다. 현재우선→history fallback 비교군, 실제 carrier/v/ix/residual 결합, 상태 전이, ON/OFF별 학습/성능 비교 및 기존 파이프라인 회귀검증은 수행하지 않았고 helper 완료와 구분한다. 연구 계약의 물리적 등변성 가정(절대 LO/IQ 불균형/켤레항 등의 영향)도 helper 단독 시험으로 입증할 수 없다.
