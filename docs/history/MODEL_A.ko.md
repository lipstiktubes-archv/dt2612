# Model A: GMP + 고정 ELM 공동 추정 — 설계·구현·비교 계획

## 최신 사용자 결정과 근거

`orca bot item show 21`의 사용자 e573 전문과 연구 노트 `/home/openclaw/.orca/bots/dpd/dpd-joint-0c249175ec09.md` 45행 전체를 읽었다. 최신 결정은 **A 우선 / C 후속 후보 / B 보류**다. 연구 노트 37행의 viii 자료 대기와 45행의 i 우선 순서는 최신 결정을 대체하지 않는다.

- GMP+DVR은 모델을 합쳐 함께 계산하는 **통합 모델·공동 추정 방향**이다. 모든 `+`를 출력 합산/특징 결합 중 하나로 다시 고르는 질문은 종료했다. + 확인은 공통 개발 차단 사유가 아니다.
- `->`는 **잔차 보정**으로 확정되었다. 잔차 기준면·학습 목표·NN 입력은 아직 확정되지 않았다.
- viii은 Adam/역전파 사전학습 없이 고정 random hidden layer의 NN 복소 기저와 GMP를 같은 LS/Ridge에서 추정하는 A를 우선 구현한다. 실제 ILC target 및 nb_warp_hgmp 코드/데이터는 아직 없다.
- DVR 원정의·구간/기저는 미확정이다. 이를 임의 기저로 대체하지 않았다. C/B/잔차 NN/DVR 추가 구현은 하지 않았다.

## 수학적 타당성과 명시적 설계 가정

목표 출력 IQ x에서 참조 구동 d를 재현하는 역모델이다. 아래 causal GMP 부분집합과 envelope 특징은 **설계 가정**이지 기존 코드와 동일하다는 주장이 아니다.

GMP aligned 열은 `x[n-m] |x[n-m]|^p`, lagging cross 열은 `x[n-m] |x[n-m-l]|^p`, m=0..M-1, l>0이며 cross에서는 p=0을 생략한다. 기본 envelope power는 (0,2,4)로 conventional odd complex polynomial order (1,3,5)에 대응한다. leading/future envelope 항은 이번 버전에 없다.

ELM 입력 기본값은 `e[n]=[|x[n]|²,...,|x[n-F+1]|²]`다. `envelope_power=2`이며 이전 amplitude 특징은 명시적 power=1로만 선택한다. 훈련 유효 행에서만 계산한 feature RMS로 나눈다. 고정 seed로 가중치를 `Normal(0,1)/sqrt(fan_in)`, bias를 Uniform[-1,1]로 뽑고 모든 층을 동결한다. 이전 normal bias도 명시적 설정으로만 지원한다. 1~2 hidden layers에서 tanh/ReLU/`rbf_projection=exp(-z²)`를 지원한다. 후자는 투영별 Gaussian 활성화이지 별도 최적화한 다차원 RBF center 모델이 아니다. 데이터에 hidden weights/bias를 학습하거나 Adam/역전파를 적용하지 않는다.

최종 hidden 실수 출력 h에 실제 원 IQ 지연 탭을 곱해 `psi_(tap,node)[n]=x[n-tap] h_node(e[n])`를 만든다. x가 전역 위상 `exp(jθ)`만큼 회전하면 e와 h는 그대로이고 모든 GMP/ELM 열이 `exp(jθ)`배이므로 전체 모델도 위상 회전 등변이다. raw 실수/허수 hidden 입력 대신 envelope를 선택한 이유다. ELM output을 단독으로 복소 출력에 더하지 않는다.

`Phi=[GMP | ELM]`는 고정된 특징에 대해 복소 계수 선형이다. **한 번의 공동 least-squares**로 두 블록의 출력 계수를 동시에 결정한다. "비반복"은 gradient 기반 NN 사전학습/블록별 반복 적합이 없다는 뜻이며 SVD 수치 알고리즘의 내부 연산까지 비반복이라고 주장하지 않는다.

## 훈련 정규화 / 안정 풀이 / ridge 의미

1. 전체 데이터셋과 고정 grouped split을 받되 fit은 train 파형의 유효 행만 읽어 envelope RMS와 기저 열 RMS를 계산한다. validation/test 목표값이나 입력 통계는 사용하지 않는다.
2. 열 scale s_j는 훈련 `sqrt(mean(|Phi_j|²))`다. 0 열은 제외하고 기록한다. 정규화 열 사이의 복소 비례 중복은 명시적 tolerance로 탐지하여 첫 열만 남기고 원 열/잔존 열/비례값을 기록한다. 더 일반적인 선형 종속성은 SVD numerical rank와 condition으로 기록한다. 허용오차는 test 점수로 고르지 않는다.
3. `Z=Phi/S`에서 `||Zc-d||²/N + lambda||c||²`를 푼다. lambda=0도 지원한다. `[Z/sqrt(N); sqrt(lambda) I]`, `[d/sqrt(N); 0]`의 **단일 복소 lstsq**를 사용하며 역행렬/normal-equation inverse를 계산하지 않는다.
4. raw coefficient는 `w=S^-1 c`로 복원하여 `apply=Phi w`를 계산한다. 이때 출력 단위는 훈련 참조 구동 단위이며 입력/출력 파형의 RF 레벨을 임의 변경하지 않는다. 특징 수치 정규화와 물리 구동 scaling은 다르다.
5. raw 계수에서 벌점은 `lambda||S w||²`이므로 unscaled raw ridge `lambda||w||²`와 같지 않다. 모든 retained 열(통과항 포함)에 같은 scaled-coordinate ridge를 적용한다. 중복 제거 후 벌점을 적용하며, 중복 수에 따라 ridge가 바뀌는 효과를 피한다. 서로 다른 사전/열 집합의 ridge도 동일한 prior라는 뜻은 아니다.
6. raw/full scaled/retained scaled의 singular values, rank threshold, numerical rank, design condition과 Gram condition 추정치를 저장한다. Gram condition은 full-column-rank일 때 design condition 제곱이며 랭크 결손/underdetermined에서는 inf다. Gram을 만들어 inverse를 계산하지 않는다. 원 full basis에서 계수 비식별이면 이를 명시하고 개별 블록 기여를 독립적인 물리 항으로 해석하지 않는다.

## API와 메모리 유효 구간

`model_a.ModelConfig`, `ReferencePair`, `fit`, `basis`, `apply`, `reference_nmse`, `solve_joint`를 제공한다.

```python
from model_a import ModelConfig, fit, basis, apply, reference_nmse
state = fit(dataset_pairs, ModelConfig(hidden_nodes=(8,), output_taps=3, seed=0), split=frozen_group_split)
b = basis(heldout_pair.target, state)
prediction = apply(heldout_pair.target, state)
score = reference_nmse(prediction, heldout_pair)
```

fit 입력에는 비교 데이터셋 전체 pair와 정확히 대응하는 고정 split manifest가 필요하다. 모델은 train pair만 선택하며, waveform/capture/ILC trajectory가 경계를 넘거나 target/reference가 다른 분할이면 거부한다. 실제 PA output을 drive teacher로 바꾸는 것은 역할 검사로 거부한다. 합성 teacher는 mock, recorded ILC/reference는 measured 출처를 요구한다. 실제 기록의 진위·ILC 수렴/비용·한도 검증은 데이터 등록 책임이고 현재는 기록이 없다.

IQRecord에 선택적 `ilc_trajectory_id`를 추가했다. 같은 원본 파형/반복 캡처뿐 아니라 같은 **ILC 전체 궤적**의 레코드를 연결하여 통째로 분할한다. 합성 smoke의 trajectory 이름은 묶음 식별용이지 실제 ILC 실행이 아니다.

유효 시작은 target.valid_start + max(필요한 causal GMP history, envelope memory, NN output taps history)이고 참조 드라이브 유효 구간과 교차한다. 음수 indexing/circular roll/선행 0 padding을 사용하지 않는다. basis/apply는 실제 sample_indices만 반환하며 leading invalid samples를 출력인 척하지 않는다. apply는 저장된 feature RMS·hidden weights/bias·config·basis label order·raw coefficients를 엄격히 재사용한다. 실제 구동 기준면/단위도 state에 저장한다.

`reference_nmse`는 **참조 구동 재현 오차**이고 `metrics.nmse`의 target-vs-관측 PA 출력 오차와 다르다. candidate drive를 실제 PA에 적용한 출력이 없으므로 Model A의 PA NMSE/ACLR/EVM은 None이다. 기존 고정 출력 IQ를 새 후보의 출력으로 재사용하지 않는다.

## 제한된 합성 비교 / 공정한 대조

기본 smoke 예산은 독립 합성 파형 6개 × 256표본, fs=1 MHz, dataset seed71, 그룹 분할 후 train3/validation1/test2 파형이다. hidden1층8nodes/output3taps, A seeds0..4, ridge1e-6로 고정하며 전체 grid를 돌리지 않는다. validation은 분리·보존하지만 이번 smoke에서는 tuning하지 않는다. 테스트 점수를 보고 구조/seed/정규화를 선택하지 않는다.

공통 교사는 분석적으로 합성한 구동 파형이고 진짜 ILC target이 아니다. GMP-only 기본15열, A39열, envelope powers(0,2,4,6,8,10,12)의 GMP 규모 대조39열을 같은 분할/유효 구간에서 비교한다. 고차 GMP 대조는 같은 parameter count지만 연산량/conditioning이 완전히 같지는 않다. 다섯 A seed별 결과·분산과 baseline을 함께 보고한다. 좋은 단일 seed만 골라 신경 기저의 우월성을 주장하지 않는다. 현재 합성 결과에서 A 평균은 규모 대조보다 우수하지 않으므로 추가 기저 수/시드 효과를 구분해야 한다.

설정으로 1/2층, nodes8/16/32/64, output taps3/5/9와 임의 명시적 seed를 지원한다. 구성 수용·phase/memory 테스트와 제한 smoke를 구분한다. 전체 조합의 학습/성능 검증을 했다고 주장하지 않는다. warm-up/환경/BLAS thread/실행 시간이 달라질 수 있어 smoke 실행 조건과 fit/apply 시간을 저장한다. GPU/FPGA 구현과 정확한 operation count는 후속이다.

## 공동 추정 노트와 대조: 반영 / 후속

반영: 훈련 열 RMS 재사용, 0/비례중복 처리·rank/condition 기록, 안정 augmented joint solver, ILC 전 궤적 묶음 분할, 실제 구동 단위 복원, 구동 참조 재현 지표와 PA 출력 성능 분리.

후속만 계획: DVR 원정의 확보 후 G/D 각 단독·공동·G→D 및 D→G 양방향 **단회** 순차 적합 ablation; 공통 열 소유 규칙과 동일 표본/특징 처리 고정. 잔차 NN을 구현하게 되면 학습 내부에서도 앞단 적합 파형과 잔차 표적 생성 파형을 나누어 누수를 막는다. 이 설계 가정으로 잔차 기준면/NN 입력이 사용자 확정되었다고 간주하지 않는다.

Frequency-weighted LS는 **미구현**이다. 계획은 파형별 valid 행에 동일한 시간/주파수 operator를 Phi와 d 모두에 적용하고, 훈련/교정에서 고정한 비음수 주파수 가중치의 제곱근을 FFT-domain residual에 적용한 뒤 augmented ridge를 푸는 것이다. 파형 경계를 이어 FFT하지 않으며 window/band/단위·가중치 정규화와 lambda 의미를 별도 검증해야 한다. test 오차로 대역 가중치를 선택하지 않는다.

실제 ILC target·기존 baseline 코드를 확보한 뒤에만 동일 target 비교를 할 수 있다. 사용자가 제공한 기존 dBc 수치를 이번 실행에서 재현했다고 주장하지 않는다. 기존 프로젝트/코드를 복사·수정하지 않았고 RF/전원/네트워크 장비 연결·git 작업은 전혀 없다. 10종 전체와 standalone ILC는 여전히 미완료다.

## 수학 검토 54행 대조 / 고정성·저장·벌점 검증 보강

연구 검토 `/home/openclaw/.orca/bots/dpd/dpd-viii-elm-joint.md` 전문은 설계 검토이지 수치/실측 증거가 아니다. 기본 특징을 현재/과거 power envelope |x|², bias를 Uniform[-1,1]로 명시하고 새 합성 실행을 별도로 기록했다. 이전 amplitude/normal-bias 결과와 같은 실험으로 취급하지 않는다. unconditional complex output intercept는 없으며 GMP power0 항은 상수1이 아니라 x tap이다.

위상 보장은 **기록 전체에 공통인 상수 위상**에 한정한다. 시간변화 위상/CFO/반송파별 독립 회전/IQ 불균형/실제 PA 역함수까지 보장하지 않는다. zero/tone/변조 복소 파형과 0,π/2,π,π/7,고정 임의 각에서 각 hidden 층의 불변성·모든 기저/최종 출력의 등변성을 검사한다. 복소 상수 출력 절편을 의도적으로 더한 음성 대조는 실패해야 한다. 미래 샘플 변경/임펄스 탭 순서/레코드 reset/첫 유효 행도 표적 테스트로 검증한다.

`model_a_storage.save_state/load_state`는 pickle 없는 버전 NPZ에 실제 **모든 층 W/b**, feature/열 RMS, 계수, config/기저 순서/훈련 IDs/진단을 저장한다. RNG는 numpy.default_rng/PCG64, 실제 float64/complex128 배열이 authoritative하다. 배열 dtype/shape/bytes의 SHA-256을 기록·검사하며 재로딩 후 예측이 같음을 테스트/각 smoke 모델에서 확인한다. 해시는 우발적 배열 손상 탐지이지 작성자 인증이나 악성 manifest의 신뢰 보장이 아니다.

현재 벌점은 모든 retained 열에 P=I다. 검토 노트의 통과항 비벌점 P 후보는 채택하지 않은 후속 ablation이며 그 기본값을 구현한 척하지 않는다. scaled ridge `lambda||beta||²`는 raw에서 `lambda||S*c||²`이고, raw identity ridge `lambda||c||²`는 scaled에서 `lambda||S^-1*beta||²`다. 양방향 동일 벌점 좌표변환의 예측 일치와, 같은 lambda라도 두 좌표에서 I를 쓰면 다른 예측임을 표적 테스트한다. 수치 rank cutoff는 기록된 고정 rcond=1e-12이고 연구 노트의 dimension×epsilon 초기 제안과 구분한다. all-zero 열과 비례중복/일반 종속 진단은 유지한다.

5-seed 비교에는 평균/표준편차뿐 아니라 **중앙값/전체 범위·각 seed**를 기록한다. 각 모델의 공통 유효 sample_indices가 정확히 일치함을 assert하고 원 표본/guard/훈련 유효 행을 남긴다. 고정 hidden 파라미터/바이트, 학습 coefficient 자유도/바이트, raw design matrix 바이트, hidden real MAC/activation 및 output complex MAC의 부분 비용도 저장한다. GMP abs/power 생성과 solver 임시 메모리를 포함한 총 operation/peak-memory 측정이 아니며, fit/apply 실측 시간과 함께 해석한다. 전체 grid·추가 관련 없는 회귀는 새 완료 조건으로 삼지 않았다.

## 저장 dtype 계약 / complex64 회귀 수정

지원 IQ 입력 complex64/complex128은 원 dtype 그대로 유지한다. fitted state의 feature RMS·column RMS·모든 hidden weights/bias는 **float64**, 출력 계수는 **complex128**이며 NPZ v1 manifest의 `float64/complex128` 계약과 같다. tanh/ReLU/rbf_projection 및 1/2 hidden 층에 적용한다. 이미 정해진 storage dtype 검사를 넓히거나 저장 시점에만 state를 변환하지 않고 fit에서 feature_rms의 canonical dtype을 확정한다.

complex64 입력의 기존 feature/RMS 계산 결과를 계산 후 float64로 **정확히 widening**한다. native float32에서 얻은 RMS 값을 다시 고정밀로 재추정하거나 입력 IQ·교사·RF 구동을 scaling하지 않는다. complex128 입력의 기존 float64 RMS 값은 변하지 않는다. 이후 hidden 계산은 이 저장된 float64 RMS를 그대로 사용한다.

동일 입력·같은 실행 환경에서 현재 fit한 state를 저장/재로딩하면 config·기저 순서·훈련 IDs·모든 배열 값/dtype과 sample_indices·complex128 예측이 **array_equal**이어야 한다(비영 허용오차를 두지 않는다). 서로 다른 입력 dtype의 학습 결과, 버그 수정 전/후 complex64 모델 예측, 다른 BLAS/플랫폼 간 bitwise 동일성까지의 보장은 아니다. 원본 complex64의 양자화나 native RMS 계산 오차를 복원했다고 주장하지 않는다. 버그 버전의 비정상 float32 RMS archive를 자동 migration하는 범위도 아니다.

배열 해시는 config 등 manifest 전체의 무결성/진위를 보호하지 않는다는 기존 제한을 그대로 유지한다. 이 수정은 dtype 불일치 한 건에 한정하며 manifest 강화·포맷 버전 변경·모델 비교 재실행을 하지 않는다.


