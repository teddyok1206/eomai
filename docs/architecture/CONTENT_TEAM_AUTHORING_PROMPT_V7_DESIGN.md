# 출제팀장 v07와 EOM 연동 지침

## 변경 경계

- staging의 `문항_생성_가이드_v07.md`(SHA-256 `7f5a438de7c95ed69e16cc8419d6c114336294b7771aee397967f9c35a1bac05`)를 출제용 정본의 입력으로 삼는다. 원본 업로드는 수정하지 않고, 새 출제 참고본의 코돈 규칙과 최종 점검 항목에만 요청 사항을 추가한다.
- Standard V18 및 Graph 출제 V15 successor에서 도입한다. 역할 instruction과 reference는 기존 검증·발행·materialization을 사용하며, 기존 V17/V14와 실행 핀은 유지한다. legacy 편집 호환성 전용 V05 authority와 HwpQuestionEditor 지침은 그대로 둔다.
- Pack 1.20.20은 이미 쓰는 교과서 필수 출제 Pack의 내용 successor다. 구/신 Pack 모두 버전·해시를 대조하고 두 Pack에 같은 교과서 근거 검증을 적용한다. Workflow, DB, 작업 큐, 역할 결과 스키마, HWPX 형식은 바꾸지 않는다.
- v07의 작법을 정본으로 사용하되, 구조화된 Brief의 자료 형식과 native 표·그림·필드 및 교과서/Graph 근거는 기존 EOM 연동 지침을 우선한다. `코돈 참고용.zip`은 별도의 승인된 자료가 실제 worker workspace에 제공된 때만 참고한다. 없으면 v07에 글로 적힌 지침으로 진행한다.

## 처리 및 전환

역할별 작은 고정 참조·버전 조회와 해시 검증은 기존 방식이며 별도 저장소나 핫패스 I/O를 추가하지 않는다. 변경 없는 지침은 기존 Artifact를 재사용하고, 출제·검토가 같은 v07 참고본을 사용한다. 발행 시 기존 transaction, 멱등성을 그대로 사용한다. 구 파일 경로를 덮어쓰는 것은 재현성을 깨뜨리므로 사용하지 않는다.

소스 추가만으로 운영이 바뀌지 않는다. 이후 운영 발행 때는 현행 프리셋의 모델·추론 깊이, 슬롯 정책과 retrieval scope를 보존한 후속 preset과 Pack을 호환된 묶음으로 활성화하고, 원래 실행의 pin은 건드리지 않는다.

## 운영 전환: 퇴역 프리셋 없는 지침 후속 발행

`standard-item`은 퇴역 상태다. Standard V18 파일은 검토된 지침의 **입력**으로만
사용하고, Standard 프리셋 발행·슬롯 등록·인증 bootstrap은 실행하지 않는다. Orchestrator가
정확한 V18 지침 및 역할별 참고 bundle revision을 기존 Artifact publisher로 발행한다.
기존 bundle의 current pointer도 이동시키지 않는다. 소비자는 이미 고정 revision을 사용한다.

신규·Shallow·Deep은 환경의 같은 `generated-knowledge-item` Pack을 사용한다.
1.20.20 템플릿은 v07 참고 경로를 직접 지정하므로, 세 소비 프리셋과 Pack을 한 번에
전환한다. 각 ACTIVE Graph 프리셋의 교과서·검토·등록 권한, 모델 목록과 순서, 생각하는
깊이, pool·timeout 및 변형별 추가 지침은 그대로 두고 지침/참고 포인터만 교체한다.
지원하지 않는 현재 지침 버전, 읽을 수 없는 포인터 또는 다른 해시는 명시적으로 거절한다.
1.20.19 Pack과 이전 프리셋·실행은 발행 상태로 보존한다.

지침 파일·Pack을 기존 소유자가 검증·발행한 뒤, Catalog application이 해당 환경의 활성
Pack과 정확한 Graph 프리셋 baseline을 고정한다. 검증과 NAS 발행은 활성 포인터를
바꾸지 않는다. 마지막 짧은 transaction은 기존 제어 advisory lock → 프리셋 키 순서의
row lock → Catalog Pack owner lock 순서를 사용한다. baseline을 다시 확인하고 기존
프리셋 게시와 Pack 활성화 함수를 호출한다. 한쪽 실패는 전체 포인터 전환을 취소한다.
같은 요청 재실행은 같은 발행된 bundle/Pack/프리셋을 반환한다. 다른 관리자 변경, 부분 전환
또는 해시 불일치는 최신 값으로 대체하지 않는다. 마지막 전환에는 모델 호출이나 NAS 쓰기가
없으며, 독립적인 기존 요청 준비가 그 경계에 걸리면 기존의 정확한 핀 검사 또는 재요청 경계를
따른다. 이미 접수된 요청의 고정 입력은 바꾸지 않는다.

조회는 고정된 프리셋 키 3개, 역할별 포인터 4개와 환경·Pack의 기존 unique index를
사용한다. 발행은 작은 지침 파일/Pack member 수에 선형이고, 결과 목록/근거를 복제하거나
새 DB 스키마, worker, runtime resolver, 서비스 재시작을 추가하지 않는다. Pack만 전환하거나
퇴역한 Standard를 일시적으로 되살리는 방법은 기존 작업에 다른 자료 또는 실행 권한을
줄 수 있으므로 사용하지 않는다.
