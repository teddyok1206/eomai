import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const staticRoot = new URL("../../apps/web_gui/eom_web_gui/static/", import.meta.url);
const names = ["index.html", "styles.css", "kakao-archive.css", "knowledge-map.css", "content-planning.css", "content-planning-draft.js", "item-db.js", "item-db-assembly.js", "item-db-draft.js", "item-db-delivery.js", "item-db-similarity.js", "item-db-similarity-list.js", "item-variation-lists.js", "authoring-form.js", "eom-mark.svg"];
const assets = new Map(await Promise.all(names.map(async name => [name, await readFile(new URL(name, staticRoot), "utf8")])));

// Exact repository HTML, CSS and controller; only the existing API and navigation
// adapters are fixtures. No production credentials, DB or model calls are used.
const fixtureApp = `
import {createItemDb} from './item-db.js';
import {createItemVariationLists} from './item-variation-lists.js';
const fixture = window.dbFixture = {calls: [], similarCalls: [], similarChecks: [], similarReads: [], records: [], opened: [], variations: [], allowSource: true, allowPlanning: true, planningCalls: 0, planningNavigations: 0, hold: null, release: null, releaseSimilar: {}};
const columns = Array.from({length: 26}, (_, index) => String.fromCharCode(65 + index)).concat(['AA','AB','AC','AD','AE','AF']);
function entry(number) {
  return {source_id: 'extitem_' + number.padStart(32, '0'), source_revision_id: 'extitemrev_' + number.padStart(32, '0'),
    external_number: number, observation_sha256: 'sha256:' + 'a'.repeat(64), major_unit: '변화와 다양성',
    minor_unit: number === '10310' ? '지질 시대의 환경과 생물' : '원소의 주기성', field_label: '통합과학',
    grade_label: '고1', author_label: '예시 출제자', match_status: 'MATCHED',
    selected_filename: number + '_최종본_3교.hwp', graph_state: 'NOT_PUBLISHED', similarity_state: 'NOT_INDEXED'};
}
function detail(number) {
  const value = entry(number);
  const text = {U: number, Q: value.major_unit, R: value.minor_unit, Z: value.field_label, Y: '기출변형',
    H: '3', J: '상', AD: value.author_label, AC: '2026-10-27', O: '고1', I: '자료 해석 능력 평가',
    AF: '<img src=x onerror=window.untrustedExecuted=true>', B: '4', N: value.selected_filename};
  return {entry: value, cells: columns.map(column => ({column, raw_text: text[column] || '', present: column in text})),
    editions: [1, 2, 3].map(edition => ({edition, available: true, match_status: 'MATCHED',
      filename: edition === 3 ? value.selected_filename : number + '_' + edition + '교.hwp', media_type: 'application/vnd.hancom.hwp'}))};
}
function nativeMetadata() {
  return {schema_version: 'material-imported-native-item-metadata/2.0', source_kind: 'EXTERNAL',
    title: '외부 한글 원문 문항', source_filename: '원본 시험지.hwp', printed_label: '12', item_number: 12,
    section_path: ['검토팀최종 목차'], physical_pages: [7, 8], external_number: null,
    original_unit: '화학 변화와 에너지', original_classification: '통합과학 - 창작',
    source_name: '<img src=x onerror=window.untrustedExecuted=true>'};
}
const graph = {source_class: 'PAST_EXAM', source_display_label: '합성 시험 17번',
  item_id: 'item_' + 'b'.repeat(32), item_revision_id: 'itemrev_' + 'c'.repeat(32),
  item_manifest_sha256: 'sha256:' + 'd'.repeat(64), graph_snapshot_revision_id: 'graphrev_' + 'e'.repeat(32),
  snapshot_sha256: 'sha256:' + 'f'.repeat(64), item_revision_state: 'APPROVED', hwpx_exam_eligible: false,
  past_exam_context: {occurrence_display_label: '합성 시험', administration_year: 2026,
    administration_month: 6, item_number: 17},
  curriculum_units: [{key:'unit-one', unit_code: '1-1', label:'물질의 규칙성'}]};
async function api(path, options = {}) {
  fixture.calls.push({path, ...structuredClone(options)});
  if (path === '/item-db/external-sources/filter-options') return {
    schema_version: 'external-item-db-filter-options/1.0',
    fields: ['Q','R','Z','Y','V','O','G','H','T','W','X','AB','AD','AE'].map(field => ({field,
      values: ({Q: ['변화와 다양성', '물질과 규칙성'], R: ['원소의 주기성', '지질 시대의 환경과 생물'],
        Z: ['물리', '화학'], Y: ['기출변형', '자유출제'], O: ['고1'], AD: ['예시 출제자']})[field] || [],
      truncated: false}))};
  if (fixture.hold && path === fixture.hold) {
    fixture.hold = null;
    await new Promise(resolve => {fixture.release = resolve;});
  }
  if (path.includes('/hwpx-builds/latest?')) return fixture.delivery?.assembly_id === path.split('/')[3] ? fixture.delivery : null;
  if (path.endsWith('/hwpx-builds') && options.method === 'POST') {
    if (fixture.failBuildOnce) {fixture.failBuildOnce = false; throw new Error('합성 제작 응답 시간 초과');}
    fixture.delivery = {assembly_id: path.split('/')[3], assembly_revision_id: options.body.assembly_revision_id,
      build_id: 'hwpxbuild_' + '4'.repeat(32), state: 'SUCCEEDED', download_available: true};
    if (fixture.loseCommittedBuildReply) {fixture.loseCommittedBuildReply = false; throw new Error('합성 완료 응답 유실');}
    return fixture.delivery;
  }
  if (path.includes('/hwpx-builds/hwpxbuild_')) return fixture.delivery;
  if (path === '/item-db/assemblies' && options.method === 'POST') {
    fixture.saved = options.body;
    const identity = options.headers['Idempotency-Key'];
    fixture.saveKeys ||= [];
    if (!fixture.saveKeys.includes(identity)) fixture.saveKeys.push(identity);
    const suffix = fixture.saveKeys.indexOf(identity).toString(16).padStart(32, '0');
    const receipt = {assembly_id: 'assembly_' + suffix, assembly_revision_id: 'assemblyrev_' + suffix,
      manifest_sha256: 'sha256:' + '3'.repeat(64), state: 'INPUT_PINNED', placement_count: options.body.placements.length};
    if (fixture.holdSave) {
      fixture.holdSave = false;
      await new Promise(resolve => {fixture.releaseSave = resolve;});
    }
    if (fixture.failSaveOnce) {fixture.failSaveOnce = false; throw new Error('합성 저장 응답 시간 초과');}
    return fixture.invalidReceipt ? {...receipt, manifest_sha256: 'invalid'} : receipt;
  }
  if (path.startsWith('/item-db/registered/search?')) {
    if (fixture.failNextSearch) {fixture.failNextSearch = false; throw new Error('합성 조회 실패');}
    const params = new URL('https://fixture' + path).searchParams;
    const registration = {item_id: 'item_' + '1'.repeat(32), item_revision_id: 'itemrev_' + '2'.repeat(32),
      item_manifest_sha256: 'sha256:' + '3'.repeat(64), approval_state: 'APPROVED',
      difficulty_band: '상', item_type_key: 'external-creative-multiple-choice'};
    if (params.get('kind') === 'AI') return {values: [{registration: {...registration, approval_state: 'IN_REVIEW'}, title: 'AI 생성 문항'}], has_more: false, next_cursor: null};
    if (params.get('kind') === 'EXTERNAL' && fixture.nativeMaterial) return {values: [{schema_version: 'material-item-db-entry/2.0', registration,
      material_title: '외부 한글 모의고사', metadata: nativeMetadata()}], has_more: false, next_cursor: null};
    if (params.get('kind') === 'EXTERNAL') return {values: [{schema_version: 'material-item-db-entry/1.0', registration,
      material_title: '외부 문제집', metadata: {source_kind: 'EXTERNAL', title: '외부 자료 문항',
        source_filename: '문제.hwpx', printed_label: '12', section_path: ['2장', '실전'], physical_pages: [7, 8]}}], has_more: false, next_cursor: null};
    if (params.get('approval_state') === 'APPROVED') return {values: [{source: entry('10310'), registration}], has_more: false, next_cursor: null};
    const number = options.body.conditions.find(value => value.field === 'U' && value.operator === 'EQ')?.value;
    if (options.body.limit === 1 && number) return {values: [{source: entry(number), registration: null}], has_more: false, next_cursor: null};
    if (options.body.cursor) return {values: [{source: entry('10319'), registration: null}], has_more: false, next_cursor: null};
    return {values: [entry('10310'), entry('10318')].map(source => ({source, registration: null})), has_more: true, next_cursor: 'next-page'};
  }
  if (path.startsWith('/item-db/registrations/') && path.includes('/source?')) {
    if (fixture.sourceReadFailed) throw new Error('합성 원본 조회 오류');
    if (fixture.nativeOriginalUnits) return nativeMetadata();
    return fixture.noOriginalUnits ? null : entry('10310');
  }
  if (path.startsWith('/item-db/registrations/')) return fixture.enableRegisteredGraph ? {
    ...graph, source_class: 'APPROVED_ITEM', past_exam_context: null,
    item_id: 'item_' + '1'.repeat(32), item_revision_id: 'itemrev_' + '2'.repeat(32),
    item_manifest_sha256: 'sha256:' + '3'.repeat(64),
  } : null;
  if (path.startsWith('/item-db/graph-items?')) {
    const params = new URL('https://fixture' + path).searchParams;
    if (params.has('item_number') && params.get('item_number') !== '17') return {values: [], has_more: false, next_cursor: null};
    const pastExam = params.get('source_class') === 'PAST_EXAM';
    return {values: [{...graph, source_class: params.get('source_class'),
      past_exam_context: pastExam ? graph.past_exam_context : null,
      ...(pastExam ? {past_exam_units: {original: fixture.noPastExamOriginalUnit ? null : {
        major_unit: '변화와 다양성', middle_unit: '지질 시대의 환경과 생물',
        reviewed: fixture.pastExamUnitReviewed === true,
      }}} : {}),
    }], has_more: false, next_cursor: null};
  }
  if (path.includes('/preview?')) return {sha256: 'sha256:' + 'a'.repeat(64)};
  if (path.startsWith('/item-db/external-sources/')) {
    const value = detail(path.split('/')[3].slice(-5));
    if (fixture.staleSource) value.entry.source_revision_id = 'extitemrev_' + 'f'.repeat(32);
    return value;
  }
  throw new Error('UNEXPECTED_FIXTURE_REQUEST ' + path);
}
async function searchSimilar(pointer, key, pinnedQuery) {
  const candidate = {...graph, source_display_label: '합성 시험 18번', item_id: 'item_' + '8'.repeat(32),
    item_revision_id: 'itemrev_' + '9'.repeat(32), past_exam_context: {...graph.past_exam_context, item_number: 18}};
  const other = entry(pointer.source_id?.endsWith('10318') ? '10310' : '10318');
  const queryPin = pinnedQuery || {schema_version: 'system-rag-reference-query-prepare-request/4.0', idempotency_key: key};
  const result = {status: 'READY', pinned_query: queryPin, candidates: [
    {kind: 'GRAPH_ITEM', entry: candidate, label: '합성 시험 18번', unit_label: '물질의 규칙성', cosine_millionths: 921234},
    {kind: 'EXTERNAL_SOURCE', entry: other, label: '고유번호 ' + other.external_number, unit_label: other.minor_unit, cosine_millionths: 870001}]};
  if (fixture.pendingSimilarity) {fixture.pendingSimilarity = false; return {status: 'PENDING', phase: 'COMPUTING', pinned_query: queryPin};}
  if (fixture.failSimilarity) {fixture.failSimilarity = false; throw new Error('합성 연결 시간 초과');}
  if (fixture.holdSimilarity) {
    const identity = pointer.source_id || pointer.item_revision_id;
    await new Promise(resolve => {fixture.releaseSimilar[identity] = resolve;});
  }
  return result;
}
const searches = {
  async submit(selections, top_k, key) {
    const record = {schema_version: 'item-db-similarity-search-view/1.0',
      search_id: 'dbsearch_' + String(fixture.records.length + 1).padStart(32, '0'),
      selections, top_k, created_at: new Date().toISOString(), status: 'PENDING', device: 'CUDA', children: [], error_code: null};
    fixture.records.unshift(record); fixture.similarCalls.push({selections, key}); return record;
  },
  async check(id) {
    fixture.similarChecks.push(id);
    const record = fixture.records.find(value => value.search_id === id);
    if (fixture.pendingSimilarity) {fixture.pendingSimilarity = false; return record;}
    record.status = 'READY';
    record.children = record.selections.map((pointer, ordinal) => ({ordinal,
      source_item_revision_id: pointer.item_revision_id || 'itemrev_' + pointer.source_id.slice(-32),
      state: 'COMPLETED', selection: {workflow_id: 'workflow_' + String(ordinal + 1).padStart(32, '0')}}));
    return structuredClone(record);
  },
  async read(id) {return structuredClone(fixture.records.find(value => value.search_id === id));},
  async recent() {return {values: structuredClone(fixture.records), next_cursor: null};},
  async result(id, ordinal) {
    fixture.similarReads.push({id, ordinal});
    const record = fixture.records.find(value => value.search_id === id);
    const value = await searchSimilar(record.selections[ordinal], 'existing-result-get-only', null);
    return {...value, search_id: id, ordinal, source_item_revision_id: record.children[ordinal].source_item_revision_id,
      candidates: value.candidates.slice(0, record.top_k)};
  },
};
function plan(entries, isCurrent) {
  fixture.planningCalls++; fixture.planningImports = structuredClone(entries);
  const finish = () => {
    if (fixture.rejectPlanning || !isCurrent()) return false;
    fixture.planningTarget = false; fixture.planningNavigations++; return true;
  };
  if (fixture.holdPlanning) return new Promise(resolve => {fixture.releasePlanning = () => resolve(finish());});
  return finish();
}
function show(view) {
  document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === view));
  if (view === 'multi-generate') variation.open();
  else variation.close();
}
fixture.openBatch = () => show('multi-generate');
const variation = createItemVariationLists({document, canUse: () => true, canStart: () => true, confirm: () => true,
  openDb: () => show('item-db'), openLegacy: value => fixture.variations.push(value),
  openResult: value => {fixture.variationResult = value;},
  api: async (path, options = {}) => {
    const listId = 'variationlist_' + 'a'.repeat(32);
    const listPath = '/item-variation-lists/' + listId;
    const runId = 'variationrun_' + 'e'.repeat(32);
    if (path === '/curriculum/editorial-outline') {
      return {units: [{key:'eom.is.large.1', level:'LARGE', code:'1', label:'통합과학 단원'},
        {key:'eom.is.large.2', level:'LARGE', code:'2', label:'물질의 규칙성'}]};
    }
    if (path === listPath + '/runs/latest' || path === '/item-variation-lists/runs/' + runId) {
      if (!fixture.variationRun) throw Object.assign(Error('없음'), {code:'ITEM_VARIATION_RUN_NOT_FOUND'});
      return structuredClone(fixture.variationRun);
    }
    if (path === listPath + '/preparation') {
      const current = fixture.variationSaved;
      if (options.method === 'POST') {
        assertFixture(options.mutation && options.headers['If-Match'] === '"v' + current.version + '"', 'prepare exact version');
        fixture.variationPreparedVersion = current.version;
      }
      const ready = fixture.variationPreparedVersion === current.version;
      return {list_id: listId, list_version: current.version, state: ready ? 'READY' : 'NOT_STARTED',
        settings: ready ? current.input.entries.map(() => ({curriculum_unit_key: 'eom.is.large.1',
          topic: '측정', task_type: 'conceptual', difficulty: 'medium', authoring_guidance: '서로 다른 상황에서 측정값을 비교합니다.',
          material_requirement: {schema_version: 'content-team-material-requirement/2.0',
            form: 'TEXT', panel_count: null, image_supporting_data: null}})) : []};
    }
    if (path === listPath + '/runs') {
      assertFixture(fixture.variationSaved.version === options.body.list_version, 'pinned list version');
      assertFixture(Boolean(options.headers['Idempotency-Key']), 'idempotent order');
      const current = fixture.variationSaved.input;
      if (options.body.schema_version === 'item-production-run-input/3.0') {
        assertFixture(current.mode === 'NEW' && current.entries.every(entry => !entry.source && entry.settings),
          'direct NEW uses only settings in the saved revision');
      } else {
        assertFixture(options.body.schema_version === 'item-production-run-input/2.0', 'configured production');
        assertFixture(fixture.variationPreparedVersion === options.body.list_version, 'prepared settings required');
      }
      (fixture.variationOrders ||= []).push(options.body);
      fixture.variationRun = {run_id: runId, list_id: listId, variation_level: current.mode,
        merged_hwpx_state: 'SUCCEEDED',
        children: current.entries.map(({source, settings}, index) => ({ordinal: index+1, source_label: source?.label || settings?.topic,
          hwpx_build_id: 'hwpxbuild_' + String(index+1).repeat(32), hwpx_state: 'SUCCEEDED',
          state: 'REGISTERED', registration: {item_id: 'item_' + 'e'.repeat(32),
            item_revision_id: 'itemrev_' + 'f'.repeat(32)}}))};
      return structuredClone(fixture.variationRun);
    }
    if (path !== '/item-variation-lists' && path !== listPath) throw Error(path);
    const previous = fixture.variationSaved;
    if (!options.method) {
      if (path.endsWith(listId)) return structuredClone(previous);
      return {values: previous ? [{list_id: listId, title: previous.input.title, variation_level: previous.input.mode,
        target_count: previous.input.entries.length}] : [], next_cursor: null};
    }
    const key = options.headers['Idempotency-Key'];
    (fixture.variationKeys ||= []).push(key);
    assertFixture(options.mutation && Boolean(key), 'list saves must include the mutation key');
    if (options.method === 'PUT') assertFixture(options.headers['If-Match'] === '"v' + previous.version + '"', 'version header');
    if (!previous || fixture.savedKey !== key) {
      fixture.variationSaved = {list_id: listId, version: (previous?.version || 0) + 1, input: options.body};
      fixture.savedKey = key;
    }
    if (fixture.variationLoseResponse) {fixture.variationLoseResponse = false; throw Error('합성 응답 유실');}
    return structuredClone(fixture.variationSaved);
  }});
function assertFixture(condition, message) { if (!condition) throw Error(message); }
const controller = createItemDb({document, api, openRegisteredItem: entry => fixture.opened.push(entry),
  canPlan: () => fixture.allowPlanning,
  canPrint: () => fixture.allowPrint !== false,
  planningSelectionHint: () => fixture.planningTarget ? '합성 교재 · 1회차' : null,
  onPlanningSelection: (pointer, label, isCurrent) => plan([{pointer, label}], isCurrent),
  onPlanningSelections: plan,
  canVary: () => true,
  addVariationSelection: (value, label) => { if (variation.select(value, label)) show('multi-generate'); },
  canReadSource: () => fixture.allowSource, similaritySearches: searches,
  previewRegisteredItem: async (_pointer, root) => {root.textContent = '합성 기준 문항 미리보기';}});
controller.install(); controller.setOwner('operator_' + '1'.repeat(32)); controller.open();
document.querySelectorAll('.view').forEach(view => view.classList.toggle('active', view.dataset.view === 'item-db'));
fixture.controller = controller;
fixture.graph = graph;
fixture.ready = true;
`;

const browser = await chromium.launch({headless: true, args: ["--no-sandbox"],
  executablePath: process.env.EOM_WEB_CHROMIUM_EXECUTABLE});
try {
  const page = await browser.newPage({viewport: {width: 1600, height: 1000}});
  const errors = [];
  const unexpected = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/preview.pdf')) return route.fulfill({contentType: 'text/html', body: '<p>합성 PDF 미리보기</p>'});
    if (url.pathname === "/studio") return route.fulfill({contentType: "text/html", body: assets.get("index.html")});
    const name = url.pathname.split("/").at(-1);
    if (name === "app.js") return route.fulfill({contentType: "text/javascript", body: fixtureApp});
    const body = assets.get(name);
    if (body === undefined) {unexpected.push(url.pathname); return route.abort();}
    return route.fulfill({body, contentType: name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : "image/svg+xml"});
  });
  await page.goto("https://item-db.invalid/studio");
  page.setDefaultTimeout(5000);
  await page.waitForFunction(() => window.dbFixture?.ready && document.querySelectorAll('#item-db-results [data-selection-key]').length === 2);
  const rows = page.locator("#item-db-results tr[data-selection-key]");
  assert.equal(await page.locator("#item-db-results article").count(), 0);
  assert.equal(await rows.count(), 2);
  assert.match(await page.locator("#item-db-table-heading").innerText(), /고유번호[\s\S]*분야[\s\S]*대단원/u);
  const left = await page.locator(".item-db-panel").boundingBox();
  const right = await page.locator("#item-db-detail-panel").boundingBox();
  assert.ok(right.x >= left.x + left.width, "desktop detail must be to the right of the metadata table");
  assert.equal(await page.evaluate(() => window.dbFixture.calls.filter(call => /^\/item-db\/external-sources\/extitem_/.test(call.path)).length), 0, "listing must not add N+1 detail calls");
  await page.evaluate(() => {window.dbFixture.hold = '/item-db/registered/search?kind=CREATIVE';});
  await page.locator("#item-db-more").click();
  await page.waitForFunction(() => typeof window.dbFixture.release === 'function');
  await rows.first().getByRole("button").click();
  await page.evaluate(() => window.dbFixture.release());
  await page.waitForFunction(() => document.querySelector('#item-db-result-count').textContent === '3개 표시');

  await rows.first().getByRole("button").click();
  await page.locator(".item-db-detail-heading h3").waitFor();
  assert.match(await page.locator("#item-db-detail").innerText(), /고유번호 10310/);
  assert.match(await page.locator('.item-db-original-unit').innerText(), /소속 단원[\s\S]*변화와 다양성 → 지질 시대의 환경과 생물/u);
  assert.equal(await rows.first().getByRole("button").getAttribute("aria-pressed"), "true");
  assert.equal(await page.locator(".item-db-edition.is-final").count(), 1);
  assert.match(await page.locator(".item-db-edition.is-final").innerText(), /3교[\s\S]*최종본/);
  assert.match(await page.locator(".item-db-detail-summary").innerText(), /문항 분류[\s\S]*기출변형/);
  assert.equal(await page.locator("#item-db-detail img").count(), 0, "untrusted metadata must remain text");
  assert.equal(await page.evaluate(() => window.untrustedExecuted), undefined);
  await page.locator(".item-db-edition.is-final").getByRole("button", {name: "PDF 미리보기 준비"}).click();
  const preview = page.locator(".item-db-edition.is-final").getByRole("link", {name: "PDF 열기"});
  await preview.waitFor();
  assert.match(await preview.getAttribute("href"), /editions\/3\/preview\.pdf\?source_revision_id=extitemrev_0+10310$/);
  await page.getByRole("button", {name: "목록에 담기", exact: true}).click();
  assert.equal(await page.locator("#item-db-draft-count").innerText(), "1개");
  assert.equal(await page.locator("#item-db-tab-count").innerText(), "1");

  // DB-first placement is available without a prior Excel destination; cancellation
  // leaves this detail intact, and a late chooser cannot navigate a different detail.
  const planOne = page.locator('#item-db-detail [data-excel-selection]').last();
  assert.equal(await planOne.isVisible(), true);
  await page.evaluate(() => {dbFixture.rejectPlanning = true;});
  await planOne.click();
  assert.equal(await page.evaluate(() => dbFixture.planningCalls), 1);
  assert.match(await page.locator('#item-db-detail').innerText(), /고유번호 10310/u);
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '1개');
  await page.evaluate(() => {dbFixture.rejectPlanning = false; dbFixture.holdPlanning = true;});
  await planOne.evaluate(button => {button.click(); button.click();});
  await page.waitForFunction(() => typeof dbFixture.releasePlanning === 'function');
  assert.equal(await page.evaluate(() => dbFixture.planningCalls), 2, 'double click opened another chooser');
  await rows.nth(1).getByRole('button').click();
  await page.waitForFunction(() => document.querySelector('.item-db-detail-heading h3')?.textContent === '고유번호 10318');
  await page.evaluate(() => {dbFixture.releasePlanning(); dbFixture.holdPlanning = false;});
  await page.waitForFunction(() => !document.querySelector('#item-db-detail [data-excel-selection]').disabled);
  assert.equal(await page.evaluate(() => dbFixture.planningNavigations), 0, 'late chooser changed the selected detail');
  await page.evaluate(() => {dbFixture.allowPlanning = false; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-detail [data-excel-selection]').last().isVisible(), false);
  assert.equal(await page.locator('#item-db-draft-to-excel').isVisible(), false);
  await page.locator('#item-db-detail [data-excel-selection]').last().dispatchEvent('click');
  await page.locator('#item-db-draft-to-excel').dispatchEvent('click');
  assert.equal(await page.evaluate(() => dbFixture.planningCalls), 2, 'permission-hidden action remained executable');
  await page.evaluate(() => {dbFixture.allowPlanning = true; dbFixture.controller.open();});

  // Slow A must never replace B, and closing/resetting a detail invalidates its reply.
  await page.evaluate(() => {window.dbFixture.hold = '/item-db/external-sources/extitem_' + '10310'.padStart(32, '0');});
  await rows.first().getByRole("button").click();
  await page.waitForFunction(() => typeof window.dbFixture.release === 'function');
  await rows.nth(1).getByRole("button").click();
  await page.waitForFunction(() => document.querySelector('.item-db-detail-heading h3')?.textContent === '고유번호 10318');
  await page.evaluate(() => window.dbFixture.release());
  assert.match(await page.locator("#item-db-detail").innerText(), /고유번호 10318/);
  await page.locator("#item-db-detail-close").click();
  assert.match(await page.locator("#item-db-detail").innerText(), /왼쪽 표/);
  assert.equal(await page.locator("#item-db-results .is-selected").count(), 0);
  await page.evaluate(() => {window.dbFixture.release = null; window.dbFixture.hold = '/item-db/external-sources/extitem_' + '10310'.padStart(32, '0');});
  await rows.first().getByRole("button").click();
  await page.waitForFunction(() => typeof window.dbFixture.release === 'function');
  await page.locator("#item-db-detail-close").click();
  await page.evaluate(() => window.dbFixture.release());
  assert.match(await page.locator("#item-db-detail").innerText(), /왼쪽 표/);

  // Frequent-field buttons retain the official AND/OR and eight-condition contract.
  await page.locator('[data-filter-field="U"]').click();
  let filters = page.locator(".item-db-filter-row");
  await filters.first().locator("input").fill("10318");
  await page.locator('[data-filter-field="Z"]').click();
  await filters.nth(1).locator('.item-db-filter-choice').selectOption('화학');
  assert.equal(await filters.nth(1).locator('input').isVisible(), false);
  await page.locator("#item-db-match-mode").selectOption("ANY");
  await page.locator("#item-db-search").click();
  let body = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.startsWith('/item-db/registered/search?')).at(-1).body);
  assert.equal(body.match_mode, "ANY");
  assert.deepEqual(body.conditions, [{field: "U", operator: "EQ", value: "10318"}, {field: "Z", operator: "EQ", value: "화학"}]);
  await filters.nth(1).locator('.item-db-filter-operator').selectOption('CONTAINS');
  assert.equal(await filters.nth(1).locator('input').isVisible(), true);
  assert.equal(await filters.nth(1).locator('input').inputValue(), '화학');
  await filters.nth(1).locator(".item-db-filter-operator").selectOption("IS_EMPTY");
  assert.equal(await filters.nth(1).locator("input").isVisible(), false);
  await page.locator("#item-db-search").click();
  body = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.startsWith('/item-db/registered/search?')).at(-1).body);
  assert.deepEqual(body.conditions[1], {field: "Z", operator: "IS_EMPTY", value: null});
  await filters.first().getByRole("button", {name: "이 조건 지우기"}).click();
  assert.equal(await filters.count(), 1);
  await page.locator("#item-db-filter-clear").click();
  assert.equal(await filters.count(), 0);
  assert.equal(await page.locator("#item-db-match-mode").inputValue(), "ALL");
  assert.equal(await page.locator("#item-db-filter-empty").isVisible(), true);
  await page.locator('#item-db-filter-add').click();
  await filters.first().locator('.item-db-filter-field').selectOption('Q');
  await filters.first().locator('.item-db-filter-choice').selectOption('변화와 다양성');
  await page.locator('#item-db-search').click();
  body = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.startsWith('/item-db/registered/search?')).at(-1).body);
  assert.deepEqual(body.conditions, [{field: 'Q', operator: 'EQ', value: '변화와 다양성'}]);
  await page.locator('#item-db-filter-clear').click();
  for (let index = 0; index < 8; index++) await page.locator('[data-filter-field="MATCH_STATUS"]').click();
  assert.equal(await filters.count(), 8);
  assert.equal(await page.locator("#item-db-filter-add").isDisabled(), true);
  assert.equal(await filters.first().locator(".item-db-status-value").isVisible(), true);
  assert.equal(await filters.first().locator("input").isVisible(), false);
  await page.locator("#item-db-filter-clear").click();

  // Category never encodes approval; the same original metadata and file tools remain.
  assert.deepEqual(await page.locator('#item-db-source option').allTextContents(), ['창작', '기출', '외부', 'AI']);
  await page.evaluate(() => {window.dbFixture.enableRegisteredGraph = true;});
  await page.locator('#item-db-approval').selectOption('APPROVED');
  await page.waitForFunction(() => document.querySelector('#item-db-result-count').textContent === '1개 표시');
  assert.equal(await page.locator('#item-db-source-filters').isVisible(), true);
  assert.match(await rows.first().innerText(), /10310[\s\S]*승인 완료/);
  await rows.first().getByRole('button').click();
  await page.getByRole('button', {name: '등록 문항 미리보기', exact: true}).waitFor();
  await page.getByRole('button', {name: '등록 문항을 목록에 담기', exact: true}).waitFor();
  assert.equal(await page.getByRole('button', {name: '등록 문항을 목록에 담기', exact: true}).isEnabled(), true,
    'legacy exam eligibility must not hide registered-item curated selection');
  assert.match(await page.locator('#item-db-detail').innerText(), /출제 의도[\s\S]*자료 해석/);
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /교육과정 단원|물질의 규칙성/u);
  assert.match(await page.locator('.item-db-original-unit').innerText(), /변화와 다양성 → 지질 시대의 환경과 생물/u);
  assert.equal(await page.locator('.item-db-edition.is-final').count(), 1);
  await page.evaluate(() => {window.dbFixture.enableRegisteredGraph = false;});
  await page.locator('#item-db-source').selectOption('EXTERNAL');
  await page.waitForFunction(() => document.querySelector('#item-db-results').textContent.includes('외부 자료 문항'));
  await rows.first().getByRole('button').click();
  assert.match(await page.locator('#item-db-detail').innerText(), /문항 종류[\s\S]*외부[\s\S]*외부 문제집[\s\S]*문제.hwpx[\s\S]*12[\s\S]*2장 → 실전[\s\S]*7, 8/);
  assert.equal(await page.getByRole('button', {name: '등록 문항 미리보기', exact: true}).isVisible(), true);
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /materialrev_|itemrev_|고유번호 12/);
  await page.evaluate(() => {window.dbFixture.nativeMaterial = true;});
  await page.locator('#item-db-search').click();
  await page.waitForFunction(() => document.querySelector('#item-db-results').textContent.includes('외부 한글 원문 문항'));
  await rows.first().getByRole('button').click();
  assert.match(await page.locator('#item-db-results').innerText(), /화학 변화와 에너지[\s\S]*편집 가능한 원본 한글/);
  assert.match(await page.locator('#item-db-detail').innerText(), /고유번호[\s\S]*미입력[\s\S]*소속 단원[\s\S]*화학 변화와 에너지/);
  assert.match(await page.locator('#item-db-detail').innerText(), /원본 분류[\s\S]*통합과학 - 창작[\s\S]*AI가 다시 만든 파일이 아닙니다/);
  assert.equal(await page.locator('#item-db-detail img').count(), 0, 'native source name became markup');
  for (const [label, role] of [['원본 문항 HWPX', 'MAIN'], ['원본 해설 HWPX', 'SOLUTIONS']]) {
    const href = new URL(await page.getByRole('link', {name: label, exact: true}).getAttribute('href'), 'https://fixture');
    assert.equal(href.pathname, '/studio/api/v1/item-db/registrations/itemrev_' + '2'.repeat(32) + '/native-document');
    assert.equal(href.searchParams.get('manifest_sha256'), 'sha256:' + '3'.repeat(64));
    assert.equal(href.searchParams.get('source_role'), role);
    assert.deepEqual([...href.searchParams.keys()].sort(), ['manifest_sha256', 'source_role']);
  }
  await page.evaluate(() => {window.dbFixture.nativeMaterial = false;});
  await page.locator('#item-db-source').selectOption('AI');
  await page.waitForFunction(() => document.querySelector('#item-db-results').textContent.includes('AI 생성 문항'));
  await rows.first().getByRole('button').click();
  assert.match(await page.locator('#item-db-detail').innerText(), /문항 종류[\s\S]*AI[\s\S]*승인 대기/);
  await page.getByRole('button', {name: '변형 목록에 담기', exact: true}).click();
  await page.getByRole('button', {name: '이 목록에 담기', exact: true}).click();
  await page.locator('#variation-list-title').fill('합성 변형 목록');
  await page.locator('#variation-list-level').selectOption('DEEP');
  await page.evaluate(() => {dbFixture.variationLoseResponse = true;});
  await page.getByRole('button', {name: '목록 저장'}).click();
  assert.match(await page.locator('#variation-list-message').innerText(), /응답 유실/u);
  await page.getByRole('button', {name: '목록 저장'}).click();
  await page.getByRole('button', {name: /합성 변형 목록.*1문항/u}).waitFor();
  assert.equal(await page.evaluate(() => new Set(dbFixture.variationKeys).size), 1);
  await page.getByRole('button', {name: 'DB에서 원본 고르기'}).click();
  await page.locator('#item-db-approval').selectOption('');

  // Published items keep exact Graph pointers and open through the existing item preview.
  await page.locator("#item-db-source").selectOption("PAST_EXAM");
  await page.waitForFunction(() => document.querySelectorAll('#item-db-results [data-selection-key]').length === 1);
  assert.equal(await page.locator("#item-db-export").isVisible(), false);
  await page.locator("#item-db-graph-year").fill("2026");
  await page.locator("#item-db-graph-month").selectOption("6");
  await page.locator("#item-db-graph-number").fill("17");
  await page.locator("#item-db-search").click();
  const pastQuery = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.startsWith('/item-db/graph-items?')).at(-1).path);
  assert.match(pastQuery, /administration_year=2026/);
  assert.match(pastQuery, /administration_month=6/);
  assert.match(pastQuery, /item_number=17/);
  await rows.first().getByRole("button").press("Enter");
  assert.match(await page.locator("#item-db-detail").innerText(), /합성 시험 17번/);
  let examUnit = page.locator("#item-db-detail .item-db-original-unit");
  assert.match(await examUnit.innerText(), /변화와 다양성 → 지질 시대의 환경과 생물/);
  assert.match(await examUnit.innerText(), /원본 분류 · 노션/);
  assert.doesNotMatch(await examUnit.innerText(), /풀이 분석/);
  await page.evaluate(() => { dbFixture.pastExamUnitReviewed = true; });
  await page.locator("#item-db-search").click();
  await rows.first().getByRole("button").press("Enter");
  assert.match(await examUnit.innerText(), /원본 분류 · 검수 반영/);
  await page.evaluate(() => { dbFixture.pastExamUnitReviewed = false; });
  await page.evaluate(() => { dbFixture.noPastExamOriginalUnit = true; });
  await page.locator("#item-db-search").click();
  await rows.first().getByRole("button").press("Enter");
  examUnit = page.locator("#item-db-detail .item-db-original-unit");
  assert.match(await examUnit.innerText(), /풀이 분석에서 연결한 단원/);
  assert.doesNotMatch(await examUnit.innerText(), /원본 분류 · 노션/);
  await page.evaluate(() => { dbFixture.noPastExamOriginalUnit = false; });
  assert.equal(await page.getByRole("button", {name: "1:1 기출변형", exact: true}).count(), 0);
  await page.getByRole("button", {name: "변형 목록에 담기", exact: true}).click();
  await page.getByRole('button', {name: /합성 변형 목록.*1문항/u}).click();
  assert.deepEqual(await page.locator('#variation-targets th').allTextContents(), ['1번', '2번']);
  await page.locator('#variation-targets tr').nth(1).getByRole('button', {name: '위', exact: true}).click();
  await page.getByRole('button', {name: '목록 저장'}).click();
  await page.getByRole('button', {name: /합성 변형 목록.*2문항/u}).waitFor();
  assert.equal(await page.evaluate(() => dbFixture.variationSaved.input.entries[0].source.item_revision_id), await page.evaluate(() => dbFixture.graph.item_revision_id));
  assert.equal(await page.locator('#variation-list-level').inputValue(), 'DEEP');
  const start = page.getByRole('button', {name: '제작 시작', exact: true});
  assert.equal(await start.isDisabled(), true);
  await page.getByRole('button', {name: '설정 준비', exact: true}).click();
  await page.getByText(/2문항의 설정을 준비/u).waitFor();
  await page.getByRole('button', {name: '설정 보기', exact: true}).first().click();
  const settings = page.getByRole('dialog', {name: '1번 문항의 출제 설정'});
  assert.match(await settings.innerText(), /통합과학 단원/u);
  await settings.getByRole('button', {name: '닫기'}).click();
  await start.click();
  await page.getByText('Deep 변형 · 2/2문항 등록', {exact: true}).waitFor();
  assert.equal(await page.getByRole('link', {name:'HWPX 다운로드', exact:true}).count(), 2);
  assert.equal(await page.getByRole('link', {name:'합본 HWPX 다운로드'}).getAttribute('href'),
    '/studio/api/v1/item-variation-lists/runs/variationrun_' + 'e'.repeat(32) + '/hwpx');
  await page.getByRole('button', {name: '완성 문항 열기'}).first().click();
  assert.equal(await page.evaluate(() => dbFixture.variationResult.item_revision_id), 'itemrev_' + 'f'.repeat(32));
  await page.setViewportSize({width: 390, height: 844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390,
    "the production table may scroll inside its panel but must not widen the whole page");
  await page.setViewportSize({width: 1600, height: 1000});
  await page.locator('#variation-targets tr').first().getByRole('button', {name: '1:1 원본 선택'}).click();
  await page.getByRole("button", {name: "선택한 기출을 기존 1:1로 열기"}).click();
  assert.equal(await page.evaluate(() => window.dbFixture.variations.length), 1);
  await page.getByRole('button', {name: 'DB에서 원본 고르기'}).click();
  await page.getByRole("button", {name: "같은 연도·월 찾기"}).click();
  assert.equal(await page.locator("#item-db-graph-number").inputValue(), "");
  await rows.first().getByRole("button").click();
  await page.getByRole("button", {name: "문항 미리보기", exact: true}).click();
  assert.equal(await page.evaluate(() => window.dbFixture.opened.length), 1);
  await page.getByRole("button", {name: "목록에 담기", exact: true}).click();
  assert.equal(await page.locator("#item-db-draft-count").innerText(), "2개");
  assert.equal(await page.locator("#item-db-tab-count").innerText(), "2");
  await page.getByRole("tab", {name: /간편 출력/}).click();
  assert.equal(await page.locator("#item-db-search-panel").isVisible(), false);
  assert.equal(await page.locator("#item-db-assembly-panel").isVisible(), true);
  assert.equal(await page.locator("#mock-exam-submit").count(), 0);
  assert.equal(await page.locator('#item-db-saved-list').count(), 0, 'saved history belongs in Excel');
  const draftRows = page.locator('#item-db-draft-list tr');
  assert.deepEqual(await draftRows.locator('th').allTextContents(), ['1번', '2번']);
  assert.equal(await draftRows.first().locator('.item-db-draft-card button').count(), 0);
  assert.equal(await draftRows.first().locator('td').nth(1).getByRole('button').count(), 4);
  assert.equal(await draftRows.first().getByRole('button', {name: '위로', exact: true}).isDisabled(), true);
  await draftRows.nth(1).getByRole('button', {name: '교체', exact: true}).click();
  assert.equal(await page.locator('#item-db-search-panel').isVisible(), true);
  assert.match(await page.locator('#item-db-replacement-label').innerText(), /2번 문항 교체/u);
  await page.getByRole('button', {name: '교체 취소', exact: true}).click();
  assert.equal(await page.locator('#item-db-replacement').isVisible(), false);
  await page.getByRole('tab', {name: /간편 출력/}).click();
  const callsBeforeImport = await page.evaluate(() => dbFixture.calls.filter(call => call.mutation).length);
  await page.evaluate(() => {dbFixture.rejectPlanning = true;});
  await page.locator('#item-db-draft-to-excel').click();
  assert.equal((await page.evaluate(() => dbFixture.planningImports)).length, 2, 'DB-first list did not open destination chooser');
  assert.equal(await draftRows.count(), 2, 'cancellation removed private draft');
  await page.evaluate(() => {dbFixture.rejectPlanning = false;});
  await page.locator('#item-db-draft-to-excel').click();
  assert.equal(await draftRows.count(), 2, 'successful DB-first handoff removed private draft');
  await page.evaluate(() => {dbFixture.planningTarget = true; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '0개');
  assert.equal(await page.locator('#item-db-quick-create').isDisabled(), true);
  assert.equal(await page.locator('#item-db-quick-create').isVisible(), false);
  await page.getByRole('button', {name: '간편 출력 목록 가져오기', exact: true}).click();
  await page.locator('#item-db-draft-to-excel').click();
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.mutation).length), callsBeforeImport, 'selection handoff performed API mutation');
  const imported = await page.evaluate(() => dbFixture.planningImports);
  assert.equal(imported.length, 2);
  assert.equal(imported[0].pointer.placement_kind, 'EXTERNAL_SOURCE_DOCUMENT');
  assert.equal(imported[1].pointer.placement_kind, 'PAST_EXAM_ITEM_REVISION');
  assert.equal(await draftRows.count(), 2, 'copy removed original DB draft');
  // Quick output fixes one immutable input then starts the existing delivery. An
  // unknown save outcome retries its key; unknown build outcome reuses that input.
  const savesBefore = await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').length);
  await page.evaluate(() => {dbFixture.failSaveOnce = true;});
  await page.locator('#item-db-quick-create').click();
  await page.waitForFunction(() => document.querySelector('#item-db-message').textContent.includes('합성 저장 응답 시간 초과'));
  assert.equal(await page.locator('#item-db-quick-result a').count(), 0);
  await page.evaluate(() => {dbFixture.failBuildOnce = true;});
  await page.locator('#item-db-quick-create').click();
  await page.waitForFunction(() => document.querySelector('#item-db-quick-result').textContent.includes('합성 제작 응답 시간 초과'));
  await page.waitForFunction(() => window.dbFixture.saved?.placements.length === 2);
  assert.equal(await page.locator('#item-db-message').isVisible(), true);
  const saved = await page.evaluate(() => window.dbFixture.saved);
  assert.equal(saved.title, '간편 출력 · 2문항');
  assert.equal(saved.schema_version, 'curated-document-assembly-draft/2.0');
  const saveAttempts = await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies'));
  assert.equal(saveAttempts.length, savesBefore + 2);
  assert.equal(saveAttempts.at(-2).headers['Idempotency-Key'], saveAttempts.at(-1).headers['Idempotency-Key']);
  assert.deepEqual(saveAttempts.at(-2).body, saveAttempts.at(-1).body);
  assert.equal(saved.placements[0].placement_kind, "EXTERNAL_SOURCE_DOCUMENT");
  assert.equal(saved.placements[1].placement_kind, "PAST_EXAM_ITEM_REVISION");
  assert.ok(saved.placements[1].graph_snapshot_revision_id.startsWith("graphrev_"));
  await page.locator('#item-db-quick-create').click();
  await page.getByRole('link', {name: 'HWPX 다운로드', exact: true}).waitFor();
  await page.getByRole('button', {name: '상태 확인', exact: true}).click();
  await page.locator('#item-db-quick-create').click();
  const deliveryCalls = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST'));
  assert.equal(deliveryCalls.length, 2, 'completed status reads never resubmit the assembly');
  assert.equal(deliveryCalls[0].headers['Idempotency-Key'], deliveryCalls[1].headers['Idempotency-Key']);
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').length), savesBefore + 2,
    'retrying an existing output saved another input');
  assert.equal(await page.evaluate(() => dbFixture.calls.some(call => call.path.startsWith('/content-planning/'))), false,
    'quick output created content usage or print records');
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /itemrev_|graphrev_|extitemrev_/);

  // A replacement edits only its original draft position; saved assembly/HWPX stays pinned.
  await draftRows.nth(1).getByRole('button', {name: '교체', exact: true}).click();
  await page.locator('#item-db-source').selectOption('EXTERNAL_SOURCE');
  await page.waitForFunction(() => document.querySelectorAll('#item-db-results [data-selection-key]').length === 2);
  await rows.nth(1).getByRole('button').click();
  await page.waitForFunction(() => document.querySelector('.item-db-detail-heading h3')?.textContent === '고유번호 10318');
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  assert.equal(await page.locator('#item-db-assembly-panel').isVisible(), true);
  assert.match(await draftRows.nth(1).locator('.item-db-draft-card').innerText(), /10318/u);
  assert.match(await draftRows.first().locator('.item-db-draft-card').innerText(), /10310/u);
  assert.equal(await page.evaluate(() => window.dbFixture.saved.placements[1].placement_kind), 'PAST_EXAM_ITEM_REVISION');
  await draftRows.nth(1).getByRole('button', {name: '교체', exact: true}).click();
  await page.locator('#item-db-source').selectOption('PAST_EXAM');
  await page.waitForFunction(() => document.querySelectorAll('#item-db-results [data-selection-key]').length === 1);
  await rows.first().getByRole('button').click();
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  assert.match(await draftRows.nth(1).locator('.item-db-draft-card').innerText(), /합성 시험 17번/u);

  // Small screens scroll the table itself, not the entire page, and show details below.
  await page.getByRole("tab", {name: "조회", exact: true}).click();
  await page.setViewportSize({width: 390, height: 844});
  await page.locator("#item-db-source").selectOption("EXTERNAL_SOURCE");
  await page.waitForFunction(() => document.querySelectorAll('#item-db-results [data-selection-key]').length === 2);
  await rows.first().getByRole("button").click();
  await page.waitForFunction(() => document.querySelector('.item-db-detail-heading h3')?.textContent === '고유번호 10310');
  const overflow = await page.evaluate(() => ({width: window.innerWidth, scrollWidth: document.documentElement.scrollWidth,
    elements: [...document.querySelectorAll('.view.active *')].filter(node => node.getBoundingClientRect().right > window.innerWidth + 1)
      .slice(0, 8).map(node => [node.tagName, node.id, node.className, node.getBoundingClientRect().width])}));
  assert.ok(overflow.scrollWidth <= overflow.width, 'no viewport-wide horizontal overflow: ' + JSON.stringify(overflow));
  const mobileLeft = await page.locator(".item-db-panel").boundingBox();
  const mobileRight = await page.locator("#item-db-detail-panel").boundingBox();
  assert.ok(mobileRight.y >= mobileLeft.y + mobileLeft.height);
  await page.getByRole("tab", {name: /간편 출력/}).click();
  assert.equal(await page.locator("#item-db-draft-list").isVisible(), true);
  assert.equal(await page.locator("#mock-exam-selections").count(), 0);
  const assemblyWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(assemblyWidth <= 390, "mobile assembly tab must not overflow the viewport");
  await page.getByRole("tab", {name: /간편 출력/}).press("ArrowLeft");
  assert.equal(await page.locator("#item-db-search-panel").isVisible(), true);

  // Similarity reuses the exact lookup/detail/draft rather than a second item viewer.
  await page.setViewportSize({width: 1600, height: 1000});
  assert.equal(await page.getByRole('tab').filter({hasText: /^(조회|간편 출력|유사도)/u}).count(), 3);
  assert.equal(await page.locator('#item-db-similarity-start').isEnabled(), true);
  await page.locator('#item-db-similarity-start').click();
  await page.locator('#item-db-similarity-run').click();
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent === '2개');
  assert.equal(await page.locator('#item-db-search-panel').isVisible(), false);
  assert.equal(await page.locator('#item-db-similarity-panel').isVisible(), true);
  assert.equal(await page.locator('#item-db-similarity-tab').getAttribute('aria-selected'), 'true');
  assert.match(await page.locator('#item-db-similarity-anchor').innerText(), /10310/);
  assert.match(await page.locator('#item-db-similarity-results').innerText(), /0\.921/u);
  const selectedRequest = await page.evaluate(() => window.dbFixture.similarCalls.at(-1));
  assert.equal(selectedRequest.selections[0].source_revision_id, 'extitemrev_' + '10310'.padStart(32, '0'));
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '2개');
  assert.doesNotMatch(await page.locator('#item-db-similarity-panel').innerText(), /itemrev_|graphrev_|extitemrev_/u);
  await page.getByRole('button', {name: '합성 시험 18번 조회에서 열기'}).click();
  assert.equal(await page.locator('#item-db-search-panel').isVisible(), true);
  assert.match(await page.locator('#item-db-detail').innerText(), /합성 시험 18번/);
  assert.equal(await rows.count(), 2, 'similarity navigation keeps the original lookup table');
  await page.getByRole('button', {name: '문항 미리보기', exact: true}).click();
  assert.equal(await page.evaluate(() => window.dbFixture.opened.at(-1).item_revision_id), 'itemrev_' + '9'.repeat(32));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '3개');
  await page.getByRole('tab', {name: '유사도', exact: true}).click();
  assert.equal(await page.evaluate(() => window.dbFixture.similarCalls.length), 1, 'opening a tab does not resubmit');
  await page.getByRole('button', {name: '고유번호 10318 조회에서 열기'}).click();
  await page.waitForFunction(() => document.querySelector('.item-db-detail-heading h3')?.textContent === '고유번호 10318');
  assert.equal(await page.locator('#item-db-search-panel').isVisible(), true);
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '4개');

  // A list is one immutable intent; top_k is pinned and PENDING observation keeps it.
  await page.evaluate(() => {window.dbFixture.pendingSimilarity = true;});
  await page.locator('#item-db-similarity-start').click();
  await page.locator('#item-db-similarity-top-k').fill('10');
  await page.locator('#item-db-similarity-run').click();
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent.includes('0/2'));
  assert.equal(await page.locator('#item-db-similarity-progress').isVisible(), true);
  assert.match(await page.locator('#item-db-similarity-progress-label').innerText(), /계산 중/u);
  assert.match(await page.locator('#item-db-similarity-elapsed').innerText(), /요청 후/u);
  assert.doesNotMatch(await page.locator('#item-db-similarity-progress').innerText(), /%/u);
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent === '2개');
  assert.equal(await page.evaluate(() => window.dbFixture.similarCalls.length), 2);
  assert.equal(await page.evaluate(() => window.dbFixture.similarCalls.at(-1).selections.length), 2);
  assert.equal(await page.evaluate(() => window.dbFixture.records[0].top_k), 10);
  assert.equal(await page.locator('#item-db-similarity-source-select option').count(), 2);
  assert.equal(await page.locator('#item-db-similarity-source-preview iframe').count(), 1);

  // Completed confirmation retains the visible rows: no new intent, check or result GET.
  const completedCounts = await page.evaluate(() => [window.dbFixture.similarCalls.length,
    window.dbFixture.similarChecks.length, window.dbFixture.similarReads.length]);
  await page.locator('#item-db-similarity-refresh').click();
  assert.equal(await page.locator('#item-db-similarity-count').innerText(), '2개');
  assert.deepEqual(await page.evaluate(() => [window.dbFixture.similarCalls.length,
    window.dbFixture.similarChecks.length, window.dbFixture.similarReads.length]), completedCounts);
  assert.equal(await page.locator('#item-db-similarity-progress').isVisible(), false);

  await page.locator('#item-db-similarity-source-select').selectOption('1');
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-anchor').textContent.includes('10318'));
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent === '2개');
  await page.locator('#item-db-similarity-source-select').selectOption('0');
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-anchor').textContent.includes('10310'));
  assert.equal(await page.evaluate(() => window.dbFixture.similarCalls.length), 2);
  assert.equal(await page.evaluate(() => window.dbFixture.similarReads.length), completedCounts[2] + 1);

  // Reopening history reauthorizes existing results but never dispatches another calculation.
  await page.locator('#item-db-similarity-history-refresh').click();
  await page.waitForFunction(() => document.querySelectorAll('.item-db-history-entry').length === 2);
  await page.locator('.item-db-history-entry').first().click();
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent === '2개');
  assert.equal(await page.evaluate(() => window.dbFixture.similarCalls.length), 2);
  assert.equal(await page.evaluate(() => window.dbFixture.similarReads.length), completedCounts[2] + 2);

  // Slow source A cannot overwrite B or force the user back from the assembly tab.
  await page.evaluate(() => {window.dbFixture.holdSimilarity = true; window.dbFixture.releaseSimilar = {};});
  await page.locator('.item-db-history-entry').first().click();
  await page.waitForFunction(() => Object.keys(window.dbFixture.releaseSimilar).length === 1);
  await page.locator('#item-db-similarity-source-select').selectOption('1');
  await page.waitForFunction(() => Object.keys(window.dbFixture.releaseSimilar).length === 2);
  await page.getByRole('tab', {name: /간편 출력/}).click();
  await page.evaluate(() => window.dbFixture.releaseSimilar['extitem_' + '10318'.padStart(32, '0')]());
  await page.waitForFunction(() => document.querySelector('#item-db-similarity-count').textContent === '2개');
  assert.equal(await page.locator('#item-db-assembly-panel').isVisible(), true);
  await page.evaluate(() => {window.dbFixture.releaseSimilar['extitem_' + '10310'.padStart(32, '0')](); window.dbFixture.holdSimilarity = false;});
  await page.getByRole('tab', {name: '유사도', exact: true}).click();
  assert.match(await page.locator('#item-db-similarity-anchor').innerText(), /10318/u);
  assert.match(await page.locator('#item-db-similarity-results').innerText(), /고유번호 10310/u);

  // An external result is pinned: a changed source does not silently open latest.
  await page.evaluate(() => {window.dbFixture.staleSource = true;});
  await page.getByRole('button', {name: '고유번호 10310 조회에서 열기'}).click();
  await page.waitForFunction(() => document.querySelector('#item-db-detail').textContent.includes('버전이 바뀌었습니다'));
  assert.equal(await page.locator('#item-db-similarity-start').isDisabled(), true);
  assert.equal(await page.getByRole('button', {name: '목록에 담기', exact: true}).count(), 0);
  await page.evaluate(() => {window.dbFixture.staleSource = false;});
  await page.locator('#item-db-search-tab').press('End');
  assert.equal(await page.locator('#item-db-similarity-panel').isVisible(), true);
  await page.locator('#item-db-similarity-tab').press('Home');
  assert.equal(await page.locator('#item-db-search-panel').isVisible(), true);
  await page.locator('#item-db-search-tab').press('ArrowLeft');
  assert.equal(await page.locator('#item-db-similarity-panel').isVisible(), true);
  await page.getByRole('tab', {name: '조회', exact: true}).click();

  const screenshot = process.env.EOM_ITEM_DB_SCREENSHOT;
  if (screenshot) {
    await page.setViewportSize({width: 1600, height: 1000});
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({path: screenshot, fullPage: true});
  }
  // Existing saved output listing/removal is covered by the Excel library tests.
  await page.evaluate(() => {window.dbFixture.failNextSearch = true;});
  await page.locator("#item-db-search").click();
  await page.waitForFunction(() => document.querySelector('#item-db-result-count').textContent === '조회 실패');
  assert.match(await page.locator("#item-db-results").innerText(), /다시 조회/);
  await page.evaluate(() => window.dbFixture.controller.open());
  await page.waitForFunction(() => document.querySelectorAll('#item-db-results [data-selection-key]').length === 2);

  // Graph navigation hydrates the exact registered source, not inferred unit labels.
  const openRegistered = async () => page.evaluate(() => window.dbFixture.controller.openGraph({
    ...window.dbFixture.graph, source_class: 'APPROVED_ITEM', past_exam_context: null,
  }));
  await openRegistered();
  await page.waitForFunction(() => document.querySelector('.item-db-original-unit')?.textContent.includes('지질 시대의 환경과 생물'));
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /물질의 규칙성/u);
  const originalRead = await page.evaluate(() => window.dbFixture.calls.findLast(call => call.path.includes('/source?')).path);
  assert.match(originalRead, /itemrev_c{32}\/source\?manifest_sha256=sha256%3Ad{64}$/u);
  await page.evaluate(() => {window.dbFixture.nativeOriginalUnits = true;});
  await openRegistered();
  await page.waitForFunction(() => document.querySelector('.item-db-original-unit')?.textContent.includes('화학 변화와 에너지'));
  assert.match(await page.locator('.item-db-original-unit').innerText(), /고유번호[\s\S]*미입력/);
  assert.equal(await page.getByRole('link', {name: '원본 문항 HWPX', exact: true}).count(), 1);
  assert.equal(await page.getByRole('link', {name: '원본 해설 HWPX', exact: true}).count(), 1);
  await page.evaluate(() => {window.dbFixture.nativeOriginalUnits = false;});
  await page.evaluate(() => {window.dbFixture.noOriginalUnits = true;});
  await openRegistered();
  await page.waitForFunction(() => document.querySelector('.item-db-original-unit')?.textContent.includes('소속 단원 정보 없음'));
  await page.evaluate(() => {window.dbFixture.noOriginalUnits = false; window.dbFixture.sourceReadFailed = true;});
  await openRegistered();
  await page.waitForFunction(() => document.querySelector('.item-db-original-unit')?.textContent.includes('불러오지 못했습니다'));
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /정보 없음|물질의 규칙성/u);
  await page.evaluate(path => {window.dbFixture.sourceReadFailed = false; window.dbFixture.hold = path; window.dbFixture.release = null;}, originalRead);
  await openRegistered();
  await page.waitForFunction(() => typeof window.dbFixture.release === 'function');
  await page.evaluate(() => {
    window.dbFixture.noPastExamOriginalUnit = true;
    window.dbFixture.controller.openGraph(window.dbFixture.graph);
  });
  await page.waitForFunction(() => document.querySelector('.item-db-original-unit')?.textContent.includes('풀이 분석'));
  await page.evaluate(() => window.dbFixture.release());
  assert.match(await page.locator('.item-db-original-unit').innerText(), /풀이 분석/u);
  assert.doesNotMatch(await page.locator('#item-db-detail').innerText(), /지질 시대의 환경과 생물/u);
  const pastUnitRead = await page.evaluate(() => window.dbFixture.calls.findLast(call =>
    call.path.startsWith('/item-db/graph-items?') && call.path.includes('manifest_sha256')).path);
  assert.match(pastUnitRead, /source_class=PAST_EXAM&item_revision_id=itemrev_c{32}&manifest_sha256=sha256%3Ad{64}$/u);
  await page.evaluate(() => {window.dbFixture.noPastExamOriginalUnit = false;});

  // A new placement and preview pin the corrected Item, not the historical Graph source.
  const correctedId = 'itemrev_' + 'e'.repeat(32);
  const correctedHash = 'sha256:' + 'e'.repeat(64);
  await page.evaluate(([revision, manifest]) => {
    const fixture = window.dbFixture;
    fixture.controller.openGraph({
      ...fixture.graph, past_exam_units: {original: null}, item_revision_state: 'SUPERSEDED',
      operating_revision: {item_id: fixture.graph.item_id, item_revision_id: revision,
        item_manifest_sha256: manifest, approval_state: 'APPROVED'},
    });
  }, [correctedId, correctedHash]);
  assert.match(await page.locator('#item-db-detail').innerText(), /승인 완료/u);
  await page.getByRole('button', {name: '문항 미리보기', exact: true}).click();
  assert.equal(await page.evaluate(() => dbFixture.opened.at(-1).item_revision_id), correctedId);
  await page.getByRole('button', {name: 'Excel에 배치', exact: true}).click();
  const restoredPlacement = await page.evaluate(() => dbFixture.planningImports[0].pointer);
  assert.equal(restoredPlacement.item_revision_id, correctedId);
  assert.equal(restoredPlacement.item_manifest_sha256, correctedHash);
  assert.equal(restoredPlacement.graph_snapshot_revision_id, await page.evaluate(
    () => dbFixture.graph.graph_snapshot_revision_id));

  await page.evaluate(() => {window.dbFixture.allowSource = false; window.dbFixture.controller.open();});
  await page.waitForFunction(() => document.querySelector('#item-db-source').value === 'PAST_EXAM');
  assert.equal(await page.locator('#item-db-source option[value="EXTERNAL_SOURCE"]').evaluate(option => option.disabled), true);
  assert.equal(await page.locator('#item-db-source option[value="EXTERNAL"]').evaluate(option => option.disabled), true);
  assert.equal(await page.locator('#item-db-similarity-results button').count(), 0, 'permission changes clear previous selections/results');
  assert.equal(await page.locator('#item-db-similarity-tab-progress').isVisible(), false);
  const sourceReads = await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.includes('/source?')).length);
  await openRegistered();
  assert.match(await page.locator('.item-db-original-unit').innerText(), /조회 권한이 없습니다/u);
  assert.equal(await page.evaluate(() => window.dbFixture.calls.filter(call => call.path.includes('/source?')).length), sourceReads);

  // Excel collects occurrences, not unique private-assembly targets. The same
  // DB controller accepts 301 repetitions and hands the whole list over once.
  await page.evaluate(() => {
    dbFixture.allowSource = true;
    dbFixture.controller.setOwner('operator_' + '2'.repeat(32));
    dbFixture.controller.openGraph(dbFixture.graph);
  });
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.getByRole('tab', {name: /간편 출력/}).click();
  await page.evaluate(() => {dbFixture.planningTarget = true; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-draft-title').innerText(), 'Excel에 담을 문항');
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '0개');
  await page.getByRole('tab', {name: '조회', exact: true}).click();
  await page.evaluate(() => dbFixture.controller.openGraph(dbFixture.graph));
  const mutationsBeforeCollector = await page.evaluate(() => dbFixture.calls.filter(call => call.mutation).length);
  await page.getByRole('button', {name: '목록에 담기', exact: true}).evaluate(button => {
    for (let index = 0; index < 301; index += 1) button.click();
  });
  await page.getByRole('tab', {name: /간편 출력/}).click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '301개');
  assert.equal(await draftRows.count(), 100, 'collector materialized unbounded DOM rows');
  assert.equal(await draftRows.first().locator('th').innerText(), '1번');
  await page.getByRole('button', {name: '다음 100개', exact: true}).click();
  await page.getByRole('button', {name: '다음 100개', exact: true}).click();
  await page.getByRole('button', {name: '다음 100개', exact: true}).click();
  assert.equal(await draftRows.count(), 1);
  assert.equal(await draftRows.first().locator('th').innerText(), '301번');
  await draftRows.first().getByRole('button', {name: '교체', exact: true}).click();
  await page.evaluate(() => dbFixture.controller.openGraph({...dbFixture.graph,
    source_display_label: '대체 문항', item_id: 'item_' + '7'.repeat(32), item_revision_id: 'itemrev_' + '7'.repeat(32)}));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  assert.match(await draftRows.first().locator('.item-db-draft-card').innerText(), /대체 문항/u);
  await draftRows.first().getByRole('button', {name: '위로', exact: true}).click();
  assert.match(await draftRows.first().locator('.item-db-draft-card').innerText(), /합성 시험 17번/u);
  await draftRows.first().getByRole('button', {name: '빼기', exact: true}).click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '300개');
  assert.equal(await draftRows.last().locator('th').innerText(), '300번');
  assert.match(await draftRows.last().locator('.item-db-draft-card').innerText(), /대체 문항/u);
  await page.getByRole('tab', {name: '조회', exact: true}).click();
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.getByRole('tab', {name: /간편 출력/}).click();
  assert.equal(await page.locator('#item-db-quick-create').isDisabled(), true);
  await page.locator('#item-db-quick-create').dispatchEvent('click');
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.mutation).length), mutationsBeforeCollector,
    'occurrence collection invoked legacy private SAVE');
  await page.evaluate(() => {dbFixture.rejectPlanning = true;});
  await page.locator('#item-db-draft-to-excel').click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '301개', 'rejected handoff lost selections');
  const rejected = await page.evaluate(() => dbFixture.planningImports);
  assert.equal(new Set(rejected.map(value => value.placementId)).size, 301);
  assert.equal(rejected.filter(value => value.pointer.item_id === 'item_' + 'b'.repeat(32)).length, 299);
  assert.equal(rejected.filter(value => value.pointer.item_id === 'item_' + '7'.repeat(32)).length, 2);
  await page.evaluate(() => {dbFixture.rejectPlanning = false;});
  await page.locator('#item-db-draft-to-excel').click();
  assert.deepEqual(await page.evaluate(() => dbFixture.planningImports), rejected, 'handoff changed occurrence order/identity');
  assert.equal(await page.locator('#item-db-draft-title').innerText(), '간편 출력 목록');
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '1개');
  assert.match(await draftRows.first().locator('.item-db-draft-card').innerText(), /합성 시험 17번/u);
  await page.evaluate(() => {dbFixture.planningTarget = true; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '0개', 'successful handoff left stale selections');
  await page.getByRole('button', {name: '간편 출력 목록 가져오기', exact: true}).click();
  await page.getByRole('button', {name: '간편 출력 목록 가져오기', exact: true}).click();
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '2개');
  await page.evaluate(() => {dbFixture.planningTarget = false; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '1개', 'Excel collection replaced private draft');
  await page.evaluate(() => {dbFixture.planningTarget = true; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '2개', 'switching modes discarded collector');
  await page.evaluate(() => {dbFixture.holdPlanning = true; dbFixture.releasePlanning = null;});
  const beforeDelayedList = await page.evaluate(() => dbFixture.planningCalls);
  await page.locator('#item-db-draft-to-excel').evaluate(button => {button.click(); button.click();});
  await page.waitForFunction(() => typeof dbFixture.releasePlanning === 'function');
  assert.equal(await page.evaluate(() => dbFixture.planningCalls), beforeDelayedList + 1, 'duplicate list click opened another chooser');
  await page.evaluate(() => {dbFixture.planningTarget = false; dbFixture.controller.open(); dbFixture.releasePlanning();});
  await page.waitForFunction(() => !document.querySelector('#item-db-draft-to-excel').disabled);
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '1개', 'late handoff replaced private draft');
  await page.evaluate(() => {dbFixture.planningTarget = true; dbFixture.controller.open(); dbFixture.releasePlanning = null;});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '2개', 'late mode-changed handoff erased collector');
  await page.locator('#item-db-draft-to-excel').click();
  await page.waitForFunction(() => typeof dbFixture.releasePlanning === 'function');
  await page.evaluate(() => dbFixture.controller.setOwner('operator_' + '3'.repeat(32)));
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '0개', 'collector leaked across owners');
  await page.evaluate(() => dbFixture.controller.openGraph(dbFixture.graph));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.evaluate(() => {dbFixture.releasePlanning(); dbFixture.holdPlanning = false;});
  assert.equal(await page.locator('#item-db-draft-count').innerText(), '1개', 'old owner completion erased new owner selections');

  // A saved response for an old operator cannot start a build for the new one.
  await page.evaluate(() => {dbFixture.planningTarget = false; dbFixture.controller.open();});
  await page.getByRole('tab', {name: '조회', exact: true}).click();
  await page.evaluate(() => dbFixture.controller.openGraph(dbFixture.graph));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.getByRole('tab', {name: /간편 출력/}).click();
  await page.evaluate(() => {dbFixture.holdSave = true; dbFixture.releaseSave = null;});
  const beforeOwnerChange = await page.evaluate(() => dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST').length);
  await page.locator('#item-db-quick-create').evaluate(button => {button.click(); button.click();});
  await page.waitForFunction(() => typeof dbFixture.releaseSave === 'function');
  await page.evaluate(() => dbFixture.controller.setOwner('operator_' + '4'.repeat(32)));
  await page.evaluate(() => dbFixture.releaseSave());
  await page.waitForFunction(() => document.querySelector('#item-db-draft-count').textContent === '0개');
  assert.equal(await page.locator('#item-db-quick-result a').count(), 0, 'old owner output remained visible');
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST').length), beforeOwnerChange,
    'old owner save response started a build');

  // A malformed saved-input pointer must not reach the build endpoint. The same
  // exact selection retains its save key while the reply is checked again.
  await page.getByRole('tab', {name: '조회', exact: true}).click();
  await page.evaluate(() => dbFixture.controller.openGraph(dbFixture.graph));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.getByRole('tab', {name: /간편 출력/}).click();
  const beforeDeniedOutput = await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').length);
  await page.evaluate(() => {dbFixture.allowPrint = false; dbFixture.controller.open();});
  assert.equal(await page.locator('#item-db-quick-create').isDisabled(), true);
  await page.locator('#item-db-quick-create').dispatchEvent('click');
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').length), beforeDeniedOutput,
    'permission-disabled quick output still submitted a saved input');
  await page.evaluate(() => {dbFixture.allowPrint = true; dbFixture.controller.open();});
  await page.evaluate(() => {dbFixture.invalidReceipt = true;});
  await page.locator('#item-db-quick-create').click();
  await page.waitForFunction(() => !document.querySelector('#item-db-quick-create').disabled);
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST').length), beforeOwnerChange);
  assert.equal(await page.locator('#item-db-quick-result a').count(), 0);
  await page.evaluate(() => {dbFixture.invalidReceipt = false;});
  await page.locator('#item-db-quick-create').click();
  await page.locator('#item-db-quick-result').getByRole('link', {name: 'HWPX 다운로드', exact: true}).waitFor();
  const checkedReceipt = await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').slice(-2));
  assert.equal(checkedReceipt[0].headers['Idempotency-Key'], checkedReceipt[1].headers['Idempotency-Key']);
  assert.deepEqual(checkedReceipt[0].body, checkedReceipt[1].body);
  const singleInput = await page.evaluate(() => structuredClone(dbFixture.saved));
  await page.getByRole('tab', {name: '조회', exact: true}).click();
  await page.evaluate(() => dbFixture.controller.openGraph({...dbFixture.graph,
    item_id: 'item_' + '6'.repeat(32), item_revision_id: 'itemrev_' + '6'.repeat(32)}));
  await page.getByRole('button', {name: '목록에 담기', exact: true}).click();
  await page.getByRole('tab', {name: /간편 출력/}).click();
  await page.evaluate(() => {dbFixture.loseCommittedBuildReply = true;});
  await page.locator('#item-db-quick-create').click();
  await page.waitForFunction(() => document.querySelector('#item-db-quick-result').textContent.includes('합성 완료 응답 유실'));
  const acceptedBuildCount = await page.evaluate(() => dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST').length);
  await page.locator('#item-db-quick-create').click();
  await page.locator('#item-db-quick-result').getByRole('link', {name: 'HWPX 다운로드', exact: true}).waitFor();
  assert.equal(await page.evaluate(() => dbFixture.calls.filter(call => call.path.endsWith('/hwpx-builds') && call.method === 'POST').length), acceptedBuildCount,
    'lost success reply rerendered an already committed output');
  const changedInput = await page.evaluate(() => dbFixture.calls.filter(call => call.path === '/item-db/assemblies').at(-1));
  assert.equal(singleInput.placements.length, 1, 'new selection mutated the prior saved input');
  assert.equal(changedInput.body.placements.length, 2);
  assert.notEqual(changedInput.headers['Idempotency-Key'], checkedReceipt[1].headers['Idempotency-Key']);
  assert.equal(await page.evaluate(() => dbFixture.calls.some(call => call.path.startsWith('/mock-exam-'))), false,
    'quick output triggered retired automatic exam planning');
  await page.evaluate(() => dbFixture.openBatch());
  await page.getByRole('button', {name:'새 신규 목록', exact:true}).click();
  const batchStart = page.locator('#variation-run-start');
  await page.locator('#variation-list-title').fill('기준이 다른 신규 문항 두 개');
  await page.getByRole('button', {name:'신규 문항 추가', exact:true}).click();
  await page.getByRole('button', {name:'설정 입력', exact:true}).first().click();
  const editor = page.locator('#variation-settings-form');
  await editor.getByLabel('교육과정 범위').selectOption('eom.is.large.1');
  await editor.getByLabel('세부 주제 (선택)').fill('측정값 비교');
  await editor.getByLabel('자료 구성').selectOption('IMAGE');
  await editor.getByLabel('자료 칸 수').selectOption('2');
  await editor.getByLabel('그림 앞 별도 자료 상자').selectOption('LABELED_DATA');
  await editor.getByLabel('출제 요구').fill('두 상황의 측정 단위를 자료 그림으로 비교하게 해주세요.');
  await editor.getByRole('button', {name:'설정 저장', exact:true}).click();
  await page.getByRole('button', {name:'목록 저장', exact:true}).click();
  await page.getByText(/1\/2문항 직접 설정/u).waitFor();
  assert.equal(await batchStart.isDisabled(), true);
  assert.equal(await page.locator('#variation-prepare').isVisible(), false);
  await page.getByRole('button', {name:'설정 입력', exact:true}).click();
  await editor.getByLabel('교육과정 범위').selectOption('eom.is.large.2');
  await editor.getByLabel('세부 주제 (선택)').fill('원소의 규칙성');
  await editor.getByLabel('난이도').selectOption('hard');
  await editor.getByLabel('과제 유형').selectOption('data_interpretation');
  await editor.getByLabel('자료 구성').selectOption('TABLE');
  assert.equal(await editor.getByLabel('그림 앞 별도 자료 상자').isVisible(), false);
  await editor.getByLabel('출제 요구').fill('서로 다른 원소의 성질을 제시한 표를 해석하게 해주세요.');
  await editor.getByRole('button', {name:'설정 저장', exact:true}).click();
  await page.locator('#variation-targets tr').nth(1).getByRole('button', {name:'위', exact:true}).click();
  await page.getByRole('button', {name:'목록 저장', exact:true}).click();
  await page.getByRole('button', {name:/기준이 다른 신규 문항 두 개.*2문항/u}).click();
  await page.locator('#variation-targets tr').first().getByRole('button', {name:'설정 편집', exact:true}).click();
  assert.equal(await editor.getByLabel('교육과정 범위').inputValue(), 'eom.is.large.2');
  assert.equal(await editor.getByLabel('난이도').inputValue(), 'hard');
  await page.getByRole('button', {name:'닫기', exact:true}).click();
  await batchStart.click();
  await page.getByText('신규 · 2/2문항 등록', {exact:true}).waitFor();
  assert.equal(await page.getByRole('link', {name:'HWPX 다운로드', exact:true}).count(), 2);
  assert.equal(await page.getByRole('link', {name:'합본 HWPX 다운로드'}).count(), 1);
  const recorded = await page.evaluate(() => ({orders: dbFixture.variationOrders,
    saved: dbFixture.variationSaved.input.entries.map(entry => entry.settings)}));
  assert.equal(recorded.orders.at(-1).schema_version, 'item-production-run-input/3.0');
  assert.deepEqual(recorded.saved.map(value => value.material_requirement.form), ['TABLE', 'IMAGE']);
  assert.deepEqual(recorded.saved.map(value => value.material_requirement.image_supporting_data), [null, 'LABELED_DATA']);
  await page.getByRole('button', {name:/기준이 다른 신규 문항 두 개.*2문항/u}).click();
  assert.equal(await page.evaluate(() => dbFixture.variationOrders.length), recorded.orders.length,
    'opening a saved batch must not start another workflow');
  await page.getByRole('button', {name:'새 신규 목록', exact:true}).click();
  await page.locator('#variation-list-title').fill('자동 준비 후 직접 편집');
  await page.locator('#variation-list-guidance').fill('서로 다른 자료를 활용하는 두 문항을 만들어 주세요.');
  await page.getByRole('button', {name:'신규 문항 추가', exact:true}).click();
  await page.getByRole('button', {name:'목록 저장', exact:true}).click();
  await page.getByRole('button', {name:'설정 준비', exact:true}).click();
  await page.getByText(/2문항의 설정을 준비/u).waitFor();
  await page.getByRole('button', {name:'설정 편집', exact:true}).first().click();
  await page.getByRole('button', {name:'닫기', exact:true}).click();
  assert.equal(await page.getByText(/2문항의 설정을 준비/u).isVisible(), true,
    'cancelling a settings edit must not replace the automatic preparation');
  await page.getByRole('button', {name:'설정 편집', exact:true}).first().click();
  await editor.getByLabel('난이도').selectOption('hard');
  await editor.getByRole('button', {name:'설정 저장', exact:true}).click();
  await page.getByText(/2\/2문항 직접 설정/u).waitFor();
  assert.equal(await batchStart.isDisabled(), true, 'copied settings must be saved before launch');
  await page.getByRole('button', {name:'목록 저장', exact:true}).click();
  await batchStart.click();
  assert.deepEqual(await page.evaluate(() => dbFixture.variationSaved.input.entries.map(entry => entry.settings.difficulty)),
    ['hard', 'medium'], 'editing one prepared setting must retain the other row');
  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log("item_db_browser=PASS live_writes=0");
} finally {
  await browser.close();
}
