# 등록 문항의 인쇄 배점 복원

복원 대상은 운영 점검에서 승인된 73개의 **현재 Item Revision 및 content SHA**다.
질문, 그림, 단원, 풀이, 정답, 사용 이력, 기존 승인·실패를 수정하지 않는다. 표기가
없는 문항이나 본문 표기와 복원 요청이 다른 문항은 거절한다. 이는 자료를 다시 학습하거나
모델에서 새 답을 받아 등록하는 기능이 아니다.

- Catalog의 기존 reviewed import/Registry가 동일 logical Item에 score-only successor를
  저장한다. DB 점수 행 직접 수정, Artifact 덮어쓰기, FLOAT 변환, 모델 재실행은 하지
  않는다. 정수는 기존 계약, 반점은 정확한 canonical block 1.1 계약으로 기록한다.
- score-only 증거는 새 component의 준비 당시 base revision/content SHA 및 old/new
  points다. 승인되는 body에서 실제 마지막 문단의 배점 표기를 읽고, 전체 다른 값이
  같은지 보장한다. 내용과 관계없는 preview용 메타데이터만 바꾸는 우회가 아니다.
- 기존 Graph·임베딩·풀이·기출 출처는 역사적 원본에 고정된다. 원판을 검증하는 담당
  resolver에서는 current를 임의로 대체하지 않는다. base revision이 바로 다음 승인
  score-only successor에 의해 superseded된 경우에만 같은 원판 증거를 계속 인정한다.
  기존 exact history 재조회, 출처 검사, 점수 외 변경과 임의 successor 거절은 유지한다.
- 기존 per-registration advisory lock, Registry base CAS, 동일 request key/replay를
  사용한다. 승인된 revision/file snapshot을 수정하지 않는다. 지배 접근은 base key
  조회·고정 회원 읽기와 O(본문) 투영이며, 배치 검증은 중복 없는 key 집합과 O(대상 수)
  순회로 구성한다. 새 실행 큐·테이블·이미지 복제·재임베딩은 필요 없다.
- 버전1.1·원본 인쇄 배점·승인 범위·과거 Graph 재조회·편집 가능한 합본을 같이 검증한
  후에 운영 등록할 수 있다. 확인되지 않은 권한이나 현재 revision으로 대체하지 않는다.

## 운영 조회와 새 편성

Graph에 붙은 이전 판은 분석·유사도 근거로 남기고, DB의 일반 조회는 검증된 현재
배점 복원판을 편집·미리보기·새 편성에 사용한다. 기출 DB 응답은 두 revision/hash를
구분한다. 정확한 revision/hash를 요청한 과거 조회, 기존 편성 및 기출 근거는 바꾸지
않는다. 외부 자료는 현재 승인판을 보여주되 Graph 편입 여부를 복원 전 근거로도 확인한다.

Catalog의 curated 편성 검증은 기존 Graph 회원 조건을 유지한다. 등록 증거의 키·양쪽
content hash·이전 manifest와 인접한 revision을 모두 확인한 배점 복원판만 이전 판의
Graph 근거를 사용할 수 있다. 사용자가 새로 선택한 문항은 그 exact 복원판으로
고정하고 기존 편성의 판을 추정하지 않는다. 이전 판의 적법한 후속 복원판이 더 이상
현재가 아니어도 이미 고정한 편성은 기존 재인가 정책을 따른다. 조회·검증은 indexed
snapshot/revision/slot keys와 작은 사전으로 일괄 실행하고, 별도 Graph 쓰기·캐시·
재임베딩·DB 변경은 하지 않는다.

## 편집 가능한 HWPX 제작 경계

반점이 있는 정식 block 1.1은 네이티브 occurrence renderer를 사용하는 합본 V2
(기본·qualified)에만 허용한다. Catalog 입력 확정과 Manager의 실행·재전송은 같은
typed Item 입력 계약을 쓴다. 기존 JSON Schema의 pointer 구조와 renderer 버전은 그대로다.
해당 문항은 원본과 표시 pointer가 동일해야 하며, 1.0용 그림 복원이나 editorial
Markdown으로 바꾸면 안 된다. V1 합본과 1.0 그림 복원 규칙은 그대로 둔다.

Manager는 기존 승인·manifest·schema·content hash 검사 후 인쇄된 반점 표기와 정확한
배점 값이 일치할 때만 native occurrence를 만든다. 이미 저장된 편성이나 이전 제작을
바꾸지 않고 동일한 indexed pointer와 queue를 이용한다. 합본 입력 버전·변환기 profile·
제작 결과 계약에 변경이 없으며, 반점을 반올림하거나 1.0으로 표시만 바꾸지 않는다.
