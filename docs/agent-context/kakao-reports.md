# KakaoTalk 학생별 보고서 초안

개발 탐색용이다. [설계](../architecture/KAKAO_STUDENT_ARCHIVE_REPORTS.md) 및
[운영 체크포인트](../operations/KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md)가 정본이다.
기존 카카오 조회·수집·정본 보관은 비AI다.

`kakao_report_sources.py`는 binding owner와 연결된 학생의 현재 방 매핑을 확인한다.
그 매핑으로 수락된 원본만 고르고, 원본 revision·학생 표시 revision을 고정한다.
조교 명부의 Q&A 역할은 원문이나 보고서 실행 권한이 아니다. NAS 열람 폴더는 입력이 아니다.

`kakao_report_evidence.py`는 학생 하나의 원본을 읽고 메시지 occurrence와 원래 첨부를
보존한다. 입력의 명시적 사진 위치는 후보가 바꾸지 못한다. 보호된 AUTO 수집의 미확정
사진은 별도 사진 키가 되며, 날짜·순서를 추정한 조건은 확인이 필요한 상태로 남긴다.
입력 및 키 제한을 넘으면 파일을 조용히 자르지 않는다.

`kakao_report_input_store.py`는 기존 file-set owner로 private index와 슬롯용 입력을
같은 revision에 저장한다. 같은 child를 다시 열 때는 원본 권한을 재검사하고, 이전 파일을
읽으며 입력을 다시 만들지 않는다. `report_coupling.py`는 모델의 유효 키·역할·사진 후보와
기간을 검사한다. 아직 실제 공유-slot 제출, 배치 순차 전이, 초안 채택, Studio 화면은 별도다.
