# API·서비스 호환 릴리스 정렬 (2026-11-23 UTC)

운영 Excel/HWPX 수정본과 Web의 확정 출력 거절 복구를 main으로 되돌린다.
후속 롤아웃은 구성 요소별로 고정한다. 패키지 버전 `0.1.0`이나 ready 응답이
기능의 호환성을 보장하지 않는다. DB migration과 승인된 데이터 변경은 없다.

| 구성 요소 | 확인할 설치·활성 경계 |
| --- | --- |
| API | 기존 Application API·Identity `da5c8e32` 및 HWPX-only overlay `4e6c9749`. API/Identity를 바꾸지 않으므로 운영 QUERY의 보호된 API provider pin과 unit은 유지한다. |
| Catalog | 최종 후보의 전체 Platform wheel + 기존 API/Kakao 계약 fallback을 고정한다. 새 publication의 source commit 환경값을 실제 Platform wheel source와 일치시킨다. |
| Workflow Runner | 공유 Python 설치본의 Runner/Orchestrator 관련 파일을 `da5c8e32` wheel과 확인한 뒤, 실행 환경의 출처 표기를 그 commit으로 맞춘다. 진행 중 임대·작업이 없다는 확인 뒤 기존 서비스만 재기동한다. |
| Web | main에 포함된 Excel 복구까지 최종 후보로 재빌드한다. 오프라인 wheel closure를 검증한 뒤 Web만 재기동한다. |
| HWPX | Manager·고정 Builder·API overlay가 함께 지원하는 합본 계약을 그대로 유지한다. 중단되거나 완료된 출력 기록의 고정된 입력은 변경하지 않는다. |
| 자료 학습 HWP | 현행 Java와 이미 검토된 V2 변환기 `288cfcea0106fb5ad70ec10210605ab9ba86464107243cd083494763ba4765c0`의 연결을 검증하고, 앞으로 준비할 요청에만 그 pin을 적용한다. 실제 자료 학습용 격리 도구에서 확인한다. |
| QUERY 및 GPU | 별도 릴리스·런타임 pin, 활성 작업과 종료 이력은 전환 대상이 아니다. readiness와 실제 PID를 전후 대조한다. |

이 정렬은 새 계약을 만들지 않는다. 자료 학습은 이미 검증된 변환기 계약을
사용하며, Java/변환기 검증을 느슨하게 바꾸지 않는다. 이미 기록된 과거 파일의
해시·버전과 출처는 유지한다. 신규 작업과 npm/Conda 설치를 함께 묶지 않는다.

롤백은 해당 서비스의 직전 protected pin 또는 이전 해시 검증 Web wheel로만
한다. 실패한 요청을 재실행하거나 성공으로 바꾸지 않는다. 실행 결과와 실제
릴리스 source는 이 문서의 계획과 별도 검증 기록으로 남긴다.
