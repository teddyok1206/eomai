# 다중 문항 변형 — 운영 준비와 검증

이 문서는 배포 절차와 시점별 증거를 분리한다. 후보 검증은 운영 활성화나 실제 모델
출제·다운로드를 대체하지 않는다.

## 호환 릴리스

1. Platform/Workflow Runner, Catalog, Application API, Web, HWPX Manager 및 HWPX
   계약을 같은 소스 후보로 준비한다. HWPX Builder의 기존
   `curated-hwpx-render-request/4.0`과 보존 검사 계약은 바꾸지 않는다.
   기존 API unit의 `PYTHONPATH`·drop-in과 패키지의 실제 import 순서를 확인한다.
   앞에 놓인 예전 HWPX 패키지가 새 wheel을 가리지 않는지 운영 서비스 계정으로 검사한다.
2. `20261117_0097 → 20261123_0098`은 세 변형 테이블과 합본 Job의 partial index만
   추가한다. 기존 행·정본·Graph·프리셋은 갱신하지 않는다. 소스와 설치본의 기대
   migration head를 맞춘 후 호환 묶음을 기동한다.
   보호된 release operator의 새 `1.33` context와 `MIGRATION_UPGRADE_0098_FROM_0097`,
   `MIGRATION_VERIFY_0098`을 사용한다. `0097` 이전 DB나 암묵적인 `upgrade head`를
   받지 않으며 이전 context/receipt는 고치지 않는다.
3. API `item_variation_generation_enabled`과 Manager
   `EOM_HWPX_VARIATION_MERGE_ENABLED=1`은 운영 확인 전 끈 채로 둔다. Manager를
   먼저 활성화하고 socket 및 기존 단건·Excel 합본 경계를 확인한 뒤 API를 활성화한다.
   API 플래그를 다시 끄면 새 다중 주문 접수와 dispatch가 멈춘다. 이미 접수된
   Workflow와 HWPX Job은 학습·임베딩 같은 기존 실행과 동일하게 취소하지 않는다.
   실제 저장 목록이 있으면 migration downgrade로 지우지 않는다.

## 독립 프리셋 준비

- 관리자 권한으로 기존 실행 설정 API를 이용해 `registered-item-variation-shallow`와
  `registered-item-variation-deep`을 각각 V2 초안으로 생성한다.
  `POST /api/v1/execution-presets`의 `execution-preset-draft-request/1.0`과
  `target_revision_schema_version=execution-preset-revision/2.0`을 사용한다.
- 같은 compatible Workflow 1.16의 일반 교과서 출제 프리셋에서 검증된 instruction,
  capacity 및 TEXTBOOK retrieval 정책을 들고 오되, 각 모드와 역할의 모델·추론 깊이를
  관리자가 지정한다. 검토의 강화 재검토 후보 등 기존 출시 기준은 삭제하지 않는다.
  일반 출제 프리셋 자체는 변경하지 않는다.
- 기존 모델 평가와 `execution-preset-revisions/{draft_revision_id}/releases` 게시 절차를
  그대로 사용한다. 실행은 선택한 모드의 현재 공개 revision이 없으면 명시적으로 거절한다.
  게시 후 Studio의 ‘관리자 설정 → 모델·생각하는 깊이 → 문항 제작’에서 각각 보인다.
  측정하지 않은 수준 차이·비용·속도를 운영 사실로 가정하지 않는다.

## 사용자 경로 검증

- 새 모델 사용 승인이 있으면 혼합 출처의 작은 목록으로 접수·검토·Registry 등록을
  확인한다. 한두 항목은 Shallow, Deep의 정책 차이를 검토할 샘플로 사용한다.
  다른 사용자 작업이 진행 중이면 기존 슬롯을 교체·비활성화하지 않는다.
- 브라우저에서 기존 단건 출제, 기존 1:1 기출변형, DB→Excel 배치, 기존 승인 대기
  Item의 HWPX와 기존 Excel 합본을 확인한다. 새 변형은 3개 이내에서 보충하며 실제
  등록 결과, 개별 파일, 목록 순서의 합본을 봐야 한다. 재조회나 같은 요청 재전송으로
  출제·HWPX가 늘지 않는지 확인한다.
- 새 동작은 합성 격리 검증과 운영 시연을 구분한다. 소스의 통과 수를 실제 모델 품질,
  사용량, 운영 활성화 증거로 사용하지 않는다.

## 소스 후보 검증 (2026-11-23 UTC)

- `ded5a382`까지의 소스로 기존 단건·1:1 기출변형·DB→Excel·실행 설정·HWPX
  경계를 회귀 검사했다. 격리 Chromium에서 기존 진입점과 새 변형 목록 UI를 확인했다.
- 임시 PostgreSQL에서 최대 3개 동시 접수, 같은 주문 재전송, 두 파일의 실제 HWPX
  합치기를 검사했다. 표·수식·그림 및 목록 순서를 보존했고, 합치기 이후 중단된 Job은
  다시 렌더링하지 않고 복구했다. 동일 다운로드 바이트와 다른 소유자 거절을 확인했다.
- 깨끗한 소스 아카이브에서 플랫폼, HWPX 계약, API, Web wheel을 작성해 신규 코드와
  계약 리소스 포함을 확인했다. 운영 배포·프리셋 게시·실제 Codex 출제·Hancom 육안
  검토는 이 체크포인트에 포함하지 않는다.

## 운영 후보 `ddef89b5` 준비 (2026-11-23 UTC)

- 0097→0098 protected release admission 1.33, API 정본 스키마 3개 mirror 및 권한 경계
  검사를 확인했다. API/Web wheel RECORD, Web 폐쇄 의존성 설치 모의, 임시 PostgreSQL의
  주문·개별/합본 파일 회귀를 통과했다. 후보 소스/아카이브/wheel은 운영에서 보호된
  설치 대기소로 인계됐으나, 이 절 자체는 실제 migration·배포 증거가 아니다.
- QUERY의 기존 provider는 `cf5c5806`, 실제 API build-info는 `da5c8e32`였다. 기존
  provider wheel·설정·코드 구성품을 먼저 대조하고 새 API wheel/설정에 맞춘 후보 pin을
  준비했다. QUERY의 자체 소스와 수치·GPU 설정은 수정하지 않는다.
- 첫 Shallow 초안은 만들었으나 이름이 같은 기본 출제 설정의 모델 목록이 현재 관측
  허용값과 달라 게시하지 않았다. 기존 초안은 보존하고 공식 OBSERVE 또는 현재 허용된
  초기 조합(Terra high/xhigh)을 재대조하여 변경 없는 교과서·Graph 규칙으로 검증한다.
  일반 출제의 프리셋은 바꾸지 않는다.

## 운영 이행·복구·접수 (2026-11-23 UTC)

- 실제 Studio 관리 권한으로 두 기능 프리셋을 각각 공개했다. 기존 일반 출제 설정은
  유지했다. 보호된 작업으로 0098 이행 및 API·Catalog·HWPX 권한 재조정을 완료했다.
- 첫 전환에서 wheel 디렉터리 통과 권한이 맞지 않았고, 이후 API unit의 예전 curated
  HWPX overlay가 후보 wheel을 가려 API 기동을 막았다. 설치 디렉터리는 코드 읽기에
  필요한 범위만 바로잡았다. 운영 서비스 계정의 설치본 import를 확인한 뒤 앞선 overlay
  항목만 제거했다. 기존 converter bundle pin과 보조 서비스의 권한은 유지했다.
- Web은 16:14:23에 내려갔고 16:24:00에 다시 시작했다. DB를 내리거나 이미 적용된
  이행을 반복하지 않고 전진 복구했다. API 직접 응답의 `data.status`와 Studio HTTPS
  응답의 `status`·`application_api_ready`를 각각 확인했다. Web 폐쇄 의존성 설치 및
  재기동 후 새 asset과 실제 활성 프로세스를 확인했다(16:25:20). QUERY owner가 준비됐고
  기존 INDEX 및 인증 브로커는 이 전환으로 재시작하지 않았다.
- Shallow의 기출 2문항을 운영에서 주문 하나로 접수했다. 이는 실행 증거이며,
  각 문항의 등록·HWPX 다운로드를 확인하기 전에는 전체 기능 검증을 완료로 판단하지 않는다.

### 실제 두 문항 주문의 중간 관측 (16:43 UTC)

- 동일 주문을 인증된 Application API로 읽었다. 두 원본은 기존 Catalog 경로에서
  모두 읽기 권한·정확한 revision 검증을 통과했고 같은 교육과정 fallback을 사용했다.
- 1번의 교과서·Graph 근거 context 작업에 기존 `CATALOG_ARTIFACT_COMMITTING` 의도는
  있지만 해당 작업의 NAS 최종 파일과 Artifact Revision 행이 모두 없었다. Graph 근거
  발행 및 출제 Workflow도 없었다. 기존 claim 재확인에서 완료로 복구되지 않았다.
  첫 NAS 저장 중단의 세부 오류는 아직 확인되지 않았다. 이행 전에 만든 계약은 근거
  요청의 UTC 시각을 요청 해시에 포함하지만 파일 작업에는 그 해시만 남긴다. 발행 전
  중단이라 원래 요청 본문이 남지 않았고, 새 시각으로 생성하면 같은 의도를 재현하지
  못한다. 이 기록을 직접 성공 처리하거나 식별자를 바꿔 같은 주문을 새로 제출하지 않는다.
- 2번은 Graph 근거가 발행되고 출제가 시작됐다. 검토 결과가 두 번 시스템 검증을
  통과하지 못해 같은 Workflow에서 기존 세 번째 검토가 실행 중이었다. 16:49에는 세 번째도
  같은 규칙으로 거절되어 기존 네 번째 기술 시도가 실행 중이었다. 이는 새 다중 주문이나
  사람 승인과는 다르다. 단일·합본 다운로드 및 Hancom 육안 검증은 관측하지 않았다.

검토 거절의 정확한 규칙은 `review-result@12.0`의 `output.independent_review_report`에서
`visual_assessment.status=NOT_APPLICABLE`인 결과에 그림 경로나 증거 ID가 남은 경우였다.
현재 canonical JSON·Pydantic·근거 재검증은 보존한다. 이미 있는 Codex 구조화 출력 투영에서
해당 없음 분기만 두 배열을 비우도록 제한한다. 수락한 결과를 수정하거나 방금 실행 중인
검토의 모델·프롬프트·권한을 바꾸지는 않는다. 소스·회귀만 확인했으며 운영 실행에는
아직 적용하지 않았다. 다음에는 Catalog에서 최초 근거 요청과 발행 의도를 함께 고정하여
같은 작업으로 재현하는 경계를 먼저 검증한다. 그 뒤 호환 릴리스를 반영하고, 실제 단일 및
합본 파일 3개가 발행되는지 다시 확인한다.

복구 설계의 소유자는 변형 화면이나 Runner가 아니라 Catalog 근거 발행이다. 최초 요청의
멱등 키로 검증된 요청(스냅샷·정책·요청자·예산·UTC 시각·hash)을 파일 저장 전에 고정한다.
재확인은 그 키의 인덱스 조회로 시작하고, 권한과 원래 pointer를 재검증한 뒤 같은 Job/Artifact
intent를 이어간다. NAS 바이트나 대형 Evidence 본문은 DB에 복제하지 않는다. 재시작·동시
재전송에서도 원본 요청의 해시가 바뀌어서는 안 된다. `now()`를 다시 계산하거나 새 ID로
재생성하는 대안은 참조와 당시 권한 근거를 바꾸므로 적합하지 않다. 이미 고정된 본문이 없는
과거 미완료 작업에는 이 방식이 자동 복구 권한을 부여하지 않는다.

## 문항별 설정 준비 후보 (2026-11-23 UTC)

- 설정 준비는 새 `item-production-settings` 정의 **1.0.0**만 공식 Workflow import로 등록한다.
  일반 제작·1:1 기출변형 정의와 기존 프리셋 revision은 갱신하지 않는다. 준비 단계는 현재
  해당 모드의 공개 프리셋에서 검증된 공유 authoring role/model을 사용한다.
- `0098 → 0099`는 설정이 포함된 주문 저장·접수 재시도 기록과 근거 준비 pointer를 추가한다.
  보호된 operator context `1.34`, `MIGRATION_UPGRADE_0099_FROM_0098`을 사용하고,
  Catalog runtime의 새 테이블 권한은 조회·추가만 준다. 시작 전 기존 QUERY pin을 확인하고,
  변화가 없는 INDEX 및 인증 브로커를 재시작하지 않는다.
- 운영 준비 창에서 같은 목록을 새로고침해도 완료된 설정을 찾을 수 있어야 한다. 목록을 고치면
  다시 준비해야 한다. 이후 실제 순번 2개를 등록하고 개별 HWPX 2개와 합본 1개를 받아야 한다.
  이 절의 소스·격리 검증은 실제 운영 반영 또는 실제 Codex 출제 완료의 증거가 아니다.

### 운영 반영 (2026-11-23 18:25 UTC)

- API와 Web의 실제 설치 SHA가 `c6d06c50c465c6195cda01461800fb873b5ec12a`로
  일치한다. 보호된 이행에서 DB `0099`, API·Catalog·HWPX 권한 조정과 새 설정 준비
  정의 1.0.0 등록을 확인했다. 실제 HTTPS 준비 응답 `READY/ACTIVE`와 새 다중 생성
  자산을 확인했다. INDEX와 인증 브로커는 기존 상태로 유지했다.
- 이 시점에는 실제 Studio 계정 인증 대기다. 변형·신규 각 2문항의 설정 준비, 등록,
  개별·합본 HWPX 상태와 다운로드는 후속 증거에 별도로 기록한다.

### 운영 역할의 접수·출력 권한

다중 제작의 주문과 자식 상태는 API가, 개별 HWPX와 합본 파일의 발행은 HWPX Manager가
소유한다. 주문·순번·원본과 설정은 기존 immutable pin을 그대로 사용한다. API는 기존
큐의 인덱스 순서, 트랜잭션 잠금, lease와 멱등 키로 최대 세 작업만 접수한다. 큐 비용과
사용하는 인덱스는 바뀌지 않는다. 기존 API 역할의 열 권한에 접수 시도·오류와 HWPX 포인터
열이 빠졌으므로 해당 열만 추가한다. 이력·원본·다른 테이블을 변경하거나 API에 주문·자식
전체 UPDATE를 주지 않는다. 배포는 기존 API 역할 조정 절차로 적용하며 대기 주문을 유지한다.
검증은 소유자 역할이 아니라 그 제약과 동일한 임시 역할로 수행한다.

합본 요청은 API가 기존 방식대로 소유자의 성공한 개별 빌드를 지정된 순서대로 읽어
만든다. 기존 `variation-hwpx-merge-order/1.0`의 최대 50개 포인터를 기존 HWPX Unix
소켓의 새 요청 종류로 보낸다. 서버 측 응답은 작은 `variation-hwpx-merge-receipt/1.0`
결과로 Job ID 또는 안정된 실패 코드를 돌려준다. API의 DB 역할에 공용 `jobs` 쓰기
권한을 주는 대안은 합본 외의 작업까지 생성할 수 있으므로 채택하지 않는다.

Manager는 소켓의 고정된 호출자 UID와 주문자의 현재 출력 권한을 확인하고 기존 합본
큐에 `variation-merge:<run>`으로 등록한다. 조회는 기존 Job ID로 유지하며, 제출과
포인터 기록 사이 중단이 생기면 같은 Job만 반환한다. 내용이 달라진 재전송은 거부한다.
Manager가 실행할 때는 개별 빌드의 소유자·Item Revision·Artifact Revision·해시를
기존 검증 경계에서 확인하므로 NAS 자료는 API나 DB에 복제하지 않는다. 입출력 포인터
검사는 문항 수에 선형이며, 원본 Job의 유일 키와 기존 정렬 인덱스를 유지한다. 임시
소켓과 역할로 승인·중복·다른 소유자·역순/손상 포인터, 일시 중단 후 재시도를 검증한다.

### 운영 진행 증거 (2026-11-23 18:54 UTC)

- 실제 Studio 인증으로 승인 원본 2개에 대해 `SHALLOW` 설정을 준비했다. 공유 1번
  슬롯의 첫 설정 결과는 정상 커밋됐지만 전용 Workflow의 완료 전환이 거절됐다.
  Runner `b407bcd3`로 하나의 정확한 설정 전용 정의·결과 계약만 완료 가능하게 했다.
  공식 reconcile로 첫 Workflow와 Job을 그대로 완료했고, 같은 준비 요청을 다시
  보내도 결과 두 건과 hash가 바뀌지 않았다. 이전 명령의 실패는 보존했다.
- 운영 API의 제한 역할로는 접수 및 출력 상태의 일부 열을 쓸 수 없어 대기가 멈췄다.
  `cfb685d4`의 범위에 맞춘 권한 조정과 API 반영으로 기존 주문을 진행시켰다.
  두 번째 문항의 일시적 Catalog 저장 오류는 고정된 같은 근거 요청으로 재시도해
  통과했다. 두 문항은 별도 기존 출제 Workflow로 들어갔다.
- `6b075b63`의 API/HWPX Manager 호환 패키지를 운영에서 함께 활성화했다. Production
  Unix 소켓의 사전 검증 및 실제 HTTPS 준비 응답을 확인했다. 작성·검토 슬롯, QUERY,
  INDEX, 인증 브로커는 재시작하지 않았다. 이 체크포인트는 제작 과정 중의 증거이며
  아직 등록, 개별·합본 파일 다운로드, 신규 2문항 통과를 뜻하지 않는다.

- 첫 변형의 Registry 등록이 끝난 뒤 API가 목록 상태를 갱신하지 못했다. 등록 기록을
  읽는 경로만 준비된 V2 자식을 기존 원본 전용 V1 구조로 검증하고 있었다. 주문에
  고정된 계약에 따라 접수·조회·등록이 같은 역직렬화를 사용한다. Workflow ID 유일
  키로 찾은 자식만 잠그고, 원본이 있을 때에는 기존과 동일하게 자기 자신으로의
  등록을 거절한다. 등록된 Item, 주문 설정 및 기록은 변경하지 않는다. 운영과 같은
  제한 역할로 신규/변형 두 항목의 등록 재전송과 출력 준비를 재현·검증했다.

- 합본의 현재 사용자 재인가는 기존 Excel 내보내기와 같이 Identity의 활성 상태,
  비밀번호 변경 필요 표시 및 현재 역할만 읽는다. 비밀번호·해시를 읽는 관리자 계정
  상세 조회는 HWPX 소유자에게 허용하지 않는다. DB 권한, 주문 Job, 포인터는 그대로다.

### 실제 변형 2문항 — 통과 (2026-11-23 19:08 UTC)

- API의 V2 등록 결과 판독 `acc51aed`와 Manager의 재인가 `b719cce0`을 각 역할에만
  반영했다. 접수 당시 주문 `variationrun_a76f72420c239445694c7fa4163ad761`의 두
  기존 Workflow가 서로 다른 Item Revision을 등록했다. 새 주문이나 중복 등록 없이
  다른 기능과 동일한 단건 HWPX 두 개와 합본 Job 하나를 완료했다.
- 실제 Studio 인증을 사용한 운영 API에서 세 파일을 각각 두 번 받아 ZIP 무결성과
  핵심 문서 XML을 확인했다. 두 번 받은 bytes가 같고 다운로드 SHA-256이 발행된
  각 파일의 hash와 일치했다. 이 검사에 Hancom 육안 관찰은 포함되지 않는다.
- 같은 로그인에서 `NEW` 2문항 설정 준비를 접수했다. 실제 신규 제작·다운로드와
  Deep 실제 출제는 이 체크포인트에서 아직 확인되지 않았다.

### 실제 신규 2문항 — 통과 (2026-11-23 19:18 UTC)

- 두 문항 모두 오류나 접수 재시도 없이 표준 Workflow를 거쳐 서로 다른 Item Revision을
  등록했다. `variationrun_04e71dffd8f06b59bc0a2c611599601d`의 개별 파일 두 개와
  합본 한 개를 운영 API에서 인증 다운로드했다. 같은 주문 재전송과 상태·다운로드 재조회가
  새 문항이나 출력을 만들지 않았다. 누적: 별도 주문 2개, Item 4개, 서로 다른 출력 6개.

### 교차 출처 운영 검사

- DB 창작 조회에서 **승인·등록된 기존 창작** 1개와 공식 기출 문항은행의 **기출** 1개를
  선택하고 하나의 `SHALLOW` 목록에 담는다. 최초 요청부터 Item ID, Revision, Manifest
  SHA를 같이 고정한다. 미등록 한글 파일, AI 신규 결과, 비슷한 문항으로 바꿔 통과시키지 않는다.
- 검증점은 DB projection → API 목록/설정 → Catalog 원본 읽기 → 작성/검토 슬롯과
  교과서 근거 → Registry 등록 → 개별 HWPX → 목록 순서의 합본이다. 각 단계의 정본
  pointer와 writer 권한을 확인한다. 목록 저장, 준비 및 제작의 재전송에서 결과 ID가
  달라지지 않는지 확인한다. 운영 파일 통과와 육안 품질은 구분한다.
- 실패가 관측되면 기존 결과·요청을 보존하고 해당 경계의 동일 계약을 임시 역할과
  합성 두 출처로 재현한다. 검증 전에는 등록 자격·Graph 출처·권한 문턱을 낮추지 않는다.

#### 연결부 점검 (2026-11-23 UTC)

- Web `c6d06c50`의 DB 창작 상세와 기출 상세는 같은 `variationAction`을 호출한다.
  창작은 외부 원본 조회의 현재 등록 포인터를, 기출은 공식 기출 문항은행 포인터를 쓴다.
  Catalog `c6d06c50`의 공통 원본 읽기는 정확한 Registry revision/manifest와 `ITEM_CONTENT`
  소유자를 확인한다. 준비와 제작은 같은 원본 읽기 계약을 쓰며, 원문을 교과서 근거로
  재분류하지 않는다. 임베딩, 대체 원본, 파일명 매칭에 의존하지 않는다.
- 실제 서비스 pin 기준 API `acc51aed`–Runner `b407bcd3`에서 `workflow-role/1.42.0`
  bundle hash가 같다. API–HWPX Manager `b719cce0`의 합본 receipt schema hash도 같다.
  접수/출력 포인터는 API의 좁은 권한, Artifact 및 합본 Job은 HWPX Manager가 소유한다.
  권한을 넓히거나 Wiki의 설명만으로 버전 호환을 간주하지 않았다.
- 118개 회귀(Registry 계약/철회, 구 1:1 경로, 설정 완료, 대기열 동시성, 제한 역할,
  Web/API, 전송·저장·실제 native 합본)를 통과했다. 이 검사는 실제 창작 출제를 대체하지 않는다.

- 운영 보관 주문을 원본 revision과 대조했다. 완료된 변형은 기출 두 문항뿐이며, 신규 두
  문항은 원본이 없다. 실제 창작 변형의 완료 증거를 재사용할 수 없었다. 창작 조회와 동일한
  exact lineage의 승인·등록 후보 1,035건에서 canonical Item Content 1.0 포인터와
  Artifact 해시가 일치했다. 이는 원문 바이트나 실행 결과의 검사와는 구별한다.
- 합성 기출·창작을 한 설정 요청에 넣어 Registry→Catalog workspace에서 별도 원본
  바이트와 순번이 보존되는지, 창작 원본의 동일 크기 바이트 변경·요청자 자격 철회가
  거절되는지 검사했다. 해당 집중 회귀 46건 통과. 운영 혼합 검증은 Studio 인증 대기다.

#### 실제 기출·창작 혼합 주문 (2026-11-24 UTC)

- 공식 기출 문항은행의 승인 원본 1개와 창작 DB의 승인·등록 원본 `10310`을 같은
  `SHALLOW` 주문 `variationrun_7e8f4e4d243de79ad5e699ee7ef5b65d`에 고정했다.
  목록 순서는 1번 기출, 2번 창작이다. 공유 슬롯 01에서 준비 작업 한 건으로 문항별
  설정 두 건을 발행했고, 동일 준비·제작 재전송은 같은 결과와 주문을 반환했다.
- 두 작업의 `resolved-execution-plan/43.0`에서 실제 주문자, 계획 해시와 각 원본의
  Item ID·revision·manifest hash가 목록과 일치했다. 두 작업 모두 별도 교과서 근거를
  가진 기존 `generic-item-development/1.16.0`을 실행했다. 등록·출력 전에 원본의 현재
  버전과 승인 상태가 유지되는 것을 확인했다.
- 창작 쪽 첫 검토는 실행 결과가 유효했으며 `CANDIDATE_FINDING_PRESENT`, `EVIDENCE_GAP`
  판정으로 강화 검토와 자동 수정 1회를 거친 뒤 수정본이 검토를 통과했다. 동일 주문의
  기존 품질 경로였고 최초 출제·검토 이력은 보존됐다. 두 작업의 접수 시도는 각각 1회였다.
- 현재 소스에서 원본·설정·API/Web·HWPX 전송 경계의 회귀 47건을 재실행해 통과했다.
- 02:27까지 두 자식의 기존 검토·등록 Workflow가 완료됐다. 기출 결과
  `itemrev_df5c3c2165c745a883ac5f487812469a`, 창작 결과
  `itemrev_b4c42e60928c45e99c817b73bb6656c2`는 각각 원본과 다른 신규 문항이고,
  등록 receipt와 단건 HWPX의 Item Revision이 일치했다. 운영 재조회에서 준비 1건,
  주문 1건, 자식 2건, 등록 2건, 개별 빌드 2건, 합본 Job 1건이었다.
- 기출 개별 파일과 창작 개별 파일의 검증 결과는 모두 `PASS`였다. 합본 receipt의
  source position `[1, 2]`와 입력 빌드 ID·SHA-256 순서가 원래 목록과 일치했다.
  실제 Studio 인증을 사용한 운영 API에서 세 파일을 각각 두 번 받아 ZIP 무결성,
  핵심 XML, 저장 해시와의 일치, 동일 바이트 재다운로드를 확인했다. Hancom 육안 품질과
  Deep 모드 실제 출제는 이 검사에 포함하지 않았다.
- 완료 후 이전 기출·신규 성공 주문과 초기 두 실패 기록이 그대로였고, 두 혼합 원본의
  승인 상태·현재 Revision도 보존됐다. 이번 혼합 주문에서는 추가 코드 변경이나 운영
  재배포가 필요한 기술 오류가 없었다.

### 통합 런타임 릴리스 (2026-11-24 UTC)

- 운영 소스는 GitHub main에 게시한 `d5b9ebfcc7e44388194b484b4218c5b402bfab20`이다.
  다중 변형 정리 및 v07 처리 지원을 포함한다. API·Catalog·Workflow Runner·HWPX
  Manager는 같은 보호된 wheel 집합을 실제로 읽는 것을 각 실행 프로세스에서 대조했다.
  Web은 동일한 다중 변형 자산 SHA-256을 실제 HTTPS에서 확인했고 재기동하지 않았다.
  Builder·유사도 QUERY/INDEX·인증 브로커·채팅의 pin은 변경하지 않았다.
- 배포 경계의 기존 세 실패는 메인 테스트가 `0087`을 요구한 상태에서 실행 코드가
  `0097`까지 올라간 기준 불일치였다. 통합 후보에는 운영 head `20261123_0099`와
  일치하는 비대화식 배포 호출, migration 버전 검사, 허용 callback 목록이 들어 있다.
  이 세 검사 및 기존 사용자 경로·격리 PostgreSQL·HWPX 회귀를 포함한 421건,
  canonical schema/mirror 검사, wheel RECORD 검사를 통과했다.
- 첫 변경 시 호스트의 systemd reload가 26.7초 걸려 25초 예산을 넘겼다. 이전 경로를
  복원하고 기존 서비스를 모두 다시 가동한 뒤, 재시도에서는 기존 프로세스를 유지한
  채 reload 완료부터 확인하고 교체했다. 03:39 UTC에 실제 HTTPS `READY/ACTIVE`와
  기존 Manager 소켓의 미존재 빌드 응답을 확인했다. 이 배포는 DB migration,
  출력 재생성, 새 모델 실행을 하지 않았다.
- v07 **런타임 지원**과 **신규 출제에서 사용하는 지침**은 구분한다. 운영의
  `standard-item`은 `RETIRED`이고 목적지인 `knowledge-grounded-item`만 활성이다.
  기존 V15 발행 절차는 활성 Standard V18을 요구하므로 적용하지 않았다. v07 지침
  묶음과 새 활성 Pack은 아직 발행·전환하지 않았으며 현행 `1.20.19`를 사용한다.
  후속 전환은 퇴역 프리셋을 재활성화하지 않고 검증된 지침만 발행해 현재 Graph
  출제 프리셋의 모델·추론·슬롯·교과서 접근과 기존 실행 pin을 보존해야 한다.

### v07 지침과 Pack 활성화 (2026-11-24 04:15 UTC)

- GitHub main의 발행 도구 `fe969a6d187756138584fa700751a8e077d76b98`를 공식
  오프라인 wheel로 빌드하고, 설치본의 격리 DB 재전송을 검증했다. 운영에는
  `eomctl control-plane activate-v07-authoring`만 실행했다. DB migration, 새 모델
  호출 및 API·Catalog·Runner·HWPX·Web·QUERY/INDEX·인증 브로커 재기동은 없었다.
- Studio가 사용하던 Pack 환경 키 `development`의 활성 Pack을 `1.20.19`에서
  `1.20.20`(`packrel_a5c01965457c4b1083c4b66215340b55`)으로 바꿨다.
  신규 출제·Shallow·Deep의 지침 후속 revision을 같은 transaction에서 활성화했다.
  종전 Pack과 각 출제 프리셋 revision은 여전히 발행 상태에서 exact pin으로 조회된다.
- 현재 실행 중인 API/Catalog 설치본의 실제 Pack binding과 요청 해석을 읽기 전용으로
  확인했다. 세 모드 모두 1.20.20과 Standard V18 지침을 선택하며, 출제·그림·검토에
  연결된 v07 참고본 하나의 실제 저장 bytes는 수락한 원본과 일치했다. 모델·추론·
  worker pool·교과서 접근을 포함해 지침/참고 포인터 이외의 정책 해시가 전후 동일했고,
  `standard-item`의 기존 revision과 `RETIRED` 상태도 그대로였다.
- 같은 운영 전환을 재조회하는 실행은 `changed=false`와 같은 Pack·프리셋 ID를
  반환했다. 실제 HTTPS `READY/ACTIVE` 및 서비스 invocation이 전후 동일했다.
  격리 회귀 230건에는 중간 실패의 전체 전환 롤백, 이전 핀 보존, 종료 결과 재전송,
  기존 권한·출제·변형·Pack 경계가 포함된다. 이 검사는 신규 문항 생성이나 교육 품질
  평가가 아니다.

### 신규 다중 문항 직접 설정 운영 반영 (2026-11-27 16:03 UTC)

- `35a85bfb1d28b04d7a3f4c590e48b833805cd554`의 검사된 API·API 계약·Web wheel을
  독립된 보호 릴리스에 설치했다. 기존 배점 수정과 Excel/HWPX 입력 검증을 제공하는
  `c2d63c82`·`d81ace3e`의 import fallback은 유지했다. GitHub에는 별도
  `hotfix/new-item-batch-completion-20261127` 브랜치를 게시했으며 `main`은 변경하지 않았다.
- 운영 서비스 계정으로 V2 자동 설정과 V3 직접 설정의 wire를 양쪽 설치본에서 검사했다.
  먼저 API를 전환해 16:03:07에 `READY`, Web 전환 뒤 16:03:36부터 실제 Studio HTTPS의
  `READY/ACTIVE`를 확인했다. 새 제작 화면 JavaScript 3개가 설치 파일과 바이트 단위로
  일치하고, 비인증 목록 조회는 401을 반환했다.
- Catalog·Workflow Runner·HWPX Manager는 재시작하지 않았다. DB 이행, 프리셋·Pack
  변경, Kakao 수집, 신규 실출제 및 HWPX 재생성은 이번 전환에 포함하지 않았다. 브라우저·
  임시 PostgreSQL 및 합본의 격리 검증은 실제 신규 출제 2문항 시연과는 구분한다.
