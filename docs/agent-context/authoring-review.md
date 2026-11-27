# 문항 출제와 검토

## 흐름과 승인 의미

요청 초안과 실제 Workflow 시작은 다르다. 시작 시 선택한 released Workflow·Content Pack·
control/preset·Graph 근거를 고정하고, 이후 검토 피드백과 재개도 원래 실행 identity를 따른다.
실행 중 설정에 최신 버전이 생겼다고 기존 실행을 몰래 바꾸지 않는다.

신규 출제의 현재 근거 정책은 API `current_item_authoring_admission.py`가 replay 반환 뒤
검사한다. Web 체크박스가 권한이나 정책이 아니며, 구 초안의 일반 모드 flag를 실행에
재사용하지 않는다. Catalog `create_item_production`은 교과서를 요청한 신규 문항 준비에서
실제 TEXTBOOK GROUNDING entry를 확보하고 기존 준비 결과도 exact revision으로 확인한다.
`item_textbook_context.py`는 기존 accepted-analysis reader로 최대 3개의 교과서 승인 분석
본문을 읽어 context에 넣고 Graph의 accepted/source/anchor 핀을 대조한다. 제목만 있는 구
context는 새 출제 근거로 재사용하지 않는다. 교과서 원문을 직접 인용한 것으로 표시하지 않는다.
과거 기출변형/production의 기출 전용 계약과 이 새 정책의 호환 범위는
`../architecture/CONTENT_TEAM_AUTHORING_PROMPT_V5_DESIGN.md`의 2026-11-11 절을 확인한다.
소스 구현은 운영 활성화의 증거가 아니다.

Catalog의 V5 요청·그림 binding·reference-composition 호환 집합은
`eom_workflow.public_similarity_control.SIMILARITY_REFERENCE_PACK_VERSIONS`의 명시적
successor를 Runner의 출제 준비와 함께 사용한다. Catalog prompt 모듈에 별도 목록을
만들거나 단일 과거 Pack 상수만 복사하면 최신 활성 Pack의 정상 요청까지
거부할 수 있다. 새 Pack 검사는 prompt/hash뿐 아니라 실제 `bind_request`의
brief·profile·그림 guard를 우회하지 않고 통과시키는 회귀를 포함한다.

출제자와 검토자는 직접 대화하지 않는다. Runner가 directive와 역할 결과·step attempt를
연결해 최대 3차 개선 경로를 관리한다. 검토 차수와 인프라 retry 횟수는 별개이며,
`WORKER_RESULT_INVALID` 같은 결과 문제를 어떤 correction 경로가 받을 수 있는지는
해당 released definition과 `engine.py`의 실제 분기를 확인한다. 무조건 모든 예외를
같은 모델 재실행으로 해결하지 않는다.

등록·HWPX 확인을 사람 승인보다 먼저 할 수 있다. 사람 승인 대기와 자동 검토 통과,
풀이보고서 accepted, Graph 반영, 임베딩 준비는 서로 다른 상태다. 승인 대기라고 해서
항상 원본/미리보기/HWPX가 불가능하다는 이전 규칙을 복원하지 않는다.

## 먼저 열 파일

- `services/workflow_runner/eom_workflow_runner/engine.py`: step 실행·결과·rework/correction.
- `packages/workflow/eom_workflow/review_rework.py`: source review/history의 typed 규칙.
- `packages/workflow/eom_workflow/review_correction.py`: correction pass와 directive.
- `services/catalog_service/eom_catalog_service/workflow_catalog.py`: Catalog의 역할 준비와 등록 연결.
- `apps/application_api/eom_api/services/item_approval_service.py`: 사람 승인 application.
- `apps/application_api/eom_api/services/hwpx_item_revision_resolver.py`: 출력할 revision 자격.
- `config/workflows`, `config/control-plane`, `content/packs`: 정본 실행 설정·내용 규칙.

## 다중 생성 목록

설계는 [다중 생성](../architecture/MULTI_ITEM_GENERATION.md)에 있다. DB 상세에서 고른
등록 Item revision은 다중 생성 화면에서 새 목록이나 저장 목록에 담는다. API
`item_variation_lists.py`가 소유자와 변경 버전을 검증한다. 목록에는 exact Item manifest
pointer만 있고, Graph 풀이보고서가 없는 문항도 목록에 담을 수 있다. 목록 저장은 제작 시작이
아니다. 기존 기출 1:1은 목록에서 원본을 골라 Graph의 정확한 기출 근거를 조회한 후 기존
단일 요청 편집기를 연다.

`item_variation_runs.py`는 목록의 버전을 실행 주문으로 고정하고 다중 변형의 미등록
자식 claim을 최대 3개로 제한한다. `RegistryService.resolve_registered_variation_source`는
Graph나 벡터 없이 원본 revision/manifest/member를 검증한다. 이 모듈은 현재 사용자
재인가나 작업 실행 권한을 주지 않으며, 모델 dispatch와 publish는 별도 연결이다.

내부 출제 시작은 `ResolvedExecutionPlanV43`에서 선택한 Shallow/Deep 프리셋과 등록 원본을
고정한다. `registered_variation_selection.py`는 현재 사용자의 원본 접근을 확인하며,
`registered_variation_workspace.py`는 출제·검토 workspace에만 원본과 본문 그림을 읽는다.
단계별 추가 프롬프트는 `registered_variation_prompt.py`에 있고 기존 Content Pack과
교과서 Evidence는 바뀌지 않는다. 두 프리셋은 게시된 경우 관리자 모델 설정에 개별로
나타난다. 다중 실행의 스케줄러 연결 및 운영 게시 여부는 구현 체크리스트를 확인한다.

`item_variation_generation.py`는 저장 목록→고정 주문→최대 3개 공유 Workflow를
연결한다. `item_variation_documents.py`는 등록 이후 기존 HWPX Manager에 순번별 개별
파일을 요청한다. 합본은 권한이 제한된 기존 Manager 소켓에 개별 출력 포인터만 제출하고,
Manager가 동일 목록에 대해 하나의 Job을 발행한다. API DB 역할은 공용 Job을 생성하지
않는다. 실제 실행에는 API의 옵트인 실행 설정과 선택한 모드(신규·Shallow·Deep)의 게시된
프리셋이 필요하다.
브라우저 닫기·재조회는 새 작업을 만들지 않는다.

신규 목록의 `entries[].settings`는 직접 편집 가능한 값이다. 모든 설정이 저장되면 신규
전용 Run V3가 exact 목록 version을 선택한다. 기존 자동 준비/변형 Run V2는 준비
Artifact를 계속 요구한다. 두 입력 모두 표준 단건 Workflow·공유 3개 claim·기존 출력을
재사용한다. Studio의 두 폼은 `authoring-form.js`의 자료 옵션 직렬화를 공유한다.

신규 및 변형의 설정 준비는 API `item_production_preparation.py` → 기존 Runner의
`item-production-settings` 정의 → 공유 authoring slot → 검증된 `settings` Artifact다.
목록의 정확한 버전·소유자·입력 해시와 결과 pointer를 확인한 뒤만 기존 출제에 전달한다.
변형의 정확한 원문 JSON은 기존 Registry workspace reader가 준비 단계에 한해 별도로 읽는다.
실제 출제부터는 기존 교과서 GraphRAG·등록·HWPX 경로를 그대로 쓴다. GUI는 `목록 → 설정 →
제작과 다운로드`로 나뉜다. 활성화·실제 출제 증거는 운영 문서를 본다.

## 프롬프트와 문항 구성

콘텐츠팀장 원문과 연동/투영 지침은 구분한다. 원문 참고 파일은 검증된 reference로
materialize하고 실제 실행 authority는 released instruction bundle이다. 원문 두 개를
마음대로 합쳐 수정하거나 staging 경로를 worker에게 직접 전달하지 않는다.
v07 출제 참고본과 기존 EOM 연동을 함께 전환하는 경계 및 V05 legacy 보존 범위는
[출제팀장 v07 연동 설계](../architecture/CONTENT_TEAM_AUTHORING_PROMPT_V7_DESIGN.md)를 확인한다.
운영 전환은 `eomctl control-plane activate-v07-authoring` → Catalog의
`knowledge_item_v07_activation.py`를 사용한다. Orchestrator의 지침 발행·프리셋 게시와
기존 Pack 활성화를 연결하며, 퇴역 Standard나 슬롯 설정을 다시 bootstrap하지 않는다.

자료는 발문·줄글·표·그림·조건·선지·해설의 의미를 canonical item 구조로 전달한다.
줄글 설명에 무조건 `<자료>` 제목이나 별도 상자를 붙이지 않는다. 비교 수치가 많으면
표도 동등한 선택이며, TABLE-only 문항은 정상이다. 자연스러운 발문 문장 하나를
하드코딩해 모든 문제에 반복하는 방식으로 고치지 않는다.

그림 한 개는 한 개로, 두 개는 독립 PNG 순서로 다룬다. `(가)/(나)`는 필요할 때 HWPX의
편집 가능한 글자이며 PNG에 구워 넣지 않는다. 과학적 label·축·수치와 GPU 소재의
분담은 이미지 계약에서 확인한다. 모델이 만든 이미지 설명을 학생용 본문으로 노출하지 않는다.

## 검증과 근거

- `tests/unit/test_workflow_state_machine.py`: Workflow 전이.
- `tests/unit/test_authoring_reference_boundary.py`: 출제 근거 경계.
- `docs/architecture/CONTENT_TEAM_AUTHORING_PROMPT_V5_DESIGN.md`: 참고 원문과 실행 지침 구분.
- `docs/architecture/HWPX_APPLICATION_API_V0.md`: 출력 application 경계.
