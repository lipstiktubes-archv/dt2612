# DPD 비교 프로젝트

**[사용 가이드](docs/USER_GUIDE.ko.md) → i 또는 ii Notebook Run All → 다른 시나리오 Run All → [comparison.ipynb](comparison.ipynb)에서 표·그래프 비교.**

각 시나리오는 독립 실행·편집 화면입니다. 공통 read-only 입력/teacher/split/교정을 읽고 기존 모듈의 해당 알고리즘 fit/apply를 직접 조립합니다. comparison은 저장된 새 관측 배열을 공통 원 index에서 비교하며 재학습이나 장비 동작을 하지 않습니다.

| Notebook | 알고리즘 |
|---|---|
| [i](notebooks/scenario_i_gmp_dvr.ipynb) | GMP + DVR |
| [ii](notebooks/scenario_ii_gmp_nn.ipynb) | GMP → NN |
| [iii](notebooks/scenario_iii_dvr_nn.ipynb) | DVR → NN |
| [iv](notebooks/scenario_iv_gmp_dvr_nn.ipynb) | GMP + DVR → NN |
| [v](notebooks/scenario_v_carrier_gmp_nn.ipynb) | per-carrier GMP → NN |
| [vi](notebooks/scenario_vi_gmp_dvr_carrier.ipynb) | GMP + DVR + per-carrier GMP |
| [vii](notebooks/scenario_vii_gmp_dvr_carrier_nn.ipynb) | vi → NN |
| [viii](notebooks/scenario_viii_model_a_elm.ipynb) | Model A: GMP + fixed envelope ELM |
| [ix](notebooks/scenario_ix_carrier_direct_nn.ipynb) | per-carrier direct NN |
| [x](notebooks/scenario_x_dvr_region_nn.ipynb) | DVR-region direct NN experts |
| [standalone ILC](notebooks/standalone_ilc.ipynb) | 새 feedback·비용·iteration·teacher 채택 상태 |

기본은 작은 **mock** 실험이며 실측 성능 결론이 아닙니다. x의 정식 PA metric 미평가와 실제 band 실패를 보존합니다. 실장비는 별도 승인/identity/session/한도/교정/보호 gate 없이는 차단합니다.

Windows 환경 준비·커널 선택·파라미터·결과 위치는 [사용 가이드](docs/USER_GUIDE.ko.md), 개발·검증 기록은 [reports](docs/reports/)를 따르세요. 원신호 hash 버전·과거 결과·고정 ZIP은 보존합니다.
