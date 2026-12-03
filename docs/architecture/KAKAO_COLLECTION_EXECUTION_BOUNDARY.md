# KakaoTalk 수집 실행 계약

기준: `KAKAO_CHANNEL_ARCHIVE_STUDIO_IMPLEMENTATION_SPEC.md` §§4–6.
이 문서는 source 계약이며 실제 카카오 capability·로그인·운영 활성화 증거가 아니다.

## 전체 방 인벤토리와 주기 실행

1. Collector는 허용된 채널 목록만 관측하고, Catalog는 범위의 완전성·방 등록·실행 계획을
   소유한다. 전체 방 찾기와 방별 자료 받기는 별도 단계다. 브라우저 입력 또는 모델에는
   메시지 전송·답장, 계정 수정, 범용 selector/URL 실행 권한을 주지 않는다.
2. 정본은 현재 권한으로 확인한 채널 및 기존 mapping, 채택된 C1 `CaptureInventory`,
   실제 수신물과 기존 수집 run/task다. 목록에 보이는 학생 이름은 방 ID나 학생 연결이 아니다.
3. 먼저 두 번의 전체 목록 traversal을 검증한다. 동일한 검증된 scope 집합에서 각 scope의
   고유 방 keys가 일치해야 한다. 순서가 바뀌어도 같은 집합이면 허용하며, 표시 순서만으로
   방을 식별하거나 다른 scope 사이의 이동을 전체 집합이 같다는 이유로 통과시키지 않는다.
4. Catalog가 완전한 인벤토리를 채택할 때 원래 channel/profile/fence/capability와 정확한
   Artifact revision·schema·SHA 및 현재 접근을 확인한다. C1의 scope/room 근거 및
   reconciliation 필드를 그대로 사용한다. 작업자는 전용 local workspace만 쓴다.
5. 주 접근은 scope별 커서 순회, 반복 등장한 안정 ID membership, room key→정본 mapping,
   binding/정책/UTC window 단일 키 조회와 순서가 있는 room task 탐색이다.
6. 순서를 보존하는 map과 scope별 set을 쓴다. 다음 cursor가 재등장하거나 마지막 지점이
   확인되지 않으면 채택하지 않는다. 주기 작업에서는 기존 binding 단일 활성 실행과
   immutable 계획 SHA 및 room retry key를 사용한다. 인덱스와 DB 상태는 그 owner에 둔다.
7. 검증은 두 pass의 관측 행·스코프 수에 선형이다. hash/정본 materialization은 명시적 채택
   경계에서만 한다. 인벤토리 한 회는 C1 상한 32 scopes/10,000 방 및 관측 상한 1,000
   나누어 읽기/50,000 관측 행 내로 제한한다. 상한 초과는 누락 없는 목록이 아니다.
8. 브라우저 관측/파일 검증 중 DB 잠금을 잡지 않는다. 채택·중복 방지·claim은 Catalog의
   binding/run 경계 안에서 한다. 기존 profile lock/실제 종료 확인을 사용한다. 대기 창은
   중첩시키지 않으며 같은 방의 성공은 재실행하지 않는다.
9. Collector DOM adapter → capture 계약 ← Catalog 순수 검증 → 기존 수집/수락 owner다.
   현재 권한이 외부에서 주입되거나 worker가 PostgreSQL/NAS에 직접 쓰지 않는다.
10. 필터를 전부 해제/순회했는지, 최종 지점·로딩 완료·재검사를 확인하지 못하면 전체 수집을
    시작하지 않는다. 인증 만료 시 완료한 방을 유지하고 해당 checkpoint를 남긴다. 이미
    접수된 요청은 결과를 재조회하고, 새 실제 시도는 이전 시도가 안전하게 닫힌 뒤에만 받는다.
11. 보이는 방 수만 세거나 이미 등록된 방을 전부라고 부르는 방식은 필터·가상 스크롤·신규 방을
    놓친다. 저장된 예상 방 수가 같더라도 카운트만 확인하면 같은 수의 방 교체를 놓친다.

출시 검증: 모의 목록으로 필터·페이지·가상 스크롤·빈 목록·중간 교체·재조회를 확인하고,
실방에서는 허용된 채널에서 확인한 필터와 실제 끝 표시를 각각 검증한다. 확인하지 않은
카카오 목록 마크업을 운영 탐색 규칙에 추가하거나 기존 `ONE_ROOM`을 전체 수집으로
바꾸지 않는다. 실제 범위 확인, 전용 계획 저장, 재시도/스케줄 연결은 각각 별도 증거를 남긴다.

주기 계획의 입력은 owner가 다시 권한 검사하고 실제 bytes를 확인한 complete C1 inventory와
그 Artifact member pointer다. 선택 한 방의 scope 또는 결과 통계를 그대로 승격하지 않는다.
계획 SHA에 inventory 논리 revision 및 정확한 Artifact pointer 차이를 포함한다. 재기동
후 같은 room ID 목록만으로 다른 인벤토리로 갈아끼우지 않는다. 계획은 첫 관측이 속한 UTC
창에 속하며, 순회 중 창 경계를 지났다고 그 계획을 다음 창으로 옮기지 않는다. 앱 세션
쿠키나 비밀번호는 저장하지 않는다. 이 pure 계획 검사는 Artifact/owner의 실제 인가·채택을
대신하지 않는다.

방별 수집 owner가 정식 종료를 확정한 `PARTIAL`/`FAILED`는 누락을 남기고 이후 방의
수집을 막지 않는다. `AUTH_REQUIRED`는 같은 방을 유지한다. 아직 종료나 실제 수신 여부를
모르는 브라우저 시도는 완료/실패로 소비하지 않는다. 이후 저장 경로는 방별 원래 receipt를
그대로 두고 실행 cursor를 원자적으로 전진시킨다. 빠진 방이 있으면 창을 `PARTIAL`로
종료하며 재조회가 원래 child 실행을 다시 만들거나 누락을 `COMPLETED`로 바꾸지 않는다.

재시작에는 worker output을 복제하지 않고 기존 control Artifact owner가 `plan.json` 한
파일을 발행한다. 등록된 방은 기존 수집 command reference만 갖고, 전체 본문·사진·CSV는
들어가지 않는다. `window_key`는 binding/정책/UTC 창을 식별하고, plan bytes의 SHA와
Artifact logical/revision은 별도다. 활성 창 저장소는 그 pointer와 작은 cursor만 가지게
한다. 고정 key에서 내용이 달라지면 충돌이며 첫 계획을 바꾸지 않는다. 발행 뒤 중단은
동일 key로만 복구하고, 조회는 latest를 사용하지 않는다. 증거/권한 검사는 기존 owner가
입출력 전후에 수행한다. DB lock 안에서 NAS 읽기·발행을 하지 않는다. 계획 한 건은 최대
10,000 commands이며 byte 크기에도 제한을 둔다. 파일을 한 번 해석하고 cursor lookup은
O(1)이다. 별도 파일 index나 실행 queue 없이 기존 run/task의 실제 결과를 재사용한다.

### 계획에서 방별 수집으로 이어가기

- Catalog는 `window_key`당 immutable 계획 포인터와 cursor만 갖는 window를 채택한다.
  binding당 활성 window는 하나다. 빈 검증 목록은 방을 열지 않고 완료한다. 브라우저
  로스터 숫자나 임의 계획 bytes를 받아주는 공개 경로는 없다.
- 방의 실제 명령·outcome은 기존 `kakao_collection_runs/tasks/attempts`를 정본으로 둔다.
  `(window, 순번, 인증 회차) → 기존 run`의 작은 관계만 추가한다. 현재 순번 조회는 PK로,
  방별 이력은 같은 접두 범위로 찾는다. 하나의 run을 둘 이상의 window에 붙일 수 없다.
  완료 계산은 매 tick 전체 목록을 조회하지 않는다.
- 계획과 해당 방 capability의 SHA·schema·lifecycle 및 현재 owner 권한을 검증한다. NAS
  바이트 해석은 transaction 밖에서 하고, 쓰기 때 owner→binding→window의 현재 pin과
  cursor를 다시 비교한다. 바뀐 정책·다른 adapter는 이전 계획을 재해석하지 않는다.
- 같은 binding lock을 사용하는 기존 방별 admission을 재사용한다. run/task와 window의
  연결을 같은 DB transaction으로 저장하며 scheduler가 브라우저를 직접 띄우지 않는다.
  실제 수집/종료를 기다린 결과로만 cursor를 전진시킨다. timeout이나 재시작, 중복 tick은
  기존 run을 다시 만들지 않는다. 기존 공개 수동 요청에서는 내부 periodic key를 사용하지
  않는다. 작업 소비자는 기존 profile lock·채널·소스 검사와 쓰기 금지를 계속 지킨다.
- 브라우저 종료가 확인된 카카오 인증 거절만 `AUTH_REQUIRED`로 보존한다. 기존 실패 run은
  다시 열지 않는다. 재개는 현재 owner의 명시적 의도와 해당 채널·프로필의 새 인증
  증거를 얻어, 동일 방의 다음 회차로 넘어가야 한다. Linux·Studio 로그인만으로 카카오
  재인증을 대신하지 않는다. 이 증거 없이는 자동으로 새 시도를 만들지 않는다.
- 테이블 수명주기는 ADD-only migration이다. 운영 롤백은 기능 조립을 끄고 이전 읽기
  경로로 되돌린다. 저장 이력이 있으면 migration downgrade로 없애지 않는다. 단일 표에
  room status와 run 결과를 복제하거나 완료 때 과거 run 전부를 다시 세는 방식 대신 위
  연결과 O(1) 진행을 사용한다. 실제 timer 및 전체 목록의 채택은 각각 별도 통과 조건이다.

#### 실제 카카오 접근 확인 뒤 같은 방에서 재개

- Catalog 순서 owner의 명시적 재개 명령만 받는다. 정본은 원래 window/계획과 C1에서
  받은 원 AUTH_REQUIRED 실행, 현재 ADMIN/READ/COLLECT owner가 기존 방 확인 절차로
  채택한 새 MANUAL 수신 증거다. 명령의 window version과 기존 방 확인 요청 키는 조회용이다.
  새 Studio 로그인·원격 창 열기·보호된 진단 샘플만으로는 카카오 접근을 증명하지 않는다.
- 현재 채널·연결·정책·profile과 동일하고, 실패한 AUTO의 정상 종료와 window 정지 뒤에
  시작한 같은 채널 MANUAL의 실제 수신 근거를 확인한다. 해당 MANUAL 창도 운영 owner가
  정상 종료해야 한다. 현재 profile fence는 그 창과 같고 배타 작업이 없으며, 동일 방을
  다시 열 새 AUTO는 기존 스케줄러가 연다. 인증이 실제로 이어지지 않을 경우 다시 멈춘다.
- 작은 불변 재개 receipt에 원 window version, 기존 실패 run, 사용한 MANUAL lease,
  이미 승인된 관측/증거의 Artifact revision·SHA, 요청 hash와 checkpoint만 pin한다.
  (window, expected version) PK에서 같은 명령을 재조회하며, 같은 lease를 다시
  소비하지 못한다. 기존 계획/파일·완료 순번·실패/원본을 복사하거나 수정하지 않는다.
- Artifact bytes는 잠금 밖에서 확인한다. binding→profile→window 순으로 잠그고 각각의
  현재 권한·버전·포인터·종료와 현재 child를 다시 본다. receipt와 OPEN/인증 회차 증가를
  같은 transaction으로 저장한다. 고정 PK/FK로 O(1) 관계만 검사한다(작은 메타데이터).
- DB는 receipt 없이 전환하지 못하게 하고, 실패 run과 다른 순번/계획 변경을 거절한다.
  성공한 이전 방 수나 누락 수를 바꾸지 않는다. 동시 요청과 중단은 최초 결과를 회수하고,
  다른 증거/옛 lease·다른 scope는 새 시도를 만들지 않는다. 짧은 boolean 인증 플래그나
  기존 실패를 재개하는 방식은 현 권한·실제 접근·중복 방지 근거를 남기지 못한다.

##### Studio에서 상태 확인과 재개 요청

- 화면은 선택한 연결의 활성 cursor 하나만 Catalog에서 읽는다. binding별 활성 window
  유일 인덱스와 owner/현재 정책 검사를 사용한다. 방 이름·외부 식별자·파일은 조회하지
  않으며, 상태·순번·건수·window key/version만 돌려준다. DB 스키마는 추가하지 않는다.
- 기존 API peer/Studio 세션과 관리자 CSRF 경계를 통과해야 한다. 명령은 위의 불변
  window/version과 기존 방 확인 요청 키만 전달한다. 미지원 설치에서는 기능을 닫으며,
  API가 DB·브라우저를 직접 조작하거나 Studio 로그인으로 수집을 자동 재개하지 않는다.
- 새 방 확인을 저장하고 원격 창을 종료한 운영자가 직접 재개한다. 응답을 받지 못하면
  같은 명령만 다시 확인한다. 성공 응답은 receipt에 고정된 전환 결과, 별도 GET은 현재
  진행 상태다. 상태 조회와 재전송 모두 Catalog에서 연결 소유권을 다시 검사한다.

### 확인된 목록을 정본 방과 연결하는 경계

- Catalog의 방 디렉터리가 방 ID·학생 mapping의 정본이다. 수동 확인과 목록 확인은 서로
  다른 검증 경로지만 같은 `(binding, provider channel key, provider room key)`의 근거다.
  이름·화면 순번으로 병합하지 않는다. 같은 provider digest가 이미 두 정본과 연결된 경우
  정리를 요구하며 어떤 이력도 자동 선택·삭제하지 않는다.
- 새 roster 근거는 고정 `INVENTORY` 명령의 binding·profile epoch·실행 ID에 연결된 두
  독립 순회만 받는다. catalog가 공급한 검증된 capability의 scope 및 channel과 일치하고,
  각 scope에 명시적인 끝과 완료된 로딩이 있어야 한다. 열린 방 하나를 전체 범위로 승격하지
  않는다. 권한·고정 capability 및 증거의 파일 종류/크기/hash는 실제 채택 owner가 다시
  확인한다. 합성 입력은 이 규칙만 검증하며 실제 채널의 scope를 인가하지 않는다.
- 전환 중에는 수동 방의 identity level·최초 등록 근거·매핑 revision을 수정하지 않는다.
  같은 provider digest에는 기존 Room ID를 사용한다. 새 방은 사용자가 학생을 연결하기 전
  `UNMAPPED`다. C1 inventory는 순회 관측과 room mapping을 구별하며 방을 논리 ID로만
  나열한다. 모든 검증된 방의 정본을 확인하지 못하면 새 완전 인벤토리는 발행하지 않는다.
- scope별 cursor 순서와 집합 비교에는 map/set을 사용한다. 두 회차에 각각 최대 1,000
  페이지·50,000 관측, 최대 10,000 고유 방만 인정한다. 하나의 정합 근거를 C1 member
  pointer로 공유하며 방마다 전체 목록 bytes를 복제하지 않는다. 방 등록은 binding의
  동일 digest lock 및 기존 unique 인덱스를 사용한다. 동급·교차 근거 등록을 직렬화하고,
  과거 정본이 이미 충돌한 경우에는 fail-closed한다.
- Collector는 조회 전용 화면 관측값을 자신에게 배정된 local workspace에만 제출한다.
  Catalog는 명령→관측→정본 방 ID→C1 형식의 변환만 수행하고, 채택/권한 관리·Artifact
  발행은 기존 owner 경계를 사용한다. NAS I/O를 방 등록 잠금 안으로 옮기지 않는다.
  증거 fingerprint가 같은 요청의 재전송은 최초 mapping revision을 반환한다. 같은 이름을
  연결하거나 등록된 방 목록을 전체 scope로 가정하는 방식은 누락/학생 혼입을 막지 못한다.
- 완전 인벤토리의 발행은 기존 control Artifact owner에 한 쌍(`inventory.json`, 원래 순회
  증거)을 한 번에 저장한다. immutable inventory revision별 같은 파일 집합만 재전송하며
  누락된 방·binding version 밀림·현재 프로필/권한 철회를 명시적으로 거절한다. 권한과 정본
  방 목록은 파일 I/O 전후에서 검사한다. 발행 뒤 응답이 끊겼다고 재수집하지 않는다. 실제
  checkpoint가 붙기 전에 발행된 포인터 자체는 브라우저나 다음 수집을 열 권한이 아니다.

#### 신규 방 채택과 수동 확인 경합

- 디렉터리 owner만 방을 생성한다. 채택 입력은 검증된 두 회차의 정합 결과와, 그 결과로부터
  생성된 C1 인벤토리 및 같은 Artifact에 발행된 exact pointers다. 대화/사진은 이 단계에
  없다. 방 식별자·학생 연결 revision·목록 revision·원본 증거 SHA를 분리한다.
- 이미 존재하는 방은 기존 ID를 유지한다. 처음 발견된 키는 동일 binding과 검증된 provider
  identity에서 owner 전용 namespace로 동일한 새 논리 ID를 할당한다. 이 ID 계산은 권한·
  파일 위치·증거가 아니다. 수동·목록으로 동시에 새 방을 등록하더라도 먼저 성공한 첫
  증거만 보존되고 ID가 달라지지 않는다. 기존 random ID나 최초 evidence는 바꾸지 않는다.
- I/O 전에는 정본/예정 ID를 읽기만 한다. 방별 사본 없이 기존 Artifact owner가 목록과
  원래 관측을 발행한다. 이후 현재 권한·binding 버전·원 실행 권한과 두 member의 승인·
  상태·schema·SHA·manifest를 다시 확인한다. 짧은 binding write lock 안에서 동일 ID
  집합을 대조하고 새 방 및 초기 UNMAPPED revision만 batch insert한다. 여기서는 파일을
  열지 않는다. 늦은 응답 유실은 같은 발행물과 방을 되찾는다.
- 예상 접근은 binding 안 digest set 조회와 없는 방에 대한 순서 보존 insert다. 최대
  10,000개 키의 한 indexed lookup과 선형 map 비교를 수행한다. 신규 행은 공통 room/
  초기 mapping insert를 batch하며 방별 lock·Artifact·receipt를 만들지 않는다. 기존
  수동 방 내부 잠금은 그대로고 binding transaction이 대량 채택과 수동 채택을 직렬화한다.
- 목록 최초 근거만으로 수동 재수집 권한을 만들지 않는다. 나중에 실제 수동 확인을 수락하면
  기존 수동 intake의 불변 receipt를 확인하며 최초 정본 evidence와 학생 연결은 그대로다.
  미확정/retired/cross-binding/중복 별칭은 새 목록에서 조용히 빼지 않고 거절한다.
  외부 key나 제목을 화면용 학생 이름으로 쓰지 않는다. 임시 방 테이블, 이름 매칭,
  방별 원본 복사는 정본 충돌/개인정보 혼입 위험을 늘리므로 추가하지 않는다.

#### 종료된 목록에서 기존 창 계획 복구

- Catalog만 `COMPLETED` 목록 실행을 기존 UTC 수집 창으로 넘긴다. 목록 포인터가 존재해도
  접수 전·브라우저 종료 전·FAILED·인증 거절이면 시작하지 않는다. 권한은 실제로 접수된
  목록의 owner와 현재 ADMIN/READ/COLLECT 및 동일 연결·정책·adapter·채널 승인에서 온다.
  앱 세션/비밀번호, 임의 operator 주입 또는 브라우저 로그인 갱신은 필요하지 않다.
- 최초 scope 승인 Artifact, 종료된 정확한 browser epoch, 저장된 inventory·순회 원본
  revision 및 SHA에서 원래 명령/두 회차를 한 번 복구한다. 파일만으로 승인하지 않는다.
  원 inventory 순서 전체를 기존 방별 capability와 계획으로 투영하고, 창의 key는 관측
  시작 시각을 기준으로 고정한다. 재시작 뒤 현재 시각으로 창을 바꾸지 않는다.
- 관리 경로의 정상 한 방·과거 계획 수락은 기존 경계를 그대로 사용한다. 목록 경로는
  각 방의 proof에 exact provider digest/room/Artifact를 재대조하고, 같은 방/목록의 불변
  capability receipt를 재사용한다. 창 DB 수락 전에도 목록 실행의 현재 scope와 전체
  순서를 다시 검증한다. 새 큐/중복 정본/워커에게 DB 권한은 만들지 않는다.
- 접근은 run 및 연결된 browser PK, UTC window key, room-key map과 기존 capability revision
  PK 조회다. 10,000개까지 목록 해석·계획 검증은 선형이며, 방마다 전체 목록 bytes를 다시
  읽지 않는다. 한 준비 호출은 소수의 새 capability만 만들고, 재시작은 기존 receipt를
  이용한다. 이미 만들어진 창의 재조회는 같은 기록을 반환하며 방을 다시 시작하지 않는다.
- 파일 해석·발행과 짧은 Catalog binding 쓰기 transaction을 분리한다. 원 창을 수락하기
  전에 중단되면 같은 방 증거/원 계획 pointer만 재개한다. 권한 변경·열려 있는 이전 창은
  해당 효과를 거절한다. 운영 timer가 새 목록을 접수하도록 활성화하는 일과 실제 scope
  adapter 확인은 별도다. 임의 최신 목록이나 단일 방 수동 증거로 계획을 만들 수 없다.
- 수락한 창에는 최초 목록 run을 선택적인 불변 FK로 연결한다. 이전 창은 NULL인 기존
  이력으로 두고, 새 링크는 같은 owner/binding/policy/adapter의 종료된 성공 목록만 받는다.
  창/방 실행은 이 링크를 PK로 읽어 승인·목록 Artifact의 현재 효력을 확인한다. 계획 접수
  뒤 또는 방의 큐 접수 뒤에 철회되더라도 실제 브라우저 dispatch/채택을 허용하지 않는다.
  별도 타이머 전용 저장소나 Artifact bytes 재해석을 매 방의 권한 확인에 쓰지 않는다.
- 기존 Catalog continuation의 `PERIODIC` 선택에서만, 진행할 한 방이나 열린 창이 없고
  같은 프로필이 STOPPED일 때 채택된 목록 중 아직 창에 연결되지 않은 하나를 찾는다.
  PK/연결 인덱스와 현재 정책을 사용하고 AUTH_REQUIRED 창이 있으면 준비를 시작하지
  않는다. 이 단계는 이전에 채택한 목록을 넘길 뿐 새로운 목록 예약, 인증 또는 스크롤을
  실행하지 않는다. `DISABLED`와 운영 `ONE_ROOM`은 기존 동작 그대로다.

#### 정해진 시각에 새 목록을 예약하는 권한과 만료

- 기존 Catalog가 보호된 설치 설정에서 동일 binding version과 실제 승인 Artifact의
  logical/revision/SHA를 모두 받을 때만 주기 예약을 검토한다. 설치 profile, 현재 ADMIN/
  READ/COLLECT, policy와 서명된 것이 아니라 기존 owner가 채택한 범위 증거를 대조한다.
  public API/worker가 이 설정이나 owner를 공급하지 않으며 새 로그인·가짜 Actor는 없다.
  해당 배포의 실방 목록 adapter가 검증되기 전에는 이 설정과 운영 주기 예약을 활성화하지 않는다.
- 정본은 기존 collection policy와 목록 run이다. UTC 시각에 속한 window의 기존
  key를 타입이 있는 `RosterDueWindow`로 계산하고, durable run에 창 시작 시각을
  고정한다. binding+불변 policy+window key의 기존 unique 제약으로 재호출·경합을 막는다.
  과거 시각을 순회해 새 예약을 만들지 않고, 열린 주기 창 및 기존 목록 예약을 보존한다.
- 저장된 현재 예약 조회가 새 시각 계산보다 먼저다. 종료 증거가 있으면 이전 시각의
  exact 출력을 회수할 수 있으나, 기존 창이 끝난 뒤에 새 브라우저/command를 시작하지
  않는다. command 유효기간 상한은 `min(기존 5분, 기존 UTC 창의 끝)`이다. 끝
  시각이 얼마 남지 않으면 신규 예약을 만들지 않는다. 따라서 목록의 관측 시각·계획 창이
  다음 슬롯으로 미끄러지지 않는다.
- 주 접근은 하나의 활성 binding/프로필, 현재 slot unique key, 단일 대기 목록과 최근
  인증 거절 조회다. 기존 B-tree의 binding prefix/활성 unique 및 목적별 작은 index를
  사용한다. 화면 읽기·파일 I/O를 DB lock 안에서 하지 않는다. binding→profile→run
  순서를 기존 browser owner와 공유하고, race는 unique 및 최신 행의 권한 검사로 닫는다.
- 설치 권한이 바뀌거나 시간이 지난 예약에서 아무 browser도 없었던 경우만 직접
  FAILED를 기록한다. 실제 browser 행이 있었다면 기존 종료 확인 후에만 FAILED를
  기록한다. 기존 시도나 실패 이력을 재작성하지 않는다. 캡처 result/정본 증거는
  기존 권한·저장 경계로 보고한다. 매 시각 반복 무조건 실행 또는 다른 스케줄러와
  별도 DB 사본은 이 중복·권한 경계를 보존하지 못하므로 추가하지 않는다.

#### 목록 자체에서 인증이 거절된 경우

- 범위 승인은 어디까지 읽을 수 있는지에 대한 고정 Artifact다. 이 파일을 교체하거나
  Studio가 로그인됐다는 사실로 provider 접근 거절을 해제하지 않는다. Catalog가 같은
  binding에서 마지막으로 실제 인증 거절된 주기 목록 실행을 조회하고, 명시적 해제 영수증이
  없으면 새 UTC 구간에도 자동 접근하지 않는다. 수동/단일 방 동작은 별도다.
- 현재 ADMIN/READ/COLLECT owner의 명시적 명령은 정확한 거절 run ID와 기존 방 확인
  요청 키만 받는다. 이미 종료된 같은 채널 AUTO 이후에 열어 실제 CSV/사진 수신으로 방을
  확인한 뒤 정상 종료된 MANUAL 증거만 받는다. channel/profile/fence와 20분의 최근
  수신 제한은 방별 재개와 공유한다. 새 권한, 범위, 인증 데이터는 만들지 않는다.
- run ID PK에 영수증 한 건을 기록한다. 임의 URL이나 Artifact 해시를 받지 않는다.
  원 run과 MANUAL lease 및 정본 방 확인 command를 FK로 고정한다. 후자는 이미
  불변 Artifact revision/SHA를 보존하므로 파일이나 포인터를 복제하지 않는다.
  동일 명령은 저장 결과를 돌려주고 다른 요청이나 같은 lease 재사용은 거절한다.
- 주요 접근은 기존 binding/최근 거절 인덱스와 receipt PK, 방 확인 unique key 조회다.
  진행 횟수와 무관하게 읽는 결과는 일정하며 추가 저장은 거절마다 작은 한 행이다.
  원본 확인은 잠금 밖에서 하고 binding→profile 잠금 안에서 권한·문서 근거·현재
  마지막 거절을 다시 확인한다. DB가 terminal 거절과 정상 종료/방 확인 연결을 검증한다.
- 동작은 다음 유효 UTC 구간을 다시 허용할 뿐, 정책 간격을 바꿔도 원래 실패 구간과
  겹치는 예약을 열지 않는다. 실패 이력·원래 범위나 구간을 갱신하거나
  과거 구간을 소급 실행하지 않는다. 새 브라우저는 기존 스케줄러에서 시작하고 실제
  인증이 또 막히면 새 거절을 보존한다. Boolean 재활성화와 승인 파일 교체는 정본
  채널에서 새로 접근한 근거가 없어서 대안으로 삼지 않는다.
- Studio는 같은 주기 수집 패널에서 방의 cursor가 없을 때만 설정된 예약의 인증 거절을
  조회한다. 방 재개와 목록 예약 해제는 서로 다른 고정 명령이다. 이전 room API는 그대로
  두고, 목록 상태/명령에는 private API peer와 admin/CSRF 경계를 같이 사용한다.
  설치 승인 pin은 Catalog가 구성에서 읽고 사용자에게 내보내지 않는다.

### 목록으로 확인한 방의 수집 입력

- Catalog가 채택된 완전 목록을 정본 방과 연결한 뒤에만 목록 기반 capability를 발행한다.
  별도 schema에 최초 inventory revision/Artifact pointer, provider 채널·공간·방 식별자,
  정본 room ID, 검증 코드 버전과 owner를 pin한다. 이름, 학생 mapping, 본문·사진·인증
  정보를 넣지 않고 수동 관측을 만들어 내지 않는다. 이미 저장된 수동 capability는 변경하지
  않는다. 승인 원본으로 계속 쓰이는 것은 실제 수신물과 기존 source owner이다.
- 한 방의 capability는 목록으로 같은 방을 고를 수 있다는 것만 보장한다. 채팅·사진·
  발신자·파일 범위·전체 수집 여부는 승격하지 않는다. 실제 프로필 lock과 C1 방 명령,
  내려받기/원본 수락은 기존 room runner를 재사용한다. 목록 근거로 popup URL을 만들거나
  검색 결과의 다른 방을 대신 열지 않는다.
- 확정한 roster를 한 번 읽어 provider digest→정본 room 관계를 만든다. 그 방의 작은
  verification/capability만 기존 immutable acceptance PK에 연결한다. 변경 없는 방/adapter
  조합은 재사용할 수 있고, 다음 수집 창은 새 완전 목록의 membership으로 별도 검증한다.
  원본 roster bytes를 방마다 복사/해석하지 않는다. 실행은 기존 PK 및 binding/owner/room
  검사로 O(1) 크기의 증거만 읽는다(대규모 목록 최초 발행은 O(방 수)).
- owner가 실제 권한·검증된 채널·provider digest와 원 source artifact schema/SHA/lifecycle을
  검증한다. 외부 파일 발행은 transaction 밖에서 하고 결과 채택 전에 현재 scope를 재검사한다.
  같은 논리 검증 요청은 원 revision을 재사용한다. 다른 방/채널, stale pin 또는 증거 부재는
  중단하며 닫힌 기록을 바꾸지 않는다. 목록용 capability는 내부 주기 run에만 허용한다.
  공개 수동 요청이 이 증거로 수동 절차를 생략할 수 없다. 단순한 새 queue, 임의 주소 입력,
  또는 manual schema에 가짜 근거를 채우는 대안은 권한·복구 경계를 깨뜨린다.

#### 기본 목록 밖의 방 다시 찾기

- 조회 책임은 기존 한 방 runner, 정본은 그 방이 포함된 채택 inventory revision이다.
  새 V2 방 근거에 두 회차에서 실제로 확인한 해당 방의 scope ID 순서를 함께 고정한다.
  과거 V1 근거, 수동·검증 popup과 C1 결과는 새로 쓰거나 다른 것으로 해석하지 않는다.
- Catalog는 기존 링크·현재 인가·방 identity와 verification Artifact의 schema/SHA를
  검사하고 그 pin에서만 V3 room command를 만든다. 별도 URL, selector, 클릭 지시나
  새 사용자 입력은 받지 않는다. 같은 revision의 재전송은 같은 보호 명령 파일을 읽으며
  Catalog 권한 검사와 profile/browser fence는 기존 lock 경계를 그대로 쓴다.
- 목록을 채택할 때 방 key→순서 있는 scope membership은 한 번만 투영한다. 각 실행은
  방별 작은 근거(최대 32 scopes)만 읽는다. 실행기는 같은 승인된 설치 adapter에서
  해당 scope만 시작부터 선택·확인하고 행 겹침과 실제 끝을 검증하는 기존 순회를 쓴다.
  후보를 찾으면 즉시 멈추고 현재 scope와 exact 방 key를 다시 본 뒤 기존 한 방 열기
  검증과 다운로드 기능으로 넘긴다. 목록 재주행은 최대 1,000 창·50,000 행 관측,
  타임아웃 제한 내 선형이고 메모리는 화면 수가 아니라 한 화면 크기에 비례한다.
- 현재 설치에서 adapter를 검증하지 못하면 사이트 접속 전에 거절한다. 범위 이탈·실시간
  이동·중단은 성공/부재로 처리하지 않는다. 승인 scope에서 실제 끝을 확인했으나 방이
  없을 때만 미발견이다. 공식 로그인 화면에 도달한 인증 거절은 기존 C1 방식으로 남긴다.
  이 변경은 목록·파일·콘텐츠 범위를 승격하지 않는다. 기본 목록을 반복 스크롤하거나
  방 링크를 추측하는 방식으로는 다른 필터의 방을 찾으면서 같은 안전 경계를 지킬 수 없다.

### 실제 목록의 제한된 관측

초기 실방 검증에서만 승인된 MANUAL 프로필·정확한 채널 목록·UTC 종료 시각을 pin한
root 소유의 선택적 arm을 사용한다. 기존 수집기에서만 같은 공식 원격 창을 읽고, 해당
목록이 하나가 아니거나 arm이 없거나 만료됐으면 읽지 않는다. 이 진단은 목록 탐색이나
계정 세션을 연장하지 않는다. 한 번에 하나의 관측, 짧은 주기와 최대 샘플 수를 지키며,
화면 변화가 관측된 경우에만 방 개수·서로 겹친 개수·스크롤/로딩 표시 또는 고정 거절
사유를 private runtime에 남긴다. 방 key나 제목·본문·사진·URL을 기록하지 않고 원본을
채택하지 않는다. arm 제거 또는 기한 만료로 종료한다. 진단만 중단돼도 기존 창과 수집을
계속 이용할 수 있다. 별도 API/Caddy/권한/DB는 없으며, 실제 scope 드라이버 검증 뒤 이
arm을 상시 설정하지 않는다.

#### 목록 범위·끝 표시 관측

[카카오 채팅 관리 가이드](https://kakaobusiness.gitbook.io/main/channel/run/chat)의 필터는
상담 진행 상태, 라벨, 담당자, 최근 대화 기간을 따로 적용한다. 진행 중 상담 한 화면으로는
완료된 상담이나 다른 조건에서만 보이는 방까지 확인할 수 없다. 안내는 필터의 의미를
확인하는 근거이며, 실제 관리자의 UI 선택 상태·기본 기간·마지막 화면은 증명하지 않는다.

- 기존 MANUAL arm과 exact 채널·프로필·시각만 사용한다. 목록 모양과 같은 DOM 평가에서
  공식 안내의 고정 문구를 가진 컨트롤, 명시적 접근성 선택 표시, 페이지 이동 후보,
  목록의 접근성 알림 존재 여부와 연속된 행 위치/크기 표시만 관측한다. 접속 계정과
  선택한 담당자·라벨·날짜·검색어, 임의 DOM·URL·제목·대화·사진은 기록하지 않는다.
- 원본은 인가된 실제 화면이다. 관측은 동일 probe ID와 순번의 불변 로컬 V2 샘플에
  집계값/고정 열거형만 남긴다. 기존 V1 arm, V1 보관 기록, AUTO 목록 DTO와 NAS/DB
  경계는 유지한다. 다른 채널·중복 창·열린 대화 모양은 기존 거절을 따른다.
- 고정 문구 membership은 작은 집합을 사용한다. 기존 목록 DOM 제한(8,192 요소,
  512행), 최대 24개 변경 샘플과 5분 arm을 그대로 사용한다. 한 화면의 비교는 요소와
  행 수에 선형, 기록은 샘플당 상수 크기다. 브라우저 입력이나 상태 변경은 없다.
- 빠진 선택/위치 표시는 미확인이다. 숫자는 provider가 표시한 단서일 뿐이다. 물리적
  바닥·값 부재·연속 위치만으로도 완전성을 승인하지 않는다. schema/기록 오류는 진단만
  멈추고 같은 브라우저 또는 수집을 재시작하지 않는다. 단순 스크롤 위치만 남기면
  필터 변경 및 실제 페이지 끝 후보를 구별하지 못하므로 이 제한된 관측을 추가한다.
- 실방에서 목록은 보였는데 V2 `LAYOUT`만 기록됐으므로, V3는 같은 exact 채널 읽기에서
  팝업 마커 렌더링, 목록 마커 없음·렌더링 안 됨·복수, 스크롤 높이 미확인을 각각 고정
  거절 코드로 남긴다. 마커는 DOM 검사 결과이지 사용자 화면이나 완료 범위의 증명이 아니다.
  이유는 기존 순서대로 처음 거절한 검사 하나만 보고한다. 동일한 probe ID/순번과 private
  쓰기 경계를 재사용하고, 이전 샘플을 수정하지 않는다. 별도 저장소·인덱스·작업은 없고
  화면당 검사 한 번과 고정 크기 집계만 사용한다. 기존 AUTO 목록 및 스크롤 거절은
  `LAYOUT` 그대로다. DOM이나 스크린샷을 보존하거나 규칙을 완화하는 것은 불필요하다.
- V3 실방에서 기존 `.list_chat`이 없음을 확인했다. V4의 읽기 전용 진단은 exact 채널과
  기존 MANUAL arm 안에서만 `li[data-chat-id]`의 공통 native/ARIA 목록을 후보로 찾는다.
  후보는 렌더링된 한 부모에 모여 있고, 목록·행·버튼에 기존 제한과 일치하는 고유한 방 ID
  근거가 있어야 한다. 팝업·페이지 이동·다른 채널·숨겨진 기존 마커를 우회하지 않는다.
  발견한 후보에는 `IDENTITY_LIST_CANDIDATE`를 명시하고 정본의 방 목록으로 채택하지 않는다.
  후보를 못 찾으면 탭 표시 여부, 프레임/버튼 마커 존재 여부, 렌더링된 기존 행 마커 수와 고정
  거절 사유만 남긴다. 임의 DOM, 프레임 안, 인증, 메시지·이름·URL·방 ID는 기록하지 않는다.
  입력 정본은 기존 같은 페이지의 한 bounded 평가이고, 작은 고정 샘플은 기존 immutable
  probe ID/순번/만료/복구 규칙을 재사용한다. DOM은 기존 상한 내 선형, 키/부모 확인은
  작은 집합과 ordered iteration, 별도 DB·API·권한·큐는 없다. CSS 추측이나 전역 버튼
  탐색을 수집에 연결하는 대신 실제 관측 전에는 AUTO/스크롤의 기존 거절을 그대로 유지한다.
- 인벤토리에 있는 방을 나중에 실제로 열 수 있는지도 별도 확인한다. 현재 목록 경로는
  기본 필터 안의 스크롤만 지원한다. 실방에서 기본 목록 밖의 방을 대조해, 검증된
  직접 경로가 상태에 관계없이 유효한지 또는 방이 관측된 scope를 먼저 다시 적용해야
  하는지 확인한다. 두 경우 모두 정확한 방 ID와 현재 접근을 다시 확인해야 하며,
  찾지 못한 방을 완료 처리하지 않는다.

### 격리 브라우저에서 정확한 전체 목록을 순회하는 계약

- Catalog가 인가한 별도 `INVENTORY` 명령만 받는다. C1 command SHA, 정확한 AUTO 프로필/
  브라우저 epoch, 채널/공간 및 짧은 만료 시각을 pin한다. worker는 기존 격리 browser에서
  설치·확인된 scope driver만 사용한다. 명령에는 selector, URL, 스크립트, 임의 클릭 지시,
  브라우저 세션·비밀을 받지 않는다. 대화방 열기·메시지·파일 받기는 이 순회의 책임이 아니다.
- 정본은 scope 완료를 확인할 수 있는 검증된 UI 상태 및 차후 Catalog에 채택된 전체 목록이다.
  현재 목록 위치/표시 key는 순회 증거일 뿐이다. scope를 실제로 선택했는지 독립적으로
  읽고, 화면 맨 위에서 이동하며, 겹침 없는 건너뜀·스크롤 역행·갑작스런 높이 변화·로딩/
  권한/경로 변화를 검증한다. 마지막 이동 위치나 로딩 표시 부재 자체는 완료 근거가 아니다.
  허용 driver가 provider의 명시적인 끝(또는 검증된 정확한 위치/개수 증거)을 확인하고,
  둘째 관측에 그대로 남아야 한다. 모르는 끝 표시는 명시적으로 실패시키고 추정하지 않는다.
- 두 회차는 scope를 처음부터 다시 선택한다. 순서 있는 커서, 동일 화면 key set과 bounded
  순회 기록만 유지하고 대화와 학생 이름은 포함하지 않는다. 각 회차 1,000 화면/50,000
  관측, 최대 32 scopes/10,000 고유 방 범위를 공유한다. 화면 겹침 검사는 화면당 O(행),
  전체 CPU·메모리는 관측 수에 선형이다. 스크롤 보폭은 화면 절반 이내다.
- 시계·설치 격리·중지 권한은 기존 profile owner에서 온다. 설정이 없거나 만료됐거나 정확한
  scope/adapter와 맞지 않으면 브라우저 조작을 시작하지 않는다. worker는 한 번의 성공한
  두 순회만 staged observation으로 제출한다. 부분/실패나 취소에서 완전 artifact를 만들지
  않으며 replacement/재실행은 기존 authorizer가 결정한다. browser→wire→Catalog의
  완전성 대조/Artifact owner 경계 및 DB/NAS worker 금지를 유지한다.
- 완료 후 후보는 기존 protected C1 reader의 고정 `outputs/roster-observation.json`으로만
  읽는다. 절대 경로를 요청에서 받지 않으며 원 attempt/권한 및 파일 소유권·mode·길이,
  바뀜/심볼릭 링크를 검사한다. 늦게 인계하더라도 만료보다 앞서 끝난 원래 epoch의 증거만
  채택한다. 파일이 있다는 사실은 현재 권한, worker 종료, 전체 범위 증거가 아니다.
- 실제 provider 필터·끝 표시가 확인되기 전에는 운영 driver를 등록하지 않는다. 격리 fixture
  driver는 코드와 상태 전이 검증에만 쓰며 실제 adapter가 아니다. 해당 채널의 exact 목록 내
  스크롤만으로 기존 방을 다시 찾는 경우에도 클릭을 추가하지 않는다(찾은 뒤 기존 방 확인을
  재사용한다). 찾기 실패는 전체 목록이나 권한의 판정이 아니다.

브라우저 수명주기는 기존 설치된 systemd unit·profile lock·control.lock의 정본을 그대로
쓴다. epoch별 기존 single-link 명령 위치에서 ROOM V1/V2와 inventory DTO version을
구분한다. 두 위치나 두 큐를 두지 않는다. 현재 systemd invocation과 DB 인가를 control
lock 안에서 재확인한 뒤 권한 제한 파일을 한 번 rename한다. 같은 바이트의 재전송은 원본을
유지하지만 같은 epoch의 다른 mode/명령 또는 불확실한 .next는 실행하지 않는다. worker는
역할을 고정된 release의 코어에서 정하며 상위 API가 URL/selector를 전달하지 않는다.
검증된 scope driver가 없으면 다운로드 workspace나 Chromium 생성 전에 고정 사유로 거절한다.
inventory 모드는 동일 headless 프로필을 사용하되 다운로드 자체를 허용하지 않는다. 목록
결과가 나왔더라도 현재 인가와 실제 종료는 Catalog가 따로 증명한다. 룸 V1/V2의 바이트,
기존 파일·timeout·실패 이력은 변경하지 않는다.

### Catalog의 전체 목록 실행 기록

방을 고르기 전에 인벤토리를 만드는 작업은 특정 방이나 기존 수집 task로 가장하지 않는다.
별도 목록 run에 owner, binding version, 정책, 설치 adapter 및 불변 scope 승인 Artifact를
pin한다. 승인에는 profile/채널/공간과 canonical C1 coverage SHA가 포함된다. artifact는
설치 adapter와 검증된 채널 외에는 효력이 없고 권한을 확장하지 않는다. 목록 결과는 기존
Artifact publisher로 발행하며 DB에는 참조와 상태만 저장한다.

기존 browser row에 목록 run을 대체 parent로 연결한다. 정확히 하나의 parent만 존재할 수
있게 DB에서 constraint를 추가한다. 수동, 한 방, 목록이 같은 binding→profile→run→browser
잠금 순서와 표준 OS 관측·종료 이력, 실행 중 프로필 포인터를 공유한다. 실행 이력에 별도
프로필/임시 방/두 번째 lock을 만들지 않는다. 기존 ROOM 전용 코드가 목록 browser를 조회하면
거절한다. 목록 run은 승인 입력과 동일 키의 재접수, 정확한 browser pin·결과 재조회가 주
접근이다. binding당 활성 run, 논리 작업당 browser 하나를 인덱스로 지킨다. O(1) 크기의
접수·결과 메타데이터 외에는 원본 bytes를 복제하지 않는다.

같은 키의 다른 승인/정책은 충돌, 중단 뒤의 재조회는 기존 epoch만 관측한다. worker의
결과 파일이나 timeout만 보고 종료를 추정하지 않는다. 종료가 증명돼도 원래 pin과 범위의
불변 결과 또는 공식 AUTH_REQUIRED만 채택한다. 계정/정책 철회는 새 효과를 금지하되 기존
정확한 실행을 안전하게 닫을 수 있다. 권한과 증거 재확인, OS·NAS 효과의 transaction 분리,
말풍선·파일 다운로드 없는 범위는 그대로다. 새로운 예정시각 정책, 실제 provider 승인 또는
운영 자동 활성화에 이 예약 기능만을 사용하지 않는다.

## 대화 CSV의 방 식별 — successor 설계

최근 운영의 대화 CSV는 채널·방 suffix가 있는 단일 대화 popup에서 수신됐고 서로 다른
사진 말풍선들의 독립 경로도 같은 방을 가리켰다. 그러나 기존 MANUAL 방 등록은 사진
전송의 원래 URL이 없으면 잠겨 있고, 새 사진 판정은 등록된 방의 AUTO에서만 실행된다.
방 식별과 다운로드 파일의 사진 occurrence 증명을 분리한다.

- trusted MANUAL 관측의 `BLOB`만 후보로 한다. 카카오 exact popup 경로, 현재 보존된
  문서, 편집 영역 제외, 한 popup 안의 서로 다른 말풍선 두 개에서 같은 채널·방을 가리키는
  서로 다른 사진 링크를 요구한다. 모호한 경로·여러 popup·다른 방 링크·잘린 관측은 거부한다.
  이 경로는 사진이 보이는 알려진 화면 구조에 한정되며, 모든 방의 완전성을 대신하지 않는다.
- 방 정본은 기존 logical identity와 현재 mapping이다. 기존 read-only preview는 receipt/
  관측 hash를 고정한다. 확인 POST에서만 CSV payload·hash·실제 파싱·선행 owner와
  exact MANUAL fence·시각 창을 확인한다. 이전 사진 proof v1은 그대로 두고, CSV 기반
  자료는 별도 tag와 schema를 pin한 room proof successor로 발행한다. capability consumer도
  exact tag에 따라 기존 사진 경로/CSV popup 증거를 따로 검사한다. 새 문서만 room 등록
  증거가 되며, 이미 받은 이미지의 원래 말풍선이나 CSV 전체 범위·정본 채택 권한이 아니다.
- 주 접근은 한 번의 bounded DOM 순회와 집합 비교, POST의 CSV 선형 검증이다.
  기존 Artifact boundary·권한 재검사·같은 요청 key/CAS/불변 revision을 쓰며 새 테이블,
  인덱스·템플릿·브라우저 동작은 필요하지 않다. 주소 suffix만 믿거나 사진 출처 확인을
  우회시키는 대안은 서로 다른 방이나 사진을 합치는 오류를 만들 수 있어 사용하지 않는다.

## 직접 다운로드 주소의 화면 근거 확인

직접 CDN 형태가 관측된 MANUAL 수신에서만, 원래 다운로드 버튼을 가진 같은 방의 사진
카드에 최종 주소가 명시돼 있었는지 읽는다. 기존 archive DOM v1은 외부 주소를 보존하지
않으므로, 과거 수신물에 이 관측을 소급해서 붙일 수 없다. 대상은 현재 다운로드 이벤트의
정확한 문서 경로와 같은 출처의 단일 대화 popup이다. 읽을 주소 후보는 해당 카드의 사진
링크와 화면 이미지 URL로 제한한다. 브라우저 안에서 query까지 포함해 정확히 대조하고,
브라우저 밖에는 `없음/한 카드/여러 카드/관측 불가/범위 초과`와 일치한 속성 종류만 남긴다.
경로/주소/digest/식별자/본문은 결과에 포함하지 않는다. 기존 보호된 수신 폴더의 선택적
운영 진단이며 새 worker wire·DB·원본 권한은 없다. 브라우저는 페이지 이동, DOM 변경, 카드나
조회 상한을 넘으면 관측을 채택하지 않는다. 한 카드와 일치하는 결과도 수동 클릭의 인과
증명이나 사진 연결 승인이 아니다. 주소를 폭넓게 수집하거나 페이지 코드를 패치하지 않는다.

## 목록 표식이 없을 때의 읽기 전용 구조 진단

같은 보호 arm과 열린 exact 채널 창에 한해, V4에서 기존 행 표식이 0개였던 경우만
V5가 추가 관측한다. 실제 브라우저 DOM이 원천이고 샘플의 정본은 기존 probe ID/순번의
로컬 파일이다. 화면에는 입력하지 않으며 새 세션·수집·승인·방 식별·DB 레코드를 만들지
않는다. 같은 origin·path, 기존 탭 수/시간/DOM 상한과 발행 직전 활성 arm 확인을 유지한다.

제목은 실제로 확인된 고정 문구 한 가지만 비교한다. 최대 네 개의 화면상 스크롤/의미
영역에서 같은 부모 아래 반복되는 태그·역할을 map으로 집계한다. 최대 두 행의 주변만
살펴 고정 속성이 있는지와 컨트롤 종류를 기록한다. 제한된 O(D log D) 후보 정렬 및
O(D) 구조 집계(`D ≤ 8192` 요소), 같은 24개 샘플 상한을 사용한다. 실제 HTML,
글자, 링크 주소, 방 key나 접근성 속성값은 출력을 허용하지 않는다. 모호한 영역이나
속성의 존재는 그 자체로 목록·방·완전성 증거가 아니다. 임의 selector나 snapshot
저장이 더 간단해도 정보 범위와 재현성을 보장하지 못한다. 오류 시 진단만 실패한다.
기존 V4 스키마와 실제 수집/스크롤 어댑터의 거절 동작은 그대로 둔다.
새 arm은 같은 MANUAL 창이 이미 열린 뒤에도 사용할 수 있다. 별도 서비스 대신 현재
브라우저의 기존 진단 task가 3초마다 보호 파일만 확인하며, arm이 없으면 페이지를
읽지 않는다. 이후에 만든 인가를 받아도 실제 브라우저를 다시 열거나 입력하지 않는다.
기간이 끝나거나 철회·소진된 arm은 같은 창에서 다시 샘플링하지 않는다.

## 사진 다운로드 출처 거부 진단

기존 수집기의 source-of-truth는 같은 페이지에서 관측한 요청 identity와 download event다.
그 연결 규칙이나 발행 계약은 바꾸지 않는다. 기존 출처 연결기가 분기별 작은 enum을 만들고,
MANUAL 수집기가 출처 실패당 한 줄만 protected 수신 폴더에 별도 보관한다. 운영에서 차단한
브라우저 stderr를 열지 않고, URL·hash·페이지 ID·본문·SDK 예외 내용도 저장하지 않는다.
기존 SDK 이벤트 전달을 그대로 사용하며 새 요청을 만들지 않는다.
거부·만료·용량 초과 기록은 메모리에서 페이지와 URL digest로만 최대64건/60초 단위 추적한다.
일반 페이지 요청은 제외하며, 수신 시에만 최대64개를 살펴 다른 페이지나 다른 주소의 후보가
있었는지 진단한다. 후보 개수는 0/1/복수로만 표시한다. 진단은 연결 권한이나 재실행 근거가
아니다. 관측이 없어 특정할 수 없는 경우를 그대로 보고하고, URL 전체를 저장하는 방식은
민감정보 노출 위험이 있어 사용하지 않는다. 새 schema·DB・권한 변경은 없다.

## 실제 별도 대화창 관측과 단일 방 실행 경계

운영 MANUAL에서 선택 방은 목록 DOM 내부가 아니라 별도 브라우저 창에 열렸다. 이번 수신의
두 receipt에는 `/space/<id>/channel/<id>/chats/<room>` 구조, 대화 popup 하나와 같은 방의
사진 경로 여섯 건이 있었다. 목록의 자동 선택용 DOM selector와 사진 download event의
출처는 이 관측으로 확정하지 않는다.

선택 click 직전부터 **그 목록 페이지의 popup event**만 받아 후보 창을 최대 둘까지만 기록한다.
기존에 열린 탭이나 다른 창은 탐색하지 않는다. 정확한 provider origin/channel/room 경로,
같은 방의 기존 popup 증거를 API 호출 전 다시 확인한다. 후보 둘 이상, 다른 경로, 시간 초과는
자동 재클릭 없이 중단한다. 기존 inline 경로는 같은 guard를 유지한다. 새 DB나 worker wire는
없으며 고정된 관측 기간에 O(1) 후보 상태만 추가한다. 더 넓게 모든 탭을 검사하는 방식은
현재 실행이 만든 창과 이미 열린 창을 구분하지 못하므로 사용하지 않는다.

## 단일 방 수신 영수증의 확정 실패

고정 attempt 경로에서 OS 보호 검사를 통과한 `open-room.json` bytes가 canonical 계약으로
해석되지 않으면 수집기는 그 파일을 다시 쓰지 않는다. Orchestrator reader는 이 경우만
별도 내부 오류로 분류하며, 파일 부재·경로 보호 실패·프로세스 관측 실패와 혼동하지 않는다.
Catalog는 기존 exact browser fence로 실제 종료를 먼저 확인한 뒤 기존 단일 방 실패 전이를
사용한다. 완료된 C1 수락, 보존 중인 로컬 파일과 이전 원본/시도는 바꾸지 않는다. 재조회는
같은 실패를 읽고, 자동 새 브라우저 또는 수신을 시작하지 않는다. 새 schema/DB/queue 없이
기존 attempt lookup과 상한이 있는 원래 1회 영수증 decode를 재사용한다. 모든 I/O 오류를
실패로 닫는 대안은 실제 실행이나 권한 상태가 불명확한 때 오판할 수 있어 채택하지 않는다.

## 실제 사진의 CSV occurrence 제안 — 2026-11-18

1. Catalog의 순수 정합 함수는 이미 검증해 읽은 두 MANUAL 수신물에서 단일 사진의 CSV
   row ordinal을 제안한다. 클릭·원본 수락·첨부 발행은 담당하지 않는다.
2. 정본은 기존 수신 reader가 확인한 CSV/사진 bytes와 각각의 관측 receipt이다.
3. 새 wire/DB 계약 없이 기존 receipt/정규화 pointer에 대한 내부 값만 반환한다.
4. 원 run/fence/page/profile, 각 capture, CSV hash와 byte 길이, 같은 문서 및 관측된
   단일 room identity를 대조한다. 현재 사용자 권한 확인은 호출 owner에 남는다.
5. DOM의 주 접근은 parent→메시지 group과 target path exact lookup, CSV의 주 접근은
   원래 row 순서에서 정확한 연속 부분열 검색이다. 원래 순서를 정렬하지 않는다.
6. DOM을 한 번 분류하고, 사진 전후의 연속 후보를 KMP로 양방향 검색한다. 같은 문장이
   반복돼도 row를 합치지 않는다. 전체 DOM/CSV 자료를 결과에 복제하지 않는다.
7. 시간은 관측 노드/CSV rows와 읽을 문자열 길이에 선형, 공간은 DOM과 검색 패턴 크기에
   선형이다. 현재 observation 노드2048, CSV100,000행 상한을 그대로 사용한다.
8. DB transaction이나 쓰기는 없다. 두 관측은 받은 같은 자료를 다시 읽어 재현한다.
9. Catalog 순수 함수→기존 수신 자료 값과 계약 방향이다. browser SDK/파일/권한은 읽지 않는다.
10. 앞뒤 정확한 텍스트가 서로 다르고, 양방향 통틀어 연속 패턴이 딱 한 곳이면
    `SEQUENCE_INFERRED`다. DOM truncation·더보기·혼합 text·앨범·다른 방·모호한 위치는
    추측하지 않는다. 시각·역할·원본 화질·방 전체 수집의 확인으로 확대하지 않는다.
11. `사진` 문자열, 파일명, timestamp 근접성이나 같은 방의 첫 row만으로 연결하면 반복
    메시지 또는 앨범에서 섞일 수 있다. 불확실하면 명시적 미확정이 더 단순하고 안전하다.

### 기존 수신물 owner에서 두 파일을 검증하는 경계

기존 `KakaoCaptureIntakeService`가 실제 operator의 binding/lease에 속한 CSV·사진 capture
두 ID만 선택해 검증한다. 새 API·DB model·권한·Artifact revision은 만들지 않는다. 정본은
기존 MANUAL lease, 실제 수신 receipt/관측, 보호된 두 payload다. 이름으로 쌍을 찾거나
정규화 revision을 꾸며내지 않는다. 기존 CSV parser의 공통 헤더/행 검증으로 raw ordinal을
읽되, 검증 전 단계에서 role·시간대·정본 ID를 할당하지 않는다. 기존 reader가 각 payload의
UID/GID/mode/hash/크기를 검사하고 같은 authorize를 파일 I/O 전후에 수행한다. reader는
receipt의 전송 상태와 actual payload를 대조하고, owner는 원래 lease 시간과 관측 종류도 확인한다.
고정 ID 두 건 lookup, 1회 payload/CSV 파싱, O(rows+bytes) 정합이고 별도 cache/queue는 없다.
파일 I/O 중 DB lock을 잡지 않으며 늦은 세션 철회나 lease 변경은 결과 전에 감지한다. 순수
검사는 제안 또는 미확정을 반환하고, 실패/입력 유실을 원본 수락 성공으로 바꾸지 않는다.
목록에서 최근 자료를 자동 결합하는 대안은 범위를 넘고 다른 방을 섞을 수 있어 선택하지 않는다.

Studio의 받은 자료에서 동일 연결·동일 로그인 회차의 CSV와 사진을 명시적으로 고른다.
기존 관리자 조회와 Catalog socket에 쓰기 없는 확인 경로만 추가한다. released 목록/방 확인
schema는 유지하고, 새 operation의 contract는 exact binding/lease/두 capture ID와
미확정 또는 행 번호만 전달한다. API/BFF는 응답의 두 ID와 binding/lease까지 반드시
대조한다. 목록은 여전히 payload를 읽지 않고 두 ID를 골랐을 때만 실제 읽는다.
응답은 no-store이고, 다른 선택/계정으로 이동한 뒤 도착한 결과를 표시하지 않는다.
현재 권한, 파일·parse 한도, 입력 오류 및 미확정의 의미는 위 owner 검사를 그대로 사용한다.
이 확인으로 원본을 새로 수집하거나 학생·질문을 저장하지 않는다.

### 한 방의 부분 수집 결과 조립

실제 AUTO collector가 확보할 방별 자료를 기존 C1 정규화/report/result로 조립한다.
정본은 고정 command/inventory/capability와 확인한 CSV bytes, 사진 member pointer,
행별 관측이다. 기존 schema와 ID를 그대로 쓰며, MANUAL 다운로드에 AUTO 권한을 부여하지
않는다. CSV는 한 번 순차 파싱하고 attachment를 row ordinal map으로 묶는다. 보고서와
정규화가 attachment ID·순서·상태를 따로 받아 불일치하지 않도록 같은 attachment에서
양쪽을 만든다. 순서·시간대·발신 근거는 pin이 허용하는 실제 관측에서만 채운다.
조립은 CSV bytes·행 수에 선형이고 첨부는 최대2,000건의 정렬을 수행한다. 추가 메모리는
행/첨부/직렬화 bytes에 선형이며
파일 I/O, DNS/브라우저, DB/NAS, 실행 또는 publication은 하지 않는다. exact command/
inventory/capability를 먼저 검증하고 표준 C1 validator에 맞는 canonical 문서만 반환한다.
미확정 범위와 사진은 PARTIAL로 남긴다. 전체 수집 선언은 목록·앨범·원본 검증을 마친
collector 단계가 별도로 필요하다. 같은 입력은 같은 결과이고 재수집 권한이 아니다.
서로 독립적인 CSV·정규화·보고서를 외부에서 넘기는 대안은 숫자·첨부·revision의 일치가
추가 검증 전까지 보장되지 않는다.

### 한 방의 고정 읽기 동작

collector 전용 adapter에서 이미 관측한 열린 방의 (1) 우측 상단 메뉴 (2) 대화 내보내기의
내 PC 저장 (3) 단일 사진의 다운로드만 지원한다. user/worker가 selector·좌표·JS·URL을
넘길 수 없으며, 계정/채널을 코드에 고정하지 않는다. 정본 실행 권한과 exact room pin은
상위 owner가 확인해야 한다. 이 adapter는 저장된 room key를 현재 화면에서 재대조하는
마지막 실행 검사다. 동일 channel route, 보이는 popup 하나, 해당 room의 단일 사진 경로
근거가 있어야 한다. 아는 DOM의 상한을 넘거나 모호할 경우 누르지 않는다.

메뉴·버튼은 코드가 고른 고정 DOM element 하나에만 click을 요청한다. 같은 JS 호출에서
정확한 section/label/anchor path·보임·편집 영역 제외·hit test를 재확인하며 좌표 click,
메시지 입력, 앱 설정 변경, 새 방 열기와 asset 직접 URL 호출은 하지 않는다. 클릭 뒤
다운로드 event와 실제 파일 수신 검증은 별도다. timeout은 요청 여부를 모를 수 있으므로
같은 동작을 자동 반복하지 않는다. 정규식과 상한이 있는 DOM scan이며 새 wire/DB/queue는
없다. 앨범, 텍스트 전용 방의 identity, 잦은 UI가 현재 adapter의 범위 밖이고 실제 채팅방
UI에서 합성 동작과 자동 수집을 별도 검증하기 전 운영 연결하지 않는다.

### 고정 동작에서 실제 로컬 수신으로

상위 collector가 현재 page와 attempt workspace를 고른다. 이 adapter는 버튼을 누르기 전
그 page의 SDK request/download event를 한 번 구독하며, 하나의 동작에 전송 하나만 대응한다.
CSV는 해당 origin의 blob, 사진은 동일한 exact path의 실제 GET 또는 기존 SDK redirect
tracker가 검증한 출발 path여야 한다. 이름과 저장 위치는 정본 identity가 아니다. 같은
page 경로가 유지되고 검증된 SDK 임시 파일이 있어야 existing protected file copy로 hash와
bytes를 확보한다. 파일을 다시 모두 읽거나 원본 파일을 변경하지 않는다. 결과는 작은
내부 수신 값과 bounded DOM 관측이며 새 wire·registry·DB·NAS 쓰기는 없다.

SDK redirect가 없는 CDN 전송은 고정 AUTO 사진 클릭에만 다음 증거로 연결할 수 있다.
클릭과 같은 DOM 검사에서 선택한 단일 사진의 표시 링크/이미지 URL이 해당 대화방의
다른 사진에 나타나지 않는지 본다. 최종 요청은 같은 페이지의 직접 GET이어야 하고
다운로드 주소가 쿼리를 포함해 클릭 시점의 후보 중 정확히 하나와 일치해야 한다.
CDN 원본/경로/자격 정보는 저장하지 않으며 비교용 digest 최대 두 개는 메모리에서만
사용한다. 이벤트와 다운로드 완료·파일 보호 경계, 기존 말풍선→CSV 행 정합은 그대로다.
주소가 없거나 겹치거나 이전 요청이 모호하면 사진은 미확정이다. 새 요청·재클릭·공개
계약·권한·DB가 없고, 기존 bounded DOM/이벤트 범위에서 선형 순회한다. 수동 클릭의
사후 관측이나 단순 클릭 순서로 사진을 연결하는 대신 선택 시점에 정확한 근거를 고정한다.

한 번의 동작/수신 동안 O(1) 이벤트 상태와 기존 최대64개 request index를 사용하고, 파일
처리는 byte 수에 선형이다. 전송을 끝내지 못했거나 모호하면 원래 요청을 자동 반복하지
않는다. attempt local의 내용 없는 write-once 시작 표시를 fsync한 뒤 click하며 같은
위치의 중복/재시작은 표시가 남아 있으면 누르지 않는다. 확인한 파일도 source 수락/
role/시간대/전체 scope로 승격하지 않는다. SDK 임시
위치와 attempt 출력의 분리를 유지하고 기존 MANUAL receipt 형식/상한 역시 보존한다.
Click 반환값만 확인하거나 provider 파일명을 읽는 대안은 실제 전송 손실이나 사진 연결을
구분하지 못한다.

### 열린 한 방의 bounded 수집 순서

한 page·방 pin·로컬 attempt를 맡은 collector가 기존 bounded DOM을 한 번 읽고, 현재
로드된 단일 사진의 정해진 경로를 추린다. 방 식별자는 같은 channel route 및 모든 해당
photo endpoint로 확인하고 닉네임으로 대체하지 않는다. 동일 경로가 둘 이상이면 어느
말풍선인지 추측하지 않는다. 메뉴를 열면 사진이 가려질 수 있어 사진을 먼저 받고, 마지막에
메뉴 열기→CSV를 한 번만 시도한다. CSV 내보내기를 모호한 이전 메뉴 상태에서 이어가지 않는다.

파일은 기존 worker local output boundary에만 쓴다. attempt와 개별 전송의 write-once
시작 표시를 사용하며, 현재까지 받은 파일의 exact hash·관측/미확정만 반환한다.
같은 위치에서 다시 누르지 않는다. 한 번에 사진 최대6건·파일당32MiB이며, DOM과 현재
사진 링크 수의 선형 scan/set과 파일 바이트만 필요하다. 앨범·초과·미로드 사진은 미확정이고
범위 완전성은 이 함수가 주장하지 않는다. 권한·DB/NAS·C1 등록은 상위 owner가 담당한다.
오래된 수신물을 조합해 새 실행을 가장하거나 임의 href를 직접 호출하지 않는다.

## 실제 방 관측에서 확인한 수집 adapter 보완 — 2026-11-18

1. 책임은 기존 MANUAL download/읽기 전용 DOM adapter다. 새 수집 권한·클릭·로그인이나
   source 수락을 추가하지 않는다. 실제로 받은 CSV보다 화면의 loaded message 수가 작을 수
   있으므로 현재 DOM만으로 전체 이력을 수집했다고 선언하지 않는다.
2. 정본은 기존 원본 download/observation receipt다. 새 관측은 새 capture identity로 저장하고
   기존 UNAVAILABLE target이나 과거 source/질문/PDF는 재해석·수정하지 않는다.
3. 기존 observation1.0의 text는 관측한 text 조각이다. leaf element만 보던 구현을 direct text/
   BR node까지 읽도록 수정하되 기존 schema bytes·상한·편집/인증 subtree 제외를 유지한다.
4. 사진은 실제 같은 페이지의 GET→redirect→download event에서 확인한 최초 same-origin
   image endpoint path만 보완한다. 최종 signed CDN URL·query·header/cookie는 저장하지 않는다.
   URL만 있는 CDN download나 다른 페이지/만료/모호한 chain은 여전히 UNAVAILABLE다.
5. 주요 접근은 page/request identity lookup, redirect predecessor lookup와 최종 URL hash의
   일회성 correlation이다. SDK 이벤트의 실제 request 객체도 비교해 object-id 재사용을 막는다.
6. 기존 run-local owner 안에서 최대64건/60초의 OrderedDict와 URL-hash→request-key set을
   사용한다. source/profile/room registry나 persistent cache·queue는 만들지 않는다.
7. lookup은 평균 O(1), expiry/eviction은 amortized O(1), 모호한 match 정리는 O(k≤64)다.
   DOM direct-text 순회도 별도 전역8192 child-node 상한을 두고 큰 subtree를 반복 읽지 않는다.
8. 같은 asyncio event loop의 synchronous request/download callback에서 cache를 갱신·소비한다.
   DB transaction은 없고 worker는 기존 로컬 결과만 쓴다. close 후 새 요청은 저장하지 않는다.
9. collector SDK adapter→기존 pure contract 방향이다. 네트워크를 새로 호출하거나 공개 API가
   request path/authority를 주입하게 하지 않는다. 실제 원본 수락·현재 권한은 Catalog가 담당한다.
10. redirect method/origin/chain/page가 맞지 않거나 둘 이상이면 상관을 거부한다. metadata
    미확인을 사진 성공/원본 화질 증명으로 승격하지 않는다. 기존 download 실패/중복 event
    구분·원본 hash 검증과 16개 MANUAL 실행 상한은 유지한다.
11. filename·시간 근접성만으로 연결하는 대안은 다른 메시지 사진을 섞을 수 있다. raw signed
    URL 저장이나 외부 cookie 복사는 불필요하다. 이 보완 자체가 AUTO/전체 방 수집의 완료는 아니다.

## 기존 수락 owner의 운영 조립 — 2026-11-17

1. 책임은 Catalog composition에서 이미 구현한 collection attempt/source owner를 질문
   읽기·저장에 연결하는 것이다. 브라우저 시작·AUTO dispatch·공개 authority 입력은 추가하지 않는다.
2. 정본은 기존 accepted run/result/report/source Artifact와 현재 DB의 권한·실행 pin이다.
3. 기존 logical/revision/Artifact/hash 모델을 그대로 사용하며 새 wire·DB 변경은 없다.
4. 명시적인 `EOM_KAKAO_COLLECTION_ADAPTER_SHA256`와 기존 `EOM_KAKAO_PROFILE_ID`를
   검증한 경우에만 owner를 조립한다. browser driver hash를 adapter hash로 대신하지 않는다.
5. 주 접근은 설정 key lookup와 기존 attempt/source의 exact indexed lookup다.
6. 작은 environment mapping과 기존 owner/index를 재사용하며 새 cache·queue는 없다.
7. 설정 검사는 O(1), 실제 원본 검증 비용과 크기 상한은 기존 owner가 그대로 담당한다.
8. 구성 시 DB/파일/브라우저 변경은 없고 기존 publication·source CAS transaction을 유지한다.
9. runner→composition→application owner 방향이며 worker/OS 구현은 필요한 실행 경계에서만
   import한다. 질문·개념·편집은 같은 source/Artifact owner를 재사용한다.
10. 설정 key 미지정은 기존 admission-disabled 동작이다. 명시했지만 불완전/잘못된 pin이면
    구성 오류이며 조용히 다른 pin/권한으로 대체하지 않는다. 실제 accepted attempt·현재 권한은
    호출마다 검사하고 source order UNKNOWN은 여전히 질문 저장을 막는다.
11. 기존 무조건 거부 callback을 계속 쓰면 올바른 accepted result도 운영 질문 경로로
    연결할 수 없다. 허용 boolean이나 가짜 API session 대신 실제 owner를 명시적으로 주입한다.
    이 조립 자체는 AUTO·MANUAL source 수락이나 실제 카카오 검증의 완료 증거가 아니다.

## 호환 운영 릴리스 준비 — 2026-11-17

1. 책임은 기존 release operator의 exact migration callback·설치 검증이다. 수집/브라우저
   실행 권한이나 일반 shell 명령을 추가하지 않는다.
2. 정본은 검토한 source commit/tree/archive와 각 component wheel/RECORD, 실제 DB revision이다.
3. 기존 context/admission1.27 bytes는 보존하고0093용1.28 successor만 추가한다.
4. source/runtime fingerprint,4개 wheel의 identity/hash와 installed package parity를 재사용한다.
5. 주 접근은 고정 callback enum/map lookup와 정확한 predecessor/target revision 조회다.
6. 기존 immutable mapping과 배포 manifest를 사용하며 새 DB/queue/index는 없다.
7. metadata 조회는 O(1), package verification은 기존대로 전체 파일 byte 수에 선형이다.
8. 0087→0093만 명시적으로 허용하고 이미0093이면 no-op 재확인한다. 실제 설치 전 기존
   MANUAL/AUTO 실행·profile lock·변경 중 claim을 확인하고 기존 배포 절차의 정지/복구 경계를 따른다.
9. shell presentation → root-protected operator → 기존 migration/role bootstrap 순서를 유지한다.
10. 알 수 없는 DB revision·source/runtime 불일치는 중단한다. timeout이면 실제 revision과
    설치 상태부터 확인하며 무조건 재업그레이드/다운그레이드하지 않는다. 실패 이력은 보존한다.
11. 기존0087 context를 넓히는 대안은 과거 승인 의미를 바꾸므로 제외한다. 별도 배포 framework는
    필요 없다. 이 source 준비는 운영 migration/서비스 재시작이나 AUTO 활성화가 아니다.

## Studio 수신 자료 확인 — 2026-11-16

기존 owner의 `KakaoRoomIntakeService.confirm_room`을 공개 경계에 연결한다. GET은 현재
관리자의 선택 binding에 속한 최근8개 MANUAL lease의 로컬 receipt만 bounded하게 읽는다.
각 lease 최대1,000개 directory entry, 전체50개 항목 상한을 두고 잘린 목록은 명시한다.
이는 최근 수신물 선택 화면이지 전체 방 inventory·수집 완전성·본문 검증 증거가 아니다.
목록은 사진/CSV bytes를 읽지 않으며 각 항목에 원래 lease/capture ID와 시각·상태만 둔다.

외부 파일은 기존 Orchestrator 로컬 입력 adapter가 UID/GID/mode·종류/link·원래 fence/run
marker·receipt/관측 identity를 검사한다. 공개 응답에는 URL·provider key·인증정보·DOM
본문·파일 경로를 넣지 않는다. room path를 실제로 관측한 항목만 작은 preview hash를 준다.
확인 POST는 화면의 hash·binding version·사용자의 채널/방 확인을 받고 기존 private
confirmation을 서버에서 구성한다. hash는 권한 token이 아니며 실제 사용자 권한과 원래
lease를 다시 검사한다. 수락 시에만 실제 payload hash를 읽어 확인한다. 파일명이 room이나
메시지 identity가 되지 않는다. 실제 CSV/사진 source 수락·학생 연결·AUTO 활성화와 구분한다.

정본은 기존 room intake proof/observation Artifact와 admission receipt다. 새 DB/queue/cache는
추가하지 않으며 같은 key 완료 재조회는 canonical proof에서 원래 입력을 복원한다. local
workspace가 사라져도 완료 receipt를 새로 만들지 않는다. 미완료 확인은 현재 metadata를
다시 대조하며 준비 hash가 바뀌면 명시적으로 거부한다. 파일 I/O 동안 DB lock은 없다.

주요 접근은 기존 owner index로 범위를 제한한 binding의 recent lease 조회와 bounded
directory iteration, capture ID exact lookup다. 사용자 MANUAL 이력 M(일반적으로1,000 미만)의
top8 정렬은 O(M log8), lease8/capture50 metadata 읽기와 작은 O(n log n) 시각 정렬이다.
AUTO 주기 수집 이력 전체를 이 UI 조회로 스캔하지 않는다. 실측상 M이 커져 병목이면 현재
query plan을 보고 owner/binding/시각 composite index를 검토한다. payload 복사·원문 parse·
모델 실행은 없다. 기존 Catalog API-peer socket →
API → Studio BFF를 사용한다. worker가 DB/NAS를 쓰거나 공용 shell/browser 명령을 받지 않는다.
임의 경로/JSON 업로드로 기존 owner를 우회하는 더 단순한 대안은 권한·원래 수신 증거가 없다.

## 수집 attempt와 source 수락 연결 — 2026-11-16

기존 run/room task와 공유 browser epoch에 최초 attempt를 하나씩 예약한다. 별도 큐나
실행 framework는 만들지 않는다. command/attempt/snapshot/normalization identity를 DB의
작은 metadata에 먼저 예약하고, 기존 worker C1 command와 실제 inventory/capability의
정확한 Artifact를 확인한 뒤 command를 고정한다. 재조회는 원래 attempt를 돌려주며,
미확인 실행이나 FAILED를 새 identity/성공으로 바꾸지 않는다. successor retry는 별도 명시
절차이며 이 최초 연결에서 암묵적으로 실행하지 않는다.

정본은 기존 Artifact owner의 command/result/report 파일이다. owner는 파일 I/O를 lock
밖에서 수행하고 현재 계정·policy·adapter·profile fence를 다시 검사해 작은 pointer만
채택한다. worker JSON만으로 source 권한을 얻지 못하며, source admission callback은
실제로 채택된 attempt의 command/capability/result/report와 room/snapshot identity를 대조한다.
원본 CSV/사진의 byte·관측·attachment coverage 검증은 기존 source owner가 계속 담당한다.
결과 proof 수락과 원본 검증은 다르다. 기존 source owner의 실제 revision 수락 후에만
task를 LOCAL_ACCEPTED로 진행하며, 이것도 질문 저장이나 run 전체 완료는 아니다.
inventory는 command마다 JSON을 복사하지 않고 별도 canonical Artifact의 작은 pointer로
고정한다. worker의 local inventory member는 명시적 입력 materialization에서만 만든다.

접근은 task/attempt PK lookup와 task별 unique claim, run→browser exact FK다. attempt당
O(1) metadata, member 검증은 bounded O(n)이다. task row lock 후 원래 attempt를 재조회하고,
browser 관측은 이미 pin된 epoch와 실제 profile gate를 사용한다. command/result 파일이나
대화 원문·사진은 DB에 넣지 않는다. dependency는 Catalog application→contracts/Artifact
owner이고 browser·로컬 workspace 동작은 Orchestrator adapter에 남는다. 단순히 caller가
전달한 fence만 믿는 대안은 실제 접수된 작업·결과의 증거가 없어 source authority에 부족하다.
실제 AUTO 시작·selector·주기 실행을 이 저장 연결만으로 활성화하지 않는다.

## 책임과 정본

### 수락 원본의 질문 후보 자동 저장 — 2026-11-17

1. 기존 `KakaoQuestionService`가 수락 source의 결정론적 후보를 기존 최초 저장 use case로
   연결한다. 수집/모델/수동 편집/packet 생성은 이 입구의 책임이 아니다.
2. 정본은 exact source resolution·원문/정규화 Artifact와 기존 질문 revision이다.
   순서가 미확인인 source는 기존 오류를 유지하며 발신 방향·사진 관측을 승격하지 않는다.
3. 기존 question-create/1.0 JSON Schema와 command/origin unique를 재사용한다. 새 wire,
   DB migration, queue나 권한 token은 만들지 않는다. 반환값은 내부 작은 frozen 값이다.
4. API는 현재 로그인, background는 실제 accepted attempt의 현재 owner/ADMIN/READ/COLLECT에
   EDIT도 확인한다. 해당 binding/room/capture만 허용하며 다른 source나 수동 편집은 위임하지 않는다.
5. 주 접근은 source exact lookup, candidate 순서 순회, bounded origin membership와 key replay다.
6. source당 한 번 해석한 map과 기존 `(room_id, origin_occurrence_id)` unique/index를 사용한다.
   한 호출은 최대100개 후보이고 기존 origin은 한 번의 bounded IN 조회로 확인한다.
7. 한 호출은 source rows/bytes에 선형 해석 + 선택 후보 수의 indexed 저장이다. 각 저장의
   기존 pointer metadata 재검사 비용 O(P)는 유지하므로 전체 O(N + K·P)이며 K≤100이다.
   다음 호출은 cursor로 이어가지만 source context는 다시 검증한다. 큰 이력 cache나 payload
   복제는 없다. 원본 parse/hash를 후보마다 반복하지 않는다.
8. 기존 intent→binding/room 잠금·예약→lock 밖 Artifact 발행→현재 권한/source 재확인→CAS
   채택을 그대로 사용한다. source/candidate의 고정 key로 발행 직후 중단도 복구한다.
9. Catalog application→기존 authorization/source/question/Artifact owner 방향이다. worker는
   authority·학생 mapping·질문 ID를 정하거나 DB/NAS에 쓰지 않는다.
10. 기존 origin은 현재 질문을 덮지 않고 건너뛴다. 분할/병합으로 supersede된 원본과 제외도
    그대로 보존한다. 경합 중 최초 생성에 진 경우도 실제 origin을 재확인한 뒤에만 건너뛴다.
    mapping 변경/권한 철회/해시 불일치는 명시적 오류이며 실패를 성공으로 바꾸지 않는다.
    규칙이 해석하지 못한 row ordinal도 결과에 남겨 후보0개를 완전 수집으로 오인하지 않는다.
11. API actor를 꾸미거나 질문 row를 직접 생성하는 대안은 인증/기존 편집 규칙을 우회한다.
    기존 저장 owner의 API/accepted-source 권한 port만 재사용한다. 이 연결 자체는 실제
    카카오 관측·AUTO dispatcher·전체 방 주기 수집·운영 활성화 완료 증거가 아니다.

### C1 결과 파일의 발행과 원 attempt 수락 — 2026-11-17

1. 기존 attempt application이 COMMAND_READY의 실제 command/capability/현재 owner를 확인한
   뒤 Orchestrator의 고정 `outputs/result.json` reader를 호출한다. 브라우저 실행 권한은 없다.
2. 결과 JSON은 untrusted proposal이고, canonical command와 capability ceiling·fence·room/
   snapshot/normalization 및 report 해시·크기를 기존 C1 validator로 검증한 뒤에만 발행한다.
3. 기존 C1 schema·attempt/result pointer·Artifact 모델을 그대로 사용한다. 새 테이블/queue/
   RPC는 없고, 결과 제안과 정본 source 수락의 차이를 유지한다.
4. 결과32KiB/report4MiB 상한·canonical JSON·closed member·현재 pins를 I/O/발행 전후 확인한다.
   FAILED/PAUSED/CANCELLED도 원 결과 그대로 보관하고 사진/source 성공으로 승격하지 않는다.
5. 접근은 attempt PK와 공식 file-set publisher의 unique idempotency key lookup다.
6. 기존 `ControlFileSetPublisher`의 최초 관측 시각·exact completed lookup·publication lock을
   사용한다. 별도 Artifact 조회기·직접 Job 수정·새 결과 registry를 만들지 않는다.
7. metadata O(1), 결과/report의 parse·hash 비용은 bounded byte 수에 선형이다. CSV/사진을
   결과 Artifact에 복사하지 않으며, 그 원본은 다음 기존 source owner가 발행한다.
8. 파일/NAS I/O는 DB lock 밖이다. 결과 Artifact 발행 후 원 attempt 수락 전에 중단되면
   같은 publication key의 정본을 읽어 기존 `accept_result`만 재개한다. 새 worker 실행은 없다.
9. Catalog application→pure C1/Artifact owner와 Orchestrator OS adapter 방향을 유지한다.
   source commit은 설치한 controller의 실제 release 값이며 ambient Git을 읽지 않는다.
10. 이미 RESULT_ACCEPTED인 내부 metadata 재조회는 기존 get_attempt와 같고 source 권한을
    주지 않는다. 그 뒤 source 작업은 기존 accepted access의 현재 권한 검사로 진행한다.
    terminal/incomplete publication은 성공/없음으로 바꾸지 않으며 supported same-key 복구만 한다.
11. local result를 읽은 뒤 임의 caller가 Artifact를 먼저 만들어 주던 대안은 collector의
    정상 결과 경로와 중단 복구를 연결하지 못한다. 기존 publisher/application을 조합한다.

### 고정된 로컬 수집 출력에서 source 채택까지 — 2026-11-17

1. Orchestrator의 filesystem adapter는 configured root 아래 exact accepted attempt의
   `outputs/` member만 읽는다. Catalog composition은 이 reader와 기존 source application을
   연결한다. reader 자체는 수집·source 권한·Artifact 발행을 하지 않는다.
2. 정본은 기존 Catalog가 수락한 command/result/report와 그 안의 member SHA다. 로컬
   workspace는 untrusted materialization이다. 파일 경로나 파일명이 identity가 아니다.
3. 기존 attempt/run/source revision을 사용한다. root/UID/GID는 설치한 trusted composition
   설정이고 public API/worker가 선택하지 않는다. 새 wire/DB/queue/authority는 없다.
4. root는 core-owned2750, attempt와 하위 출력 directory는 worker-owned750, member는
   worker-owned640/control group이다. 기존 OS adapter로 symlink·다중 link·위험 권한·크기·
   읽는 동안의 변경을 거부하고, exact member 크기/SHA를 확인한다. 오류에는 경로를 넣지 않는다.
5. 접근은 validated attempt ID/direct member lookup다. directory 전체를 탐색하거나 복사하지 않는다.
6. 기존 `protected_directory`/`read_protected`와 typed `LocalMember`/`CsvMember`를 재사용한다.
   복사본 index/cache·새 generic filesystem framework는 만들지 않는다.
7. metadata는 경로 깊이에 선형, 실제 bytes 검증은 O(member bytes)다. 전체 입력 예산은
   기존 C1 report의256MiB, CSV32MiB 상한과 publisher의 closed member set이 계속 보호한다.
8. 파일 I/O 중 DB lock을 보관하지 않는다. application의 현재 owner/pin 재검사와 source
   CAS/멱등 발행·task 채택을 재사용한다. 같은 member의 모든 bytes는 단일 read에서 반환한다.
9. Catalog composition→기존 attempt/source use case 및 Orchestrator OS adapter 방향이다.
   worker는 staged local output만 제공하고 PostgreSQL/NAS·다른 worker를 호출하지 않는다.
10. adapter 생성은 lazy이며 completed source replay에 파일 존재를 요구하지 않는다.
    missing/변조/다른 attempt는 실패이지 재다운로드나 FAILED 성공 변경의 이유가 아니다.
11. 임의 `Path.read_bytes()` callback은 실제 file type/owner/link/범위 검사가 없어 부족하다.
    이 연결은 실제 browser/selector·원문 발신 방향/사진 occurrence 확인을 대체하지 않으며,
    설치하지 않은 root를 추측해 읽거나 AUTO를 활성화하지 않는다.

### 수락된 run의 background 원본 권한 — 2026-11-17

1. 수집 application이 이미 수락한 특정 RESULT_ACCEPTED attempt의 원본 발행/채택만
   계속한다. 공개 API의 로그인/다운로드·새 수집 요청 권한은 바꾸지 않는다.
2. 권한의 정본은 실제 run/attempt·현재 Identity·binding/room·고정 policy/capability와
   원 command/result/report Artifact다. 브라우저/worker가 선언한 owner는 쓰지 않는다.
3. 기존 run/task/attempt와 source revision 모델을 유지한다. 세션·토큰·새 authority row는 없다.
4. internal source authorization port는 API actor adapter와 accepted collection adapter 두
   실제 용도만 지원한다. background 객체는 worker JSON/HTTP DTO가 아니며 attempt 범위에
   고정된다. 현재 owner와 모든 pin은 각 I/O/commit 경계에서 다시 확인한다.
5. 접근은 attempt/run PK와 기존 unique source replay lookup이다. 순회/새 큐는 없다.
6. 같은 SourceService의 예약·원문 검증·발행·CAS를 재사용하고 API/배경 권한만 명시적으로
   분리한다. binding/room lifecycle·잠금 규칙은 기존 authorization owner에 한 번 둔다.
7. metadata는 indexed O(1), 실제 입력의 byte/row/pixel 선형 검증 비용은 기존과 같다.
8. 현재 binding→profile→run→browser→task 잠금 순서와 기존 source의 짧은 transaction을
   유지한다. background 객체를 만들 때 DB lock이나 mutable ORM session을 보관하지 않는다.
9. Catalog application/authorization adapter→기존 contracts/Identity repository 방향이다.
   worker는 DB/NAS/Identity·타 worker와 통신하지 않는다. 새 cross-service 메시지는 없다.
10. 정상 logout/HTTP 만료는 접수된 정확한 작업의 실행 권한을 없애지 않는다. 계정 중지·역할
    철회·원본/채널 폐기·잘못된 policy/adapter/fence·FAILED/미수락 결과는 거부한다. terminal
    run의 새 발행은 거부하고, 이미 수락된 source의 같은 요청 재조회/채택 복구만 허용한다.
    원래 실패·원문·Artifact·수동 질문 편집은 변경하지 않는다.
11. 기존 API 세션을 연장/가장하거나 system/ADMIN actor를 만드는 대안은 인증과 accepted
    intent를 혼동하므로 사용하지 않는다. 별도 source 저장소/우회 발행 framework도 만들지 않는다.

### 수락된 수집 결과에서 원본 자료 발행까지 — 2026-11-17

1. 책임은 기존 collection attempt application과 Catalog의 원본/사진 발행 adapter다.
   브라우저를 시작하거나 worker에게 DB/NAS 권한을 주지 않는다.
2. 정본은 실제 attempt가 채택한 command/capability/result/report Artifact와 그 report의
   exact 로컬 출력이다. caller가 전달한 worker identity를 새 권한으로 받지 않는다.
3. 원래 run/task/attempt/snapshot/normalization ID를 그대로 사용한다. 원본·사진 발행과
   source revision 채택은 기존 각 owner가 맡는다. 새 entity/table/queue는 없다.
4. 현재 actor·owner·run pins와 accepted result 포인터를 I/O 전후 확인한다. 로컬 reader는
   trusted Orchestrator 조립 지점이 제공하며 report member 밖의 path를 받지 않는다.
   bytes/hash/size/JSON·원문 재파싱과 media decode는 기존 발행/수락 owner가 재검증한다.
5. 주 접근은 attempt PK·unique(binding,capture_attempt)·source revision PK다.
6. 기존 unique index와 report member map/사진 hash map을 사용한다. DB에 원문을 복제하지 않는다.
7. 파일 검증/발행은 bounded O(bytes+rows+pixels), metadata lookup은 indexed O(1)이다.
   같은 이미지의 여러 occurrence는 따로 남기되 같은 bytes의 발행은 재사용한다.
8. 파일 I/O는 DB lock 밖에서 수행한다. source와 task 채택은 기존 짧은 두 transaction이며
   분산 atomic이라고 부르지 않는다. source head precondition은 명시적 입력으로 고정한다.
9. application→기존 Catalog Artifact/원본/사진 adapter와 contracts 방향이다. 새 cross-service
   wire family는 없고 기존 CaptureResult/SourceAdmission을 사용한다.
10. 같은 key·원래 source precondition의 완료 replay는 저장한 source admission을 재인가하고
    task 채택만 복구한다. 로컬 파일·parser·decoder를 다시 호출하지 않는다. 중간 발행 후
    중단은 같은 snapshot/normalization/media 발행 key를 재사용한다. 실패/취소 결과·다른
    owner/key/precondition·철회된 원본을 거부하고 역사적 실패를 성공으로 고치지 않는다.
11. 호출자가 직접 Artifact를 조립하는 대안은 authority 확인과 중단 복구가 분산되므로
    작은 한 use case로 연결한다. 이 연결만으로 실제 collector·selector·AUTO를 활성화하지 않는다.

### 최초 browser 관측과 최신 상태 확인 분리 — 2026-11-17

실제 수신물 진단에서 다운로드19:11 뒤 RENEW가 `browser_observed_at`을19:16으로 갱신해
기존 intake의 하한 검사가 정상 과거 수신물을 거부했다. 이 필드를 최초 시각으로 재해석하거나
latest 갱신을 멈춰 gateway 관측 시각을 거짓으로 만들지 않는다.

1. 기존 MANUAL session owner에 nullable `browser_first_observed_at` 한 열을 추가한다.
2. 정본은 실제 browser observer가 처음 확인해 `prepare_gateway`가 채택한 UTC 시각이다.
3. lease/run/fence/command identity는 그대로이며 새 entity/revision을 만들지 않는다.
4. 최초와 최신 시각·고정 invocation/start pin을 함께 검증한다. source/Artifact 검사는 유지한다.
5. access는 기존 session PK/owner index lookup이다. 별도 검색·스캔·cache/index는 없다.
6. 최초 값은 단일 nullable timestamp이고 최신 관측은 기존 필드다.
7. time/space 증가는 row당 O(1)이며 lease별 주기 관측 횟수에 무관하다.
8. 기존 첫 browser 채택 transaction에서 한 번 설정하며 DB trigger가 재기록/사후 추정을 막는다.
9. domain 계약과 worker 메시지는 바꾸지 않고 Catalog persistence/application owner만 확장한다.
10. 새 intake는 최초 값을 하한으로 쓴다. 역사적 NULL은 보존하고 기존 latest 관측의 보수적
    하한만 사용한다. 과거 row에 created_at/CSV/현시각을 추측 backfill하지 않는다. 만료·종료·
    잘못된 fence는 계속 거부하며 같은 요청 복구는 기존 source idempotency를 따른다.
11. 최초 값을 latest 필드에 고정하는 대안은 복합 runtime 관측의 시각 의미를 깨고, lease 생성
    시각으로 하한을 넓히는 대안은 실제 browser 관측 증거가 없어 사용하지 않는다.

additive0097 migration과 기존 보호 release context의 successor로 검증·배포한다. 새 최초
값이 있는 운영 이력은 downgrade로 버리지 않는다. 현재 로컬 preview 읽기는 이 migration의
운영 적용/과거 source 수락을 대신하지 않는다.

### 원본 수락 후 task 채택의 단일 application 입구 — 2026-11-17

`KakaoCollectionAttemptService.admit_capture_source`는 기존 source admission 계약과
`KakaoSourceService.admit_source`→`accept_source_revision`을 순서대로 호출한다. 별도 wire
schema/queue/table은 추가하지 않는다. 각 owner의 현재 권한·실제 accepted capture callback·
raw 재파싱/hash·immutable Artifact·head CAS가 정본이며 새 입구가 authority를 만들지 않는다.
logical source/immutable revision/Artifact/hash는 기존 계약대로 분리된다. 입력은 기존의
exact command/capability/result/report/source pointers와 원래 idempotency key다.

접근은 attempt/room/source PK·기존 unique replay key이며 추가 상태/캐시는 없다. metadata는
indexed O(1), 원본 검증은 기존 byte/row 수에 선형이다. 긴 file I/O는 source owner의 lock
밖이고 source 채택과 task 채택은 기존의 두 짧은 transaction이다. 이를 분산 atomic이라고
부르지 않는다. source commit 직후 task 채택 전에 중단돼도 같은 입력/key는 원 revision을
재조회한 뒤 원 task만 채택한다. 새 다운로드·snapshot·attempt나 FAILED 성공 변경은 없다.
현재 사용자 철회/다른 owner/다른 pointer는 기존 경계에서 거부한다. application→기존
application owner→계약/Artifact adapter 방향을 유지한다. caller마다 두 호출을 반복하는
대안은 중단 후 한쪽만 재개하기 쉬워 이 작은 use case로 묶는다. 실제 collector/selector나
운영 source admission 활성화는 별도이며 이 입구의 source 존재로 성공을 주장하지 않는다.

Catalog는 현재 사용자·binding 권한과 lifecycle, capability revision, 결과 발행의
소유자다. Orchestrator는 task/attempt/fence, 프로세스·profile 잠금과 local workspace를
관리한다. Collector는 승인된 화면을 관측해 local CSV/첨부/작은 결과 manifest만
제출한다. worker 간 통신, PostgreSQL·NAS 접근, 메시지 전송·차단·상태 변경은 없다.
브라우저 인증은 보호된 profile에 있고 command/result에 cookie·URL·비밀번호를 넣지 않는다.

정본은 발행된 raw CSV와 첨부 Artifact다. worker 결과와 정규화는 별도 파생물이다.
이 단계의 `CaptureCapability`는 owner가 검증한 관측과 release의 exact pin이며,
임의 worker/client가 제공한 JSON만으로 실행 권한·채널 검증을 얻을 수 없다.
새 capability를 발행하고 활성화하는 application은 별도 현재 권한 검사를 해야 한다.

## identity와 작은 계약

- binding/room/snapshot ID는 기존 Catalog 계약을 따른다.
- run/task/command/attempt ID와 증가하는 fence는 별개다.
- capability는 `kakaocapabilityrev_…`와 canonical SHA, adapter release SHA를 함께 pin한다.
- inventory는 `kakaoinventoryrev_…`; 수집 room은 해당 inventory의 확인된 내부 room이다.
- 출력은 ASCII relative path·size·SHA·detected media의 local member만 받는다.
  CSV는 32 MiB, 각 이미지 64 MiB, room 전체 256 MiB, CSV 100,000행,
  첨부 2,000건을 초기 상한으로 둔다. 이는 사용량 추정이 아니라 검증 예산이다.
- 원문 본문과 외부 서명 URL, 원본 파일명, DB/NAS 경로를 명령·결과에 넣지 않는다.
  CSV 원문은 raw member에, 방향/정합 관측은 별도 bounded JSON member에 둔다.

## 주요 접근과 구조

실행은 exact ID lookup, 정렬된 목록 순회, membership/중복 검사다. dict/set으로
scope/room/첨부 ID와 local member를 O(n)에 확인하고, 순서는 tuple로 유지한다.
같은 SHA의 반복 사진은 서로 다른 occurrence로 보존한다. 같은 path는 동일 bytes의
재사용일 때만 허용하며 서로 다른 hash/media를 가리킬 수 없다. unresolved 목록은
확인된 room/attachment 목록과 분리하되 coverage에서 사라지지 않는다.

작은 capability·command·result는 immutable value다. 긴 inventory/첨부 관측 JSON은
local member로 넘겨 owner materialization boundary에서 한 번 검증한다. 이 pure
module은 DB/파일 읽기/브라우저 실행을 하지 않으며 새 queue·scheduler를 만들지 않는다.

## 완전성·발신 방향

목록 complete는 확인된 전체 scope, filter 초기화 증거, 명시적 목록 끝,
loading 없음, 두 번째 pass의 신규 room 없음, unresolved 없음을 모두 요구한다.
종료를 못 증명한 반복 scroll은 complete가 아니다. inventory는 단일 시점의
원자적 snapshot이라고 주장하지 않고 시작/종료/reconciliation UTC를 남긴다.

CSV 순서·timezone·방향은 unknown을 허용한다. `USER` 이름으로 role을 추정하지 않는다.
정규화 parser는 별도 owner 경계에서 raw CSV를 재파싱한다. worker row count와 관측
JSON은 검증해야 할 주장이다. `사진` 행에 파일이 없다고 사진이 없었던 것으로 처리하지
않고 attachment inventory coverage와 unresolved 상태를 보존한다. 원본 확보와
PNG/JPEG/WebP 렌더 지원은 별개이며 지원하지 않는 파일은 unresolved로 남긴다.

## 상태·동시성·실패

도메인 run 상태와 허용 전이는 명시적 표로 둔다. 기존 global Job enum은 바꾸지 않는다.
활성 상태에서 중단/취소는 먼저 PAUSING이고, checkpoint+process/profile stop 관측 후
PAUSED/CANCELLED가 된다. lease 시간 만료 자체는 프로세스 종료 증거가 아니다.
DB의 atomic claim/최신 fence와 OS profile lock을 모두 owner가 확인해야 하며 이 pure
계약은 그 확인을 대신하지 않는다.

timeout이면 원래 command/attempt 조회가 먼저다. 유효 결과는 재발행이 아니라
같은 publication intent를 이어간다. 결과 처리가 불명확한 동안 새 attempt는 없다.
네트워크 오류의 재시도는 최대 3회, 이전 process/profile stop 확인 이후에만 허용한다.
AUTH_REQUIRED는 로그인 자동 반복 금지, UI_CHANGED/HASH_MISMATCH는 점검 대기,
ACCESS_DENIED는 권한 변화 전 반복 금지다. NAS 발행 실패는 local 결과를 보존하고
publication recovery를 사용하며 재수집하지 않는다. FAILED 기록은 변경하지 않는다.

## 수락과 단순 대안

command/result exact identity·capability hash·현재 fence → local 파일 type/link/크기/hash
→ core staging → 현재 ACL/lifecycle → 기존 Artifact commit → domain pointer 연결 순이다.
외부 다운로드 동안 DB transaction을 유지하지 않는다. NAS와 domain DB를 단일 atomic
transaction이라고 부르지 않으며 기존 publication idempotency로 중간 실패를 복구한다.

더 간단한 `성공 여부 + CSV 경로`만으로는 어느 채널/시점/attempt의 결과인지, 사진·목록이
누락됐는지, timeout 뒤 중복 실행인지 구분할 수 없다. 반대로 selector registry·새 workflow
framework는 현재 필요 없으므로 만들지 않는다. 실제 capability 실증 전 운영 자동 수집은
활성화하지 않는다.

## 다음 구현: 최소 영속 owner 경계

이 절은 2026-11-16 소스 재검토의 설계 제안이다. 아직 아래 DB·scheduler·collector가
구현되거나 설치됐다는 뜻이 아니다. 기존 binding은 DRAFT/RETIRED뿐이고 capability는
NOT_VERIFIED다. 다음 담당자는 실제 최신 migration head와 공유 diff를 먼저 확인한다.

### 이미 있는 것을 재사용할 위치

| 기존 코드 | 재사용하는 책임 | 재사용하지 않는 것 |
| --- | --- | --- |
| `kakao_archive_authorization.authorize_kakao_actor` | 실제 API actor/session·현재 permission·owner 확인 | worker가 전달한 operator나 role을 authority로 사용 |
| `kakao_archive_commands.lock_kakao_intent`, `kakao_command_sha256` | 짧은 owner/scope/key 잠금과 같은 요청 replay | 다운로드 동안 transaction 유지 |
| `kakao_student_models`, `kakao_student_service` | owner별 학생·불변 display revision·CAS 패턴 | 이름 중복 제거, 다른 owner 학생 연결 |
| `material_learning_store.claim_next_material_run`, `lock_material_run` | indexed `FOR UPDATE SKIP LOCKED`, lease 검증 **패턴** | 카카오를 material learning task로 등록하거나 그대로 재사용 |
| `material_learning_coordinator.authorize` | 저장된 run owner로 현재 권한을 다시 확인하는 **패턴** | 오래된 API session이 계속 유효하다고 간주 |
| `CatalogArtifactService.commit_file_set` | publication lock, exact idempotency, COMMITTING 복구 | collection run과 publication Job을 같은 ID로 간주 |
| `kakao_archive_intake.publish_kakao_capture` | raw hash·재파싱 일치 확인, raw/normalization 별도 발행 | arbitrary worker normalization만 믿고 정본 등록 |
| `kakao_pdf_execution.KakaoPdfExecutor` | core local staging, exact command/result, stopped-attempt recovery **패턴** | renderer 프로세스에 카카오 profile·network 권한 부여 |
| `capture`, `kakao_remote` pure 계약 | 상태 전이, exact capability, fence, stop receipt 검증 | bool receipt만으로 실제 종료·권한·채널 검증을 대체 |

`JobRecord`는 닫힌 실행 상태와 Artifact publication을 이미 소유한다. 신규 run의
AUTH_REQUIRED/PAUSING/PARTIAL을 여기에 추가하지 않는다. PDF/수집 실행은 새 source별
도메인 run/task의 pointer·상태로 관리하고, canonical 발행 Job ID는 별도 FK로 연결한다.
일반 Codex worker slot을 카카오 브라우저 슬롯인 것처럼 등록하지 않는다.

### 실제 수집을 시작하기 전에 필요한 authority

1. 현재 owner가 만든 binding과 보호된 profile의 연결은 owner runtime inventory다.
   public request·collector 결과의 profile 경로나 owner 주장은 받지 않는다.
2. 실제 원격 로그인 후 **예상 채널 ↔ 현재 열린 채널**을 비교할 관측 근거가 필요하다.
   사용자 확인과 adapter가 관측한 source identity/evidence를 작은 immutable verification
   receipt로 남긴다. 확인된 안정 ID가 없으면 수동 context 연결이며 이름 유사도로 대체하지
   않는다. 이 경우 자동 재접속에서 동일 채널을 재검증할 수 있는지 실증 전에는 보류한다.
3. 그 verification에 연결된 capability Artifact와 installed adapter release hash를
   Catalog가 확인한 뒤에만 binding ACTIVE 전이를 허용한다. `channel_verified=true`인
   임의 JSON 업로드나 worker self-report만으로 ACTIVE가 될 수 없다.
4. API command는 기존 실제 session 검증을 사용한다. 오래 걸리는 run과 schedule은
   **이미 저장된 owner의 실행 의도**를 현재 Identity ACTIVE/permission/binding grant에
   다시 대조한다. `authorize_kakao_actor`를 허위 actor/session으로 우회하지 않는다.
   별도 Catalog background authorizer는 run ID로 owner를 읽으며 operator ID를 worker에서
   받지 않는다. scope는 현재 ACTIVE binding과 해당 run의 exact capability/policy다.
5. Orchestrator의 실제 peer/launcher만 attempt admission을 요청한다. Catalog의 current
   lease/fence와 runtime owner의 process/profile-lock 관측이 함께 맞아야 한다. 현재
   `ProfileStopReceipt`는 값 모델이므로 receipt를 만들 수 있다는 것이 종료 증거는 아니다.

실제 채널·CSV 범위·사진 다운로드 실증 없이 2–3을 통과했다고 표시하지 않는다.
이 authority가 아직 없는 동안 학생·질문·packet 같은 독립 기능의 source/DB 검증은
합성 fixture로 진행할 수 있지만, 운영 방 수집·자동 스케줄은 비활성 상태다.

### 권장 최소 테이블과 조회 패턴

기존 binding/student 테이블은 유지한다. 다음 표는 한 번에 전부 추가하라는 지시가 아니라
후속 migration을 나눌 최소 aggregate 경계다. 본문·사진·전체 room 목록 JSON은 넣지 않는다.

| 작은 record | 핵심 필드·제약 | 주요 인덱스/용도 |
| --- | --- | --- |
| capability revision | binding, revision, adapter SHA, verification/manifest Artifact pointer, observed/accepted UTC, accepted owner | unique(binding,revision), exact Artifact composite FK; current pointer만 binding에 추가 |
| room | owner+binding, server-issued room ID, verified identity method/key, identity evidence pointer, current mapping rev nullable, resource_version, lifecycle, last_observed UTC | unique(binding,verified provider identity key) **verified일 때만**; (binding,last_observed,room) keyset |
| room-student mapping revision | binding/room, mapping rev, previous rev, student ID 또는 명시적 UNMAPPED, exact display rev, actor/time, reason, request hash/key, result version | unique(room,revision number), unique(owner,room,idempotency key); room/binding/owner, student/owner, student/display composite FK |
| collection run | run, owner, binding, policy/capability pins, state, current inventory pointer, active task, created/update UTC, next event sequence | owner+idempotency key/request hash; partial unique(binding) for nonterminal run; (state,created,run) |
| room task | task, run, room, operation, state, current attempt, ordinal, result pointer | unique(run,room,operation); (run,state,ordinal); inventory task는 room NULL인 별도 부분 unique |
| attempt | attempt, task, attempt number, command hash, profile/browser IDs, fence, lease owner/token/expiry, outcome/error, local-result receipt pointer, publication linkage | unique(task,attempt number), unique(command); (state,lease expiry,task); terminal history는 불변. profile/fence unique는 실제 browser epoch가 소유 |
| snapshot acceptance | snapshot/normalization revision, binding/room, accepted attempt, raw/normalization exact pointers, row count, observed time, source scope/timezone/order | unique(snapshot), unique(normalization), (room,observed,snapshot); publication Job FK 별도 |
| media blob | binding, SHA, size/MIME/dimensions, original exact pointer | unique(binding,SHA); 다른 binding 전역 dedup 없음 |

binding별 browser 모드·증가 fence는 실제 원격 lease persistence와 **한 owner record**에서
조정한다. collection 전용 profile gate를 하나 더 만들어 MANUAL과 AUTO가 서로 다른
배타성 테이블을 보게 하지 않는다. pending task를 모두 claim하는 별도 queue도 만들지
않고, run row를 claim한 owner가 현재 task 하나를 고른다. 초기 전체 동시 run 1 제한은
기존 owner tick의 고정 설정으로 충분하며 범용 capacity framework는 추가하지 않는다.

mapping revision 자체가 immutable 명령 결과를 담을 수 있으므로 이를 위해 별도 범용
command bus를 만들 필요는 없다. 다만 실제 public API의 create/read/rename/replay 모양에
맞추기 위해 기존 student command receipt 구조를 그대로 택하는 것도 가능하다. 둘을
동시에 도입하지 않는다. 이벤트가 필요하면 run의 monotonic sequence 아래 작은 ID·state·
error만 append하고 다른 도메인의 이벤트 테이블에 카카오 본문을 넣지 않는다.

### Worker room ID를 정본으로 바로 수락하지 않기

worker inventory의 room ID는 proposed reference다. 타 binding의 기존 ID를 제시했다고
그 방을 가져오거나 update하지 않는다. 수락 owner가 verified source identity를 binding
범위 안에서 lookup하고, 새 방이면 canonical room ID를 발급한다. 안정 ID를 확보하지 못한
항목은 unresolved로 보존하고 사람이 확인한 context mapping 없이는 기존 방과 합치지 않는다.
닉네임·정렬 순서·마지막 메시지·CSV hash는 영구 room identity가 아니다.

raw inventory와 **accepted inventory/identity mapping manifest**는 별도 revision이다.
후자는 raw exact pointer와 proposed observation→canonical room 대응을 pin하고, 이후
CaptureCommand가 사용하는 room ID와 inventory revision을 고정한다. worker의 기존 결과
파일을 제자리 수정하지 않는다. 현재 pure `CaptureInventory`는 관측 proposal 계약이며,
owner가 그 객체를 파싱했다는 사실만으로 source identity acceptance를 얻지 않는다.

### 가장 짧은 구현·transaction 순서

1. room+mapping 저장/조회부터 구현한다. owner 일치와 composite FK, same-key replay,
   두 동시 mapping CAS를 disposable DB에서 검사한다. 이 단계는 collector를 실행하지 않는다.
2. capability/verification 발행·수락을 연결한다. DRAFT에서 ACTIVE로 가는 guarded command와
   실제 current source authorizer가 있어야 다음 단계를 켠다. 단순 표시용 READY는 부족하다.
3. run intent를 실제 API actor로 접수한다. 짧은 key lock 안에서 owner/binding/policy와
   request hash를 확인하고 run/task identity를 고정한다. 같은 key는 같은 run을 돌려준다.
4. owner tick은 row lock으로 run/task를 claim하고 command/attempt/fence를 기록한 뒤
   transaction을 닫는다. 이전 process/profile 종료가 불명확하면 recovery로 보내고 launch하지
   않는다. 브라우저 실행 중 DB lock을 유지하지 않는다.
5. Orchestrator가 capability/input hash·실제 profile lock을 검증하고 local collector를 실행한다.
   result는 exact command/fence/capability와 파일 bytes 검사를 통과한 뒤 core staging에 둔다.
   unknown capability가 full/verified/original로 승격된 worker 결과는 거부한다.
6. Catalog는 현 권한·binding ACTIVE·pinned capability lifecycle을 재검사하고 기존 Artifact
   publication 경계로 raw inventory/CSV/사진을 발행한다. publication은 수집과 다른 Job이다.
7. 짧은 domain transaction에서 같은 current attempt/fence를 다시 확인하고 exact pointer,
   room mapping, snapshot acceptance, task state/checkpoint를 함께 연결한다. publication 후
   이 transaction이 실패하면 미채택 Artifact를 보존하고 **같은 attempt의 accept**만 재개한다.
8. normalize/candidate/question은 accepted pointer에서 만든다. owner-issued occurrence IDs와
   alignment receipt를 고정하고, 매번 이름/본문 hash로 새 identity를 추측하지 않는다.

### 필수 부정·복구 검사

- 다른 owner/binding/room/student/Artifact revision, retired source, expired public session 거부.
- 저장된 background intent가 있어도 owner 비활성/권한 철회 뒤 claim·accept·download 거부.
- 두 claim 경합, manual/auto 경합, lease 만료지만 process 생존, 늦은 이전 fence 결과 거부.
- worker가 타 room ID를 끼워 넣기, unknown source identity를 stable로 승격, 일부 scope를
  빠뜨리고 inventory complete 주장, unsupported 첨부를 누락시키는 결과 거부.
- publication 성공 후 domain commit 전 중단 → 원래 publication pointer 연결, 재수집 0회.
- 정규화 raw 재파싱 불일치, source hash 불일치, 동일 문구/동일 사진의 서로 다른 occurrence 보존.
- 원본 rows/Artifact/FAILED 기록 변경 없음; Item·Graph·임베딩 호출 0회.
- owner/room keyset page, bound 10,000-room inventory의 선형 검증; 불필요한 N+1·전체 history LCS 없음.

source 프로토콜 검사는 63개, 기존 remote 회귀와 합쳐 146개가 통과했다. 이는 위 신규 영속
owner·Kakao runtime·운영 배포를 검증한 수치가 아니다. 그 단계의 검사와 실증은 각각 별도다.

### 0082의 제한된 구현 범위

첫 영속 slice는 room, immutable mapping revision, internal admission receipt의 3개 테이블이다.
공개 room create나 channel activate API는 없다. Catalog 내부 admission은 현재 실제 actor와
필수 owner-authority callback, 발행된 room-observation Artifact의 exact schema/hash/상태를
모두 검사한다. callback은 이미 검증한 source bytes와 현재 runtime/source authority를
대조하며 transaction 안에서 긴 파일 I/O를 하지 않는다. DRAFT binding에 자료를 연결해도
채널이 ACTIVE가 된 것으로 표시하지 않는다. RETIRED binding은 새 admission/mapping을 거부한다.

처음 확인한 room identity/display/evidence는 보존하고, 같은 verified source identity의
재접수는 기존 room과 해당 시점 mapping을 반환한다. worker의 변경된 이름/ID로 기존 방을
덮지 않는다. 주기적 재관측 이력은 후속 snapshot owner가 관리한다. mapping 수정만 current
pointer/version을 CAS 갱신한다. immutable mapping revision이 명령 key/hash를 보유하므로
mapping 전용 command 테이블을 또 만들지 않는다. 최초 UNMAPPED revision은 public key가 없다.

admission과 mapping은 owner/scope/key 잠금 뒤 binding → room → student 순서로 짧게 잠근다.
같은 source identity 동시 admission은 binding 내 identity 잠금과 unique constraint가 막고,
두 mapping 수정은 room lock+expected revision/version으로 하나만 수락한다. 이름으로 identity를
추정하지 않으며 public mapping은 같은 owner의 현재 ACTIVE student/display revision만 받는다.
이전 mapping 조회와 same-key replay는 나중의 rename/unmap으로 내용이 바뀌지 않는다.

## 실제 내보내기 경험에 따른 실행 방식 결정 — 2026-11-16

실제 방에서 CSV와 사진2건의 download event·로컬 보존·hash를 확인했다. 이것은 전체 방
수집이나 사진 occurrence 정합의 완료 증거가 아니다. 사용자 승인 아래 화면을 읽고 누른
개발용 좌표를 운영 selector로 승격하지 않는다.

**반복 수집에는 결정론적 Playwright adapter를 사용하고 전용 Codex 슬롯은 배정하지 않는다.**
CSV 내보내기와 사진 내려받기는 관측 가능한 고정 업무이며 모델의 판단이 필요한 작업이 아니다.
AI가 임의 클릭을 계획하면 인접한 차단/신고/상담 완료 기능의 위험과 재현성 비용이 커진다.
Codex는 개발·장애 원인 분석에만 사용한다. 실제 UI에서 검증한 label/DOM·채널/방 identity를
고정된 동작으로 구현하고, 일치 개수·현재 방·다운로드 결과가 예상과 다르면 `UI_CHANGED` 등으로
멈춘다. 추측 클릭·일반적인 브라우저 명령 실행 도구·메시지 입력/전송 경로는 추가하지 않는다.
이는 기존 ‘운영 수집·질문 구성·PDF에 AI를 쓰지 않는다’는 결정을 유지한다.

### 코드 수집과 전용 Codex 슬롯의 비교·적용 범위

사용자는 사진 확보 성공 여부와 별개로 두 방식을 비교하고 EOM 원칙에 맞게 정리하도록
요청했다. 현재 판단은 **고정 코드 수집을 계속 구현하고, 운영 전용 Codex 슬롯/프롬프트를
추가하지 않는 것**이다. 이는 실제 전체 방 자동 수집이 검증됐다는 결론은 아니다.

| 판단 기준 | 기존 고정 코드 경로 | 전용 Codex 슬롯을 수집자로 쓰는 경로 |
| --- | --- | --- |
| 반복 업무 | 확인한 방 열기·내보내기·다운로드·순회에 한정 | 동일 동작에 모델 판단·결과 검증·사용량 관리가 추가됨 |
| 위험 동작 | 코드에 없는 클릭/키 입력 경로를 만들지 않음. 검증된 selector 불일치는 중단 | 전용 프롬프트만으로 오클릭·전송 금지를 강제할 수 없어 결국 같은 실행 guard가 필요함 |
| 재시도 | 원래 command/fence/수신 receipt와 publication을 재조회 | 모델의 새 판단이 원래 요청과 같은 실행인지 별도로 입증해야 함 |
| UI 변경 | `UI_CHANGED`와 확인된 관측을 남기고 점검 | 화면 해석이 가능하더라도 새 selector의 운영 검증을 대체하지 못함 |
| 책임·유지보수 | 기존 Catalog/Orchestrator/collector/Artifact/PDF owner를 사용 | 별도 슬롯·프롬프트·모델/추론 설정·출력/권한 검증을 추가 관리해야 함 |

전용 모델이 필요한 의미 판단 업무는 현재 요구에 없다. 질문 후보는 기존 결정론적 규칙으로
구성하고 애매한 분할·학생 연결·사진 누락은 명시적으로 검토 대상으로 남긴다. 이 기능을
GraphRAG/문항 출제 슬롯이나 외부 LLM에 연결하지 않는다. 개발 중 Codex가 실제 화면을
관찰한 사실도 무인 운영용 selector/권한 검증을 통과한 것으로 취급하지 않는다.

운영용 adapter의 동작 집합은 방 열기/닫기, 내보내기 메뉴, 파일 내려받기와 스크롤뿐이다.
실제 확인한 대상의 종류·일치 수·채널/방 context·다운로드 결과를 매 단계 검사해야 하며,
불명확한 경우 다른 위치를 추측해서 누르지 않는다. 메시지 편집/전송·차단/신고·상담 완료·
담당자/설정 변경은 집합에 넣지 않는다. 로그인/2단계 인증은 기존 사용자 원격 화면 경계에
남긴다. 현재 MANUAL driver의 download 관측은 입력/클릭 메서드를 노출하지 않으며,
실제 자동 selector·전체 방 목록·사진 occurrence 실증 전 AUTO는 계속 비활성이다.

확보하지 못한 사진이나 불명확한 메시지 연결은 incomplete로 보존하고, 텍스트와 사진을
억지로 짝짓거나 모델이 추측하게 하지 않는다. 코드만으로 필요한 UI identity를 관측할 수
없는 경우에는 그 제약을 보고하고 수동 확인 경로를 쓴다. 전용 AI 슬롯으로 조용히 우회하지 않는다.

### 로컬 수신물의 owner 입력 경계

1. 책임: 기존 Orchestrator OS adapter가 browser의 로컬 수신 파일을 읽고, 기존 Catalog
   source/media publisher에 넘길 검증된 입력을 만든다. 새 수집 서비스/큐/registry는 없다.
2. 정본: 로컬 수신물은 untrusted staging이다. canonical source는 별도 실제 권한·방/메시지
   정합 검증 후 기존 Artifact owner가 발행한 revision이다. 읽기 성공은 admission 권한이 아니다.
3. identity: 기존 `manual-download-v1`의 capture/profile/browser-run/fence/page-instance와
   payload SHA를 재사용한다. page instance나 filename을 provider room/message ID로 쓰지 않는다.
4. resolution: exact fence와 run marker, STARTED/terminal receipt의 identity, 고정 member,
   UID/GID/mode·종류·단일 link·symlink 없음·크기·SHA를 검사한다. 경로 입력은 서버 설정과
   검증된 ID로만 구성한다. payload나 receipt가 없거나 바뀌면 명시적으로 거부한다.
5. access/구조: capture ID의 직접 directory lookup과 bounded streaming/read다. O(file bytes),
   최대32MiB 입력을 owner materialization 경계에서 한 번 읽는다. 반복 목록 탐색이나 재다운로드는 없다.
6. persistence/concurrency: DB와 worker output은 변경하지 않는다. 읽기 FD 전후 metadata를
   대조하고, consumer는 반환된 고정 receipt/bytes를 사용한다. source 수락은 기존 짧은 CAS와
   publication 멱등 계약이 담당하며 이 reader가 claim·권한·성공 상태를 만들지 않는다.
7. dependency: pure 계약 → Orchestrator filesystem adapter → Catalog application 방향을 유지한다.
   Catalog가 collector private module을 import하거나 worker가 Catalog/NAS를 호출하지 않는다.
8. failure/retry: 미완료/FAILED·다른 run/fence·변조·위험한 파일은 읽기 오류다. 같은 검증된
   capture를 다시 읽을 수 있지만 재클릭/새 capture 생성/과거 FAILED 재해석은 하지 않는다.
9. 단순 대안: 임의 경로와 `read_bytes()`만 넘기면 잘못된 실행·완료 전 파일·위험 경로를
   구별하지 못한다. 기존 OS file 검증과 작은 수신 계약을 확장하며 범용 storage layer는 만들지 않는다.

MANUAL 세션이 종료되어도 이미 RECEIVED인 수신물은 검증할 수 있다. 이것은 세션 만료 뒤
자동 수집을 허용하거나 현재 owner/source 권한 확인을 생략하라는 뜻이 아니다. 실제 사진은
메시지별 관측과 연결하고, 남은 사진을 확보하지 못하면 incomplete로 보존한다.

### 다운로드 순간의 제한된 DOM 관측

실제 CSV는 blob 다운로드이고 사진은 방별 읽기 URL에서 CDN으로 redirect한다. 파일명과
page instance만으로 메시지 occurrence를 알 수 없으므로, 기존 MANUAL download receiver가
같은 download event의 page를 읽어 별도 `page-observation.json`을 남긴다. schema를 먼저
정의하며 이것은 untrusted local evidence다. 단순히 저장됐다고 provider identity나 source
권한이 확인된 것은 아니다. 이 관측은 새 명령 queue, 외부 디버그 포트나 범용 JS 실행 API가 아니다.

- exact capture/profile/run/fence/page instance를 기존 STARTED receipt와 연결한다. page URL은
  실제 관측된 `https://business.kakao.com` origin과 query/fragment를 뺀 path만 허용한다.
  download target은 같은 origin path 또는 blob 여부만 남긴다. CDN 서명 URL은 남기지 않는다.
- DOM은 고정된 read-only expression 하나로 한 번 읽는다. 값·cookie/storage·script·HTML·
  event handler·임의 attribute는 읽지 않는다. form/input/textarea/contenteditable/iframe
  subtree는 제외한다. tag/class/role/명시적 label, bounded leaf text, 소수 data identity,
  같은 origin의 link path와 image 존재 여부만 기록한다. image src·CDN URL은 저장하지 않으며
  이 관측은 사진 bytes의 대체물이 아니다.
- 시간은1.5초, 최대2,048개 element·65,536 text code point·최대1MiB JSON이다. 초과/clip은
  `truncated`로 표시하며 완전한 관측으로 사용하지 않는다. 페이지 종료·다른 origin·timeout은
  명시적인 UNAVAILABLE이다. DOM 관측 실패 자체로 정상 다운로드 bytes를 버리지 않는다.
  이 제한된 DOM text로 질문 본문을 만들지 않고, 원본 CSV 전체를 기존 parser로 읽는다.
  node index/parent index는 해당 snapshot의 임시 배치 값이며 메시지의 logical identity가 아니다.
- 실제 SDK page가 전달한 결과라도 schema/한계/identity를 확인한다. raw DOM 예외·URL·
  대화 원문은 log로 출력하지 않는다. 파일은 기존 수신 directory의 write-once0640이다.
  기존 file 수신 상태와 FAILED 기록은 바꾸지 않고, disk/receipt 쓰기 실패는 기존 수신 경계에서
  오류로 처리한다. worker는 NAS/DB에 쓰지 않는다.
- 주 access는 download event별 한 번의 bounded DOM 순회와 capture ID lookup이다.
  관측은 O(scanned DOM nodes + emitted text), 최대8,192 node를 검사한다. parent 관계는
  map으로 만들고 전체 DOM 복제·재파싱·주기적인 전체 화면 dump는 하지 않는다.
- 별도 control service나 전용 Codex 슬롯을 여는 대안은 과하다. 기존 receiver의 page callback과
  보호된 로컬 receipt helper를 재사용한다. 실제 DOM/selector 실증 전 자동 클릭·수집은 켜지 않는다.

#### 다운로드 이벤트와 DOM 관측 사이의 화면 이동

`receive`는 SDK download callback 안에서 query/fragment/credentials 없는 page path를
동기적으로 고정한다. 비동기 관측을 시작할 때의 page path, 관측된 document path와 관측 후
page path가 모두 같을 때만 DOM을 수신물에 붙인다. path가 바뀌었거나 일치하지 않으면 기존
`UNAVAILABLE/OBSERVATION_INVALID`로 남기며, 정상 수신 bytes와 원래 receipt는 보존한다.
다른 방 화면을 읽었을 때 재관측·추측 연결·재다운로드로 덮지 않는다.

이는 기존 collector의 관측 adapter가 소유하는 O(1) path 비교다. schema/DB/API·새 registry나
service를 추가하지 않는다. **같은 path 안에서 바뀌는 UI나 방/메시지 identity의 증명은 아니다.**
미래 source 수락은 여전히 실제 provider identity와 occurrence 관측을 별도로 확인해야 하며,
이 검사만으로 capability를 상향하거나 기존 실제 수신물에 DOM을 소급해서 붙이지 않는다.

## 관측한 MANUAL 방을 기존 방 디렉터리에 수락하기

첫 실제 방 등록은 `KakaoRoomService.admit_room`과 기존 admission receipt를 재사용한다.
새 수집 tracker/큐나 범용 승인 service는 만들지 않는다. 방 등록은 CSV/사진 source 수락,
학생 연결, capability 검증, AUTO 활성화와 서로 다른 단계다. DRAFT 연결을 fake ACTIVE로
바꾸지 않고, 사용자 확인이 필요한 작은 경로를 명시적으로 `MANUAL_CONFIRMED`로 기록한다.

1. 책임/정본: Catalog의 `KakaoRoomIntakeService`가 실제 현재 owner·COLLECT/ADMIN을 확인하고
   보호된 MANUAL 수신물을 읽어 기존 Artifact owner와 Room application을 연결한다. 원문 DOM/
   수신 receipt는 private Artifact에, canonical room/최초 mapping은 기존 room 테이블에 둔다.
2. 입력/identity: schema-first 명령은 binding/lease/capture ID, 사용자가 확인할 channel/room
   provider key, 표시 이름과 binding version만 받는다. 파일 path·권한·profile/fence·Artifact
   pointer를 클라이언트가 정하지 않는다. provider key는 canonical room ID가 아니며 기존
   room owner가 별도 ID를 발급한다. 이름으로 방/학생을 합치지 않는다.
3. 근거: actual SDK download target에서 관측된 `/api/profiles/<channel>/chats/<room>/…/image`
   구조와 document의 channel path가 맞아야 한다. query/서명 URL·filename은 join key가 아니다.
   현재 확실히 관측하지 않은 문서의 room URL suffix나 selector는 추측하지 않는다. 그 근거가
   없는 CSV/blob/text-only 방은 이 단계에서 IDENTITY_UNAVAILABLE이며 최종 제품의 남은 의존이다.
4. 수신 접근: 현재 operator의 새로운 유효 세션으로 자기 소유 과거 capture를 확인할 수 있다.
   이것은 원격 화면을 다시 여는 권한이 아니다. remote `_owned`/TTL/session 일치 규칙은 그대로다.
   원래 lease의 owner/binding/fence·실제 browser 관측 및 capture 시각을 확인하며 ENDED/실패
   이력은 수정하지 않는다. 과거 VNC의 30초 grant를 현재 원격 접근 권한으로 재사용하지 않는다.
5. materialization: 기존 Orchestrator reader로 원래 payload·receipt·DOM의 hash/종류/UID/GID/
   mode를 검사한다. room proof는 원래 receipt/관측 bytes를 pointer와 SHA로 연결한 작은 값이다.
   새 JPEG 복사·재다운로드·NAS writer는 없다. 질문 본문은 나중에 원본 CSV에서 만든다.
6. 저장/동시성: existing Artifact publication의 같은 owner/binding/key를 재사용하고, 마지막
   `admit_room` transaction에서 actual source callback과 현재 ACL/lifecycle을 재검사한다.
   canonical channel 고정에는 immutable `kakao_manual_channel_pins` 한 테이블만 추가한다.
   owner+binding unique/FK와 evidence Artifact FK로 첫 channel identity를 고정한다. 같은
   binding의 다른 channel은 명시적으로 거부하며 전환은 다른 binding의 별도 작업이다.
7. access/복잡도: owner/binding/lease/capture의 indexed lookup, 기존 admission key lookup과
   bounded 파일 읽기다. 첫 수락 O(bytes), 완료 재조회는 작은 canonical proof만 해석하고
   원본 payload를 다시 hash/read하지 않는다. node/대화 전체 검색이나 N+1은 없다.
8. transaction: 긴 file I/O·Artifact 발행 중 DB lock을 잡지 않는다. 방의 기존 intent/binding
   잠금 뒤 channel-pin intent를 직렬화하고 pin과 room/admission을 한 transaction에 채택한다.
   source 발행 후 중단은 같은 key/publication으로 이어가고 실패를 성공으로 바꾸지 않는다.
9. replay: 기존 room admission의 exact evidence를 찾아 실제 owner/원래 명령/hash·source 접근을
   다시 검증한다. 완료본은 worker staging이 정리된 뒤에도 canonical Artifact로 재조회한다.
   확인 전에 바뀐 binding version은 거부하되 이미 완료된 receipt는 이후 policy edit로 바꾸지 않는다.
10. 계층: HTTP/CLI가 invariant를 구현하지 않는다. Catalog application → 기존 room/manual
    metadata/read·Artifact/Orchestrator adapter → pure 계약 방향을 유지한다. worker는 이
    테이블·NAS·Identity에 접근하지 않고 이 기능에 Codex 슬롯/AI를 추가하지 않는다.
11. 단순 대안: boolean callback 허용이나 이름/filename 매칭은 근거가 없다. 별도 intake queue와
    다중 command 테이블은 기존 admission/publication receipt와 중복이다. 작은 channel pin만
    새로 두고 나머지는 현재 owner를 재사용한다. 이 절은 source 구현 설계이며 운영 승인 증거가 아니다.

## MANUAL 방 근거에서 수집 capability를 고정하는 최소 owner

1. 책임은 Catalog의 `KakaoCapabilityService`다. 이미 수락된 MANUAL room observation과
   그 source proof를 검증해 기존 worker `CaptureCapability`를 발행한다. 임의 capability JSON,
   worker bool, 사용자 path·adapter hash를 받지 않는다. 현재 actor/ADMIN/COLLECT 검사는 필수다.
2. 정본은 기존 Artifact의 방 관측·원래 수신 proof와 새 capability JSON/verification이다.
   DB에는 불변 수락 한 row만 두고 본문·사진·전체 관측 JSON은 넣지 않는다.
3. capability revision은 owner/binding/idempotency key에 대한 독립 UUID다. 파일 SHA와 다르며,
   Artifact/revision도 별개다. 동일 명령의 발행 중단을 이어가기 위해 UUID5로 예약 identity를
   결정하되 request hash 충돌은 기존 publication과 DB unique로 거부한다.
4. 원래 방 관측·proof의 schema/media/hash와 방·채널 pin·MANUAL lease/fence·시각·현재 권한을
   재검사한다. completed replay는 채택한 Artifact만 읽고 temporary download 파일을 요구하지 않는다.
   바뀐 정책/version은 새 수락 전에 확인하고 과거 완료 receipt를 최신 값으로 바꾸지 않는다.
5. access는 owner/binding/key와 exact capability revision의 indexed lookup, bounded JSON 읽기다.
   `kakao_capability_acceptances` 한 테이블만 추가한다. mutable current/activation head나 새 큐는
   아직 필요 없으며 이후 collection run이 사용할 exact revision을 명시적으로 pin한다.
6. 첫 관측의 검증 비용은 작은 JSON bytes에 선형, metadata lookup은 indexed O(log n)이다.
   동일 수신 JPEG를 다시 복사·decode·hash하지 않고 원래 proof pointer를 worker input 경계에서 해석한다.
   초기 수백 binding·수만 capability revision을 가정하며, 이는 설계 규모이고 현재 운영 수치가 아니다.
7. 파일 발행 동안 DB lock을 잡지 않는다. 현재 scope 확인 → 기존 idempotent publication →
   짧은 owner/key 잠금과 늦은 재인가 → 불변 수락 row 순이다. 같은 key의 동시 요청은 같은 revision이다.
8. worker에는 기존 `capability.json`과 `inputs/manual-room-proof.json` local member만 전달할 수
   있게 한다. 이 절의 owner는 아직 worker를 실행하거나 NAS 경로/권한을 worker에게 주지 않는다.
9. MANUAL proof가 확인하는 것은 채널과 그 방뿐이다. 내부 scope `MANUAL_SELECTED_ROOM`은
   사용자가 확인한 단일 방을 뜻하며 카카오 UI 필터명이나 전체 방 목록이 아니다. CSV 범위·순서·
   시간대·발신 방향·메시지 identity·album·원본 화질·읽음 여부는 UNKNOWN으로 고정한다.
   더 강한 관측은 실제 adapter 실증에 따른 successor이며 임의 request로 상향하지 않는다.
10. 실패/중단은 원래 Artifact와 기록을 보존한다. 첫 수락 중 binding version/권한 변경은
    채택하지 않으며 재발행/새 작업으로 우회하지 않는다. 조회는 실행·activation·로그인을 하지 않는다.
11. 수락된 capability는 **자동 수집 활성화가 아니다**. 기존 DRAFT/NOT_VERIFIED DTO를 고쳐
    ACTIVE로 위장하지 않는다. 완전한 collection owner/원격 실행/실제 UI capability 검증과 guarded
    activation이 남아 있다. 별도 registry framework나 boolean 승인 callback보다 이 작은 owner와
    기존 Artifact/Room/Identity 경계를 재사용하는 방식이 단순하다.

2026-11-16에 열람한 [카카오 공식 채팅 가이드](https://kakaobusiness.gitbook.io/main/channel/run/chat)의
목록 필터 설명은 기간 조건을 최근 대화 시점 기준으로 안내한다. 이를 질문 기간으로 그대로
적용하면 필요한 방을 누락할 수 있다는 것은 설계상 추론이다. 따라서 전체 방 수집과 질문 단위
구성 뒤의 출력 기간 선택을 분리한다. 열람한 가이드에서는 CSV `USER` 열의 발신 방향 의미나
실제 export 범위의 검증 근거를 확인하지 못했으므로, 문서만으로 capability를 상향하지 않는다.

## Collection intent와 공용 profile gate 연결

1. Catalog collection owner가 현재 실제 ADMIN/READ/COLLECT로 단일 방 수집 의도를 접수한다.
   첫 public command는 `KakaoRoomCollectionCreate`다. 이는 전체 방 수집의 대체물이 아니라
   실제 한 방 실증을 위한 첫 단계이며, 전체 목록 수집·주기 실행은 여전히 완료 조건이다.
2. 원본은 기존 Artifact이며 run/task/attempt/browser epoch에는 작은 ID·pin·state만 저장한다.
   새로운 범용 큐나 Job 상태 enum을 만들지 않는다. 처음 선택한 room/capability/policy는 불변이다.
3. 하나의 run이 순서 있는 task를 소유하고 한 번에 하나만 실행한다. browser epoch는 실제
   persistent context의 identity/lifecycle이다. 여러 방의 command가 같은 browser/fence를 사용할
   수 있으므로 `unique(profile,fence)`는 browser epoch에 두고 attempt에 두지 않는다.
4. profile은 기존 `kakao_profile_runtime` 한 gate를 재사용한다. AUTO current-browser pointer만
   추가하고 MANUAL lease와 동시에 소유할 수 없게 한다. DB 예약 뒤 실제 OS 시작/종료는 기존
   Orchestrator adapter가 관측한다. 시간 만료나 DB 예약 자체를 프로세스 실행·종료로 보지 않는다.
5. primary access는 owner/binding/key replay, active run lookup, run별 ordered task claim, exact
   epoch/attempt lookup이다. unique/partial B-tree와 FK를 사용한다. 초기 수천 방/run, 수만
   attempt 이력을 가정하며 본문 list scan이나 N+1은 없다. 상태 집계는 run별 bounded aggregate다.
6. source/파일 I/O 중 DB lock은 잡지 않는다. profile 예약 순서는 binding → 기존 installed-profile
   advisory gate → profile → run이다. 실제 runtime을 관측한 뒤 같은 epoch/pointer를 CAS로 수락한다.
   source 발행은 기존 publication intent를 재사용하며 worker 재실행과 구분한다.
7. background 권한은 원래 HTTP session의 만료와 분리한다. owner는 **저장된 run/task 참조**에서
   읽고 현재 Identity ACTIVE/ADMIN/READ/COLLECT·binding·capability·policy를 재검사한다. worker가
   owner/role/session을 주장하거나 새 OPERATOR ActorContext를 가장하지 않는다. 내부 참조는
   public RPC/worker 입력에서 생성할 수 없다. 공개 요청의 기존 session 검증은 그대로 유지한다.
8. 첫 actual binding/profile owner는 보존한다. 같은 Studio owner가 STOPPED profile로 다른
   자기 binding을 선택할 수 있도록 MANUAL history의 profile FK와 binding FK를 분리한다.
   과거 lease를 현재 binding에 종속시키지 않으며 다른 owner로 profile을 넘기지 않는다.
   actual channel identity는 기존 수락 proof와 매 실행 관측으로 검증하고 이름으로 선택하지 않는다.
9. unknown dispatch/살아 있는 worker는 같은 epoch를 조회한다. 새 browser/attempt를 자동
   생성하지 않는다. 명시적 중단·권한 상실은 profile을 붙잡은 채 종료 관측을 거치며 FAILED는
   보존한다. 이미 검증된 local output의 발행 복구와 실제 재수집 retry는 다른 경계다.
10. 계층은 기존 API → Catalog application/state → typed contract, Orchestrator OS adapter다.
    worker는 local command/result만 사용한다. 새 browser service나 Codex 슬롯을 추가하지 않는다.
11. 더 단순한 run row 하나에 모든 방/프로세스/attempt를 덮어쓰면 재개 위치와 실제 프로세스
    identity를 잃는다. 반대로 room마다 브라우저를 재시작하는 구조도 불필요하다. 작은 run/task/
    attempt/epoch 관계만 두고 실제 UI selector·source 수락·전체 방 실행은 각 단계에서 검증한다.

### 0091의 첫 구현 범위: 수집 의도와 방별 checkpoint

`collection-intent-v1` schema를 먼저 정의하고 `KakaoCollectionService`가 현재 실제 API
actor의 ADMIN/READ/COLLECT·binding/room 권한으로 한 방의 의도를 접수한다. 실제 수락된
capability owner의 canonical proof를 DB lock 밖에서 해석한 뒤, 같은 방·scope·설치 adapter를
확인한다. 짧은 owner/key → binding → room transaction에서 늦은 권한/version을 다시 확인하고
run과 첫 QUEUED task를 함께 저장한다. 첫 단계의 scope는 MANUAL_SELECTED_ROOM이며 전체
방 inventory의 대체물이 아니다. 실제 수집 활성화·브라우저 실행·정본 수락 권한을 만들지 않는다.

DB에는 `kakao_collection_runs`와 `kakao_collection_tasks` 두 작은 metadata 테이블만 추가한다.
run은 원래 request/version·policy hash·capability revision·adapter pin·owner를 보존하고
current state/version만 이후 갱신할 수 있다. task는 방/순서 identity를 보존한다. 기존 room/
capability/policy FK, same-key unique, nonterminal binding partial unique와 (run,state,ordinal)
인덱스를 사용한다. deferred 초기 task guard가 run만 저장되는 것을 막으며 terminal row·원래
pin·순서의 UPDATE/DELETE를 거부한다. 본문/사진/큰 JSON·NAS path·인증정보를 넣지 않는다.

접근 패턴은 indexed exact run/key lookup·방별 중복 차단과 정렬된 checkpoint다. 수락/재조회는
고정 개수의 indexed metadata 조회이며 첫 capability 해석만 bounded JSON bytes에 선형이다.
초기 scale은 연결당 수천 방·수만 attempt를 가정한다. 같은 요청 replay와 상태 GET은 이미
수락된 capability를 새 파일로 발행하거나 브라우저를 실행하지 않는다. 요청 body가 다르면
conflict이고 다른 key의 unfinished run은 명시적 pending 오류다. 더 단순한 process-local dict는
재시작/동시 접수에 부족하며, 별도 command table/queue는 원래 run receipt와 중복이라 만들지 않는다.

`read_background_intent`는 오직 trusted owner composition의 **준비용 metadata read**다.
owner는 저장된 run에서 읽고 Identity의 현재 ACTIVE/ADMIN/READ/COLLECT를 재확인한다.
원래 HTTP 세션의 만료를 무시한 새 ActorContext/session을 만들지 않으며, public 조회는 계속
유효한 현재 session을 요구한다. 계정/권한 철회·retired binding/room·정책 변경·adapter 불일치·
terminal run은 신규 준비를 거부한다. 과거 receipt는 최신 정책/adapter로 바꾸지 않는다.

이 metadata에는 actual attempt/profile fence·원본 source authority가 없다. 전체 capability
evidence closure의 byte materialization/재인가는 실제 실행·수락 직전에 기존 owner가 수행해야
한다. **이 read만으로 browser launch/source admission을 허용하면 안 된다.** 기존 공용 profile
gate의 AUTO 소유, 실제 epoch/attempt, guarded activation과 full inventory·주기 실행은 다음
구현이다. 이 첫 단계가 검증돼도 DRAFT/NOT_VERIFIED·AUTO 비활성은 그대로다.

### 다음 연결: 공용 프로필과 실제 collection browser epoch

- 기존 `kakao_profile_runtime`을 단일 gate로 유지한다. collection browser epoch 한 테이블과
  profile/run의 current pointer만 추가한다. worker task/attempt, source authority나 별도 queue를
  이 record로 대체하지 않는다. epoch는 process lifetime, task는 수집 작업 identity다.
- worker가 받는 고정 입력은 기존 `ProfileFence` schema를 재사용한다. owner 간 intent/
  running/closure 관측은 새 `collection-browser-v1`의 작은 typed metadata이며 public/worker가
  보낸 bool을 authority로 받지 않는다. 실제 OS 관측 callback은 필수이고 lock 밖에서 실행한다.
- same-owner의 다른 binding 전환을 위해 MANUAL history의 (owner,binding,profile) FK를
  (owner,profile)와 (owner,binding)로 분리한다. 과거 lease/수신물은 수정하지 않는다. 실제 정지·
  profile lock 해제 확인 전이나 다른 owner로는 바꾸지 않는다. 채널 identity는 별도 관측이다.
- binding → 기존 installed-profile advisory gate → profile → run → epoch 순서로 잠근다.
  시작 예약은 AUTO 소유와 증가 fence를 원자적으로 고정한다. 재조회는 같은 epoch를 반환하고
  불명확한 이전 dispatch/이미 CLOSED인 원래 run을 새 browser로 자동 재생성하지 않는다.
- (profile,fence), (run,epoch_number), non-CLOSED profile의 partial unique와 exact current
  FK를 사용한다. 접근은 indexed lookup이며 큰 payload·원문·사진·인증정보는 저장하지 않는다.
  수천 방을 같은 browser lifetime에서 순회할 수 있고 room마다 browser를 재시작하지 않는다.
- PREPARING/RUNNING/STOPPING/CLOSED와 version으로 관리한다. running 관측의 실제 boot/
  invocation/PID/monotonic start가 고정되고, stop timeout은 CLOSED가 아니다. 종료 callback의
  정확한 실행·gateway 정지·profile lock 해제·freshness를 확인해야만 profile을 반환한다.
- closure와 cleanup은 이미 접수된 epoch로 수행하므로 계정/정책 철회 뒤에도 실제 프로세스를
  정지할 수 있다. 새 실행 준비/수락은 현재 accepted run의 권한·policy/adapter pin을 재검사한다.
  HTTP session이나 worker actor를 가장하지 않는다. terminal epoch와 과거 실패는 보존한다.
- epoch 예약/시작만으로 상위 run이나 문항 수집이 완료되지 않는다. parent run의 수집 상태는
  실제 command/task owner가 관리한다. browser 종료는 current pointer만 반환하며 자동 retry·
  source 수락·guarded activation은 후속 경계다. DRAFT의 예약도 AUTO 실증/활성화가 아니다.
- 이 claim은 실제 방→CSV/사진→질문/PDF 경로를 위한 선행 저장 경계다. 현재 core/remote와
  같은 OS adapter를 재사용하고, 실제 selector나 원격 브라우저를 fixture 근거로 활성화하지 않는다.
- process-local bool lock이나 두 번째 AUTO 전용 mutex는 재시작/MANUAL 경합에 부족하다.
  반대로 browser record에 방별 result를 복제하거나 새 runtime service를 만드는 것도 불필요하다.

### 열린 방의 다운로드에서 기존 C1 제안으로

- Catalog의 C1 제안 작성자가 다운로드 증거를 정규화하되 수락 권한은 기존 attempt/source
  owner에 둔다. 원본은 작업공간의 정확한 CSV/이미지 member이며 정본은 수락된 Artifact다.
  방의 논리 ID와 snapshot/normalization revision은 기존 command에 pin한다.
- 내부 입력은 파일명·크기·SHA-256, scope가 검증된 provider 방 ID와 두 다운로드 시점의
  문서다. 같은 방의 양쪽 텍스트 앵커로 CSV 행이 유일할 때만 사진을 붙이고, 파일명·사진
  순번·후보 첫 행으로 매칭하지 않는다. 사진 member는 원본 바이트와 실제 형식을 검사한다.
- 등록은 중복 행을 제거하는 작업이 아니다. 행별 attachment identity와 revision은 pin된
  snapshot/row/bytes에서 안정적으로 도출하고, 원본 이미지 bytes의 중복 제거는 기존 owner에
  맡긴다. 증거 부족이나 같은 행을 경쟁하는 사진은 미연결로 기록한다.
- 주 접근은 CSV의 선형 순회와 최대 여섯 사진의 제한된 앵커 탐색이다. 유일한 행인지 확인하는
  데 Counter를 사용한다. O(rows + bounded photo bytes)이며 새 DB/index/복제본은 없다.
- 제안 작성은 저장하지 않는다. permission/fence/트랜잭션 및 idempotent replay는 기존 C1
  수락 경계를 그대로 거친다. hash/크기 불일치나 CSV 범위보다 많은 관측은 명시적으로 거부한다.
- 순서·시간대·발화자·전체 사진 범위는 확인 없이는 unknown/PARTIAL이다. 이 제안 작성자는
  공개 요청을 받지 않는다. 다운로드 증거를 곧바로 완전한 원본으로 받아들이는 방식은
  서로 다른 학생의 사진을 섞거나 중복을 숨길 수 있어 사용하지 않는다.

행에 대응하는 검증된 수신 파일이 지원하지 않는 이미지라면 기존 `failed` /
`UNSUPPORTED_MEDIA` attachment occurrence를 같은 행에 남긴다. 잘못된 파일을 이미지
Artifact로 만들지 않는다. 크기·SHA 불일치, 읽기 실패 및 decoder 미설치는 여전히 source
입력/운영 오류다. 다운로드와 정합의 identity, row/attachment 정렬과 C1 schema, 현재 owner
인가 및 source commit 위치는 바뀌지 않는다. 성공 경로는 decoder가 계산한 SHA를 재사용하고,
decoder가 지원 불가로 끝났을 때만 수신 바이트의 SHA를 별도로 확인한다.

`ONE_ROOM`의 봉인된 수신물에서 명령 identity, 읽기로 확인한 크기/SHA, 또는 strict CSV 형식이
확정적으로 틀리면 같은 닫힌 브라우저·run·task를 기존 `FAILED` 전이로 닫는다. Catalog의
attempt 입력 판정만 이 분류를 만들 수 있고, DB 소유자가 브라우저 `CLOSED`와 미채택
attempt를 다시 검사한다. 공개 상태·DB 스키마·인덱스는 그대로다. local 입력/증거를 삭제하거나
브라우저를 다시 열지 않는다. 불명의 I/O·decoder·권한·발행 오류나 이미 채택한 결과에는 이
전이를 적용하지 않으므로 동일 키의 정상 복구를 막지 않는다.

사진이 관측 시점의 대화 끝에 있으면 양쪽에 텍스트가 없어도 제한적으로 정합할 수 있다.
먼저 파일이 어느 말풍선에서 받았는지 기존 증거로 확인해야 한다. 그 다음 사진부터 화면
가장자리까지 빠짐없는 단일 사진열과 반대쪽의 서로 다른 완전한 두 텍스트를 요구한다.
CSV 다운로드 시점의 화면에도 같은 사진 식별자와 문장이 같은 끝 구간에 있어야 한다.
CSV와 양 방향으로 비교해 전체에서 유일하고 같은 가장자리에서 끝날 경우에만 행을 제안한다.
중간 누락·앨범·추가 CSV 행·반복 패턴은 미확정이다. 가장자리 대응은 선택한 수신물에서
검사하는 근거이지 방 전체·과거 기간이 수집됐다는 뜻이 아니다. 단순 사진 수나 최신 순서만으로
매칭하지 않고, 기존 선형 앵커 검색·고정된 원본 권한/불변 revision을 재사용한다.

실방에서 본문 `p.txt_chat`의 직접 텍스트가 비어 있고 바로 아래 단일 `span`에 전체
텍스트가 들어오는 형태를 확인했다. 이 형태만 기존 DOM v1의 완전한 본문 후보로 읽는다.
본문과 자식에 텍스트가 나뉘거나 자식이 여러 개이면 v1에서 원래 개행이나 조각 순서를
복원할 수 없으므로 미확정이다. 원문은 여전히 CSV이고 기존 exact 일치/유일성·방·사진
출처 조건을 그대로 적용한다.

### 수집 프로세스의 다운로드 증거 인계

수집기가 같은 attempt의 로컬 `outputs/open-room.json`을 한 번 발행한다. 수락된 C1 command의
SHA, 다운로드 시각 구간, raw 파일 pointer와 최대 6건 사진의 관측만 담는다. CSV/사진 bytes,
인증정보, public 권한, 중복 원본, browser 동작 지시는 담지 않는다. command SHA로 attempt,
fence, 대상 room/snapshot/revision을 함께 pin하고, 방의 provider scope는 owner가 별도로 준다.
새 schema는 기존 C1/문서 관측 shape를 참조하고 이전 schema를 변경하지 않는다.

Orchestrator는 정해진 attempt root에서 UID/GID/mode/크기와 기존 file guard를 재사용한다.
Catalog는 protected receipt를 매핑하고 기존 `publish_and_accept_result`/원본 수락의 exact 재조회,
권한과 concurrency를 사용한다. 완료 replay는 receipt나 브라우저를 다시 요구하지 않는다.
파일 수와 경로 조회는 고정 bound이며 수신 bytes/CSV 행 외에 새 DB나 query/index가 없다.
파일이나 command hash가 다르면 채택하지 않는다. CSV 실패나 실행 결과가 불확실한 다운로드는
receipt를 발행하지 않고 기존 시작 표시와 raw 파일을 보존한다. 프로세스 실행/만료는 기존
attempt에서 조율한다. 직접 넘기는 Python 객체는 OS process 경계를 넘지 못하고, 파일 전체를
다른 서비스에 복제하거나 새 queue를 만드는 방식도 필요하지 않다.

사진 동작의 고정 DOM 검사에서 **클릭 전 거부**가 명시되고, 동일 페이지에서 다운로드
이벤트가 없으면 선택된 그 사진만 미확정으로 남긴다. 가상 스크롤 등으로 사진이 사라져도
다른 사진과 CSV를 검증할 수 있다. 기다리는 도중 페이지가 바뀌거나 다운로드가 발생하거나
동작 응답이 불확실하면 이 예외를 적용하지 않는다. 각각의 다음 동작은 고정 방·화면·버튼을
독립 검사하며, 최초 시작 표식과 사진 번호도 유지한다. 원본·영수증 스키마와 채택 권한은
바뀌지 않는다.

단일 사진의 경우만 예외적으로, 고정 사진 읽기 동작에서 같은 방의 허용 CDN GET과 단일
다운로드 완료가 관측됐지만 원래 사진 요청과의 연결이 없는 경우를 구분한다. 해당 다운로드
bytes는 채택하지 않고, 이 사진부터 나머지 계획된 사진까지 미확정으로 센다. 추가 사진 버튼을
누르지 않고 정확한 방을 다시 검사하는 기존 CSV 내보내기를 한 번 수행할 수 있다. CSV를
검증한 경우에만 기존 receipt로 검증된 자료와 미확정 수를 인계하며, Catalog는 그대로
`PARTIAL`로 처리한다. URL·파일 순서로 occurrence를 추정하지 않는다. 중복 이벤트, 화면
이동, 다운로드 타임아웃/실패, 다른 파일 경로는 계속 전송 실패로 멈춘다. 대상을 초기에
정하는 기존 bounded list와 attempt/command의 불변 pin·고정 파일만 사용하므로 schema,
permission, 잠금, retry, 저장소나 복잡도는 바뀌지 않는다. 모든 실패에서 계속하거나
CSV를 확인하기 위해 사진 동작을 다시 실행하는 방법은 불확실한 동작을 반복하게 되므로
사용하지 않는다.

### 고정 AUTO browser의 단일 방 실행

브라우저 자식의 stdout/stderr는 계속 폐기한다. AUTO 종료 시 부모에게 알려줄 진단은
고정된 단계별 exit status로만 전달하고, supervisor가 같은 고정 목록의 코드만 journal에
기록한다. systemd에 반환하는 기존 실패 상태는 그대로라서 실패 실행이 재해석되거나
재시도되지 않는다. URL, 예외 메시지, 인증, 화면 내용은 전달하지 않는다. 모르는 오류는
일반적인 AUTO 오류로 남기고, MANUAL 종료 계약과 기존 workspace는 변경하지 않는다.

기존 systemd supervisor의 AUTO profile lock 아래에서만 headless Chromium을 실행한다.
Catalog owner가 현재 RUNNING epoch·받아들인 C1 command·등록된 provider room을 확인하고
정해진 browser-run member에 1건만 원자 발행한다. command의 hash, profile/run/attempt/fence와
room/snapshot은 기존 pin이고, 추가 입력은 URL이나 스크립트가 아닌 channel route의 검증된
세 키뿐이다. 설치 디렉터리/읽기 권한을 재사용하고 browser는 DB/NAS를 읽거나 쓰지 않는다.

정해진 채널 목록 경로와 유일한 안정 ID가 보일 때만 이미 승인된 방을 연다. 이름·좌표·본문·
아무 버튼으로 대체하지 않고, 열린 뒤에도 기존 방 검사를 거쳐 다운로드한다. 알려지지 않은
selector/읽음 효과를 운영 검증으로 간주하지 않는다. 로그인 redirect·scope/DOM 변경은
명시적으로 멈추며 자동 credential 입력은 없다. MANUAL/Xvnc 경로는 바꾸지 않는다.

실제 `CSV_POPUP` 방 근거가 고정한 경우에는 목록 버튼을 거치지 않는 AUTO 명령 v2를
사용할 수 있다. 정본은 기존 Catalog가 검증하는 exact CSV popup proof이며, 실행 입력은
기존 세 provider key와 frozen C1 command뿐이다. v2의 고정 목적지는 같은 origin의 기존
관측된 `/space/<space>/channel/<channel>/chats/<room>`이다. 사용자 URL·query·이름을 받지
않고, 해당 주소와 열린 방 DOM이 다시 일치해야만 기존 읽기 동작을 실행한다. 다른 주소로
이동하거나 확인에 실패하면 클릭/목록 fallback 없이 멈춘다. v1과 기존 성공/실패 기록은
그대로다. 기존 run/attempt/fence 및 등록 방의 identity/권한 검사를 재사용하므로 DB·index·
publication 경계 변경은 없다. lookup과 bounded DOM 검사 비용도 기존과 같다. 목록 버튼
조건을 완화하거나 확인되지 않은 방 주소를 조합하는 대안은 사용하지 않는다.

주소 확인 실패는 고정 유형으로만 나눈다. 직접 주소가 정확한 채널 목록으로 돌아오면
그 목록의 기존 `PROBE`만 최대 2초 수행해 등록 행/버튼 여부를 판정하고 항상 멈춘다.
계정 도메인, 그 외 경로, DOM 범위·크기·팝업 불일치도 정해진 종료 이유만 남긴다.
표시값·주소·본문·개수나 HTML을 전달하지 않으며 클릭 fallback, 새 영수증이나 스키마는 없다.
문서가 아직 준비되지 않았거나 주소가 브라우저의 관측과 DOM 검사 사이에 바뀌는 경우,
기존 시간 상한 내에서 읽기 전용 확인만 기다린다. 직접 주소가 뒤늦게 다른 화면으로
옮겨가도 즉시 이동과 같은 고정 판정으로 종료한다. 다운로드·클릭·재이동을 반복하지 않는다.
방 주소가 카카오 계정 화면으로 이동한 경우에만, 같은 브라우저에서 검증된 채널 목록 주소를
2초 안에 한 번 읽어 방 주소에서만 이동했는지 구분한다. 목록의 exact 방 관측이나 목록 역시
계정 화면으로 이동했다는 고정 진단만 남긴다. 어떤 판정에서도 방 열기·다운로드·로그인·재시도는 없다.

### 운영자가 지정한 열린 상담 목록의 한 단계 스크롤

- 이 경로는 보호된 MANUAL 목록 진단의 명시적 동작이다. 정본은 root 소유의
  일회용 arm과 기존 MANUAL 브라우저 fence다. 기존 읽기 arm(1.0)은 그대로 읽기만
  한다. 새 action은 프로필·실행 ID·fence epoch·정확한 채널·짧은 UTC 기한에 고정한다.
  공개 API/버튼은 추가하지 않으며 로그인·계정 전환·방 열기·클릭·키 입력·전송·파일
  수신·AUTO 목록 승인과 분리한다.
- 실제 관측한 `GRID → DIV[role=row] → LI` 반복 목록과 보이는 채팅 목록 제목을
  같은 화면에서 유일하게 확인한다. 좌표나 임의 selector, 방 이름·내용, 확인되지 않은 링크로
  대체하지 않는다. 브라우저에 목록 탭 한 개만 열려 있어야 한다. 다른 주소의 탭이나
  별도 창도 화면을 불명확하게 하므로 목록 주소 검사 전과 읽기 후의 탭 확인에서 거절하고,
  자동으로 탭을 닫지 않는다. 계정/다른 채널, 여러 후보, 화면 내 팝업, 로딩 중 또는 바뀐
  위치도 효과 전에 거절한다. 대상 owner는 정확한 목록 컨테이너만 화면 절반 이내로 직접 내린다.
  실제 전후 위치의 수치와 상태만 돌려주며 물리적인 바닥 또는 현재 행 수는 범위의 끝이 아니다.
- 단일 액션은 방 수집과 같은 MANUAL 브라우저 안에서 일시적으로 배타적으로 실행한다.
  이미 실행 중인 방 수집이나 잠긴 원격 입력은 바꾸지 않고 거절한다. 브라우저 run·현재
  arm·종료 신호를 다시 확인한다. worker에는 DB·다른 사용자의 화면 권한·뷰어 grant를
  주지 않는다. 이전 viewer가 구동한 창에 새 명령을 보낼 경우 공식 운영 경계에서 다시
  현재 사용 권한과 대상 실행을 대조한다.
- 명령 ID의 로컬 O_EXCL claim을 먼저 고정하고, 같은 ID의 결과를 별도 고정 파일로
  한 번만 기록한다. claim 이후 프로세스나 응답이 끊기면 그 효과는 미확정이다. 이전 요청을
  재실행하거나 파일을 덮어쓰기 위해 자동 재시작하지 않는다. 새 요청은 명시적인 운영
  동작이다. 조회는 정해진 경로의 소형 receipt만 읽으며 화면 내용/주소/방 key는 저장하지 않는다.
- 접근은 단일 명령·결과 key 조회와 제한된 DOM 순회(O(요소), 최대 8,192)이며 상태는
  명령마다 소형 파일 최대 2개다. 기존 브라우저 프로세스/경로를 재사용하고 DB·인덱스·큐·
  서비스·의존성을 추가하지 않는다. 물리 휠 좌표 재생이나 없는 방 ID를 추정하는 대안은
  정확한 대상·범위·동시성 검증을 보장하지 못한다. 설치·실제 화면 검증 전 자동 주기
  수집 모드 및 기존 한 방 처리에는 적용하지 않는다.

### 계정 화면 이동의 실패 결과 보존

방과 검증된 채널 목록이 모두 계정 origin으로 이동하면 실행기는 기존 C1 `FAILED / AUTH_REQUIRED`
결과를 고정된 로컬 `outputs/auth-refusal.json`에 한 번 기록한다. 같은 room·run·정확한 command digest와
attempt/fence/adapter/capability를 그대로 쓰고 report나 source member는 없다. 확인되지 않은
다른 이동과 실패는 기존 방 수신 처리로 남긴다. 브라우저는 로그인이나 다운로드를 하지 않는다.

Catalog 한 방 owner는 고정 workspace의 기존 제한 reader를 통해 이 결과를 읽고, 실제 동일
브라우저의 닫힘을 확인한 뒤 기존 C1 발행·인가·exact-key replay로 실패 근거를 채택한다.
결과 채택과 단일 방 run 종료 사이의 중단은 이미 채택한 정확한 결과로 복구한다. run과 task는
기존 `FAILED`로 종료해 자동 재시도나 새로운 상태/잠금 정책을 만들지 않는다. 성공/부분 수신은
기존 source 흐름이며 실패 결과와 수신 영수증의 충돌을 성공으로 처리하지 않는다.

정본은 기존 result Artifact와 Attempt pointer, 상태 트랜잭션은 기존 binding→profile→run→browser→task
잠금을 따른다. attempt당 고정 파일 한 개(32 KiB 상한), index lookup과 멱등 발행이며 새 저장
형식·index·migration·외부 동작은 없다. 저널 파싱이나 추측으로는 실패 결과를 채택하지 않는다.

### Studio의 로그인 필요 안내

조회에서만 명시적으로 요청할 수 있는 상태 설명 계약을 별도로 둔다. 기존 collection status,
POST와 GET 기본 응답은 그대로다. 새 조회는 이미 인가된 동일 방·run의 최초 task와 채택한
C1 실패 결과를 조회해 `FAILED/AUTH_REQUIRED`이면 `KAKAO_LOGIN_REQUIRED`만 반환한다.
채택한 근거가 없는 과거 실패를 추정하지 않는다. 권한, 상태, 브라우저 동작은 바뀌지 않는다.
접근은 기존 run/ordinal unique key와 attempt FK/unique key 조회이며 상수 크기 응답이다.
조회는 멱등이며 로그·화면·파일에 접근하지 않는다. v1에 새 필드를 넣거나 `FAILED`를 열린
`AUTH_REQUIRED` state로 바꾸면 구 설치와 작업 상태 의미가 어긋나므로 별도 읽기 projection을 쓴다.

epoch당 고정 입력/attempt 출력의 indexed path lookup, 제한된 DOM 탐색과 기존 원본 I/O만
수행한다. 프로세스가 끊길 때 시작 표시와 원본을 남기고 같은 command를 자동 재실행하지
않는다. 수락/재조회 권한·트랜잭션은 기존 Catalog owner에 남는다. 새 큐/DB/index/상시
서비스나 임의 브라우저 IPC 대신 기존 잠금·로컬 인계 경계를 유지한다. 이 한 방 명령은
전체 목록, 주기 실행, 사진 전체를 다뤘다는 의미가 아니다.

### 단일 방 브라우저 수명과 후속 원본 채택

기존 수집 owner가 만든 run/첫 task, 공유 profile과 browser epoch, exact C1 attempt를 그대로
연결한다. reserve는 현재 계정·권한·재인가된 pin과 OS fallback이 아닌 실제 idle proof에 근거한다.
이전 MANUAL/AUTO는 보호된 OS fence가 가리킨 exact DB 기록이 이미 닫혔고 OS invocation도
닫힌 경우만 선행 실행으로 쓴다. 최신 row 또는 화면 이름으로 대신하지 않는다. 새 run의
start 직전 기존 profile gate에서 버전·owner·phase를 재검사한다. staged epoch는 관측만
하며 불확실한 시작을 다시 호출하지 않는다.

정해진 local receipt가 나오기 전에는 실행 중/종료를 실제 OS에서 구분한다. receipt가 있으면
원래 프로세스의 종료를 확인하고 기존 source owner로 채택한다. 파일이 없으면 성공으로
처리하지 않으며 실패 산출물을 지우지 않는다. 원본 commit/재조회는 기존 멱등 키와 CAS를
재사용한다. 조회는 기존 정확한 PK/unique index이고 DB lock 안에서 systemd/NAS I/O를
하지 않는다. 새 queue/schema/cache는 필요 없으며 아직 전체 방 스케줄러나 첫 실제 공급자
검증을 의미하지 않는다.

### 등록된 한 방에서 C1 명령을 준비하는 경계

정본은 기존 accepted collection run/task와 capability verification Artifact, 그 manifest가 pin한
room observation·수동 방 proof·capability다. Catalog가 현재 계정/room/policy/runtime pin을
다시 확인한 뒤 exact member를 읽고 서로 다른 채널/방/adapter를 배제한다. 발행 직전과 pin할
때 재인가한다. 과거 proof를 재사용할 뿐 현재 채널/전체 방을 관측했다고 기록하지 않는다.

원래 attempt에 기존 C1 `command.json`/`inventory.json` 두 작은 문서를 한 번 발행한다.
inventory revision은 attempt에 고정되고 선택된 방만 담는다. proof와 capability 원본은
복제하지 않고 exact SHA/size 참조와 기존 immutable Artifact를 재사용한다. 우세한 접근은
attempt ID, 두 member,하나의 방 lookup이다. 추가 DB/index/queue가 필요 없고 시간/공간은
고정 상한의 증거 크기에 선형이다. `space_key`는 수동 proof가 SHA로 pin한 기존
`page-observation.json`의 카카오 경로에서만 가져온다. 채널·방은 같은 관측의 다운로드
대상과 대조한다. 설치자나 화면에서 raw URL을 받지 않는다.

발행 후 DB pin 직전 중단은 같은 command/identity의 기존 발행을 재사용한다. 서로 다른 명령이나
현재 권한이 바뀌면 기존 run을 새 방/새 profile로 재작성하지 않는다. 관리 UI에서 raw browser
URL/자격을 선택하거나 직접 DB 입력을 만들어 넣는 대안은 이 보호 경계를 우회한다.

### Studio 요청과 기존 Catalog 실행부 연결

- API의 현재 operator가 기존 수락 서비스에만 실행 의도를 저장한다. 요청 재전송은 같은
  run이며 상태 조회는 작업을 움직이지 않는다. 실행 권한은 worker나 공개 응답에 넣지 않는다.
- 설치 pin을 모두 명시한 `ONE_ROOM`에서만 기존 Catalog process가 durable pending run을
  순서대로 진전시킨다. MANUAL의 같은 profile은 그대로 공유한다. 이미 시작된 attempt는
  원래 ID, 명령과 browser fence를 재관측하고, 실제 OS 종료를 확인하기 전엔 실패/완료로
  만들지 않는다. in-process 한 ID는 반복 명령 읽기만 줄이는 힌트이며 authority가 아니다.
- 상태/claim/동시성은 existing run/attempt PK와 pending index, 원본 idempotency/CAS를 쓴다.
  원본 발행이 처음이면 그 시점의 head CAS, 이미 원본 명령이 있으면 처음의 predecessor와
  version만 쓴다. 원본 revision을 latest로 재해석하지 않는다. 새 프로세스·큐·DB는 없다.
- 보호 소켓은 closed schema를 사용하고 기존 API peer만 허용한다. 브라우저 위치·OS path·
  권한·인증·대화는 명령/상태 API에 없다. 기능이 비활성이면 작업을 접수하지 않는다.

Studio의 대화방 수집 패널은 기존 BFF admin session/CSRF 경계를 사용한다. 원래 상태 정본은
Catalog run이고 브라우저에는 같은 탭의 선택별 작은 POST 키/조건/조회 ID만 보관한다.
operator/binding/room 기준 키 lookup이며 DB/브라우저 권한이나 원문을 담지 않는다. 접수
응답이 없으면 POST를 자동 반복하지 않고 사용자 확인으로만 같은 조건을 재전송한다.
접수 후에는 GET만 한다. 변경된 방/계정의 늦은 응답은 그 화면에 섞지 않는다. 사용자
명시 버튼만 새 run을 요청하며 재시도·완료·권한 판정은 기존 owner가 유지한다.
