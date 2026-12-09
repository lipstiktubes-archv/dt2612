# 공통 지표 / 시각화 API와 수치 규약

이번 단계는 독립 offline 지표와 plot 구현이다. 미확정 DPD 구조·ILC 갱신식, 실장비 제어/측정을 구현하지 않는다. 모든 결과의 `provenance`와 `method`를 함께 해석한다.

## 대응·유효 구간·정렬

- 입력은 `IQRecord`다. `nmse(target, observed, drive, comparison=ComparisonSpec(...))`는 서로 다른 target/drive/output ID와 명시적 `(start, stop)` 공통 유효 구간을 요구한다. stop은 exclusive이며 모든 관련 레코드의 선언된 valid 구간 안에 있어야 한다.
- 관측 출력을 사용하는 spectrum/AM/ACLR도 실제 대응 `drive`를 요구하고 기존 `output_eligibility`를 호출한다. 다른 구동 ID, 동작점/파형/캡처 또는 출처 불일치는 예외로 차단한다. `unevaluated` 원본을 지표로 채점하지 않는다. 원본 데이터의 진위와 ID 내용/고유성은 외부 데이터 등록 책임이다.
- sample rate와 공통 정렬 규칙/근거가 맞아야 한다. NMSE의 target/output은 단위·기준면·표적 선형 gain도 같아야 한다. 입력 배열은 이미 확정된 공통 규칙으로 정렬된 것이어야 한다. 이 함수들은 지연·위상·gain 보정이나 보간/resampling을 **적용하지 않는다**. 레코드 보정량/정규화 이력은 사용자가 실제 전처리와 일치하게 기록해야 한다.
- 시험 오차를 줄이는 모델별 gain/phase/time fitting은 없다. target은 이미 공통 출력 기준면의 목표 복소 IQ다. `target_linear_gain` 메타데이터를 다시 곱하지 않는다.

## NMSE

`metrics.nmse`:

```text
NMSE[dB] = 10 log10( sum |y[n]-target[n]|² / sum |target[n]|² )
```

동일 유효 구간을 쓴다. 완전 일치하면 `-inf` dB, 표적 에너지 0(또는 수치 underflow)이면 `unevaluated`, `nmse_db=None`와 이유를 반환한다. 입력/대응 오류와 연산 overflow는 `ValueError`로 거부하며 파형을 임의 scaling하지 않는다. 반환값에는 실제 ID, 구간, 표본 수, 에너지와 `gain_fit=False`, 출처를 보존한다. 단일 fixture 진단값은 일반화 성능이 아니다.

## Power Spectrum / PSD

`metrics.power_spectrum(record, valid_interval=..., nfft=..., window=..., center_hz=..., drive=...)`:

- 샘플률 `fs`는 record의 명시적 Hz 값이다. complex IQ의 양측 periodogram이며 one-sided 2배 보정은 없다.
- 선택 구간 길이 N, FFT 길이 M=`nfft`≥N. 작게 지정하여 데이터를 자르지 않는다. 큰 FFT는 zero padding이며 원래 관측 시간의 물리적 분해능을 개선하지 않는다.
- window는 `rectangular` 또는 `hann_periodic`만 지원한다. periodic Hann은 `np.hanning(N+1)[:-1]`다. window 에너지가 0인 길이는 거부한다.
- `PSD[k] = |FFT_M(x*w)[k]|² / (fs * sum(w²))`, `df=fs/M`. `fftshift`로 정렬한다. DC 제거/detrend, coherent-tone amplitude 보정, Welch 평균화, RF 보정은 하지 않는다.
- `sum(PSD)*df = sum(|x*w|²)/sum(w²)`다. rectangular인 경우 평균 `|x|²`와 같다. Hann인 경우 window-energy 가중 평균이므로 비정상 신호의 원래 평균과 항상 같지는 않다.
- PSD 단위는 `(record.units)^2/Hz`, 적분값은 `(record.units)^2`다. 디지털 IQ라면 디지털 진폭 제곱이지 W/dBm이 아니다. 임피던스, IQ 정의의 1/2 factor, 경로 교정 등이 없으므로 **절대 RF 전력이라 주장하지 않는다**. `absolute_rf_power=False`를 명시한다.
- `center_hz`는 모든 주파수의 명시적 축 원점이다. 실제 RF 중심 주파수를 조회/추정하지 않는다. offset 대역이면 0을 지정한다.

`plots.plot_power_spectrum`은 PSD의 `10log10`를 그리며 축에 re 1 (입력 단위²/Hz)를 표시한다. 0인 PSD bin은 `-inf`이고 임의 noise floor를 만들지 않는다.

## ACLR — FSW 실측이 아닌 FFT 적분 추정

`metrics.aclr(observed, drive, ..., observed_band_hz, main_band_hz, left_band_hz, right_band_hz)`:

- 모든 대역은 동일 주파수 축의 명시적 `(low_hz, high_hz)` **반개구간**이다. 왼쪽/주/오른쪽은 순서대로 겹치지 않아야 한다. 잘못된/비유한 대역은 거부한다.
- 필터는 이상적인 직사각형 band selection이다. **bin 중심이 해당 구간 안에 있는 전체 bin**의 PSD×df를 합산한다. 경계 bin의 fractional weighting, 보간, 장비 RBW/filter/검파 특성 재현은 없다. 미세한 band 경계 오차·spectral leakage·FFT 분해능의 영향을 받는다.
- `observed_band_hz`는 검증된 실제 획득 유효 대역이다. fs의 Nyquist 범위 안이어야 하지만 fs만 보고 아날로그 관측 대역을 추정하지 않는다. 캡처가 alias-free인지/대역 내 교정이 맞는지는 외부 확인 사항이다.
- 각 측 ACLR은 `10log10(Pmain / Padjacent)`다. 주/인접 적분값도 함께 보존한다.
- 명시적으로 `None`을 전달한 대역 메타데이터 누락, 주 대역/해당 인접 대역 미포함, 선택 FFT bin 없음은 해당 측 `unevaluated`, `aclr_db=None`, 이유를 반환한다. 한쪽만 누락되면 반대쪽은 독립 계산한다. 주 대역 누락이면 양측 미평가다. 미관측 구간은 wrap하거나 zero로 채우지 않는다.
- 주/인접 적분값이 0이면 유한한 ratio/noise floor를 정할 수 없어 미평가다. 부동소수점 leakage에서 나온 극소수치는 물리적 noise floor나 측정 dynamic range를 보장하지 않는다.
- method=`fft_periodogram_not_FSW`와 원래 `mock`/`measured` 출처를 함께 반환한다. `measured` IQ에서 계산해도 **FSW의 실측 ACLR 값과 동일한 출처가 아니다**.

## AM-AM / AM-PM

`metrics.am_data`, `plots.plot_am_am`, `plots.plot_am_pm`은 **실제 구동 IQ와 그에 대응한 관측 출력 IQ**를 쓴다. target IQ를 임의로 입력 구동으로 바꿔 쓰지 않는다.

- AM-AM: `abs(drive)` 대 `abs(observed)` raw scatter. 표본 순서 유지, averaging/sorting/재정규화 없음. 영진폭도 포함한다. x/y 단위는 각 레코드 단위로 별도 표시한다.
- AM-PM: `angle(observed)-angle(drive)`를 **[-π, π)**로 wrap한다. phase unwrap은 구현하지 않아 다른 정책은 거부한다. 표시만 degree로 변환한다.
- 명시적 유한 비음수 `zero_threshold`를 요구한다. 입력 또는 출력 진폭이 그 값 이하이면 위상이 정의되지 않는 것으로 처리해 phase를 NaN으로 두고 mask/excluded count를 반환하며 plot에서 제외한다. 문턱 수치는 각 레코드 진폭 단위로 해석한다. 단위/스케일이 다르면 문턱 선택의 의미를 사용자가 확인해야 한다. 영진폭을 임의 위상 0으로 치환하지 않는다.
- 독립 plot 함수는 전달된 axes를 사용하거나 새 figure를 만들며 `(ax, data)`를 반환한다. `show()`/장비 호출/입력 변경을 하지 않아 inline notebook과 standalone/headless 호출에서 재사용할 수 있다.

## 실행 검증 예시

`experiment.ipynb` 첫 셀에 FFT/window/유효 구간/관측·적분 대역/위상 정책/합성 gain·phase와 tone 설정을 모았다. 별도 `synthetic_metrics_demo.py`는 명시적으로 합성한 3-tone x와 `y=1.1 exp(j0.25)x` fixture를 사용한다. 이는 관측 데이터의 재조정이나 검증된 PA 모델이 아니다. notebook은 독립 모듈로 세 plot을 생성하고 PNG와 수치 결과를 표시한다. 실제 실행 증거는 `REPORT.ko.md`에 기록한다.
