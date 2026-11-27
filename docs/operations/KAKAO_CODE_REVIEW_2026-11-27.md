# KakaoTalk 코드 검수 — 2026-11-27 UTC

먼저 고칠 것은 **사진을 받았다는 표시와 위치를 확인했다는 표시 분리**, **연결 설정을
다시 읽고도 이전 버전으로 수집하는 화면**, **서비스 재시작 후 PDF를 이어받는 경로**다.
보고서는 수집 이력이 많은 학생을 대상으로 기간 선택과 실패 복구를 검증한 뒤 넓힌다.

검수 기준은 `1a93c8ed` 소스다. 운영 `eom-api`, `eom-web-gui`,
`eom-catalog-application-runner`가 각각 `active`임을 읽기 전용으로 확인했다. 설치
설정은 한 방 수집, 학생별 `PRIVATE_NAS`, 보고서 공유 슬롯이다. 활성 상태나 설정은 실방
업무 완료의 증거가 아니다. 최근 수집기 설치 기록과 기존 운영 검증은 [운영 체크포인트](KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md)를
따른다. 별도 작업 폴더에 있던 MANUAL/Catalog 연결 책임 정리 미커밋 변경은 검수 기준 또는
배포에 섞지 않았다. 아래 항목은 코드에서 확인한 동작과 그 영향이며, 새 실방 재현, 실제
학생 데이터 열람, 신규 PDF 발행, 슬롯 실행 또는 카카오 메시지 전송은 하지 않았다.
감독 수집, 보고서 실행, 학생 NAS 보관·명부, 파일 수신 계약과 Studio/API 경계의 기존
집중 회귀 212건을 격리 실행해 통과했다. 이 숫자는 아래 위험 항목이 이미 수정되거나
실방 문제가 재현됐다는 뜻은 아니다.

## P1 — 수집·보고서 흐름을 멈추거나 결과를 잘못 이해하게 하는 수정 후보

| ID | 코드에서 확인한 점과 사용자 영향 | 담당 경계와 수정·확인 기준 |
| --- | --- | --- |
| K01 | [수집기가 받았으나 위치 미확정인 사진을 보존](../../services/kakao_archive_collector/eom_kakao_archive_collector/supervised_room.py#L336)하지만, [상태 응답](../../services/catalog_service/eom_catalog_service/kakao_supervised_service.py#L50)은 확인된 대상의 `photo_capture_ids`만 세고 [화면](../../apps/web_gui/eom_web_gui/static/kakao-supervised-room.js#L35)에서 그 숫자를 ‘수신’으로 부른다. 따라서 **사진 0개 수신**과 **받은 자료에 사진 있음**이 동시에 가능하다. 대상 확인은 CSV 메시지 연결과도 별개다. | 영수증에서 **파일 보관 / 화면 사진 대상 확인 / 메시지 연결**을 별도로 보여준다. 0개와 미확인 상태를 구별한다. `CSV 1개 + 미연결 사진 1개` fixture에서 양쪽 화면의 수와 문구가 맞고 PDF에는 임의 삽입하지 않는지 검사한다. |
| K02 | [열린 방 UI](../../apps/web_gui/eom_web_gui/static/kakao-supervised-room.js#L51)는 같은 창·방이면 새 `bindingVersion`을 받더라도 `scope`를 교체하지 않는다. [새 수집](../../apps/web_gui/eom_web_gui/static/kakao-supervised-room.js#L61)은 그 이전 확인값으로 전송하고, [Catalog](../../services/catalog_service/eom_catalog_service/kakao_supervised_service.py#L168)는 정상적으로 `PRECONDITION_FAILED`를 반환한다. 화면 안에서 최신 연결을 받아도 오류가 반복될 수 있다. 이전에 발생한 개별 문의를 이 코드만으로 설명했다고 단정하지 않는다. | Web 수집 상태 소유자가 미접수로 확정된 경우 새 연결 버전을 반영한다. 응답만 유실된 기존 주문이나 진행 중인 작업의 요청은 그대로 보존한다. 같은 창·방 그대로 연결 수정 → 새 수집 1회, 응답 유실 → 같은 키 재조회만 되는지 Chromium에서 검사한다. |
| K03 | [PDF 실행 대기열](../../services/catalog_service/eom_catalog_service/kakao_pdf_coordinator.py#L21)은 프로세스 메모리에만 있고, [출력 신청](../../services/catalog_service/eom_catalog_service/kakao_delivery_application.py#L106)을 같은 키로 다시 전송해야 `PENDING`/`RUNNING`에 다시 신호를 보낸다. [Catalog 재시작 루프](../../services/catalog_service/eom_catalog_service/application_runner.py#L562)는 빈 큐를 읽기 때문에 제작 접수 뒤 재시작하면 이후 상태 조회만으로는 멈춘 출력이 이어지지 않는다. PDF·DB 정본은 유실되지 않는다. | 기존 Export 소유자에서 진행 중인 정확한 레코드를 복구하도록 한다. 현재 접근 권한, 고정 입력 해시, 실제 실행 종료 증거, 기존 Job·산출물이 확인되어야 한다. 조회 GET에서 새 제작을 시작하거나 실패 이력을 고치지 않는다. 임시 DB에서 접수 직후, 렌더링 직후, 발행 직전 중단을 구분해 재시작 후 **출력 1개**를 검증한다. |
| K04 | [보고서 원본 조회](../../services/catalog_service/eom_catalog_service/kakao_report_sources.py#L153)는 기간과 무관하게 해당 학생의 원본을 모두 순위화한 뒤 최대 12개를 적용한다. [입력 준비](../../services/catalog_service/eom_catalog_service/kakao_report_evidence.py#L139)에는 이미 해당 기간과 앞뒤 문맥만 고르는 단계가 있지만, 원본 선택 상한에 먼저 걸리면 이 단계에 도달하지 않는다. 이력이 쌓이면 하루치만 필요해도 `KAKAO_REPORT_INPUT_LIMIT`가 날 수 있다. | 검증된 범위와 필요한 앞뒤 문맥을 기준으로 증거를 찾고 그 범위에 한도를 적용한다. 질문을 먼저 구성한 뒤 요청 기간을 적용하고, 날짜·순서 미확정 범위는 표시한다. 13개 이상 원본에서 하루와 다음 날 늦은 답변을 선택하는 회귀를 격리 DB에 둔다. |
| K05 | [보고서 자식 실행](../../services/catalog_service/eom_catalog_service/kakao_report_batch_execution.py#L104)은 매핑되지 않은 오류를 일정한 20초 재시도로 보낸다. 예를 들어 변경 없이 해결되지 않는 저장 상태 오류는 이 방식으로 다음 상태가 되지 않는다. [대기열 커서](../../services/catalog_service/eom_catalog_service/kakao_report_batch_service.py#L284)는 현재 학생이 끝나야 다음 학생을 고르므로, 같은 신청의 나머지 학생이 계속 대기할 수 있다. 또한 `due()`에서 고정 레코드를 해석하지 못하면 예외 처리가 시작되기 전이며, 바깥 루프에는 일반 경고만 남는다. | 보고서 실행 소유자가 영구 계약 오류와 일시적 관측 오류, 실행 중 폴링을 구별한다. 영구 오류는 학생 단위의 명확한 검토/실패 상태로 남긴다. 실제 Workflow가 살아 있는지 불명확하면 다음 학생을 투입하기 전에 동일 Worker 실행을 안전하게 확인한다. 합성 3학생 중 가운데 실패·일시 장애를 따로 검증한다. |
| K06 | [학생 폴더 갱신 예약](../../services/catalog_service/eom_catalog_service/kakao_student_archive_updates.py#L57)은 원본 수락 시점에 학생이 연결돼 있어야만 만들어진다. [보고서 원본](../../services/catalog_service/eom_catalog_service/kakao_report_sources.py#L69)은 이 예약에 적힌 매핑까지 요구한다. 새 학생이 먼저 질문하고 조교가 나중에 학생을 등록·연결하면 이전 정식 원본이 보존돼도 보고서와 학생 폴더에 자동 포함되지 않는다. 현재 설계는 잘못된 자동 재배정을 막기 위해 보수적이다. | **과거 수신물 연결 검토**라는 명시적 단계를 추가한다. 같은 방을 증명하고 등록한 학생과 고정 원본을 권한 있는 사람이 확인할 때만 연결한다. 이름이 같거나 최신 연결이라는 이유로 기존 자료의 학생을 바꾸지 않는다. 첫 질문→나중 등록, 오등록·동명이인, 접근 회수 케이스를 구분한다. |
| K12 | 공유 슬롯용 [보고서 본문 전처리](../../services/catalog_service/eom_catalog_service/kakao_report_evidence.py#L180)는 참여자 표기와 특정 연락처·URL 패턴을 가린다. [본문 선별](../../services/catalog_service/eom_catalog_service/kakao_report_evidence.py#L249)에서 식별 규칙에 걸리지 않은 자유 입력(예: 조교가 본문에 쓴 학교·반·이름)은 그대로 남을 수 있다. 명부 컬럼이나 원본 사진을 슬롯에 직접 실어 보낸다는 뜻은 아니며, 운영 노출 여부는 확인하지 않았다. | 슬롯에 필요한 학습 대화와 학생 등록 문구를 구분한다. 등록 내용을 제외하거나 검토가 필요한 입력으로 보류하며, 원문 가림과 접근 권한 검사를 담당하는 기존 입력 준비 경계에 둔다. 합성 식별 정보만 쓰고 원본·명부 내용은 진단 로그에 남기지 않는다. |

## P2 — 반복 사용과 자료 누적 시 생기는 문제

| ID | 코드에서 확인한 점과 사용자 영향 | 담당 경계와 수정·확인 기준 |
| --- | --- | --- |
| K07 | 횟수 제한 제거 뒤 [최신 수집 상태](../../services/orchestrator/eom_orchestrator/kakao_supervised_control.py#L153)는 방의 마지막 시도를 찾을 때 역순으로 파일을 읽는다. [받은 자료 확인](../../services/catalog_service/eom_catalog_service/kakao_capture_intake_service.py#L191)도 최근 창별 모든 시도를 메모리로 읽고 나서 방과 등록 여부를 거른다. 서로 다른 방을 많이 수집하면 표시용 조회가 한 창의 전체 작업 수에 비례한다. 현재 성능 장애를 재현한 것은 아니다. | 기존 불변 수집 영수증을 정본으로 두고, 방별 마지막 작업·최근 받은 자료를 순번으로 인덱싱하고 페이지 단위로 읽는다. index 쓰기 전 중단에서는 영수증으로 복구한다. 수집 횟수 제한을 되살리지 않고 합성 500시도에서 열람 비용과 누락을 측정한다. |
| K08 | [학생별 현재 CSV](../../services/catalog_service/eom_catalog_service/kakao_student_archive_plan.py#L69)는 새 원본마다 기존 CSV 전체와 합쳐 다시 쓴다. [행·바이트 상한](../../services/catalog_service/eom_catalog_service/kakao_student_archive_rows.py#L157)을 넘으면 같은 입력으로는 해결되지 않지만 [갱신 대기열](../../services/catalog_service/eom_catalog_service/kakao_student_archive_updates.py#L122)은 해당 학생의 뒤쪽 갱신까지 막으면서 계속 기다린다. 정식 원본은 유지되는데 NAS 보기용 갱신만 멈출 수 있다. | Catalog의 정본은 그대로 두고 학생별 투영의 한도·보류를 노출한다. 분할 보관은 실제 용량 측정 후 적용한다. 누적 비용과 현재 CSV 복구, 상한 도달·NAS 일시 오류·다른 학생 진행을 분리해 검사한다. |
| K09 | [보고서 학생 선택](../../apps/web_gui/eom_web_gui/static/kakao-reports.js#L158)은 현재 채널이 아니라 [권한 내 공용 학생 목록](../../apps/application_api/eom_api/routers/kakao_students.py#L58)을 읽는다. 다른 채널에만 연결된 학생이나 연결이 없는 학생도 고를 수 있어 불필요한 요청 뒤에 데이터 없음이 나온다. [현재 채널·매핑 검사](../../services/catalog_service/eom_catalog_service/kakao_report_sources.py#L57)가 있어 이 자체를 다른 학생 원문 노출로 판단하지 않는다. | 현재 채널에서 보고서에 필요한 학생을 `준비됨 / 방 연결 필요 / 대상 기간 자료 없음`으로 구분한다. 서버의 기존 채널 매핑 조회와 권한을 사용하고, 학교·전화번호를 보고서 검색/슬롯 데이터로 복제하지 않는다. |
| K10 | [보고서 상태 자동 조회](../../apps/web_gui/eom_web_gui/static/kakao-reports.js#L278)는 성공 응답을 받을 때만 다음 조회를 예약한다. 일시 네트워크 단절이나 게이트웨이 오류가 한 번 발생하면 실제 작업이 계속 진행되어도 화면은 사람의 `진행 상태 확인` 클릭까지 갱신되지 않는다. | 기존 조회만 제한된 간격으로 재시도한다. 권한 회수·채널 이동·완료에서는 즉시 중단하며 새 보고서를 접수하지 않는다. `502 1회 → 기존 요청 완료`를 브라우저에서 확인한다. |
| K11 | [보고서 초안 사진 1장을 열 때](../../services/catalog_service/eom_catalog_service/kakao_report_workspace.py#L128)도 전체 초안과 입력·출력 근거를 열어 모든 사진의 표시 데이터를 만든 뒤 한 포인터를 가져온다. 사진을 여러 장 확인할 때 같은 초안 해석·투영 비용이 반복된다. 다운로드 중 권한 재검증은 유효한 보호 장치다. | 우선 합성 보고서에서 초안 해석/사진 조회 비용을 잰다. 유의미하면 검증된 동일 초안의 사진 별칭→고정 포인터 조회로 물질화를 줄인다. 요청마다 현재 권한·정확한 해시는 유지하며 별도 학생 자료 캐시를 만들지 않는다. |

## 완성 범위와 별도 검증

- **수집:** [`kakao_periodic_plan.py`](../../services/catalog_service/eom_catalog_service/kakao_periodic_plan.py)가 계산하는 전체 방·실행창 계획이 설치된 수집 루프에 연결된 것은 아니다. 이력 스크롤, 앨범·화면 밖 사진, 전체 방 목록, 로그인 만료 뒤 재개는 한 방 수집 성공과 별도다. 범위가 확정되기 전에는 전체 방 또는 전체 사진 성공이라고 표시하지 않는다.
- **보고서:** [공유 슬롯 초안](../../apps/web_gui/eom_web_gui/static/kakao-reports.js#L348)은 검토용이다. 정식 질문 편집·묶음·PDF 실행 경로는 따로 있지만 [보고서 Workspace](../../services/catalog_service/eom_catalog_service/kakao_report_workspace.py#L117)는 초안/사진을 조회할 뿐, 승인된 초안을 해당 학생의 기존 질문 편집기로 넘기는 기능은 없다. 확인된 고정 자료만 기존 질문 합치기·나누기·제외와 immutable packet/PDF 소유자로 넘겨야 한다. AI 초안과 관련 개념 후보는 보관 원본을 수정하거나 PDF를 자동 승인하지 않는다.
- **지킬 경계:** 카카오 원본 수집은 지정 방·조회 동작 허용 목록을 사용한다. 중복 메시지 횟수를 보존하고, 파일명/다운로드 순서만으로 사진을 연결하지 않는다. 학생·채널·원본 접근을 다시 확인하고, 변환된 CSV와 원본 Artifact를 분리한다. 사진 없는 성공과 미확정 사진 보존을 구별하고, 질문 한 페이지가 넘으면 편집 대상으로 둔다. 자동 전송·답장이나 로그인 연장용 가짜 활동은 수정 방향에 포함하지 않는다.
- **권장 순서:** K01·K02 → K03·K05 → K04·K06, K12는 슬롯 입력 범위 확장 전에 검증 → K07~K11. 그 뒤 사람이 로그인한 단일 방에서 `CSV/사진 수신 → 보관·정합 → 학생 초안 편집 → PDF 재조회·다운로드`를 한 번 닫은 다음 전체 방·주기 수집을 확장한다. 재수집·사용량을 소모하는 실험·운영 릴리스는 이 정적 검수에 포함하지 않았다.
