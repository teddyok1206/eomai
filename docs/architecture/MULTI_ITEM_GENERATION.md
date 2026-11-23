# 문항 제작 → 다중 생성

## 요청과 범위

- '문항 제작 → 다중 생성'은 '여러 문항 변형'과 '여러 신규 문항'을 구분한다.
  먼저 변형을 완성하고, 신규 문항은 기존 '새 문항 요청'을 N회 실행하는 후속 기능으로 둔다.
- DB에서 기출에만 달린 버튼은 모든 등록 문항의 '변형 목록에 담기'로 대체한다.
  기출·창작·AI 모두 대상이다. 보고서/임베딩 유무로 제외하지 않는다. 등록되지 않은 파일은 대상이 아니다.
- 제목과 순서를 가진 목록을 저장·다시 열고, 시작하면 그때의 revision과 순서를 고정한다.
  Shallow와 Deep은 각각 다른 실행 프리셋과 출제·검토 프롬프트를 사용한다.
  모델과 추론 깊이는 관리자가 프리셋에서 설정하고, 작업은 선택된 공개 revision을 고정한다.
  기존 기출 1:1 계약과 이력은 계속 실행·조회할 수 있어야 한다.
- 사용자가 한 목록을 시작하거나 여러 목록을 시작해도 다중 변형 기능 전체에서 미등록
  자식 Workflow를 최대 3개 유지한다. 빈 자리가 생기면 대기 중인 대상 순서대로 보충한다.
  실제 슬롯은 기존 Orchestrator의 공유 정책으로 배정하며, 예약하거나 선점하지 않는다.
- 결과는 기존 Workflow·검토·Registry로 돌아오고 사람 승인 의미는 바꾸지 않는다.
  결과마다 개별 HWPX와 원본 목록 순서의 합본 HWPX를 다운로드할 수 있어야 한다.

## 시스템 경계

| 책임 | 정본과 실행 경계 |
| --- | --- |
| 이름 있는 목록 | API의 소유자·제목·버전·순서 있는 Item pointer를 담은 작업 지시서. 문항 내용은 저장하지 않음 |
| 실행 | 고정된 주문, 자식 순번과 안정된 operation key. 실제 상태는 Workflow와 출력 소유자에서 읽음 |
| 변형 원본 | Registry exact Item Revision과 content pointer. 실제 사용자의 권한을 검사하고 Graph 기출 출처를 위조하지 않음 |
| 출제·검토·등록 | Catalog·Workflow Runner·Orchestrator 기존 경계. 교과서/Graph grounding은 유지하고 변형 원본 역할을 별도로 지정 |
| 출력 | 기존 Manager 개별 HWPX와 native 합본·검증·발행. 별도 파일 형식과 저장소 없음 |

목록 대상은 Item ID, exact revision ID, manifest SHA-256이다. 저장과 실행에서 identity,
revision·manifest, 접근 가능 상태를 검사한다. 제목이나 화면 분류는 권한·원본 근거의
대체물이 아니다. 허용된 reference material만 기존 staging 경계에서 worker에게 전달한다.
일반 등록 문항은 기출만 대상으로 하는 기존 태그의 의미를 바꾸지 않고 별도 계약으로 표현한다.

## 자료구조와 동시성

- 주 접근은 소유자별 목록·ID 조회, 순서 열람, 다음 대상 claim, 자식 상태 조회다.
  bounded ordered tuple과 set으로 순서와 중복을 확인한다. 실행이 mutable 목록을 다시 읽지 않는다.
- 자식은 실행 ID + 순번으로 식별하고, 같은 admission/output key를 재사용한다.
  listener가 만료된 시작을 재개할 때도 저장된 operation key를 바꾸지 않는다. 새 작업의 전역
  3개 할당은 짧은 DB transaction으로 보호하고 외부 작업은 lock 밖에서 진행한다.
  등록 후의 HWPX·사람 승인은 생성 window를 점유하지 않는다.
- 한 화면의 목록 순회와 중복 검사는 O(n), 한 tick의 새 admission 후보는 최대 3개다.
  소유자별 목록과 미완료 실행에 필요한 인덱스를 둔다. 이미지·한글·풀이 bytes는 저장하지 않는다.
- 한 문항이 실패해도 다음 문항은 진행한다. 부분 성공 시 만든 개별 결과는 받되,
  전체 순서를 채운 합본으로 표시하지 않는다. 응답 유실 때 같은 key로 결과를 확인한다.
- 브라우저가 N번 시작 요청을 보내는 방식은 탭을 닫거나 인증이 만료되면 지속되지 않는다.
  Excel 편성이나 옛 25문항 전용 계획은 일반 변형의 정본으로 삼지 않는다.
  주문과 기존 자식 Workflow/출력만 연결하는 얇은 서버 조정을 사용한다.

## 단기 — 저장·선택

- [x] 요청과 단계, 정본·권한·동시성 경계 문서화.
- [x] 목록의 JSON Schema 2020-12, API DTO, 순서·revision 저장, 재전송·동시 편집 검사.
- [x] 다중 생성 화면 및 등록 문항 공통 담기, 사용자별 저장·다시 열기.
- [x] Shallow/Deep 선택 표시. 신규 다중 생성의 실제 실행은 후속임을 명시.

## 중기 — 출제와 실행

- [x] 기출 전용과 일반 등록 문항의 exact-source reference를 각각 연결하고,
  근거와 검토를 보존한 채 기존 출제/등록 결과로 돌아오는 application 계약 구현.
- [x] 최신 기존 생성 경로는 텍스트·이미지 mode와 별도로 교과서 근거를 강제한다.
  일반 등록 원본은 그 근거의 대체물이 아니다. 원본 파일의 내용은 출제 요구 문자열에
  붙이지 말고, 정확한 원본과 권한을 pin한 별도 workspace 자료로 전달한다.
  기준 Graph에 아직 없는 등록 문항을 위해 원본 재료는 Registry가 검증하고,
  일반 교과서 근거는 기존 GraphRAG가 검증한다. 새 실행계획 변형에만 Registry 원본
  pointer를 넣고 구형 기출 plan의 serializer와 hash는 바꾸지 않는다.
- [x] Worker staging·검토·등록의 원본 provenance와 권한/해시 경계를 검사.
  - [x] 등록 원본 resolver는 정확한 Item·manifest·content와 media pointers를 읽고,
    오래된 선택·철회·byte 손상에 실패한다. 운영 기출·등록 V1.1·출제 V3 표본은 읽기 전용 확인.
  - [x] 공식 새 실행계획, 현재 사용자 재인가, 역할별 프롬프트와 worker 원본 workspace.
  - [x] 기존 등록에 원본 추적 연결. 등록 Item의 Workflow ID를 따라 V43 계획의 원본
    revision을 추적한다. 기출 전용 provenance를 일반 원본에 붙이거나 정본을 갱신하지 않는다.
- [x] 최대 3개 실행 window와 즉시 보충, capacity 대기·실패·재시작·동시 claim 검사.
  - [x] 불변 실행 입력 보존, 전역 3개 claim, 만료 시 같은 admission key 재사용,
    등록·확정 실패의 빈자리 보충을 격리 PostgreSQL에서 검사.
  - [x] 기존 Workflow의 생성·상태 관측을 이 claim에 연결. 응답 유실은 접수된
    실행계획의 운영자·원본·프리셋 pin을 먼저 읽어 동일 Workflow를 붙인다.

### 등록 원본 실행 연결 결정

- Workflow 1.16의 일반 교과서 기반 출제와 기존 역할 결과/사람 승인 규칙을 유지한다.
  내부 admission만 별도 해시가 있는 실행계획 V43을 만들며, 원본 Item Revision·manifest,
  canonical content member, 수준 및 실행 요청자의 ID를 고정한다. 기존 Workflow 요청,
  기출 전용 계획, Evidence Bundle의 역사적 해시와 스키마에는 필드를 추가하지 않는다.
- Shallow는 학습 목표와 핵심 풀이 골격을 유지하고 자료·수치·상황을 실질적으로 바꾼다.
  Deep은 학습 목표만 유지하고 상황·표현·추론 경로까지 새로 설계한다. 두 수준 모두
  단순 복제는 허용하지 않는다. 실행 프리셋 키는 각각
  `registered-item-variation-shallow`, `registered-item-variation-deep`이다.
  모델과 reasoning 값은 해당 프리셋 소유이며 다른 수준이나 일반 출제로 대체하지 않는다.
  관리자 모델 설정의 ‘문항 제작’에 게시된 각 프리셋을 별도 항목으로 표시한다.
  두 초기 프리셋의 생성·검증·게시는 기존 V2 프리셋 절차를 쓴다. 일반 프리셋의 모델 값을
  코드에 복사하거나 아직 게시되지 않은 프리셋을 활성화됐다고 표시하지 않는다.
- 현재 권한 및 원본 생존 여부를 Catalog에서 확인한다. 첫 승인 이후에도 실행 계정과
  원본을 재확인한다. authoring/review에만 검증된 파일과 자료별 명시적 입력 계약을
  stage한다. 근거 packet의 TEXTBOOK과 원본의 Registry provenance는 별도이며,
  source에 없는 데이터나 Graph 인용을 합성하지 않는다.
- 정확한 단원이 원본에 기록돼 있으면 그 고정 metadata를 이용한다. 불확실한 경우
  사용자가 주문에 지정한 기준 단원을 이용한다. 원본이 승인 대기이거나 임베딩되지
  않았다는 이유로 건너뛰지 않는다. 모델에 전달하지 않는 UI 제목은 출제 근거가 아니다.
- 점검은 claim/plan ID indexed lookup과 Item 단건 projection, 원본 본문 및 제한 수의
  media member를 읽는 O(bytes) stage다. 검증된 artifact pointer만 장기 저장한다.
  계획 기록과 Workflow 시작 명령을 같은 transaction에 넣는다. 재실행 시 요청의
  hash와 원본 선택을 검증한 후 기존 명령을 돌려준다. revocation/mismatch는 오류로
  남기고 최신 Item을 대체 원본으로 고르지 않는다.
- 실행 주문은 접수 시점의 정확한 Workflow·Content Pack·선택 프리셋과 명시적 단원
  보완값을 고정한다. 승인된 호출자는 세션과 요청의 ID만 남기고 토큰·비밀번호는 저장하지
  않는다. 백그라운드 dispatch는 최신 Identity 권한을 다시 확인한다. 같은 실행과 순번에서
  기존 production occurrence를 안정적으로 생성해 다른 원본이 같은 단원·조건이라고
  하나의 Workflow로 합쳐지지 않도록 한다.

## 장기 — 출력과 최종 검증

- [x] 자식의 등록 revision과 개별 HWPX를 고정하고 전체 성공 시 순서대로 합본 발행.
  기존 DB curated admission은 승인과 Graph 노드를 요구하므로 등록 직후 결과에 그대로
  쓸 수 없다. 기존 등록 자격으로 제작된 개별 HWPX 발행 pointer를 입력으로 삼아
  기존 native merger·Manager 검증·다운로드를 재사용한다. 가짜 Graph 노드를 만들거나
  일괄 사람 승인하지 않는다.
- 개별 HWPX는 등록 확정 후 기존 자동 렌더러의 작업으로 요청한다. 결정론적 출력
  대기는 생성 3개 제한을 점유하지 않는다. 순번별 안정 키와 결과 build ID로 같은 요청을
  반복하지 않고, 완료 상태·해시는 HWPX Manager가 소유한다. 조회는 묶음으로 한다.
- [x] 등록 결과 열기·개별 HWPX 제작/상태/다운로드를 기존 경로에 연결. 기존 단건/합본
  오너의 결과 의미와 사람 승인 경계는 유지한다.
- 합본은 모든 개별 HWPX가 검증 통과한 경우에만 요청한다. 런의 순번, 출력 build ID와
  Item Revision, 검증된 HWPX Artifact revision·해시를 순서대로 고정한다. 재생성·사람
  승인·Graph 등록 없이 기존 HWPX Manager의 Job, 편집 가능 native 합치기, 독립
  보존 검사, Artifact 커밋과 다운로드를 사용한다. 변형 주문 ID가 합본 Job 멱등 키를
  결정하며 실패·이전 출력 증거는 덮어쓰지 않는다.
- 합본의 정본은 HWPX Manager의 Job 입력 및 발행 Artifact이며 작업 목록 SQL에는 Job
  ID만 저장한다. 대기는 작업 종류와 비종료 상태의 partial index로 읽고, O(n)의 source
  순서 확인과 bounded 파일 staging은 HWPX 환경에서만 실행한다. 동일 Job dispatch는
  advisory lock과 영속 dispatch 기록으로 한 번만 진행한다. 중단 시 이미 나온
  결과를 검증·발행하거나 파일 없이 끝났음을 기록한다. 조건부 실패를 감추거나 또 다른
  합본을 만들지 않는다.
- 운영 설치·프리셋 준비·활성화 순서는 [다중 변형 릴리스](../operations/MULTI_ITEM_VARIATION_RELEASE.md)를 따른다.
- [x] 확정된 결과를 다시 열 때 새 작업이나 출력 없이 결과를 돌려주고 접근 권한은 다시 검사.
- [x] 혼합 출처, 1개/3개 초과, 접근 상실, 중복 시작/발행, 한 자식 실패, 재시작,
  화면에서 다운로드, 기존 단일 출제 회귀를 검증.
- [ ] 여러 신규 문항의 요청·편집 UX 및 수준별 성능 튜닝은 별도 후속.

설계 확인, 합성 검증, 설치본·운영 검증을 구분한다. 이 문서는 배포나 운영 출제,
샘플 승인 또는 프롬프트 정책 변경을 자체 승인하지 않는다.

## 개발 체크포인트 — 2026-11-23 UTC

목록의 API·DB·Studio handoff와 불변 실행 주문/세 자리 동시성은 소스에서 구현했다.
Chromium에서는 실제 컨트롤러에 합성 API를 붙여 DB→목록, 기출/AI 혼합, 순서 변경 후
저장, 응답 유실 재전송, 기존 1:1 단일 입력 연결을 검증했다. 격리 PostgreSQL에서는
같은 키 동시 등록, 편집 충돌, migration 왕복, 실행 입력 보존, 세 자리 보충과 만료 복구를
검증했다. 원본 resolver 외에는 운영에 요청하지 않았고 운영 쓰기는 하지 않았다.

다음 접점은 API의 기존 Workflow admission 및 Orchestrator 실행계획을 사용하는 새 등록
원본 준비다. 기존 1:1은 Graph의 PAST_EXAM/REFERENCE_PATTERN 전용이므로 종류만
바꾸거나 기존 plan hash를 재작성하지 않는다. 새 실행계획의 문서·prompt·review receipt가
맞아야 dispatcher와 '변형 시작' 버튼을 붙인다. 등록된 출력의 HWPX 발행과 다운로드까지가
완료 기준이다. migration과 호환 release는 미활성이다.
