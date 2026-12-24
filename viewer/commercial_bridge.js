/* Thin docking bridge between the static viewer and the commercial API.
 *
 * Loaded as a classic script after app.js so it can call the existing
 * loadStructureTextIntoViewer() Molecule viewer entry point and reuse the
 * vendored Plotly build for the pose score chart.
 */
(function () {
  'use strict';

  const FILE_BASE = window.location.protocol === 'file:' ? 'http://127.0.0.1:8000' : '';
  const API_BASE = String(window.COMMERCIAL_API_BASE || FILE_BASE).replace(/\/+$/, '');
  const POLL_MS = 1500;
  const DEFAULT_ENGINE_PROFILE = 'v2+ils+r35';
  const API_TOKEN_STORAGE_KEY = 'betelgeuze.commercial.apiToken';
  const PRIMARY_SDF_ARTIFACT = 'top_poses.sdf';
  const PRIMARY_SDF_DOWNLOAD_LABEL = 'SDF 다운로드 (결합차수·점수 포함)';

  const state = {
    jobId: null,
    lastJob: null,
    timer: null,
    health: null,
    apiToken: '',
    selectedPoseRank: 1,
    selectedPoseJobId: null,
    topPosesPdbCache: null,
    dockingOverlayRequestId: 0,
    compareActive: false,
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function readSessionToken() {
    try {
      if (typeof window.sessionStorage === 'undefined' || !window.sessionStorage) return '';
      const value = window.sessionStorage.getItem(API_TOKEN_STORAGE_KEY);
      return typeof value === 'string' ? value.trim() : '';
    } catch (error) {
      return '';
    }
  }

  function persistSessionToken(token) {
    try {
      if (typeof window.sessionStorage === 'undefined' || !window.sessionStorage) return;
      const normalized = String(token || '').trim();
      if (normalized) {
        window.sessionStorage.setItem(API_TOKEN_STORAGE_KEY, normalized);
      } else {
        window.sessionStorage.removeItem(API_TOKEN_STORAGE_KEY);
      }
    } catch (error) {
      // Tab storage can be unavailable (private mode / restricted file origin); keep memory only.
    }
  }

  function getApiToken() {
    const input = byId('dockingApiToken');
    if (input && typeof input.value === 'string') {
      return input.value.trim();
    }
    return String(state.apiToken || '').trim();
  }

  function authHeaders(extraHeaders = undefined) {
    const headers = new Headers(extraHeaders || {});
    const token = getApiToken();
    if (token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    return headers;
  }

  function artifactUrl(jobId, name) {
    return `${API_BASE}/api/v1/docking/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(name)}`;
  }

  function splitPdbModels(text) {
    const source = String(text || '');
    const lines = source.split(/\r?\n/);
    const blocks = [];
    let current = null;
    for (const line of lines) {
      const trimmed = line.trim();
      if (/^MODEL\b/i.test(trimmed)) {
        if (current && current.length) blocks.push(current);
        current = [line];
        continue;
      }
      if (/^ENDMDL\b/i.test(trimmed)) {
        if (current && current.length) {
          current.push(line);
          blocks.push(current);
          current = null;
        }
        continue;
      }
      if (current) current.push(line);
    }
    if (current && current.length) blocks.push(current);
    if (!blocks.length) {
      const trimmed = source.trim();
      return trimmed ? [trimmed] : [];
    }
    return blocks.map((blockLines) => blockLines.join('\n').trim()).filter(Boolean);
  }

  function selectCompareModels(text) {
    const models = splitPdbModels(text);
    if (!models.length) return null;
    const modelCount = models.length;
    return {
      models,
      modelCount,
      top1: models[0],
      topK: modelCount > 1 ? models[modelCount - 1] : models[0],
      singleModel: modelCount === 1,
    };
  }

  function responseErrorDetail(response, payload) {
    if (payload && payload.detail != null) {
      return typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail);
    }
    return response.statusText || 'request failed';
  }

  async function parseErrorResponse(response) {
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    return responseErrorDetail(response, payload);
  }

  async function fetchArtifactText(jobId, name) {
    const response = await fetch(artifactUrl(jobId, name), { headers: authHeaders() });
    if (!response.ok) {
      throw new Error(`${response.status} ${await parseErrorResponse(response)}`);
    }
    return response.text();
  }

  async function ensureTopPosesPdbText(jobId, name = 'top_poses.pdb') {
    const cache = state.topPosesPdbCache;
    if (cache && cache.jobId === jobId && String(cache.name).toLowerCase() === String(name).toLowerCase()) {
      return cache.text;
    }
    const text = await fetchArtifactText(jobId, name);
    state.topPosesPdbCache = { jobId, name, text };
    return text;
  }

  function setStatus(message, tone = 'info') {
    const node = byId('dockingJobStatus');
    if (!node) return;
    node.textContent = message;
    node.dataset.tone = tone;
    const toastFn = window.toast;
    if (typeof toastFn === 'function' && (tone === 'error' || tone === 'ok')) {
      try {
        toastFn(message, tone === 'ok' ? 'success' : 'error');
      } catch (error) {
        console.warn('commercial bridge toast failed', error);
      }
    }
  }

  function setBusy(busy) {
    const submit = byId('btnDockingSubmit');
    if (submit) submit.disabled = Boolean(busy);
    const cancel = byId('btnDockingCancel');
    if (cancel) cancel.disabled = !state.jobId;
  }

  async function api(path, options = {}) {
    const requestOptions = { ...options, headers: authHeaders(options.headers) };
    const response = await fetch(`${API_BASE}${path}`, requestOptions);
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!response.ok) {
      const detail = responseErrorDetail(response, payload);
      throw new Error(`${response.status} ${detail}`);
    }
    return payload;
  }

  function updateHealthBadge(ok, detail) {
    const badge = byId('dockingHealthBadge');
    if (!badge) return;
    if (ok) {
      const executor = detail.executor_available ? 'executor ready' : 'executor missing';
      const rustCpu = detail.native_rust_cpu === true ? 'Rust CPU: on' : 'Rust CPU: off';
      const rdkit = detail.rdkit_available === true ? 'RDKit: on' : 'RDKit: off';
      const viewerState = detail.viewer_ready === false ? ' · viewer missing' : '';
      const release = detail.release_label || 'v0.8.1-beta';
      const profile = detail.engine_profile || DEFAULT_ENGINE_PROFILE;
      const scorer = detail.scorer_version || 'v2';
      const search = detail.search_engine || 'ils';
      const rescorer = detail.rescorer || 'r35';
      const claimSafe = detail.claim_safe === true ? 'true' : 'false';
      badge.textContent = `API 연결됨 · ${release} (${detail.product_status || 'public_beta'}) · ${profile} · scorer:${scorer} · search:${search} · rescorer:${rescorer} · claim_safe:${claimSafe} · ${detail.backend || 'backend'} · ${executor} · ${rustCpu} · ${rdkit}${viewerState}`;
      badge.dataset.tone = detail.executor_available ? 'ok' : 'warn';
    } else {
      badge.textContent = `API 연결 실패: ${detail.message || detail}`;
      badge.dataset.tone = 'error';
    }
  }

  async function checkHealth() {
    try {
      const health = await api('/api/v1/health');
      state.health = health;
      updateHealthBadge(true, health);
      return health;
    } catch (error) {
      updateHealthBadge(false, error);
      return null;
    }
  }

  function parsePocket() {
    const centerRaw = String(byId('dockingPocketCenter')?.value || '').trim();
    const sizeRaw = String(byId('dockingPocketSize')?.value || '').trim();
    if (!centerRaw && !sizeRaw) return null;
    if (!centerRaw || !sizeRaw) {
      throw new Error('포켓을 쓰려면 center와 size를 함께 입력하세요.');
    }
    const parseTriplet = (raw, label) => {
      const values = raw.split(/[,\s]+/).filter(Boolean).map(Number);
      if (values.length !== 3 || values.some((value) => !Number.isFinite(value))) {
        throw new Error(`포켓 ${label}는 숫자 3개(x,y,z)여야 합니다.`);
      }
      return values;
    };
    const center = parseTriplet(centerRaw, 'center');
    const size = parseTriplet(sizeRaw, 'size');
    if (size.some((value) => value <= 0)) {
      throw new Error('포켓 size는 양수여야 합니다.');
    }
    return { center, size };
  }

  function readConformerCount() {
    const input = byId('dockingConformersInput');
    if (!input) return 8;
    const value = Number(input.value);
    if (!Number.isInteger(value) || value < 1 || value > 16) return 8;
    return value;
  }

  function readEngineProfile() {
    const select = byId('dockingEngineProfile');
    if (!select || typeof select.value !== 'string' || !select.value) {
      return DEFAULT_ENGINE_PROFILE;
    }
    return select.value;
  }

  function summaryRows(summary) {
    const ranking = Array.isArray(summary?.ranking) ? summary.ranking : [];
    return ranking.map((pose, index) => ({
      rank: pose.rank ?? index + 1,
      score: Number(pose.score),
      validity: pose.validity && typeof pose.validity === 'object'
        ? (pose.validity.valid === false ? 'invalid' : 'valid')
        : '-',
      refined: pose.refined === true ? 'yes' : (pose.refined === false ? 'no' : '-'),
    }));
  }

  const SCORE_TERM_LABELS = {
    hbond: 'H-bond',
    h_bond: 'H-bond',
    hbond_score: 'H-bond',
    vdw: 'vdW',
    van_der_waals: 'vdW',
    hydrophobic: 'Hydrophobic',
    hydrophobics: 'Hydrophobic',
    electrostatics: 'Electrostatics',
    electrostatic: 'Electrostatics',
    torsion: 'Torsion',
    torsions: 'Torsion',
    ligand_strain: 'Ligand strain',
    strain: 'Ligand strain',
    total: 'Total',
    total_score: 'Total',
  };
  const SCORE_TERM_ORDER = [
    'hbond', 'h_bond', 'hbond_score', 'vdw', 'van_der_waals', 'hydrophobic',
    'hydrophobics', 'electrostatics', 'electrostatic', 'torsion', 'torsions',
    'ligand_strain', 'strain', 'total', 'total_score',
  ];

  function finiteNumber(value) {
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    if (typeof value === 'string' && value.trim() !== '') {
      const parsed = Number(value);
      return Number.isFinite(parsed) ? parsed : null;
    }
    return null;
  }

  function formatScoreTermValue(value) {
    const numeric = finiteNumber(value);
    if (numeric !== null) return numeric.toFixed(3);
    if (value === null || value === undefined || typeof value === 'object') return '-';
    return String(value);
  }

  function scoreTermEntries(scoreTerms) {
    if (!scoreTerms || typeof scoreTerms !== 'object' || Array.isArray(scoreTerms)) return [];
    const keys = Object.keys(scoreTerms);
    const orderedKeys = [];
    SCORE_TERM_ORDER.forEach((key) => {
      if (Object.prototype.hasOwnProperty.call(scoreTerms, key) && !orderedKeys.includes(key)) {
        orderedKeys.push(key);
      }
    });
    keys.slice().sort().forEach((key) => {
      if (!orderedKeys.includes(key)) orderedKeys.push(key);
    });
    return orderedKeys.map((key) => {
      const normalized = String(key).toLowerCase();
      return {
        key,
        label: SCORE_TERM_LABELS[normalized] || key,
        value: scoreTerms[key],
      };
    });
  }

  function interactionCount(interactions, countKeys, listKeys) {
    for (const key of countKeys) {
      if (interactions[key] !== undefined && interactions[key] !== null) {
        const numeric = finiteNumber(interactions[key]);
        if (numeric !== null) return numeric;
      }
    }
    for (const key of listKeys) {
      if (Array.isArray(interactions[key])) return interactions[key].length;
    }
    return 0;
  }

  function poseForRank(summary, rank) {
    const ranking = Array.isArray(summary?.ranking) ? summary.ranking : [];
    if (!ranking.length) return null;
    const target = ranking.find((pose) => String(pose?.rank ?? '') === String(rank));
    return target || ranking[0];
  }

  function rescoreValue(pose, keys) {
    for (const key of keys) {
      const numeric = finiteNumber(pose?.[key]);
      if (numeric !== null) return numeric;
    }
    return null;
  }

  function appendTopPoseDetails(summary, container, poseOverride = null) {
    const ranking = Array.isArray(summary?.ranking) ? summary.ranking : [];
    const top = poseOverride && typeof poseOverride === 'object' ? poseOverride : ranking[0];
    if (!top || typeof top !== 'object') return;
    const rankLabel = top.rank ?? 1;
    const termEntries = scoreTermEntries(top.score_terms);
    const interactions = top.interactions && typeof top.interactions === 'object'
      && !Array.isArray(top.interactions)
      ? top.interactions
      : null;
    const validityLabel = top.validity && typeof top.validity === 'object'
      ? (top.validity.valid === false ? 'invalid' : 'valid')
      : '-';
    const refinedLabel = top.refined === true ? 'yes' : (top.refined === false ? 'no' : '-');
    const scoreValue = finiteNumber(top.score);
    const r3Score = rescoreValue(top, ['rescorer_r3_score', 'rescore_r3_score', 'r3_score']);
    const r3Delta = rescoreValue(top, ['rescorer_r3_delta', 'rescore_r3_delta']);
    const r2Score = rescoreValue(top, ['rescore_score', 'rescorer_r2_score', 'rescore_r2_score']);
    const r2Delta = rescoreValue(top, ['rescore_delta', 'rescorer_r2_delta']);

    const poseHeading = document.createElement('div');
    poseHeading.className = 'status-banner pose-detail-heading';
    poseHeading.textContent = `selected pose rank ${rankLabel} · score: ${scoreValue !== null ? scoreValue.toFixed(3) : '-'} · validity: ${validityLabel} · refined: ${refinedLabel}`;
    container.appendChild(poseHeading);

    const rescore = document.createElement('div');
    rescore.className = 'docking-pose-rescore';
    let rescoreText = `rescorer_r3_score: ${r3Score !== null ? r3Score.toFixed(3) : '-'}`;
    if (r3Delta !== null) rescoreText += ` (R3 delta: ${r3Delta.toFixed(3)})`;
    if (r2Score !== null) rescoreText += ` · R2 rescore_score: ${r2Score.toFixed(3)}`;
    if (r2Delta !== null) rescoreText += ` (R2 delta: ${r2Delta.toFixed(3)})`;
    rescore.textContent = rescoreText;
    container.appendChild(rescore);

    if (!termEntries.length && !interactions) {
      const empty = document.createElement('div');
      empty.className = 'status-banner muted';
      empty.textContent = `pose rank ${rankLabel}: score_terms/interactions 세부 정보가 없습니다.`;
      container.appendChild(empty);
      return;
    }

    if (termEntries.length) {
      const heading = document.createElement('div');
      heading.className = 'status-banner';
      heading.textContent = `pose score_terms (rank ${rankLabel})`;
      container.appendChild(heading);

      const table = document.createElement('table');
      table.className = 'docking-score-table docking-score-terms';
      const thead = document.createElement('thead');
      const headRow = document.createElement('tr');
      ['term', 'value'].forEach((label) => {
        const cell = document.createElement('th');
        cell.textContent = label;
        headRow.appendChild(cell);
      });
      thead.appendChild(headRow);
      table.appendChild(thead);
      const tbody = document.createElement('tbody');
      termEntries.forEach((entry) => {
        const tr = document.createElement('tr');
        [entry.label, formatScoreTermValue(entry.value)].forEach((value) => {
          const td = document.createElement('td');
          td.textContent = String(value);
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      container.appendChild(table);
    }

    if (!interactions) return;
    const heading = document.createElement('div');
    heading.className = 'status-banner';
    const tier = typeof interactions.evidence_tier === 'string'
      ? ` · ${interactions.evidence_tier}`
      : '';
    const interactionLabel = String(rankLabel) === '1'
      ? 'top pose interactions'
      : `pose rank ${rankLabel} interactions`;
    heading.textContent = `${interactionLabel}${tier}`;
    container.appendChild(heading);

    const hbondCount = interactionCount(interactions, ['hbond_count'], ['hbonds', 'hbond_candidates']);
    const hydrophobicCount = interactionCount(interactions, ['hydrophobic_count'], ['hydrophobic_contacts']);
    const polarCount = interactionCount(
      interactions,
      ['polar_electrostatic_count', 'polar_count'],
      ['polar_electrostatic_contacts'],
    );
    const clashCount = interactionCount(
      interactions,
      ['clash_count', 'steric_clash_count'],
      ['steric_clashes'],
    );
    const countsRow = document.createElement('div');
    countsRow.className = 'docking-interaction-counts';
    countsRow.textContent = `H-bond ${hbondCount} · hydrophobic ${hydrophobicCount} · polar/electrostatic ${polarCount} · clashes ${clashCount}`;
    container.appendChild(countsRow);

    const hbonds = Array.isArray(interactions.hbonds)
      ? interactions.hbonds
      : (Array.isArray(interactions.hbond_candidates) ? interactions.hbond_candidates : []);
    const residueItems = [];
    const seenResidues = new Set();
    hbonds.forEach((contact) => {
      if (!contact || typeof contact !== 'object') return;
      const residue = contact.receptor_residue || contact.residue || '';
      if (!residue || seenResidues.has(residue)) return;
      seenResidues.add(residue);
      const distance = finiteNumber(contact.distance_angstrom);
      residueItems.push(distance !== null
        ? `${residue} (${distance.toFixed(1)} Å)`
        : String(residue));
    });
    if (!residueItems.length && Array.isArray(interactions.key_residues)) {
      interactions.key_residues
        .filter((item) => typeof item === 'string' && item.trim())
        .slice(0, 8)
        .forEach((item) => residueItems.push(item));
    }
    if (residueItems.length) {
      const residues = document.createElement('div');
      residues.className = 'docking-interaction-residues';
      residues.textContent = `H-bond residues: ${residueItems.slice(0, 8).join(', ')}`;
      container.appendChild(residues);
    }

    const note = document.createElement('div');
    note.className = 'status-banner muted';
    note.textContent = 'geometric interaction candidates only (evidence_only); not a validated binding or binding-affinity claim.';
    container.appendChild(note);
  }

  function summaryConformerCount(summary) {
    const candidates = [
      summary?.conformer_count,
      summary?.conformers,
      summary?.conformers?.selected,
      summary?.conformers?.selected_conformer_count,
      summary?.conformers?.conformer_count,
      summary?.conformers?.count,
    ];
    if (Array.isArray(summary?.conformers?.selected)) {
      candidates.push(summary.conformers.selected.length);
    }
    for (const value of candidates) {
      const numeric = finiteNumber(value);
      if (numeric !== null && Number.isInteger(numeric) && numeric >= 1) return numeric;
    }
    return null;
  }

  function summaryScorerBackend(summary) {
    const scoring = summary?.scoring && typeof summary.scoring === 'object' ? summary.scoring : {};
    const charge = scoring.charge_assignment && typeof scoring.charge_assignment === 'object'
      ? scoring.charge_assignment
      : {};
    const candidates = [
      scoring.scorer_backend_active,
      scoring.scorer_backend,
      charge.scorer_backend,
      summary?.scorer_backend_active,
      summary?.scorer_backend,
      summary?.backend?.scoring,
    ];
    for (const value of candidates) {
      if (typeof value === 'string' && value.trim()) return value.trim();
    }
    return null;
  }

  function appendHbondSummary(job, container) {
    const report = job?.hbond_summary;
    if (!report || typeof report !== 'object' || Array.isArray(report)) return;
    const heading = document.createElement('div');
    heading.className = 'status-banner';
    const tier = typeof report.evidence_tier === 'string' && report.evidence_tier
      ? report.evidence_tier
      : 'evidence_only';
    const claimSafe = report.claim_safe === true ? 'true' : 'false';
    heading.textContent = `H-bond summary · ${tier} · claim_safe: ${claimSafe}`;
    container.appendChild(heading);

    const hbondCount = finiteNumber(report.hbond_count);
    const donorCount = finiteNumber(report.donor_count);
    const acceptorCount = finiteNumber(report.acceptor_count);
    const counts = document.createElement('div');
    counts.className = 'docking-interaction-counts';
    let countsText = `H-bond count: ${hbondCount === null ? 'n/a' : String(Math.trunc(hbondCount))}`;
    if (donorCount !== null) countsText += ` · donor sites: ${Math.trunc(donorCount)}`;
    if (acceptorCount !== null) countsText += ` · acceptor sites: ${Math.trunc(acceptorCount)}`;
    counts.textContent = countsText;
    container.appendChild(counts);

    const keyResidues = Array.isArray(report.key_residues)
      ? report.key_residues
        .filter((item) => typeof item === 'string' && item.trim())
        .slice(0, 8)
      : [];
    if (keyResidues.length) {
      const residues = document.createElement('div');
      residues.className = 'docking-interaction-residues';
      residues.textContent = `H-bond key residues: ${keyResidues.join(', ')}`;
      container.appendChild(residues);
    }
    const reason = typeof report.reason_code === 'string' && report.reason_code
      ? ` · reason: ${report.reason_code}`
      : '';
    const note = document.createElement('div');
    note.className = 'status-banner muted';
    note.textContent = `H-bond BackMap geometric diagnostics only (evidence_only, claim_safe=false); not a validated binding or affinity claim.${reason}`;
    container.appendChild(note);
  }

  function renderSummary(job) {
    const container = byId('dockingSummary');
    if (!container) return;
    container.replaceChildren();
    const existingDetail = byId('dockingPoseDetail');
    if (existingDetail) existingDetail.replaceChildren();
    const summary = job?.summary;
    if (!summary) {
      const empty = document.createElement('div');
      empty.className = 'status-banner muted';
      empty.textContent = '잡이 완료되면 점수 요약이 표시됩니다.';
      container.appendChild(empty);
      appendHbondSummary(job, container);
      return;
    }
    const rows = summaryRows(summary);
    const backend = summary.backend;
    const backendLabel = typeof backend === 'string'
      ? backend
      : (backend && typeof backend === 'object' ? (backend.search || backend.scoring || JSON.stringify(backend)) : '-');
    const conformerCount = summaryConformerCount(summary);
    const scorerBackend = summaryScorerBackend(summary);
    const claimSafe = summary.claim_safe === true ? 'true' : 'false';
    const release = summary.release_label || job?.release_label || 'v0.8.1-beta';
    const profile = summary.engine_profile || job?.engine_profile || DEFAULT_ENGINE_PROFILE;
    const scorerVersion = summary.scorer_version || job?.scorer_version || 'v2';
    const searchEngine = summary.search_engine || job?.search_engine || 'ils';
    const rescorer = summary.rescorer || job?.rescorer || 'r35';
    let headerText = `status: ${summary.status ?? '-'} · poses: ${rows.length} · backend: ${backendLabel}`;
    if (conformerCount !== null) headerText += ` · conformers: ${conformerCount}`;
    if (scorerBackend) headerText += ` · scorer: ${scorerBackend}`;
    headerText += ` · ${release} · ${profile} · scorer:${scorerVersion} · search:${searchEngine} · rescorer:${rescorer} · claim_safe:${claimSafe}`;
    const header = document.createElement('div');
    header.className = 'status-banner';
    header.textContent = headerText;
    container.appendChild(header);
    const honesty = document.createElement('div');
    honesty.className = 'status-banner muted';
    honesty.textContent = `Betelgeuze ${release} · ${summary.product_status || job?.product_status || 'public_beta'} · Public Beta · claim_safe=${claimSafe} · geometric/research output only; not a validated binding-affinity claim.`;
    container.appendChild(honesty);

    const selectedRank = resolveSelectedPoseRank(job, rows);
    const table = document.createElement('table');
    table.className = 'docking-score-table pose-ranking-table';
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    ['rank', 'score', 'validity', 'refined'].forEach((label) => {
      const cell = document.createElement('th');
      cell.textContent = label;
      headRow.appendChild(cell);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);
    const tbody = document.createElement('tbody');
    tbody.id = 'dockingRankBody';
    rows.forEach((row) => {
      const tr = document.createElement('tr');
      const isSelected = selectedRank !== null && String(row.rank) === String(selectedRank);
      tr.className = isSelected ? 'pose-rank-row selected' : 'pose-rank-row';
      tr.dataset.rank = String(row.rank);
      tr.tabIndex = 0;
      tr.setAttribute('role', 'button');
      tr.setAttribute('aria-selected', isSelected ? 'true' : 'false');
      tr.title = `Pose rank ${row.rank} 상세 보기`;
      [row.rank, Number.isFinite(row.score) ? row.score.toFixed(3) : '-', row.validity, row.refined]
        .forEach((value) => {
          const td = document.createElement('td');
          td.textContent = String(value);
          tr.appendChild(td);
        });
      const activate = () => {
        selectPoseRank(job, summary, row.rank);
      };
      tr.addEventListener('click', activate);
      tr.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ' || event.key === 'Spacebar') {
          event.preventDefault();
          activate();
        }
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    container.appendChild(table);
    const detail = ensurePoseDetailContainer(container);
    renderPoseDetail(job, summary, selectedRank, detail);
    appendHbondSummary(job, container);
  }

  function ensurePoseDetailContainer(summaryContainer) {
    let detail = byId('dockingPoseDetail');
    if (detail) return detail;
    detail = document.createElement('div');
    detail.id = 'dockingPoseDetail';
    detail.className = 'docking-pose-detail';
    detail.setAttribute('aria-live', 'polite');
    if (summaryContainer) summaryContainer.appendChild(detail);
    return detail;
  }

  function resolveSelectedPoseRank(job, rows) {
    if (!rows.length) return null;
    const jobId = job?.job_id || null;
    if (state.selectedPoseJobId !== jobId) {
      state.selectedPoseJobId = jobId;
      state.selectedPoseRank = rows[0].rank;
    }
    const exists = rows.some((row) => String(row.rank) === String(state.selectedPoseRank));
    if (!exists) state.selectedPoseRank = rows[0].rank;
    return state.selectedPoseRank;
  }

  function renderPoseDetail(job, summary, rank, detailOverride = null) {
    const detail = detailOverride || byId('dockingPoseDetail');
    if (!detail) return;
    detail.replaceChildren();
    const pose = poseForRank(summary, rank);
    if (!pose) return;
    appendTopPoseDetails(summary, detail, pose);
  }

  function selectPoseRank(job, summary, rank) {
    const pose = poseForRank(summary, rank);
    if (!pose) return;
    const resolvedRank = pose.rank ?? rank;
    state.selectedPoseRank = resolvedRank;
    state.selectedPoseJobId = job?.job_id || null;
    const tbody = byId('dockingRankBody');
    if (tbody) {
      Array.from(tbody.querySelectorAll('tr')).forEach((tr) => {
        const selected = String(tr.dataset.rank) === String(resolvedRank);
        tr.classList.toggle('selected', selected);
        tr.setAttribute('aria-selected', selected ? 'true' : 'false');
      });
    }
    renderPoseDetail(job, summary, resolvedRank);
    if (job?.job_id) {
      syncDockingInteractionsForPose(job, summary, resolvedRank).catch((error) => {
        console.warn('docking overlay sync after pose selection failed', error);
      });
    }
  }

  function renderScoreChart(job) {
    const node = byId('dockingScorePlot');
    if (!node || !window.Plotly) return;
    const rows = summaryRows(job?.summary).filter((row) => Number.isFinite(row.score));
    if (!rows.length) {
      window.Plotly.purge(node);
      node.style.display = 'none';
      return;
    }
    node.style.display = 'block';
    const trace = {
      type: 'bar',
      x: rows.map((row) => `pose ${row.rank}`),
      y: rows.map((row) => row.score),
      marker: { color: '#177E89' },
    };
    const layout = {
      margin: { l: 46, r: 8, t: 28, b: 34 },
      title: { text: 'Pose score', font: { size: 12 } },
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      font: { color: '#cbd5e1', size: 10 },
      xaxis: { fixedrange: true },
      yaxis: { fixedrange: true, zeroline: true },
    };
    try {
      window.Plotly.react(node, [trace], layout, { displayModeBar: false, responsive: true });
    } catch (error) {
      console.warn('commercial bridge score plot failed', error);
    }
  }

  async function downloadArtifact(jobId, name) {
    const response = await fetch(artifactUrl(jobId, name), { headers: authHeaders() });
    if (!response.ok) {
      throw new Error(`${response.status} ${await parseErrorResponse(response)}`);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = String(name || 'artifact');
    anchor.rel = 'noopener';
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    try {
      anchor.click();
    } finally {
      anchor.remove();
      setTimeout(() => {
        try {
          URL.revokeObjectURL(objectUrl);
        } catch (error) {
          // Object URL revocation is best-effort cleanup.
        }
      }, 1000);
    }
    return true;
  }

  function renderArtifacts(job) {
    const container = byId('dockingArtifactList');
    if (!container) return;
    container.replaceChildren();
    const primarySdfLabel = container.dataset?.primarySdfLabel || PRIMARY_SDF_DOWNLOAD_LABEL;
    const artifacts = Array.isArray(job?.artifacts) ? job.artifacts : [];
    if (!artifacts.length) {
      const empty = document.createElement('div');
      empty.className = 'status-banner muted';
      empty.textContent = '아직 결과 파일이 없습니다.';
      container.appendChild(empty);
      return;
    }
    artifacts.forEach((name) => {
      const isPrimarySdf = String(name).toLowerCase() === PRIMARY_SDF_ARTIFACT;
      const row = document.createElement('div');
      row.className = isPrimarySdf ? 'docking-artifact-row primary' : 'docking-artifact-row';
      const label = document.createElement('span');
      label.className = 'docking-artifact-label';
      label.textContent = name;
      row.appendChild(label);
      if (/\.(pdb|ent|cif|mmcif|sdf|sd|mol|mol2)$/i.test(name)) {
        const loadButton = document.createElement('button');
        loadButton.type = 'button';
        loadButton.className = 'btn-small docking-artifact-load';
        loadButton.textContent = '뷰어로 로드';
        loadButton.addEventListener('click', () => {
          loadArtifactIntoViewer(job.job_id, name).catch((error) => {
            setStatus(`아티팩트 로드 실패: ${error.message}`, 'error');
          });
        });
        row.appendChild(loadButton);
      }
      if (isPrimarySdf) {
        const sdfButton = document.createElement('button');
        sdfButton.type = 'button';
        sdfButton.className = 'btn-small primary artifact-sdf-download';
        sdfButton.dataset.artifact = name;
        sdfButton.textContent = primarySdfLabel;
        sdfButton.title = 'top_poses.sdf (결합차수·점수 SD 태그 포함) 다운로드';
        sdfButton.addEventListener('click', () => {
          downloadArtifact(job.job_id, name).catch((error) => {
            setStatus(`SDF 다운로드 실패: ${error.message}`, 'error');
          });
        });
        row.appendChild(sdfButton);
      }
      const link = document.createElement('a');
      link.className = 'docking-artifact-link';
      link.href = artifactUrl(job.job_id, name);
      link.textContent = '다운로드';
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.download = String(name || 'artifact');
      link.addEventListener('click', (event) => {
        if (!getApiToken()) return;
        event.preventDefault();
        downloadArtifact(job.job_id, name).catch((error) => {
          setStatus(`다운로드 실패: ${error.message}`, 'error');
        });
      });
      row.appendChild(link);
      container.appendChild(row);
    });
  }

  async function syncDockingInteractionsForPose(job, summary, rank, pdbTextOverride = null) {
    const viewerApi = window.BetelgeuzeViewer;
    if (!viewerApi || typeof viewerApi.setDockingInteractions !== 'function') return false;
    if (!job || !job.job_id) return false;
    if (!state.lastJob || state.lastJob.job_id !== job.job_id) return false;
    const artifacts = Array.isArray(job.artifacts) ? job.artifacts : [];
    const pdbName = artifacts.find((name) => /^top_poses\.pdb$/i.test(name));
    if (job.status !== 'succeeded' || !pdbName) {
      if (typeof viewerApi.clearDockingInteractions === 'function') {
        try { viewerApi.clearDockingInteractions(); } catch (error) {}
      }
      return false;
    }
    const pose = poseForRank(summary, rank)
      || (Array.isArray(summary?.ranking) ? summary.ranking[0] : null);
    if (!pose) {
      if (typeof viewerApi.clearDockingInteractions === 'function') {
        try { viewerApi.clearDockingInteractions(); } catch (error) {}
      }
      return false;
    }
    const requestId = ++state.dockingOverlayRequestId;
    try {
      const pdbText = typeof pdbTextOverride === 'string' && pdbTextOverride
        ? pdbTextOverride
        : await ensureTopPosesPdbText(job.job_id, pdbName);
      if (requestId !== state.dockingOverlayRequestId) return false;
      if (!state.lastJob || state.lastJob.job_id !== job.job_id) return false;
      if (state.compareActive) return false;
      const result = viewerApi.setDockingInteractions({
        jobId: job.job_id,
        poseRank: pose.rank ?? rank ?? 1,
        interactions: pose.interactions && typeof pose.interactions === 'object' ? pose.interactions : {},
        pdbText,
        structureName: pdbName,
        score: pose.score,
        validity: pose.validity,
        refined: pose.refined,
      });
      return Boolean(result?.ok);
    } catch (error) {
      console.warn('docking interaction overlay sync failed', error);
      return false;
    }
  }

  function updateDockingCompareControls(job = state.lastJob) {
    const compareButton = byId('btnDockingCompare');
    const singleButton = byId('btnDockingSingleView');
    const artifacts = Array.isArray(job?.artifacts) ? job.artifacts : [];
    const hasTopPosesPdb = artifacts.some((name) => /^top_poses\.pdb$/i.test(name));
    const succeeded = job?.status === 'succeeded';
    if (compareButton) {
      compareButton.disabled = !(succeeded && hasTopPosesPdb);
    }
    if (singleButton) {
      singleButton.disabled = !(succeeded || state.compareActive);
    }
  }

  function resetViewerForNewJob(job = null) {
    state.topPosesPdbCache = null;
    state.dockingOverlayRequestId += 1;
    state.compareActive = false;
    const viewerApi = window.BetelgeuzeViewer;
    try {
      if (viewerApi && typeof viewerApi.clearDockingInteractions === 'function') {
        viewerApi.clearDockingInteractions();
      }
    } catch (error) {
      console.warn('clear docking interactions failed', error);
    }
    try {
      if (viewerApi && typeof viewerApi.clearCompareSplit === 'function') {
        const pending = viewerApi.clearCompareSplit();
        if (pending && typeof pending.catch === 'function') {
          pending.catch((error) => console.warn('clear compare split failed', error));
        }
      }
    } catch (error) {
      console.warn('clear compare split failed', error);
    }
    updateDockingCompareControls(job);
  }

  async function loadCompareTop1VsTopK(job = state.lastJob) {
    if (!job || !job.job_id) {
      setStatus('비교할 도킹 잡 결과가 없습니다.', 'warn');
      return { ok: false, reason: 'no_job' };
    }
    if (job.status !== 'succeeded') {
      setStatus('도킹 잡이 완료된 뒤 분할 비교를 실행할 수 있습니다.', 'warn');
      return { ok: false, reason: 'job_not_succeeded' };
    }
    const artifacts = Array.isArray(job.artifacts) ? job.artifacts : [];
    const pdbName = artifacts.find((name) => /^top_poses\.pdb$/i.test(name));
    if (!pdbName) {
      setStatus('분할 비교할 top_poses.pdb 아티팩트가 없습니다.', 'warn');
      return { ok: false, reason: 'missing_top_poses_pdb' };
    }
    const viewerApi = window.BetelgeuzeViewer;
    if (!viewerApi || typeof viewerApi.loadCompareSplit !== 'function') {
      setStatus('분할 비교 뷰어 API를 찾을 수 없습니다 (app.js 로드 확인).', 'error');
      return { ok: false, reason: 'missing_compare_api' };
    }
    try {
      const pdbText = await ensureTopPosesPdbText(job.job_id, pdbName);
      const selection = selectCompareModels(pdbText);
      if (!selection) {
        setStatus('top_poses.pdb에서 비교할 포즈 모델을 찾지 못했습니다.', 'warn');
        return { ok: false, reason: 'empty_pdb' };
      }
      state.dockingOverlayRequestId += 1;
      if (typeof viewerApi.clearDockingInteractions === 'function') {
        try { viewerApi.clearDockingInteractions(); } catch (error) {}
      }
      state.compareActive = false;
      const titleA = `Top-1 · model 1/${selection.modelCount}`;
      const titleB = selection.singleModel
        ? `Top-K · model 1/${selection.modelCount} (단일 모델)`
        : `Top-K · model ${selection.modelCount}/${selection.modelCount}`;
      const result = await viewerApi.loadCompareSplit({
        textA: selection.top1,
        textB: selection.topK,
        titleA,
        titleB,
        formatA: 'pdb',
        formatB: 'pdb',
        jobId: job.job_id,
      });
      if (result?.ok) {
        state.compareActive = true;
        if (result.viewerReady === false) {
          setStatus(`Top-1 vs Top-K 분할 비교 레이아웃 준비됨 (models=${selection.modelCount}, Mol* 뷰어 미가용)`, 'warn');
        } else if (selection.singleModel) {
          setStatus('Top-1 vs Top-K 분할 비교 완료 (단일 모델: A/B 동일 포즈)', 'ok');
        } else {
          setStatus(`Top-1 vs Top-K 분할 비교 완료 (models=${selection.modelCount})`, 'ok');
        }
      } else {
        setStatus(`Top-1 vs Top-K 분할 비교 실패: ${result?.reason || 'viewer unavailable'}`, 'warn');
      }
      updateDockingCompareControls(job);
      return result || { ok: false };
    } catch (error) {
      setStatus(`Top-1 vs Top-K 분할 비교 실패: ${error.message}`, 'error');
      updateDockingCompareControls(job);
      return { ok: false, reason: String(error?.message || error) };
    }
  }

  async function restoreDockingSingleView() {
    const job = state.lastJob;
    const viewerApi = window.BetelgeuzeViewer;
    state.dockingOverlayRequestId += 1;
    try {
      if (viewerApi && typeof viewerApi.clearDockingInteractions === 'function') {
        viewerApi.clearDockingInteractions();
      }
    } catch (error) {
      console.warn('clear docking interactions failed', error);
    }
    try {
      if (viewerApi && typeof viewerApi.clearCompareSplit === 'function') {
        await viewerApi.clearCompareSplit();
      }
    } catch (error) {
      console.warn('clear compare split failed', error);
    }
    state.compareActive = false;
    state.dockingOverlayRequestId += 1;
    const artifacts = Array.isArray(job?.artifacts) ? job.artifacts : [];
    const poseName = artifacts.find((name) => /^top_poses\.pdb$/i.test(name))
      || artifacts.find((name) => /^top_poses\.sdf$/i.test(name))
      || artifacts.find((name) => /\.pdb$/i.test(name))
      || artifacts.find((name) => /\.sdf$/i.test(name));
    if (job && job.status === 'succeeded' && poseName) {
      try {
        await loadArtifactIntoViewer(job.job_id, poseName);
      } catch (error) {
        setStatus(`단일 뷰어 복원 실패: ${error.message}`, 'error');
        updateDockingCompareControls(job);
        return { ok: false, reason: String(error?.message || error) };
      }
    } else if (job) {
      await syncDockingInteractionsForPose(job, job.summary, state.selectedPoseRank);
    }
    updateDockingCompareControls(job);
    setStatus('단일 뷰어로 복원했습니다.', 'ok');
    return { ok: true, mode: 'single' };
  }

  function preparationForJob(job) {
    const candidates = [
      job?.preparation,
      job?.summary?.preparation,
      job?.result?.preparation,
      job?.options?.preparation,
      job?.preparation_metadata,
    ];
    for (const candidate of candidates) {
      if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
        return candidate;
      }
    }
    return null;
  }

  function preparationTextList(value) {
    if (value == null || value === '') return '';
    if (Array.isArray(value)) {
      return value
        .map((item) => (item && typeof item === 'object' ? JSON.stringify(item) : String(item)))
        .filter((item) => String(item).trim())
        .join(', ');
    }
    if (typeof value === 'object') {
      try {
        return JSON.stringify(value);
      } catch (error) {
        return String(value);
      }
    }
    return String(value);
  }

  function preparationWarningsText(prep) {
    const parts = [];
    const keys = [
      'salt_warnings',
      'salt_warning',
      'desalt_warnings',
      'tautomer_warnings',
      'tautomer_warning',
      'stereo_warnings',
      'stereo_warning',
      'warnings',
      'warning',
      'warnings_list',
    ];
    for (const key of keys) {
      if (prep[key] == null) continue;
      const text = preparationTextList(prep[key]);
      if (text) parts.push(`${key.replace(/_/g, ' ')}: ${text}`);
    }
    return parts.length ? parts.join(' · ') : 'none';
  }

  function appendPreparationLine(parent, text, className = '') {
    const line = document.createElement('div');
    if (className) line.className = className;
    line.textContent = text;
    parent.appendChild(line);
    return line;
  }

  function renderPreparation2D(container, prep, preparedSmiles, formalCharge, formula) {
    if (!container) return;
    container.replaceChildren();
    const ns = 'http://www.w3.org/2000/svg';
    let svg = null;
    try {
      svg = document.createElementNS(ns, 'svg');
    } catch (error) {
      svg = null;
    }
    if (svg) {
      svg.setAttribute('viewBox', '0 0 320 104');
      svg.setAttribute('width', '100%');
      svg.setAttribute('height', '104');
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', 'prepared ligand schematic');
      const box = document.createElementNS(ns, 'rect');
      box.setAttribute('x', '2');
      box.setAttribute('y', '2');
      box.setAttribute('width', '316');
      box.setAttribute('height', '100');
      box.setAttribute('rx', '12');
      box.setAttribute('class', 'smiles-2d-box');
      svg.appendChild(box);
      const ring = document.createElementNS(ns, 'polygon');
      ring.setAttribute('points', '46,32 68,20 90,32 90,58 68,70 46,58');
      ring.setAttribute('class', 'smiles-2d-ring');
      svg.appendChild(ring);
      const inner = document.createElementNS(ns, 'polygon');
      inner.setAttribute('points', '52,36 68,27 84,36 84,54 68,63 52,54');
      inner.setAttribute('class', 'smiles-2d-ring-inner');
      svg.appendChild(inner);
      const chain = document.createElementNS(ns, 'polyline');
      chain.setAttribute('points', '90,45 122,45 140,28 170,28');
      chain.setAttribute('class', 'smiles-2d-chain');
      svg.appendChild(chain);
      const label = document.createElementNS(ns, 'text');
      label.setAttribute('x', '184');
      label.setAttribute('y', '33');
      label.setAttribute('class', 'smiles-2d-label');
      const shortSmiles = preparedSmiles.length > 22
        ? `${preparedSmiles.slice(0, 21)}…`
        : (preparedSmiles || '-');
      label.textContent = shortSmiles;
      svg.appendChild(label);
      const badge = document.createElementNS(ns, 'text');
      badge.setAttribute('x', '110');
      badge.setAttribute('y', '82');
      badge.setAttribute('class', 'smiles-2d-badge');
      badge.textContent = `formula ${formula || '-'} · charge ${formalCharge}`;
      svg.appendChild(badge);
      container.appendChild(svg);
    }
    const schematic = document.createElement('div');
    schematic.className = 'docking-smiles-2d-note';
    schematic.textContent = '내장 2D 스키매틱 미리보기 (RDKit JS 미사용; 정확한 화학 구조도 아님) · prepared_smiles 표시';
    container.appendChild(schematic);
  }

  function renderPreparation(job) {
    const statusNode = byId('dockingSmilesPrepStatus');
    const canvasNode = byId('dockingSmiles2D');
    if (!statusNode && !canvasNode) return null;
    const prep = preparationForJob(job);
    if (!prep) {
      if (statusNode) {
        statusNode.className = 'status-banner muted';
        statusNode.textContent = job
          ? '이 잡에는 SMILES 준비 메타데이터가 없습니다 (파일 ligand 입력 또는 준비 전).'
          : 'SMILES를 입력하면 파일 업로드 대신 pH 7.4 휴리스틱으로 준비합니다.';
      }
      if (canvasNode) canvasNode.replaceChildren();
      return null;
    }
    const statusValue = prep.status ?? prep.preparation_status ?? prep.status_code ?? 'reported';
    const preparedSmiles = String(prep.prepared_smiles ?? prep.canonical_smiles ?? prep.smiles ?? '');
    const formalCharge = prep.formal_charge ?? prep.net_formal_charge ?? prep.charge ?? '-';
    const ph = prep.ph ?? prep.prepare_ph ?? prep.requested_ph ?? 7.4;
    const policy = prep.protonation_policy ?? prep.policy ?? 'unknown';
    const rules = preparationTextList(prep.rules_applied ?? prep.applied_rules ?? prep.rules);
    const warningsText = preparationWarningsText(prep);
    const formula = String(prep.formula ?? prep.molecular_formula ?? prep.formula_hill ?? '');
    const claimSafe = prep.claim_safe === true ? 'true' : 'false';
    const calibrated = prep.calibrated === true ? 'true' : 'false';
    const scientificallyValidated = prep.scientifically_validated === true ? 'true' : 'false';
    if (statusNode) {
      statusNode.className = 'status-banner docking-smiles-prep-details';
      statusNode.replaceChildren();
      appendPreparationLine(statusNode, `SMILES 준비: ${statusValue} · pH ${ph} · policy ${policy}`);
      appendPreparationLine(statusNode, `prepared_smiles: ${preparedSmiles || '-'}`);
      appendPreparationLine(statusNode, `formal_charge: ${formalCharge}`);
      appendPreparationLine(statusNode, `rules_applied: ${rules || 'none'}`);
      appendPreparationLine(statusNode, `warnings: ${warningsText}`);
      appendPreparationLine(
        statusNode,
        `claim_safe=${claimSafe} · calibrated=${calibrated} · scientifically_validated=${scientificallyValidated} · 비보정 연구용 준비(검증된 결합 친화력 주장 아님)`,
        'muted',
      );
      const artifacts = Array.isArray(job?.artifacts) ? job.artifacts : [];
      const preparedArtifact = artifacts.find((name) => /^prepared_ligand\.sdf$/i.test(String(name))) || 'prepared_ligand.sdf';
      if (job?.job_id) {
        const linkLine = document.createElement('div');
        linkLine.className = 'docking-preparation-artifact';
        const link = document.createElement('a');
        link.href = artifactUrl(job.job_id, preparedArtifact);
        link.textContent = `prepared_ligand.sdf 다운로드 (${preparedArtifact})`;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.download = preparedArtifact;
        link.addEventListener('click', (event) => {
          if (!getApiToken()) return;
          event.preventDefault();
          downloadArtifact(job.job_id, preparedArtifact).catch((error) => {
            setStatus(`prepared_ligand.sdf 다운로드 실패: ${error.message}`, 'error');
          });
        });
        linkLine.appendChild(link);
        statusNode.appendChild(linkLine);
      }
    }
    if (canvasNode) {
      renderPreparation2D(canvasNode, prep, preparedSmiles, formalCharge, formula);
      const preparedBadge = document.createElement('div');
      preparedBadge.className = 'docking-smiles-badge';
      preparedBadge.textContent = `formula: ${formula || '-'} · formal_charge: ${formalCharge} · policy: ${policy}`;
      canvasNode.appendChild(preparedBadge);
    }
    return prep;
  }

  function resetPreparationUi() {
    const statusNode = byId('dockingSmilesPrepStatus');
    const canvasNode = byId('dockingSmiles2D');
    if (statusNode) {
      statusNode.className = 'status-banner muted';
      statusNode.textContent = '새 도킹 잡: SMILES 준비 정보 없음 (파일 ligand 또는 준비 대기).';
    }
    if (canvasNode) canvasNode.replaceChildren();
  }

  function updateSmilesModeHint() {
    const smilesInput = byId('dockingLigandSmiles');
    const statusNode = byId('dockingSmilesPrepStatus');
    if (!smilesInput || !statusNode) return;
    if (preparationForJob(state.lastJob)) return;
    const active = String(smilesInput.value || '').trim().length > 0;
    const policy = byId('dockingPreparePh74')?.checked ? 'ph74_heuristic' : 'off';
    statusNode.className = 'status-banner muted';
    statusNode.textContent = active
      ? `SMILES 모드 활성화: prepare_ph 7.4 · protonation_policy=${policy} (비보정 연구용)`
      : 'SMILES를 입력하면 파일 업로드 대신 pH 7.4 휴리스틱으로 준비합니다.';
  }

  function renderJob(job) {
    state.lastJob = job;
    state.jobId = job?.job_id || null;
    const incomingJobId = job?.job_id || null;
    const isNewJob = incomingJobId !== state.selectedPoseJobId;
    if (isNewJob) {
      state.selectedPoseJobId = incomingJobId;
      state.selectedPoseRank = 1;
      resetViewerForNewJob(job);
      resetPreparationUi();
    }
    const jobNode = byId('dockingJobId');
    if (jobNode) jobNode.textContent = job?.job_id ? `job: ${job.job_id}` : 'job: -';
    const statusNode = byId('dockingJobStatus');
    if (statusNode && job?.status && job.progress?.terminal) {
      statusNode.textContent = `status: ${job.status}`;
      statusNode.dataset.tone = job.status === 'succeeded' ? 'ok' : (job.status === 'failed' ? 'error' : 'warn');
    } else if (statusNode && job?.status) {
      statusNode.textContent = `status: ${job.status} (${job.progress?.stage || '-'})`;
      statusNode.dataset.tone = 'info';
    }
    renderSummary(job);
    renderScoreChart(job);
    renderArtifacts(job);
    renderPreparation(job);
    updateDockingCompareControls(job);
    if (job?.status === 'succeeded') {
      syncDockingInteractionsForPose(job, job.summary, state.selectedPoseRank).catch((error) => {
        console.warn('docking overlay sync after job render failed', error);
      });
    }
    setBusy(false);
  }

  async function loadArtifactIntoViewer(jobId, name, preloadedText = null) {
    if (state.compareActive) {
      state.compareActive = false;
      const viewerApi = window.BetelgeuzeViewer;
      try {
        if (viewerApi && typeof viewerApi.clearCompareSplit === 'function') {
          await viewerApi.clearCompareSplit();
        }
      } catch (error) {
        console.warn('clear compare split before artifact load failed', error);
      }
    }
    const text = typeof preloadedText === 'string'
      ? preloadedText
      : await fetchArtifactText(jobId, name);
    const lower = String(name).toLowerCase();
    const format = /\.(cif|mmcif)$/.test(lower)
      ? 'mmcif'
      : (/\.(sdf|sd|mol)$/.test(lower) ? 'sdf' : (/\.mol2$/.test(lower) ? 'mol2' : 'pdb'));
    const loader = window.loadStructureTextIntoViewer;
    if (typeof loader !== 'function') {
      setStatus('Mol* 뷰어 로더를 찾을 수 없습니다 (app.js 로드 확인).', 'error');
      return;
    }
    await loader(text, format);
    setStatus(`뷰어에 ${name} 로드를 완료했습니다.`, 'ok');
    triggerBindingFocus();
    if (/^top_poses\.pdb$/i.test(String(name))) {
      state.topPosesPdbCache = { jobId, name, text };
      const job = state.lastJob && state.lastJob.job_id === jobId ? state.lastJob : null;
      if (job) {
        await syncDockingInteractionsForPose(job, job.summary, state.selectedPoseRank, text);
      }
    } else if (/\.(pdb|ent|cif|mmcif|sdf|sd|mol|mol2)$/i.test(String(name))) {
      const viewerApi = window.BetelgeuzeViewer;
      if (viewerApi && typeof viewerApi.clearDockingInteractions === 'function') {
        try { viewerApi.clearDockingInteractions(); } catch (error) {}
      }
    }
  }

  function triggerBindingFocus() {
    try {
      const button = byId('btnFocusBinding');
      if (!button || button.disabled) return false;
      if (typeof button.click === 'function') {
        button.click();
        return true;
      }
      if (typeof button.dispatchEvent === 'function') {
        const event = typeof MouseEvent === 'function'
          ? new MouseEvent('click', { bubbles: true, cancelable: true })
          : new Event('click', { bubbles: true, cancelable: true });
        button.dispatchEvent(event);
        return true;
      }
    } catch (error) {
      console.warn('commercial bridge binding focus trigger failed', error);
    }
    return false;
  }

  async function loadResult(job) {
    if (!job || !job.job_id) return;
    if (!state.lastJob || state.lastJob.job_id !== job.job_id) {
      state.lastJob = job;
      state.jobId = job.job_id;
    }
    updateDockingCompareControls(job);
    const artifacts = Array.isArray(job.artifacts) ? job.artifacts : [];
    const poseName = artifacts.find((name) => /^top_poses\.pdb$/i.test(name))
      || artifacts.find((name) => /^top_poses\.sdf$/i.test(name))
      || artifacts.find((name) => /\.pdb$/i.test(name))
      || artifacts.find((name) => /\.sdf$/i.test(name));
    if (!poseName) {
      setStatus('결과에 로드할 포즈 구조 파일(top_poses.pdb 등)이 없습니다.', 'warn');
      return;
    }
    try {
      await loadArtifactIntoViewer(job.job_id, poseName);
      if (job.status === 'succeeded') {
        await syncDockingInteractionsForPose(job, job.summary, state.selectedPoseRank);
      }
    } catch (error) {
      setStatus(`결과 구조 로드 실패: ${error.message}`, 'error');
    }
  }

  async function waitForJob(jobId) {
    if (state.timer) {
      clearTimeout(state.timer);
      state.timer = null;
    }
    while (state.jobId === jobId) {
      let job;
      try {
        job = await api(`/api/v1/docking/jobs/${encodeURIComponent(jobId)}`);
      } catch (error) {
        setStatus(`상태 조회 실패: ${error.message}`, 'error');
        return;
      }
      renderJob(job);
      if (job.progress?.terminal) {
        if (job.status === 'succeeded') {
          setStatus('도킹 완료. 결과를 뷰어로 불러옵니다.', 'ok');
          await loadResult(job);
        } else if (job.status === 'failed') {
          setStatus(`도킹 실패: ${job.error || '알 수 없는 오류'}`, 'error');
        } else {
          setStatus('도킹 잡이 취소되었습니다.', 'warn');
        }
        return;
      }
      await new Promise((resolve) => {
        state.timer = setTimeout(resolve, POLL_MS);
      });
    }
  }

  async function submitJob() {
    const receptorInput = byId('dockingReceptorInput');
    const receptorCifInput = byId('dockingReceptorCifInput');
    const ligandInput = byId('dockingLigandInput');
    const smilesInput = byId('dockingLigandSmiles');
    const phToggle = byId('dockingPreparePh74');
    const receptorCif = receptorCifInput?.files?.[0] || null;
    const receptor = receptorCif || receptorInput?.files?.[0] || null;
    const ligand = ligandInput?.files?.[0];
    const smilesText = String(smilesInput?.value || '').trim();
    const useSmiles = smilesText.length > 0;
    if (!receptor || (!useSmiles && !ligand)) {
      setStatus(
        useSmiles
          ? 'receptor 파일을 선택하세요 (SMILES 모드는 ligand 파일이 필요하지 않습니다).'
          : 'receptor와 ligand 파일을 모두 선택하세요.',
        'warn',
      );
      return;
    }
    let pocket;
    try {
      pocket = parsePocket();
    } catch (error) {
      setStatus(error.message, 'warn');
      return;
    }
    let receptorContent;
    let ligandContent;
    try {
      receptorContent = await receptor.text();
      if (!useSmiles) {
        ligandContent = await ligand.text();
      }
    } catch (error) {
      setStatus(`파일 읽기 실패: ${error.message}`, 'error');
      return;
    }
    const payload = {
      receptor: { filename: receptor.name, content: receptorContent },
    };
    if (useSmiles) {
      payload.ligand_smiles = smilesText;
      payload.prepare_ph = 7.4;
      payload.protonation_policy = phToggle && phToggle.checked ? 'ph74_heuristic' : 'off';
      setStatus(
        `SMILES 준비 요청: pH 7.4 · policy=${payload.protonation_policy} (비보정 연구용)`,
        'info',
      );
    } else {
      payload.ligand = { filename: ligand.name, content: ligandContent };
    }
    if (pocket) payload.pocket = pocket;
    payload.max_conformers = readConformerCount();
    payload.engine_profile = readEngineProfile();

    setBusy(true);
    setStatus('도킹 잡을 제출하는 중...', 'info');
    try {
      const job = await api('/api/v1/docking/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.jobId = job.job_id;
      renderJob(job);
      if (job.progress?.terminal) {
        await waitForJob(job.job_id);
      } else {
        setStatus(`잡 제출 완료: ${job.job_id}`, 'info');
        await waitForJob(job.job_id);
      }
    } catch (error) {
      setStatus(`제출 실패: ${error.message}`, 'error');
      setBusy(false);
    }
  }

  async function cancelJob() {
    if (!state.jobId) {
      setStatus('취소할 잡이 없습니다.', 'warn');
      return;
    }
    try {
      const job = await api(`/api/v1/docking/jobs/${encodeURIComponent(state.jobId)}/cancel`, { method: 'POST' });
      renderJob(job);
      setStatus(`잡 취소 요청 처리됨: ${job.status}`, job.status === 'cancelled' ? 'warn' : 'info');
    } catch (error) {
      setStatus(`취소 실패: ${error.message}`, 'error');
    }
  }

  function initApiToken() {
    const input = byId('dockingApiToken');
    const stored = state.apiToken || readSessionToken();
    state.apiToken = stored;
    if (!input) return;
    if (stored && !input.value) input.value = stored;
    const sync = () => {
      const token = String(input.value || '').trim();
      state.apiToken = token;
      persistSessionToken(token);
    };
    input.addEventListener('input', sync);
    input.addEventListener('change', sync);
    sync();
  }

  function init() {
    initApiToken();
    byId('dockingLigandSmiles')?.addEventListener('input', updateSmilesModeHint);
    byId('dockingPreparePh74')?.addEventListener('change', updateSmilesModeHint);
    const submit = byId('btnDockingSubmit');
    if (!submit) return;
    submit.addEventListener('click', submitJob);
    byId('btnDockingCompare')?.addEventListener('click', () => {
      loadCompareTop1VsTopK(state.lastJob).catch((error) => {
        setStatus(`Top-1 vs Top-K 분할 비교 실패: ${error.message}`, 'error');
      });
    });
    byId('btnDockingSingleView')?.addEventListener('click', () => {
      restoreDockingSingleView().catch((error) => {
        setStatus(`단일 뷰어 복원 실패: ${error.message}`, 'error');
      });
    });
    byId('btnDockingCancel')?.addEventListener('click', cancelJob);
    byId('btnDockingRefresh')?.addEventListener('click', () => {
      checkHealth();
      if (state.jobId) {
        waitForJob(state.jobId).catch((error) => setStatus(error.message, 'error'));
      }
    });
    setBusy(false);
    checkHealth();
  }

  window.CommercialBridge = {
    apiBase: API_BASE,
    checkHealth,
    submitJob,
    cancelJob,
    loadResult,
    loadArtifactIntoViewer,
    downloadArtifact,
    authHeaders,
    getApiToken,
    triggerBindingFocus,
    selectPoseRank,
    loadCompareTop1VsTopK,
    restoreDockingSingleView,
    splitPdbModels,
    selectCompareModels,
    syncDockingInteractionsForPose,
    renderPreparation,
    resetPreparationUi,
    getLastJob: () => state.lastJob,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
