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
