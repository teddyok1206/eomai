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
