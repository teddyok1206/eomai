# KakaoTalk 비공개 질문 보관

사용자 메뉴는 **일반 → KakaoTalk**, 내부 feature/route는 `kakao-archive`다.
[설계서](../architecture/KAKAO_CHANNEL_ARCHIVE_STUDIO_IMPLEMENTATION_SPEC.md)는 원문 보존하며,
후속 사용자 이름 결정과 실제 구현 범위는
[체크포인트](../operations/KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md)에 기록한다.
이 문맥은 개발 탐색용이며 카카오 로그인·수집·운영 활성화 증거가 아니다.

2026-11-17 사용자 추가 요구는
[개념 보강·Studio 편집 설계](../architecture/KAKAO_QUESTION_STUDY_PACKET_DESIGN.md)에 있다.
Studio에서 편집 후 PDF를 받으며 질문1쪽 뒤에 필요한 개념 쪽을 붙인다. 기존 수집은 비AI,
새 선택적 개념 추천만 기존 공유 Codex 슬롯/GraphRAG를 사용한다. 보강 편집/추천 source와
역할별 PDF·저장/공개 연결은 자료 출력 문맥을 따른다. 실제 설치·활성화와 모델 검증 범위는
최신 운영 체크포인트에서 별도로 확인한다.
기존 packet/render v1 의미를 바꾸지 않는다. HWPX 출력은 이번 추가 범위가 아니다.
샘플의 수작업과 공식 반복 기능의 차이, turn_v1 경계/기간의 알려진 한계는
[자동 출력 점검](../architecture/KAKAO_ARCHIVE_REPEATABLE_OUTPUT_AUDIT.md)에 있다.
샘플 제작용 staging 프로그램을 운영 경로로 복사하지 않는다.
역할/metadata를 유지하는 후속 PDF 입력과 공통 해석 owner는
[자료 출력 문맥](kakao-study-output.md)에서 찾는다.

학생별 NAS 보관·공유 슬롯 보고서 초안·조교 명부는
[학생별 보관과 보고서 설계](../architecture/KAKAO_STUDENT_ARCHIVE_REPORTS.md)를 따른다.
보관 manifest/CSV/파일 발행 모듈은 파생 열람 뷰만 만들며 원본 소스/학생 권한을 만들지 않는다.
`kakao_student_archive_updates.py`는 source 채택의 같은 transaction에 현재 학생–방
매핑과 최초 표시 이름에 대한 정확한 갱신 의무를 저장한다. `kakao_student_archive_projection.py`는
같은 capture 권한으로만 검증된 원본을 열고, Orchestrator의 `kakao_student_archive.py`가
준비된 generation을 공개하거나 복구한다. NAS 장애는 기존 수집 상태나 원본을 재실행하지
않으며, DB0102와 설치 전용 `PRIVATE_NAS` 모드 없이는 실행되지 않는다.
학교·연락처 DTO는 기존 학생 이름·표시 revision 계약과 별도이며, 연락처는 보고서 입력이 아니다.
`KakaoStudentRosterService`는 실제 `Q&A` 역할과 채널 배정을 함께 검사한다. 해당 계정의
현재 역할이 회수되면 등록 재전송도 허용하지 않는다. 역할 자체는 기존 카카오 원문·원격
로그인·수집·내보내기 권한을 포함하지 않는다. 기존 채널 소유자의 관리자 경계는 유지한다.
공개 학생 관리는 `kakao_roster_rpc.py` → 기존 API 전용 Catalog socket →
API `routers/kakao_roster.py` → Studio BFF `kakao_roster_routes.py` →
`static/kakao-roster.js`다. 연락처 보관은 Catalog에 설치된 선택 credential이 있을 때만
활성화하며, 그 유무를 기존 수집 및 PDF 실행의 필수 조건으로 쓰지 않는다.

## 책임과 원문

기존 Studio/BFF → API → Catalog → Orchestrator 경계를 사용한다. 학생 대화는 비공개
source이며 문항 DB·GraphRAG·자료 학습과 분리한다. AI/OCR/임베딩을 호출하지 않는다.
현재 operator의 권한과 binding owner를 함께 검사하며 ADMIN도 타인 원문에 우회 접근하지 않는다.

`kakao_csv_parser.py`는 strict UTF-8 CSV를 읽고 원문·순서·중복 행을 보존한다. 발신 역할,
시간대와 순서는 실제 관측이 없으면 UNKNOWN이다. `kakao_message_alignment.py`는 제한된
범위만 정합하며 사라진 행을 삭제로 판정하지 않는다. `kakao_question_rules.py`는 원문을
바꾸지 않고 row/attachment occurrence 포인터로 후보를 만든다. 기간 선택은 후보 생성 뒤다.

`kakao_archive_intake.py`는 검증된 로컬 입력을 기존 CatalogArtifactService로 발행한다.
원본 CSV와 snapshot receipt, 정규화 Artifact가 분리되고 exact hash/ID로 연결된다.
Job metadata에는 학생 이름·대화 원문을 넣지 않는다. 호출자의 실제 권한과 fence 재확인
callback은 필수다. 이 adapter 자체가 공개 권한이나 private 다운로드 경계를 완성하지 않는다.

`kakao_media_publication.py`는 PNG/JPEG/WebP의 크기·정적 이미지 여부·실제 decode를 검사하고
원본 bytes·EXIF·SHA를 그대로 발행한다. 같은 binding의 같은 bytes는 기존 Artifact publication을
재사용하며 사진 blob과 메시지별 attachment identity를 구분한다. Pillow는 선택적인
`kakao-runtime` 의존으로 지연 import하며 이 기능을 켜지 않은 Catalog에는 필요하지 않다.

`kakao_source_service.py`는 수락된 방의 원본·정규화·사진과 실제 capture 증거를 하나의 불변
source resolution으로 연결한다. 큰 본문/occurrence map은 Artifact에, DB에는 작은 pointer·
current/version·명령 예약만 둔다. source 수락은 내부 use case이며 실제 수집 권한 callback과
exact attempt/fence 검증이 필수다. 같은 요청은 원래 identity를 재사용하고 새로운 snapshot은
이전 source를 덮지 않는다. 실제 collector 연결 없이 fixture를 운영 수집으로 간주하지 않는다.
`resolve_question_source`는 이 accepted revision을 기존 질문 규칙의 입력으로 해석하며
실제 I/O 이후에도 현재 권한과 같은 Artifact pointer를 재확인한다. 호출자는 고유 source별
한 번 해석한 결과를 해당 요청의 질문들에 재사용한다. source 전용 command를 범용 큐로 쓰지 않는다.
저장 연결의 범위와 후속 질문/출력 책임은
[저장 설계](../architecture/KAKAO_ARCHIVE_DURABLE_CONTENT.md)에 정리한다.

`resolve_question_source_context`는 같은 해석에 accepted source closure를 함께 반환한다.
`validate_question_source_metadata`는 I/O 없는 짧은 transaction에서 원본·resolution·capture
근거의 metadata와 현재 owner 권한을 다시 검사한다. 정규화/사진만 확인하는 것으로 원본
접근 철회 검사를 대신하지 않는다. 이 내부 context는 새로운 실행 권한을 부여하지 않는다.

열린 창 수집은 `kakao_supervised_source_publication.py`에서 보호된 인계와 실제 관리자의
권한·방·lease/fence를 확인한 뒤 같은 source owner의 v2 원본으로 채택한다. 0105는 원본마다
실제 스키마와 수집 ID를 고정한다. `kakao_supervised_archive_access.py`는 채택된 보관 의무의
해당 학생·방·원본만 읽는다. 미확정 사진은 기존 미디어 포인터로 누적하되 질문의 확정 첨부로
만들지 않는다. `kakao_supervised_source_workspace.py`는 선택 방의 후보와 수락 이력을
기존 capture socket에 연결한다. Studio에서 같은 head·인계 SHA를 담은 POST만 원본 등록을
실행한다. 공개 모드는 기본 비활성이며 실방 운영 반영은 최신 체크포인트에서 따로 확인한다.

`kakao_question_service.py`는 accepted source 후보의 최초 저장과 exact revision 조회·검토
수정을 담당한다. 서버 ID/시각/mapping을 작은 command에 예약하고 기존 publisher 밖의 I/O
뒤에 current를 CAS로 채택한다. 다른 key의 같은 origin은 명시적 중복 오류이며 수동 결과를
덮지 않는다. `resolve_questions`는 packet/export의 ordered exact selection을 한 번에 읽고,
고유 source마다 한 번 해석한다. 목록은 작은 metadata만 읽는다. schema는
`kakao_question_store.py`, DB는 `kakao_question_models.py`에 있고 본문은 Artifact다.
이는 source/storage 구현 경계이며 운영 migration 완료 증거가 아니다.

`create_source_candidates`는 같은 저장 owner의 내부 bounded 최초 저장 연결이다. 실제 API
actor 또는 trusted accepted-source port를 사용하고, background는 원 capture의 현재 EDIT까지
검사한다. 자동 경로가 수동 리뷰/편집 권한을 얻지 않도록 분리한다. 원본은 호출당 한 번 읽고
기존 origin membership·고정 key를 재사용하며, 제외/분할/병합된 원본도 재생성하지 않는다.
미해석 row와 다음 candidate cursor를 작은 결과로 남긴다. source bytes/질문은 DB에 복제하지
않으며 `test_kakao_candidate_autosave.py`와 기존 실제 worker PDF 검사가 담당한다.
실제 collector 실행·정식 Studio export 활성화 증거는 아니다.

`refresh_question_source`는 늦게 받은 답변/사진을 **사람이 명시적으로 선택**해 같은 질문의
새 UNREVIEWED revision으로 저장한다. additive `kakao_question_refresh.py`의 작은 명령/RPC가
exact parent/version/source/candidate/mapping과 표시 편집 대체 동의를 받는다. 기존 예약/
발행/CAS를 사용하며 첫 학생 occurrence가 다르거나 superseded면 거부한다. 원 parent의
manifest와 양쪽 source 권한도 I/O/채택 경계에서 재검사한다. 자동 수집 authority로 이 수동
갱신을 실행하지 않는다. 이전 질문/packet/PDF는 그대로이며 새 본도 확인 전 최종 출력 불가다.
후보 UI의 ‘이 원본으로 새 검토본 준비’는 기존 질문 열람→동의→같은 POST/key 확인을 사용한다.
공개 경계는 기존 dispatch/API/BFF의 `/questions/{id}/refresh-source`이며 수집 버튼이 아니다.
저장/HTTP 테스트는 수집 문맥 index의 `test_kakao_question_refresh_*`를 따른다. 실제 카카오
관측·운영 활성화는 별도다. 정본 설계는 저장 문서의 ‘늦게 받은 답변/사진’ 절이다.

질문 공개 연결은 `kakao_question_rpc.py` → 기존 API-only Catalog socket의
`kakao_question_dispatch.py` → 위 owner와 `kakao_question_reads.py`다. exact 질문을 해석해
원문 text와 사진 occurrence metadata만 화면 projection으로 내보낸다. 사진은 그 질문에
포함된 attachment ID만 허용하고 verified FD를 연 뒤 현재 source/session을 다시 확인한다.
room hint가 없는 deep link도 exact revision의 실제 room을 조회·재인가하며 latest로 바꾸지 않는다.
`routers/kakao_questions.py`, Web의 `kakao_question_routes.py`/gateway와 실제 화면은
목록·exact 열람·확인/제외의 같은 key/parent/ETag를 사용한다. 일반 사용자 리뷰에는
클라이언트가 만든 quality acceptance stamp를 받지 않는다. BFF는 길이/hash를 검증한 뒤
same-origin 사진만 내보낸다. 소스 조립은 accepted-source 읽기만 노출하며 capture authority가
없는 원본 admission은 명시적으로 거부한다. 채널 수집 불가와 accepted history 읽기 불가를
동일시하지 않는다. 이 연결의 source/임시 DB/브라우저 검증은 운영 활성화 증거가 아니다.

`kakao_packet_service.py`는 선택한 exact question revision·기간·출력 모드의 불변 묶음을
저장한다. 새 선택은 새 packet revision이며 기존 묶음을 최신 질문으로 다시 구성하지 않는다.
원본/사진은 복제하지 않고 기존 question batch resolver와 packet publisher를 사용한다.
`resolve_student`는 선택 학생의 source만 해석해 출력 입력으로 넘기며 이름으로 합치지 않는다.
metadata 목록은 본문을 읽지 않는다. 저장 DTO와 모델은 각각 `kakao_packet_store.py`,
`kakao_packet_models.py`다. 이 저장 경계를 실제 PDF 실행·private download 연결과 구별한다.

`kakao_pdf_inputs.py`는 그 학생의 exact selection을 기존 render projection에 연결하는
로컬 materialization adapter다. 원본 사진은 검증된 Artifact FD에서 pointer별 한 번 읽고
occurrence 수와 순서는 유지한다. 파일·font의 hash와 source 권한을 확인하고 기존 파일을
덮지 않는다. worker command에는 로컬 member만 들어가며 NAS/DB/인증정보를 넘기지 않는다.
이 단계의 입력 생성·실제 합성 렌더·Artifact 조회 시험은 export 상태 owner나 HTTP
다운로드·운영 sandbox 활성화의 대체 증거가 아니다.

`kakao_export_service.py`는 학생별 PDF build identity, 같은 요청/같은 build의 작은 receipt,
한 번의 실행 claim, exact command pin과 불변 output revision을 저장한다. 긴 I/O와 렌더 중
DB lock을 잡지 않고 완료 publication의 DB 채택만 재개할 수 있다. GET은 렌더하지 않는다.
명시적 같은 POST의 PENDING/RUNNING replay는 기존 작업만 깨우고 완료본은 재렌더하지 않는다.
실패 attempt는 보존하고 실제 정지 증거 뒤의 명시적 retry만 새 attempt/fence를 만든다.
`open_pdf`는 exact export revision의 현재 source 접근을 파일 FD 열기 전후에 재확인한다.
작은 profile/로컬 RenderCommand 외에 본문·사진·PDF는 DB에 없다. owner 저장·파일 adapter의
합성 PostgreSQL 검증과 실제 카카오 실증·운영 worker 활성화는 구별한다.

`kakao_delivery_rpc.py`/`kakao_delivery_dispatch.py`는 기존 API-only socket의 packet/PDF
wire family다. `kakao_delivery_application.py`가 packet/export owner를 재사용하며,
`kakao_pdf_delivery.py`는 기존 materializer → executor → publisher → export 채택을 연결한다.
`kakao_pdf_coordinator.py`의 bounded deque/set은 process-local wake-up hint이고 DB 정본이 아니다.
기본 composition은 DISABLED다. ENABLED일 때만 고정 renderer/font/template pin을 요구한다.
private staging parent는 Catalog primary group, per-attempt input/output만 render group이다.
실제 원 cgroup 정지 확인 뒤에만 원 command의 publication/채택을 복구한다.
HTTP `routers/kakao_deliveries.py`와 Web `kakao_delivery_routes.py`/gateway는 exact
packet/output revision과 현재 권한을 확인한다. `static/kakao-publications.js`는 질문 선택,
저장한 packet·학생별 PDF 상태와 다운로드만 표시한다. GET 재조회는 실행이 아니다.
확정된 날짜/확인 상태 거절은 사용자 선택을 다시 열고, 불확실한 응답은 동일 key/body를 유지한다.

`kakao_archive_service.py`는 DRAFT 연결과 불변 정책 revision/명령 receipt의 소유자다.
현재 session·permission·ADMIN 역할은 Identity repository에서 다시 확인하며 다른 owner의
binding은 존재하지 않는 것과 같은 오류다. `kakao_archive_rpc.py`는 기존 Catalog API-peer
socket의 별도 closed operation family이고, 실제 actor/session만 전달하며 caller 역할 주장을
받지 않는다. HTTP/BFF는 기존 인증·CSRF·If-Match와 같은 replay key를 유지한다.
설정 생성은 채널 검증·수집·원격 로그인을 수행하지 않는다.

`kakao_student_service.py`는 owner 범위 학생 identity와 immutable display revision을
관리한다. 이름으로 학생을 합치지 않으며 rename/retirement 뒤에도 이전 exact revision과
원래 명령 replay를 보존한다. `kakao_archive_commands.py`의 짧은 intent 잠금·정규 request
hash만 binding과 공유한다. 학생 정보는 Item/Graph로 등록하지 않는다.

`kakao_room_service.py`는 수락된 방 identity와 불변 학생 연결을 관리한다. 방 생성은
검증된 관측 Artifact와 현재 owner 권한을 요구하는 내부 admission이고 공개 create API는
없다. worker의 room ID·닉네임은 정본 식별자가 아니다. public 읽기/연결/해제는 실제
binding·owner 범위에서 수행하며 이전 mapping과 정확한 학생 표시 revision을 보존한다.
공통 intent 잠금과 짧은 CAS를 재사용하며, 방에는 현재 mapping pointer/version만 UPDATE한다.

`kakao_room_intake.py`는 현재 owner가 실제 MANUAL download 관측의 채널·방을 확인하는
내부 application이다. `kakao_manual_capture_access.py`가 과거 capture의 실제 lease/fence와
현재 권한을 검사하고, 기존 Orchestrator reader·Artifact publisher·room admission을 재사용한다.
작은 immutable channel pin만 추가하며 별도 큐/실행 tracker를 만들지 않는다. 같은 요청의
완료 재조회는 canonical proof를 읽어 staging 수명과 분리한다. 새 로그인으로 자기 소유 수신물을
확인할 수 있지만 원격 화면의 원래 session/TTL이나 ENDED 기록은 바꾸지 않는다.
관측된 사진 download path와 document channel이 맞아야 하며 이름·filename은 identity가 아니다.
이는 source 구현/임시 DB 검증 경계다. 공개 API/화면·source 수락·AUTO 활성화와 구분한다.

`kakao_capability_service.py`는 이 수락된 방 관측과 canonical MANUAL proof만 사용해 기존
worker `CaptureCapability`와 verification을 발행·채택한다. public 입력은 방/version만 받고
임의 capability bool/path/adapter pin을 받지 않는다. pin은 설치 composition의 책임이다.
DB에는 작은 immutable acceptance row 하나, 파일은 기존 Artifact owner에 둔다. 완료
replay는 같은 revision/Artifact를 읽고 adapter 변경·정책 수정으로 재해석하지 않는다.
`MANUAL_SELECTED_ROOM`은 확인된 단일 방의 내부 scope이며 전체 UI 목록/필터가 아니다.
CSV 범위/방향/시간대·메시지/album identity·화질·읽음 여부는 UNKNOWN으로 남긴다.
이 수락을 DRAFT binding의 ACTIVE 승격이나 실제 worker 실행 권한으로 사용하지 않는다.
실제 collection claim/runtime/source admission의 연결은 별도 다음 단계다.

`kakao_collection_service.py`는 `collection-intent-v1`의 한 방 수집 의도를 현재 실제 API
actor·수락된 capability proof로 검증해 run/ordered 첫 task를 원자적으로 저장한다. 같은 요청은
원래 receipt, GET은 작은 상태만 읽으며 브라우저·Artifact 발행을 재실행하지 않는다. 작은
run/task metadata만 DB0091에 두고 nonterminal binding partial unique·첫 task deferred guard·
immutable pin/terminal history를 사용한다. 내부 `read_background_intent`는 저장된 owner의
현재 권한을 재확인하는 준비 metadata일 뿐, API session/실행 권한/원본 수락을 가장하지 않는다.
public actor/session 확인은 그대로다. 실제 공용 profile claim·epoch/attempt·source authority와
전체 방/주기 실행은 아직 후속이며 이 owner를 활성화나 실제 수집 PASS로 간주하지 않는다.

`kakao_question_editing.py`는 질문의 exact source span/사진·분할/병합·검토와 packet
선택을 담당한다. `kakao_question_publication.py`는 결과 manifest만 기존 Artifact owner로
발행하고 CSV/사진은 다시 복사하지 않는다. 발행 후 DB 수락·현재 mapping/source 권한은
호출 use case 책임이며 이 함수 자체가 private 원문 조회 권한은 아니다.
`kakao_question_selections.py`는 `question-compose-v1`의 작은 block/span 선택과 exact
질문 revision/version을 위 순수 분할·병합에 연결한다. 결과 ID/시각은 저장 owner가 예약해
전달하며 요청이 원문·사진 pointer·권한을 주장하지 못한다.
`kakao_question_compose_service.py`는 이 선택을 기존 question/source/Artifact owner에
연결한다. command와 순서 있는 입력·출력 ID를 예약하고, 파일 발행 이후 모든 새 질문과
입력의 supersession을 한 transaction에 채택한다. 반복 요청은 같은 초기 출력 revision을
읽으며 입력의 원래 revision과 packet은 유지된다. 목록만 superseded 질문을 제외한다.
DB0088의 deferred adoption guard가 일부 질문만 저장되는 것을 막으며 기존 source-origin
unique는 재수집 중복을 계속 막는다. source 구현/임시 DB 검증과 공개 API·GUI/운영 배포는
구분한다. 기존 `kakao_question_composition.py`는 다른 책임인
application 조립 지점이며 이 선택 규칙과 구분한다.
공개 조합은 additive `kakao_question_compose_rpc.py`와 같은 API-peer socket의
`kakao_question_compose_dispatch.py`를 사용한다. API/BFF `/questions/compose`는 사용자
권한·CSRF·같은 요청 key와 모든 input revision/version을 전달하며 exact output을 대조한다.
released 질문 v1 wire bytes는 바꾸지 않는다. 공개 source 연결은 GUI 버튼·운영 활성화
증거가 아니며 실제 수집/다운로드 owner와 구분한다.
`kakao_render_projection.py`는 packet 안의 요청한 학생 subset만 골라 exact source를
로컬 렌더 manifest로 바꾼다. source binding·질문 revision·학생 표시·사진 포인터를
대조하며 다른 학생의 입력을 함께 넘기지 않는다.

## PDF와 화면

별도 `eom_kakao_archive_contracts`와 `eom_kakao_archive_worker` wheel은 격리 렌더링 경계다.
worker 구현은 staged local members만 읽고 DB·NAS·브라우저 profile·네트워크를 사용하지 않는다.
`kakao_pdf_execution.py`는 exact attempt/fence·로컬 input/output·중단 후 동일 결과
수락을 연결한다. private read-only namespace parent는 descriptor walk와 호환되는0755이며
현재 attempt bind 외의 host 형제 디렉터리는 가린다. 실제 전용 UID·sandbox의 실행 검증과
합성/source 검사, 실제 카카오 수락·Studio 다운로드는 각각 별도 증거다. 최신 운영 증거는
체크포인트를 확인한다. Noto ToUnicode alias의 PDF readback은 원문을 치환하지 않고 pinned
font의 같은 nonzero glyph만 허용하며 원문 codepoint는 manifest/coverage에 남긴다.
`kakao_pdf_publication.py`는 이 완료 결과를 기존 Artifact 발행에 연결한다. 별도 NAS
writer나 재렌더 없이 export+attempt의 같은 publication을 재조회하고, 원래 JSON bytes의
hash와 PDF/PNG/layout member 집합을 유지한다. 발행 후 현재 export pointer 수락과
권한별 다운로드는 별도 use case이며 아직 운영 완료로 표시하지 않는다.
질문 한 개가 한 페이지이며 사진은 자르지 않는다. glyph/배치/필수 사진 조건이 실패하면
명시적으로 검토 필요이고 성공 PDF로 발행하지 않는다. 검증된 원본과 EXIF 적용 derivative를
구분하며 원본을 덮지 않는다. Pillow는 이 worker와 선택적으로 활성화한 사진 수락에서 사용한다.
날짜가 확인되지 않은 DRAFT는 `날짜 확인 필요`로 표시한다. 날짜를 추정하지 않으며,
같은 미확정 입력의 FINAL은 계약과 순수 규칙에서 거부한다.

`static/kakao-archive.js`는 기존 api/session/presenter를 주입받는다. private 파일 URL은
검증한 논리 ID와 pinned revision으로 만들고 source payload의 임의 URL을 쓰지 않는다.
실제 API가 없는 화면은 fixture 검증일 뿐 수집 성공으로 표시하거나 운영 연결로 보고하지 않는다.
`kakao-question-composer.js`는 기존 compose API에 block 사이/문장 안 나누기와 순서 있는 질문 합치기를
연결한다. 원문/사진 대신 ID·revision·version·block 선택만 POST하며 저장 규칙을 재구현하지 않는다.
미확정 응답은 같은 key/body, 성공 후 목록 실패는 저장 결과 열기만 재시도한다. owner 변경은
이전 intent/표시를 지우고, 저장 중 다른 질문을 열면 늦은 결과가 새 선택을 덮지 않는다.
질문 v1 bytes는 그대로 두고 additive `kakao_question_edit_context.py`의 exact revision
읽기에서 text block별 절대 원문 span만 받는다. 기존 reads owner가 READ+EDIT·현재 source
권한을 I/O 뒤에도 확인한다. 본문/사진 pointer는 새 DTO에 복제하지 않는다. 연 메시지에만
읽기 전용 textarea와 caret map을 만들고 CRLF·이모지·조합 글자의 표시 좌표를 원문 code point로
대응시킨다. 저장은 기존 compose의 TEXT_SPAN·같은 key/body·입력 CAS를 사용한다.
표시문 override는 원문 좌표가 아니므로 내부 분할을 막는다. 표시문 수정 UI는 아직 미연결이다.
이 확장의 source/API/임시 DB/실제 browser 합성 검증과 실제 카카오/운영 활성화는 별도다.

`kakao_question_candidates.py`의 candidate-page 공개 read는 기존 순수 후보 계약과 별개다.
처음만 source owner의 명시적 current selection을 읽고 모든 후속 조회/저장은 exact source
revision/hash를 pin한다. reads owner가 같은 source를 한 번 해석하고 origin occurrence의
indexed membership query로 이미 저장/분할·병합된 후보를 구분한다. 다른 source를 latest로
대체하거나 수동 결과를 재수집으로 덮지 않는다. 수락된 원본이 없는 방은 빈 목록이며,
원문 순서가 미확정인 원본은 명시적으로 거부한다. 사진/본문은 DB에 추가 복제하지 않는다.
`kakao-question-candidates.js`는 후보 조회와 기존 CREATE만 연결한다. flat command의
결정론적 key는 응답 유실·새로고침 뒤에도 원 요청을 재사용하며 저장 성공 뒤 열람 실패는
GET/결과 열기만 재시도한다. lookup 실패로 source pin을 버리지 않고 계정/방 변경의 늦은
응답을 차단한다. 이 UI는 카카오 수집을 시작하거나 unknown capability를 승인하지 않는다.
학생 디렉터리는 `kakao-students.js`가 담당한다. 실제 학생 RPC/API/BFF를 사용하며 연결
선택과 독립된 owner/요청 순서 검사로 늦은 응답을 차단한다. 학생 생성 자체는 방 mapping이 아니다.
`kakao-rooms.js`는 확인된 방 조회와 학생 연결/해제를 같은 경계에서 수행한다. 연결 변경은
방 version·mapping parent·학생 표시 revision을 함께 확인한다. hard reload는 확정된 DB
상태를 다시 읽으며, 아직 응답이 확정되지 않은 변경 intent는 같은 화면 세션에서만 보존한다.
학생·채널 이름과 변경 이유의 길이는 브라우저에서도 schema와 같은 Unicode code point 기준이다.
동명 channel binding은 사용할 수 있는 연결이 둘 이상일 때만 화면에서 번호로 구분하고,
해제한 연결은 별도 이력에 남기며 실제 요청은 exact ID를
유지한다. 이름으로 합치거나 특정 채널명을 코드에 고정하지 않는다. MANUAL START의 확정된
PROFILE_UNAVAILABLE 거절은 선택 수정이 가능하지만 timeout/응답 유실은 같은 intent를 유지한다.
채널을 연 후 GUI는 **대화 수집 → 질문 검토 → 학생별 PDF**로 나뉜다. 탭 전환은 기존 controller를
종료·재실행하지 않는 화면 선택일 뿐이다. 질문 탭은 현재 방 범위와 exact revision의 강조를,
PDF 탭은 기존 선택 목록에서 계산한 질문 수를 표시한다. 새 자료 양식은 필요할 때 펼치고, 연결·학생
관리와 기술 ID는 접을 수 있다. 원격 로그인·수집 권한과 실패/재조회 계약은 그대로다. 수집과 PDF의
같은 상태 코드는 별도 표현 사전으로 읽으며 현재 PDF 결과가 정확히 일치하는 기록에 나타나면 중복
표시하지 않는다.
서버의 profile owner/fence를 UI 편의상 풀지 않는다. source는 실제 STOPPED 확인 뒤 같은
owner의 다른 binding 전환을 지원하도록 history의 profile/binding FK를 분리한다. 자세한
collection claim·종료 경계는 [수집 실행 문맥](kakao-collection.md)을 참고하며 운영 활성화와 구분한다.

원격 browser/gateway의 종료 소켓은 각 격리 runtime의 `endpoint_cleanup.py`가 고정
systemd `ExecStopPost`에서 정리한다. runtime directory와 request 감사본을 보존하는 것과
죽은 통신 socket을 남기는 것은 다르다. 고정 unit scope·UID/group·socket inode·단일 link를
확인하고 실제 연결이 거절된 경우에만 제거한다. browser는 같은 profile flock도 획득해야
한다. 살아 있는 endpoint·잘못된 종류·변경된 inode는 거부하며 profile/인증/DB는 수정하지
않는다. 정상/실패 종료 뒤 재시작은 이 lifecycle 경계에서 검증한다.

headed MANUAL은 전용 PrivateTmp 안에 X11 socket directory를 준비한다. Xvnc의 불필요한
GLX만 끄고 Chromium sandbox는 유지한다. RFB socket만 열린 것을 display 준비로 보지 않고
기존 host `x11-utils`의 고정 `xdpyinfo`로 실제 Xauthority 접속이 성공한 뒤 Chromium을
띄운다. probe 출력은 버리며 짧은 timeout/실제 child 종료를 확인한다. GPU 추론/임베딩이나
호스트 그래픽 driver 설정은 변경하지 않는다.

pure `manual_download.py` 계약과 collector의 동명 adapter는 승인된 MANUAL 내보내기
event만 구독한다. 실제 SDK 다운로드를 허용하고 별도 로컬 staging에 시작/종료 receipt와
고정 payload member를 보관해 context 종료 뒤에도 남긴다. suggested filename은 metadata이고
경로/identity가 아니며 URL·인증정보를 저장하지 않는다. 동일 event는 한 번, 같은 filename의
새 event는 별도 capture다. 크기/건수/대기 상한과 취소·부분 파일 검사를 적용한다.
이는 provider room/사진 occurrence 검증이나 Catalog의 accepted source가 아니다.
다운로드 수신 source/fixture PASS와 설치 활성·실제 카카오 파일 수신은 따로 확인한다.

`eom_orchestrator.kakao_download_inputs.read_received_kakao_download`는 이 로컬 수신물의
owner 입력 adapter다. 기존 `kakao_runtime_os`의 FD 검사를 재사용해 exact run/fence,
STARTED/완료 receipt, UID/GID/mode·크기/hash를 검사하고 bounded bytes를 한 번 읽는다.
읽기 성공은 채널/방/학생 권한이나 사진 occurrence 정합을 뜻하지 않는다. source/media
application의 정본 수락과 권한 검사는 별도이며, reader는 재다운로드·NAS/DB 쓰기를 하지 않는다.
collector `manual_observation.py`는 download event의 실제 page에서 고정된 read-only DOM
projection만 읽는다. 별도 `manual-page-observation-v1`은 exact capture/run/fence/page와
query 없는 path·제한된 node metadata를 담는다. 입력·편집·로그인 subtree와 image src·서명
URL·cookie/storage는 제외한다. 기존 수신 receiver와 로컬 metadata writer를 재사용하며
click/key/network tool을 노출하지 않는다. `kakao_download_inputs`는 이 선택적 관측이 있으면
동일 capture·시각·권한/hash 경계에서 검증하고, 과거 관측 없음은 UNKNOWN으로 유지한다.
receiver는 callback 시점의 정제된 page path를 고정하고 observer는 관측 전/후·document path를
대조한다. 이동/불일치는 DOM만 UNAVAILABLE이며 정상 다운로드는 보존한다. 같은 path의 방
변경까지 검증한 것이 아니고 provider identity/사진 occurrence 수락 책임은 별도다.
DOM excerpt는 원본 CSV 본문이나 메시지 logical ID가 아니며, 미검증 selector를 활성화하지 않는다.
반복 수집의 실행 방식은 [수집 실행 계약](../architecture/KAKAO_COLLECTION_EXECUTION_BOUNDARY.md)의
실증 후 결정 절을 따른다. 전용 Codex 슬롯이나 임의 클릭 도구를 운영 수집에 추가하지 않는다.

`kakao_manual_service.py`는 고정 프로필의 owner/binding 배정, MANUAL 의도와 짧은 접근
허가를 저장한다. 새 DB 큐가 아니라 프로필 하나의 indexed gate이며, AUTO도 나중에 같은
gate를 사용해야 한다. DRAFT 연결의 첫 로그인은 허용하되 채널 검증/수집 성공으로 바꾸지
않는다. 시작은 PREPARING 접수이며, 브라우저·gateway 실관측 뒤에만 ACTIVE가 된다.
같은 명령은 원래 응답을 재사용하고 수명을 늘리지 않는다. OS 호출은 DB 잠금 밖에서 한다.
현재 Identity session·ADMIN·remote 권한을 재확인하며 내부 lookup은 실제 접수된 owner/
session pointer를 사용한다. HTTP/RPC의 클라이언트는 profile·fence·READY·TTL을 주장할 수 없다.

`AUTHORIZE_KAKAO_MANUAL`은 기존 history READ와 다르다. 현재 owner/Identity session/
MANUAL fence/TTL을 검증하고, DB 잠금 밖의 실제 runtime 관측 뒤 같은 revision과 권한을
다시 대조한다. GET admission은 실행·갱신·복구를 하지 않는다. API/BFF 성공은 빈 204다.
WebSession에는 작은 lease/binding pointer만 두고 매 접속 때 API를 재조회한다. 세션 삭제·
만료·이전 응답은 generation/CAS로 기존 연결을 되살리지 못한다. 고정 transport 검사는
순수 Kakao contracts를 재사용하며 현재 lease 권한 규칙을 Web에 복제하지 않는다.

Web의 선택 설정 `kakao_remote_transport`는 HTTPS origin과 설치된 정적 파일 경로만
가진다. Secure cookie·허용 host를 확인하며 생략하면 접근이 꺼져 있다. 관리자는
`remote/configuration`에서 boolean 표시 설정만 읽고, 실제 접속은 별도 현재 lease
검사를 거친다. 구성 조회 응답만으로 ACTIVE나 로그인을 만들지 않는다.

`kakao_manual_coordinator.py`는 고정 profile의 현재 intent를 기존 service 전이와 OS
adapter에 연결한다. 별도 bounded thread가 systemd 대기를 담당해 기존 Catalog 업무를
막지 않는다. `kakao_manual_composition.py`는 설치 pin이 없거나 비활성일 때 전용 worker
package/UID를 요구하지 않는다. 정상 history GET이 active라고 보여도 실제 gateway
admission이 보장되는 것은 아니다. 갱신 발행 직전에는 준비 상태가 일시 불일치할 수 있다.

## 실제 브라우저 프로세스 경계

`kakao_browser_runtime.py`는 하나의 고정 systemd unit에 AUTO/MANUAL을 함께 연결한다.
별도 `eom_kakao_archive_collector` supervisor는 실제 profile flock을 child lifetime 동안
잡으며, root-installed 고정 driver만 실행한다. Catalog owner의 권한·현재 fence 검사는
필수 callback이고, DB lease 만료만으로 profile을 넘기지 않는다. 종료는 실제 invocation,
boot, cgroup 비어 있음과 exit status로 판정한다. 같은 실행의 시작 응답이 사라졌으면
다시 launch하지 않고 원래 run을 관측한다.

MANUAL driver는 별도 collector 환경에서 Playwright와 Xvnc를 실행한다. 원격 gateway의
기존 lifetime은 PDF worker에서 `eom_kakao_archive_gateway/lifetime.py`로 이동했으며,
고정 UDS→UDS 통로와 짧은 grant 감시를 담당한다. `kakao_gateway_runtime.py`는 실제 VNC
준비와 exact lease/epoch 실행을 확인한다. 공용 `kakao_runtime_os.py`는 두 고정 unit의
보호 파일·boot·systemd·cgroup 관측만 담당하며 scheduler/권한 규칙을 갖지 않는다.

READY 이전 실패와 reboot는 원래 staged intent/hash를 보존한 채 관측한다. PID가 없어도
systemd Job이 남아 있으면 종료 완료가 아니다. 정확한 실제 종료가 확인되기 전 입력을
갈아끼우거나 marker를 지우지 않는다. 종료 관측은 성공/flush 증거나 신규 권한이 아니다.

이 단계는 소스/local subprocess/임시 DB 검증이며, actual selector·Caddy와 원격 admission·
전용 UID/systemd 설치·실제 카카오 로그인/수집은 별도 gate다. `scripts/kakao/install_runtime.py`
역시 준비된 보호 runtime만 설치하는 경계이며, 코드 존재를 설치 완료로 해석하지 않는다.
`scripts/kakao/publish_runtime.py`는 초기 설치의 3개 prefix·2개 asset만 보호하며 기존
install manifest와 정확한 dependency lock을 검사한다. Conda는 최종 전용 prefix에서
준비하고 새 root inode로 게시한다. tmp 환경 복사·다른 환경 업그레이드·서비스 시작은 하지
않는다. 일부 게시 후 실패하면 기록/준비본을 보존하고 별도 확인 없이 재설치하지 않는다.
`config/caddy/kakao-remote.caddy`는 검증용 opt-in template이다. 운영 Caddyfile에는
자동 import하지 않는다. forward metadata는 Caddy가 덮어쓰고, 허용된 private UDS로
보내기 전에 cookie/authorization을 제거한다. 허가 실패를 200으로 반환하지 않는다.

## 먼저 볼 코드·검사

- `packages/catalog_contracts/eom_catalog_contracts/kakao_archive.py`
- `packages/catalog_contracts/eom_catalog_contracts/kakao_snapshot.py`
- `services/catalog_service/eom_catalog_service/kakao_archive_intake.py`
- `services/catalog_service/eom_catalog_service/kakao_archive_service.py`
- `services/catalog_service/eom_catalog_service/kakao_student_service.py`
- `services/catalog_service/eom_catalog_service/kakao_room_service.py`
- `services/catalog_service/eom_catalog_service/kakao_manual_service.py`
- `packages/catalog_contracts/eom_catalog_contracts/kakao_manual_rpc.py`
- `apps/application_api/eom_api/routers/kakao_manual.py`
- `services/orchestrator/eom_orchestrator/kakao_browser_runtime.py`
- `services/orchestrator/eom_orchestrator/kakao_gateway_runtime.py`
- `services/kakao_archive_collector/eom_kakao_archive_collector/manual_driver.py`
- `services/kakao_archive_gateway/eom_kakao_archive_gateway/supervisor.py`
- `packages/catalog_contracts/eom_catalog_contracts/kakao_students.py`
- `services/catalog_service/eom_catalog_service/kakao_archive_authorization.py`
- `packages/catalog_contracts/eom_catalog_contracts/kakao_archive_rpc.py`
- `apps/application_api/eom_api/routers/kakao_archive.py`
- `apps/web_gui/eom_web_gui/kakao_archive_routes.py`
- `packages/kakao_archive_contracts/eom_kakao_archive_contracts/`
- `services/kakao_archive_worker/eom_kakao_archive_worker/`
- `tests/unit/test_kakao_archive_rules.py`
- `tests/unit/test_kakao_archive_intake.py`
- `tests/unit/test_kakao_question_render.py`
- `tests/web_gui/test_kakao_archive_browser.py`

실제 카카오 selector·채널 export 범위·사진 capability는 별도 실증 대상이다. 임시 합성
CSV/브라우저/worker PASS를 실사나 설치된 활성 계약과 동일시하지 않는다.
