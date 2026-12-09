# 초기 비교 데이터 계약 / 후속 인터페이스 제안

출처: 연구봇 `/home/openclaw/.orca/bots/dpd/dpd-intake-6642deb463a2.md` 27–50행의 초기 인터페이스 제안. 최신 사용자 item21 e573 및 공동 추정 노트 검토에 따라 GMP+DVR은 통합 공동 추정 방향, `->`는 잔차 보정으로 확정되었다. viii은 Model A GMP+고정 ELM joint LS 우선 구현이며 C는 후속 후보, B는 보류다. DVR 원정의·잔차 기준면/학습 목표/NN 입력·반송파 처리의 세부사항은 여전히 미확정이다. `+`의 이분법 질문이나 viii 원자료 대기로 A 개발을 막지 않는다.

## 이번에 구현한 계약

`data_contract.IQRecord`는 다음을 명시적으로 요구한다.

- 별도 역할 `target`(표적 IQ), `drive`(실제 구동 IQ), `observed_pa_output`(그 구동에 대응하는 관측 출력). mock 예시의 output은 실측 PA 출력이 아닌 echo다.
- 레코드 ID, 원본 파형 ID, 반복 캡처 묶음 ID, 동작점 ID와 `mock` / `measured` / `unevaluated` 출처.
- 복소 배열, 단위, 기준면, 샘플률, 반개구간 `[valid_start, valid_stop)`, 교정/정렬 규칙 ID와 근거, 시간·위상 보정량, 적용 gain·표적 선형 gain, 명시적 정규화 이력, 원본 경로·포맷, 시각 또는 트리거.
- 관측 출력은 반드시 대응 실제 구동 레코드 ID를 갖는다. 배열은 복사하여 read-only snapshot으로 보관한다. ID는 실험 데이터셋 전체에서 일관되게 관리해야 한다.
- `ilc_trajectory_id`가 있으면 같은 ILC의 전체 반복 궤적을 연결해 함께 분할한다. `grouped_split`은 waveform/capture/trajectory 연결의 전이까지 합친다. Model A의 `ReferencePair`는 표적 IQ와 참조 구동의 명시적 쌍이고 synthetic teacher와 recorded ILC drive의 출처를 구분한다. 수치 특징의 훈련 열 RMS는 RF scaling이 아니며 apply에서 원 구동 단위로 복원한다. 구동 참조 재현 지표를 PA 출력 성능으로 부르지 않는다. 구현·후속 ablation 계획은 `MODEL_A.ko.md`를 따른다.

`grouped_split`은 같은 원본 파형 **또는** 같은 반복 캡처 묶음을 공유하는 모든 레코드를 연결 성분으로 합친다. 연결의 전이도 포함하므로 동일 파형의 다른 창, 반복 캡처, target/drive/output이 분할 경계를 넘지 않는다. seed와 정렬된 ID 기준으로 재현 가능하고 입력 순서에 무관하다. 비율은 표본 수가 아니라 독립 묶음 수 기준이다. 결과의 ID 목록을 고정·보관하고 모델마다 재분할하지 않는다. 독립 묶음이 3개 미만이면 샘플 분할로 대체하지 않고 `unevaluated`와 이유 및 빈 분할을 반환한다. 충분한 경우도 `partitioned_not_scored`일 뿐 성능 평가 완료가 아니다.

기존 `split_indices`는 배열 처리 진단용 저수준 도구다. **그 결과만으로 동일 파형의 창/반복 취득에 대한 일반화 성능을 주장하지 않는다.** notebook의 synthetic waveform은 하나여서 새 grouped 계약상 일반화 결과는 미평가다. guard 설정은 묶음 분할을 대체하지 않는다.

`output_eligibility`는 구동 ID 및 파형·캡처·동작점 문맥과 출처 일치를 검사한다. 고정된 기존 출력 IQ를 다른 구동 후보의 성능으로 재사용하면 `unevaluated`로 차단한다. `eligible_not_scored`는 출처 gate 통과만 뜻하며 NMSE/ACLR 계산이나 동기화·물리적 정확성을 보장하지 않는다. mock은 measured로 승격하지 않는다. 측정/모의 원본의 진위, ID 내용 일치 및 고유성은 외부 데이터 등록 단계에서 검증해야 한다.

정렬 근거는 calibration/train/common_pilot/none만 허용한다. 모델별 시험 오차를 최소화하는 test-specific gain/phase/time 재조정은 금지한다. 이 인터페이스는 메타데이터 계약이지 잘못 선언한 보정의 자동 탐지기가 아니다. 실제 정렬 수식은 아직 구현하지 않았다.

## 공통 지표 계약 및 후속 명세

후속 공통 지표 작업에서 NMSE·FFT 적분 ACLR·독립 plot을 `metrics.py`와 `plots.py`에 구현했다. 수치 규약과 제한은 `METRICS.ko.md`를 따른다. 아래 ILC·정렬·OP holdout·실장비 항목은 여전히 미구현이다.

- 같은 동작점의 새 파형 시험과 학습에서 제외한 동작점 시험을 별도 프로토콜로 고정한다. 현재 grouped split은 OP holdout을 구현하지 않는다. 독립 묶음 부족 시 해당 일반화 결과를 미평가로 남긴다.
- 반송파 중심/대역폭, 유효 대역폭, 경로 교정과 동작점 상세, 원본/포맷 버전, 분할 ID/manifest의 영속 보관을 확정한다. 실제 포맷 정보 없는 수신 데이터는 추정하지 않는다.
- 시간·위상·gain 정렬 규칙을 교정/학습 자료에서 동결하고, 공통 pilot 기반 캡처 동기화는 보정량/제외 구간을 기록한다. 기준면·표적 선형 gain·유효 구간을 모든 모델에 동일하게 적용한다. 시험 세트를 구조/튜닝 선택에 사용하지 않는다.
- NMSE는 같은 표적/관측 유효 구간의 오차 에너지 비 dB다. `metrics.nmse`는 명시적 target/drive/output 대응 및 유효 구간을 요구하고 자동 gain fitting을 하지 않는다.
- ACLR은 주채널/인접채널 전력비 dB, 좌·우 각각 기록한다. 중심 주파수, 주/인접 적분 대역·필터, 관측 대역폭이 필요하다. **인접 대역 미포함 또는 대역 메타데이터 누락 시 해당 측을 `unevaluated`, 값은 `None`, 이유는 필수로 남긴다. 0이나 임의 성능으로 대체하지 않는다.** FSW 계측값과 IQ 추정값의 출처를 분리한다. `metrics.aclr`에 FFT bin-center 적분 추정만 구현했고 method=`fft_periodogram_not_FSW`를 기록한다. 실제 FSW 측정/연결은 미구현이다.
- ILC 반복 인터페이스 제안: `target_record_id`, `previous_drive_record_id`, `corresponding_observation_record_id`, `iteration_index`, `observation_count`, `observation_elapsed_seconds`, `termination_reason`, `provenance`, `valid_interval`, `limits_id`를 기록한다. 종료 사유는 진행 중 None, 종료 시 수렴/한도/관측실패/예산/수동중단 등 확정된 사유를 사용한다. 새 파형의 피드백 비용은 별도 계상한다. **갱신 수식/종료 판정/안전 동작점이 미확정이므로 ILC 반복 실행은 없다.**
- 동일 표적 출력·동작점·구동 한도·관측 대역에서 비용/복잡도/시드별 실패와 성능을 비교한다. 고정된 PA 모의 모델에서 새 후보를 적용해 얻은 결과만 mock 성능으로 기록하고 기존 실측 출력의 재사용으로 새 DPD 실측 성능을 만들지 않는다.

이번 추가 범위는 데이터 계약/분할/출처 gate와 표적 테스트뿐이다. 장비 연결·RF·전원 제어 권한을 추가하지 않았다.
