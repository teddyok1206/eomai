# 외부 AI 문항 입력

브라우저 폴더 해석은 `external-ai-archive.js`, 서버의 HWPX/엑셀 검사와 자료
학습 접수는 `external_ai_items.py` 및 해당 API adapter가 담당한다. 공식 단원 목록은
출제와 같은 editorial-outline을 읽는다. 새 문항 저장소나 worker protocol은 없다.

원본의 인쇄 번호와 Registry가 발급한 5자리 코드는 다르다. DB는 외부 AI를 별도
분류하지만 Graph는 공통 외부 자료 흐름을 그대로 사용한다.
[설계와 검증 경계](../architecture/EXTERNAL_AI_ITEM_INTAKE.md)를 먼저 확인한다.
