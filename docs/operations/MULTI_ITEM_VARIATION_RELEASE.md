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
