# 공통 정수·소수샘플 지연 / 상수 복소 gain 정렬 검증 보고

## 완료 범위와 후보

확인한 대상은 host `ubuntu-4gb-hell1-6`, `/home/orca/projects/dpd-comparison`이다. 기존 `alignment.py`, manifest/API, `tests/test_alignment.py`, 이전 보고서, 해당 notebook/실행기, `IQRecord` 및 metrics 계약을 먼저 읽고 **고정 fractional-delay 정렬 v2**를 추가했다. 기존 정수 v1 API와 구형 JSON을 지원한다.

변경 소스는 `alignment.py`, `alignment.ipynb`, 새 `tests/test_alignment_fractional.py`, 본 보고서다. 기존 `tests/test_alignment.py`와 `execute_alignment_notebook.py`는 수정하지 않았다. ILC/Model A 및 `data_contract.py`, `metrics.py` 등 다른 production은 수정하지 않았다. 이전 보고서의 정수 전용 한계는 본 보고서로 대체하며, 이전 정수 실행 증거는 기존 artifacts에 그대로 남아 있다.

**최종 정렬 전용 테스트: 59 passed in 6.76s. 해당 alignment notebook만 fresh Unix IPC kernel에서 코드 셀 3개 실행 성공.** 전체 suite, ILC/Model A notebook, 다른 모델/성능 sweep/실제 xorg 학습·교사/장비/설치/외부 네트워크/git/하위 worker는 실행하지 않았다. Git commit SHA가 아니라 아래 실제 파일 SHA256을 후보 식별자로 사용한다.

## API와 고정 calibration 정책

- `fit_calibration`의 기존 인자에 `fractional_bandwidth=None`을 추가했다. 생략하면 기존 정수 `fixed-integer-complex-v1` 경로다. 명시적인 `0 < fractional_bandwidth <= 0.30`이면 `fixed-fractional-complex-v2`다. 단위는 Hz가 아니라 **cycles/sample의 양측 절댓값 대역 상한**이다.
- `basis`는 `calibration` 또는 `train`만 허용한다. validation/test별 목표에 맞춰 fitting하는 API는 없다. 호출자가 데이터 partition을 사실대로 선언해야 한다는 기존 한계는 유지된다.
- 명시 pilot `[a,b)`와 양 끝 포함 **정수** 탐색 범위 `(lo,hi)`를 받는다. v2에서는 실수 지연을 그 범위 안에서 탐색한다. 기존처럼 소수형 allowed_lags를 암묵적으로 반올림하지 않고 거부한다.
- 모든 지연 후보는 같은 reference pilot을 사용한다. v2에서는 모든 탐색 후보의 FIR 문맥까지 관측 valid interval 안에 있어야 한다: `[a+lo-32,b+hi+32)` 전체가 실제 데이터여야 한다. 참조 pilot 밖 IQ와 관측의 탐색+필터 문맥 밖 IQ는 추정 통계에 들어가지 않는다.
- 정수 normalized correlation 점수를 모두 보존하고, 전체 범위를 **1/8 sample grid**로 확인한 뒤 모든 발견된 국소 최소 basin을 golden-section으로 refine한다. 목적함수는 `sum|y_interpolated-g*x|² / sum|y_interpolated|²`, `g=vdot(x,y_interpolated)/vdot(x,x)`다. 단지 정수 최고점 하나만 선택해 소수 peak를 놓치는 방식은 아니다.
- golden bracket 폭은 **1e-7 sample**이다. 이는 수치 최적화 종료조건이지 물리 추정 정확도 보증이 아니다. 실제 검증에서 지연 오차 허용치는 2e-5 sample, 잔여지연 허용치는 3e-5 sample로 별도 설정했다.
- 최소 상관 0.999, peak 모호성 tolerance 1e-10, 최소 gain 1e-8, 최소 공통 길이 64를 notebook에서 명시한다. separated peak(0.25 sample 초과 거리)의 상관 차이가 tolerance 이하면 거부한다. 상수/tone/반복 pilot 자기상관 거부도 유지한다.
- 최적점이 탐색 양끝의 **1e-4 sample 이내**면 v2는 거부한다. true delay가 범위 밖일 가능성을 경계에서 조용히 허용하지 않는다. 다만 유한 noisy/arbitrary 신호에서 alias peak가 범위 안에 생기는 모든 경우를 증명적으로 배제하는 기능은 아니다.

## 지연·위상 부호와 실제 보간

시간 부호는 `y_continuous(n+d)=g*x_continuous(n)`, 즉 생성식 `y[n]=g*x_continuous(n-d)`다. **양수 d는 관측이 늦음**이다.

정수/소수 분해는 `m=floor(d+0.5)`, `u=d-m`, `-0.5 <= u < 0.5`로 고정했다. 예를 들어 -0.4는 `(m,u)=(0,-0.4)`, -2.4는 `(-2,-0.4)`다. IQRecord의 `delay_samples`는 제거한 전체 실수 d, `phase_rad=arg(1/g)`, `applied_gain=abs(1/g)`다.

v2 보간/보정식:

`corrected[n] = sum(k=-32..32, h_u[k] * raw_observed[n+m+k]) / g`

`h_u[k] = sinc(u-k) * Kaiser65_beta8.6[k] / sum(weights)`.

- **65 tap, Kaiser beta=8.6, DC 정규화 windowed sinc**를 선택했다. 단순 선형보간의 대역별 amplitude droop를 전대역 정밀도로 오인하지 않도록, 실제 FIR 응답을 직접 검사하는 구성을 택했다. 65 tap은 이번 작은 bandlimited 합성 기준에서 아래 오차 한계를 통과한 고정 설정이지 최소 tap 수의 최적화 결과가 아니다.
- 오프라인 비인과 보간으로, 각 출력의 관측 중심 양쪽 **32개 실제 문맥 표본**이 필요하다. 동일 연산을 causal하게 옮기려면 추가 lookahead/latency 32 samples가 필요하다. 별도 streaming 구현/실시간 성능을 주장하지 않는다.
- `apply`는 frozen manifest만 사용한다. test target 오차로 d/g를 재추정하지 않는다. target을 20배 바꾸어도 적용된 observation IQ는 byte-equivalent하고, 기존 NMSE는 큰 오차를 그대로 반환하는 테스트를 통과했다.
- 지원 rate/길이는 기존처럼 calibration과 동일해야 한다. 다른 rate나 record 길이를 암묵적으로 resample하지 않는다. 입력 provenance는 기존처럼 mock만 실행 가능하다.

## 유한 문맥과 공통 유효마스크

관측 valid interval `[ys,ye)`, reference/drive의 valid interval을 각각 `[xs,xe)`, `[ds,de)`라 할 때:

- `a=max(xs,ds,ys-m+32)`
- `b=min(xe,de,ye-m-32)`
- reference/drive는 `[a,b)`를 crop한다.
- 관측 보간은 실제 support `[a+m-32,b+m+32)`만 사용한다. 마지막 출력 `b-1`의 마지막 tap까지 관측 valid interval 안이다.
- 세 출력 record의 valid interval은 공통 `[0,b-a)`다. audit의 `common_valid_mask`는 contiguous half-open representation으로 원 참조 구간/출력 구간을 기록한다. manifest에는 실제 데이터 교집합 mask 정책을 고정한다.
- `observation_interval`은 v2에서 **보간 tap 전체가 읽은 raw support**다. 보간 중심 정수 구간 `observation_center_interval`, 이상적인 실수 좌표 `ideal_observation_coordinates`도 따로 저장한다. v1의 observation_interval 의미/값은 그대로다.
- **FFT circular shift, finite-record 주기 연장, zero-filled 평가 표본을 사용하지 않는다.** FFT는 오직 아래 대역 품질 검사에만 쓰며 IQ 생성/이동을 하지 않는다. 관측의 context edge는 보간의 입력으로 사용할 뿐, 문맥 없는 보정 출력으로 점수화하지 않는다.
- 각 입력 valid interval을 다르게 제한하고, invalid edge에 `999+111j`류 값을 넣은 회귀도 통과했다. 문맥이 부족하면 crop된 공통 길이를 확인하고 거부한다.

## 지원 대역과 실제 응답 측정

선택한 각 fractional manifest에서 `|f| <= declared_bandwidth`의 **4097개 선형 주파수 grid**로 FIR 응답 `H(f)`를 계산하고, 이상적인 advance `exp(+j*2*pi*f*u)`를 제거해 다음을 저장한다.

- amplitude 오차: `max ||H|-1|`, 허용치 **5e-5** (linear ratio).
- phase 오차: `max |arg(H*exp(-j*2*pi*f*u))|`, 허용치 **5e-5 rad**.
- 지원 상한: **|f| <= 0.30 cycles/sample**. 1 MHz 예제에서 -300 kHz부터 +300 kHz까지다. Nyquist 전대역 지원을 주장하지 않는다.

추가 작은 응답 회귀는 fraction `linspace(-0.5,0.5,17,endpoint=False)`에서 같은 주파수 grid를 검사했다. 실제 최악값은 amplitude **9.021744689308164e-06**, phase **7.945252043783469e-06 rad**다. 이는 해당 grid에서의 측정값이며 연속적인 모든 fraction/주파수에 대한 수학적 최대오차 증명은 아니다. 새 manifest는 그 선택된 u에서 응답을 재검사하고, JSON load 시에도 설정/저장된 응답 오차의 일치를 검증한다.

fit에서는 reference pilot 및 모든 탐색/FIR 관측 문맥, apply에서는 실제 사용 관측 문맥의 **finite-record Hann FFT out-of-band energy fraction <= 1e-3**를 검사한다. 이는 대역 선언을 대신하는 증명이 아니라 unsupported 신호를 거르는 품질 gate다. 유한 길이의 spectral leakage 때문에 경계 가까운 실제 대역제한 신호도 거부될 수 있다. 예제의 실제 생성 대역은 **|f| <= 0.27**로 0.30 gate와 guard를 둔다. 임의 신호에 대한 strict bandwidth 검증, RF 주파수 응답 equalization이나 선형보간 전대역 보장은 없다.

## Manifest / audit / 저장 및 기존 metrics 연결

frozen manifest에 calibration 원본 ID/source/rate/길이, pilot/허용지연, 모든 정수 lag 점수, 전체 d와 m/u, g, 단위/기준면, target gain, quality threshold, version, 보간법/taps/beta, 수치 지연 tolerance, 응답 tolerance/실측값/grid 개수, 허용 대역, 대역 gate threshold, grid/golden estimator와 경계 margin, 공통 mask 정책을 저장한다.

각 apply audit는 manifest 전체와 실제 crop/support/mask, 원본 ID/path/format/unit/plane/valid interval/history, g 및 실제 correction을 보존한다. v2에서는 **65개 실제 계수**, offsets -32..32, 정수/소수 분해, 32-sample context/latency, 해당 응답 측정, observation out-of-band fraction까지 기록한다. normalization history와 새 corresponding_drive_id를 연결한다. RF 송신 scaling과는 다른 오프라인 reference-plane 변환이다.

기존 `metrics.nmse` / `ComparisonSpec`를 수정 없이 직접 호출했다. metrics 자체의 delay/gain fitting은 없고, 모든 결과에서 `gain_fit=False`다. reference/drive는 gain 변환하지 않고 observation만 명시된 reference unit/plane으로 변환한다. raw IQ bytes 및 전체 metadata는 유지한다.

manifest JSON roundtrip, raw/aligned NPZ와 metadata JSON 재읽기 및 **IQRecord 재구성**을 notebook에서 실제 검증했다. 원래 v1 필드만 가진 JSON(신규 필드 없음)도 load/apply 가능함을 회귀로 검증했다. v1은 integer direct slicing으로 기존 exact 성질을 유지하고 v2 FIR 문맥을 강제하지 않는다.

## TDD와 최종 실행 증거

1. 새 fractional 표적 테스트를 먼저 작성·실행: `interpolation_response` 미구현으로 collection 실패한 실제 RED 로그를 보존했다.
2. 구현 후 fractional 표적 회귀: **21 passed in 6.50s**. 이후 legacy v1 JSON, nontrivial valid mask/poisoned edge, train/test partition 회귀를 추가했다.
3. 최종 affected integer/frac alignment tests를 함께 **1회** 실행: **59 passed in 6.76s**.
4. 해당 alignment notebook만 fresh IPC kernel에서 1회 실행 성공. 다른 notebook은 실행하지 않았다.

명령:

- `OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_alignment_fractional.py -q --basetemp=artifacts/alignment/fractional-red --junitxml=artifacts/alignment/fractional-red.xml`
- `OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_alignment_fractional.py -q --basetemp=artifacts/alignment/fractional-green --junitxml=artifacts/alignment/fractional-green.xml`
- `OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest tests/test_alignment.py tests/test_alignment_fractional.py -q --basetemp=artifacts/alignment/fractional-final-tests --junitxml=artifacts/alignment/fractional-final.xml`
- `OPENBLAS_NUM_THREADS=1 .venv/bin/python execute_alignment_notebook.py`

첫 RED 명령은 실제로 thread 환경변수 없이 실행했다. 표준출력/오류는 각각 `artifacts/alignment/fractional-{red,green,final}.txt`, JUnit은 같은 stem의 `.xml`에 있다. notebook 출력은 `artifacts/alignment/fractional-notebook.stdout.txt`, 실행 완료 파일은 `artifacts/alignment/alignment.executed.ipynb`다.

거부 회귀는 unsupported 선언 대역/실제 wideband, 부족한 pilot/FIR/apply 문맥, 탐색 경계/범위 밖, 모호 tone pilot, 낮은 상관, NaN, 변조된 manifest 설정/NaN, test/validation fitting을 포함한다. 기존 integer 테스트는 반복/peak tie, unit/plane/drive ID/rate/길이/이중 적용/zero energy/near-zero gain 및 raw 보존도 그대로 확인한다.

## 독립 합성 기준과 정확한 실제 결과

생성은 `x_continuous(t)=sum(c[k]*exp(2j*pi*f[k]*t))`의 직접 해석식이다. 보간기나 estimator inverse를 이용하지 않으므로 같은 구현의 오류가 생성/보정 사이에서 상쇄되는 기준이 아니다. 각 파형은 21 tone이고 ±0.27 endpoint 및 seed별 불규칙 주파수/phase를 포함한다. unit test의 두 calibration seed, notebook의 calibration/validation/test seed **7/8/29**로 서로 다른 multitone을 검사했다. 캡처 길이는 768, rate는 1 MHz, g는 `1.7*exp(0.4j)`, pilot `[96,672)`, 허용지연 `[-5,5]`다.

**유한 reference record 밖의 생성 문맥을 사용한 사실을 명시한다.** 저장한 reference integer samples는 `[0,768)`지만 생성 기준의 analytic context envelope는 `[-8,776]`이다. 예를 들어 d=0.25의 관측 생성에 필요한 참조 실수 좌표는 `[-0.25,766.75]`, d=-2.4에서는 `[2.4,769.4]`다. 이는 실제 finite record를 주기/zero 연장한 것이 아니라 별도로 정의한 continuous-time 기준이다. 각 raw history 및 `*-generating-context.json`에 그 사실과 정확한 좌표를 저장했고 `*-generating-spectrum.npz`에는 주파수/복소 계수를 보존했다. apply는 이 생성 문맥을 입력받지 않고 캡처된 observation의 실제 FIR 문맥만 쓴다.

아래는 notebook의 실제 **test** 결과다. 잔여지연은 알려진 tone basis의 LS 계수 phase-vs-frequency 기울기로 **검증용으로만** 추출했으며 apply나 NMSE에 피드백하지 않았다.

| known d | 추정 d (sample) | test 잔여지연 (sample) | test NMSE dB | test 최대 phase 오차 rad | test 최대 amplitude 오차 |
|---|---|---|---|---|---|
| 0.25 | 0.24999891896081433 | 9.15100290599353e-07 | -110.39497027795883 | 5.676041103111006e-06 | 1.7505548333129894e-06 |
| -0.4 | -0.3999987980254518 | -1.0792280718021695e-06 | -107.93989225027693 | 7.240415542788105e-06 | 3.530881038660283e-06 |
| 3.25 | 3.2499989189608143 | 9.151002905317753e-07 | -110.39332355609695 | 5.676041104046905e-06 | 1.7505548344232125e-06 |
| -2.4 | -2.399998798025452 | -1.0792280714784972e-06 | -107.92321025937528 | 7.2404155417015115e-06 | 3.5308810384382383e-06 |

0.25의 추정오차는 -1.0810391856685975e-06 sample, -0.4는 +1.2019745482261257e-06 sample이다. 정수 혼합 case도 verification JSON에 전체 정밀도로 저장했다. relative complex gain 오차는 각각 9.279369185890106e-07 및 1.3067817244902831e-06이며, 혼합 case도 같은 수준이다. validation의 결과도 같은 JSON에 남겨 두었다.

각 case의 유효 출력은 **704 samples**다. d=0.25/-0.4는 참조 `[32,736)`, d=3.25는 `[29,733)`, d=-2.4는 `[34,738)`이고 사용한 관측 support는 모두 `[0,768)`다. 본 NMSE는 잡음 없는 알려진 합성 변환의 수치 검증이지 PA/모델 성능이 아니다.

실제 산출물 기준 디렉터리:

`/home/orca/projects/dpd-comparison/artifacts/alignment/fractional-notebook-runs/b4e480c96a34422b87f6bb2b22da47e5/`

- `verification.json`: 전체 결과와 응답 grid 측정.
- `case-0`부터 `case-3`: 각 고정 `manifest.json`, validation/test `*-application.json`, raw/aligned `*.npz`와 metadata JSON, 생성 context/spectrum.
- 실제 notebook 안에서 위 raw/aligned 파일을 재읽고 재구성했다. 완료 후 case-0 manifest/application, case-3 생성 context를 도구로 다시 읽어 선언/실제 구간을 확인했다.

## 후보 SHA256 및 변경하지 않은 경계

실제 `sha256sum` 출력: `/home/orca/projects/dpd-comparison/artifacts/alignment/fractional-candidate.sha256`.

- `alignment.py`: `2df625b1b31f767e13ce606ac112c95cd93df96d67dcaf8bd11c45f28b2d33d6`
- 새 `tests/test_alignment_fractional.py`: `614f53c3e7d1c5da08823989b82cf7aef71440d2bd2c22bd248a224aa8357922`
- `alignment.ipynb`: `207dcc34f7eb0bada51dd405057e01d27976c6b9b62d27ebaf953aac5aa11276`
- 미변경 `tests/test_alignment.py`: `4ebfdb29227ff575ce0663fa40cb69ad4d5afe54515298caf179cbad6abf62cd`
- 미변경 `execute_alignment_notebook.py`: `06ff23b8b850af2026bd98482ecfbedbe8f792cc522b68842e5422eb3733fb89`

미변경 `ilc.py` SHA는 이전 보고서와 동일한 `459ef0f228069189b4ec02332d9a7a9ec50fabd831c05e545a9a6d6e6afec2cb`다. `model_a.py`, `data_contract.py`, `metrics.py`도 수정하지 않았다. ILC의 identity-only 경계를 확대하거나 새 정렬 결과를 강제로 넣지 않았다.

**남은 한계:** CFO, clock drift, sample-rate resampling, frequency-dependent RF correction은 미구현이다. mock/동일 rate·길이/고정 상수지연·복소 gain/명시 bandlimited calibration 문맥에 한정한다. 선언 대역과 noise/pilot 식별성은 유한 품질 gate만으로 인증할 수 없고, 탐색 grid는 임의 adversarial 신호의 모든 국소 peak를 증명적으로 보장하지 않는다. 실측 calibration, 실제 PA/teacher, 다른 모델 및 전체 10종 비교 완료를 주장하지 않는다.
