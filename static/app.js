/* 林地外业调查 — 前端主逻辑（在线优先 + 轨迹本机缓存）
 *
 * 路由： #/  项目列表  →  #/project/<id> 小班列表  →  #/sub/<id> 录入/拍照/轨迹
 * 录入： 小班号之后的表头字段逐行渲染，输入即校验、停顿 1.2s 自动保存 + 底部「保存录入」
 * 拍照： 原生相机 / capture 输入 → 压缩水印(EXIF 优先) → 上传服务器（服务器转存 COS）
 * 轨迹： watchPosition 按「轨迹采样间隔」节流 → 每 5 点自动 PUT 上传，断网本机缓存
 */
const $ = (selector) => document.querySelector(selector);
const BASE = (document.querySelector('meta[name="out-base"]')?.content || '').replace(/\/+$/, '');
const url = (path) => `${BASE}${path.startsWith('/') ? path : `/${path}`}`;
const state = {
  me: null, projects: [], project: null, detail: null, subIds: [],
  filters: { township: '', village: '', search: '' },
  saveTimer: null, saving: false, dirty: false, toastTimer: null,
  map: null, polyline: null, markers: [], trackPoints: [], watchId: null,
  recording: false, lastTrackAt: 0, trackDirty: false,
};

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}
function formatDate(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false });
}
function hhmmss(date = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}`;
}
function toast(message, error = false) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.toggle('error', error);
  node.classList.remove('hidden');
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => node.classList.add('hidden'), 3600);
}
async function api(path, options = {}) {
  const response = await fetch(url(path), options);
  const type = response.headers.get('content-type') || '';
  const payload = type.includes('application/json') ? await response.json() : null;
  if (response.status === 401) {
    showLogin(payload?.login_url);
    throw new Error(payload?.error || '登录已过期，请重新登录');
  }
  if (!response.ok) throw new Error(payload?.error || `请求失败（${response.status}）`);
  return payload;
}
function showLogin(loginUrlFromServer) {
  const link = $('#loginLink');
  if (link) link.href = OutAuthUrls.loginUrl(loginUrlFromServer, BASE);
  $('#loginMask').classList.remove('hidden');
  $('#currentUser').classList.add('hidden');
  $('#adminLink').classList.add('hidden');
  $('#logoutButton').classList.add('hidden');
}
function hideLogin() { $('#loginMask').classList.add('hidden'); }
function updateTopbar() {
  const me = state.me;
  if (!me?.user) return showLogin();
  $('#currentUser').textContent = me.user;
  $('#currentUser').classList.remove('hidden');
  $('#logoutButton').classList.remove('hidden');
  $('#adminLink').classList.toggle('hidden', me.role !== 'admin');
  $('#adminTip').classList.toggle('hidden', me.role !== 'admin');
  if (me.role === 'admin') {
    const adminHref = OutAuthUrls.authUrl(`${BASE}/admin/`, BASE);
    if ($('#adminLink')) $('#adminLink').href = adminHref;
    if ($('#adminTipLink')) $('#adminTipLink').href = adminHref;
  }
}
function showView(name) {
  ['projectsView', 'listView', 'detailView'].forEach((id) => {
    $(`#${id}`).classList.toggle('hidden', id !== `${name}View`);
  });
  $('#backButton').classList.toggle('hidden', name === 'projects');
  $('#saveStatus').classList.toggle('hidden', name !== 'detail');
  window.scrollTo(0, 0);
}
function navigate(path) {
  if (location.hash === path) handleRoute();
  else location.hash = path;
}
function setSaveStatus(text, kind = '') {
  const node = $('#saveStatus');
  node.textContent = text;
  node.classList.remove('hidden');
  node.className = `save-status ${kind}`;
}
function setBottomStatus(text, kind = '') {
  const node = $('#bottomStatus');
  node.textContent = text;
  node.className = `bottom-status ${kind}`;
}

/* ── 项目列表 ───────────────────────────────────────────── */
async function loadProjects() {
  showView('projects');
  $('#pageSubtitle').textContent = '调查项目';
  try {
    const data = await api('/api/projects');
    state.projects = data.projects || [];
    renderProjects();
  } catch (error) { toast(error.message, true); }
}
function renderProjects() {
  $('#projectCount').textContent = `${state.projects.length} 个项目`;
  const list = $('#projectList');
  if (!state.projects.length) {
    list.innerHTML = '<div class="empty-state">还没有调查项目。管理员请在「管理」后台上传 Excel 调查表。</div>';
    return;
  }
  list.innerHTML = state.projects.map((project) => `
    <button class="project-item" type="button" data-project-id="${project.id}">
      <span class="file-icon">XLSX</span>
      <span class="project-info">
        <strong>${escapeHtml(project.filename)}</strong>
        <span>${project.subcompartment_count} 个小班 · ${project.photo_count} 张照片（已上云 ${project.photo_cos_count}） · ${formatDate(project.uploaded_at)}</span>
      </span>
      <span class="open-label">进入项目 →</span>
    </button>`).join('');
  list.querySelectorAll('[data-project-id]').forEach((button) => {
    button.addEventListener('click', () => navigate(`#/project/${button.dataset.projectId}`));
  });
}

/* ── 小班列表 ───────────────────────────────────────────── */
async function loadProject(projectId) {
  showView('list');
  $('#pageSubtitle').textContent = '小班列表';
  try {
    const project = await api(`/api/projects/${projectId}`);
    state.project = project;
    state.subIds = (project.subcompartments || []).map((item) => item.id);
    state.filters = { township: '', village: '', search: '' };
    $('#projectTitle').textContent = project.filename;
    const params = project.params || {};
    $('#projectMeta').textContent = `${project.subcompartment_count} 个小班 · 唯一ID列 ${project.id_column}`
      + `${project.fid_auto ? '（底表无 FID 列，已自动生成 FID 并保留小班号）' : ''} · 项目名「${params.项目名称 || '林地外业调查'}」`;
    $('#exportAll').href = url(`/api/projects/${projectId}/export.xlsx`);
    $('#exportShp').href = url(`/api/projects/${projectId}/export.shp.zip`);
    populateFilters();
    renderSubcompartments();
  } catch (error) {
    toast(error.message, true);
    navigate('#/');
  }
}
function colByKey(key) {
  return (state.project?.columns || []).find((column) => column.key === key);
}
function setOptions(selector, values, selected, allLabel) {
  const uniq = [...new Set(values.filter((v) => v !== null && v !== undefined && String(v) !== ''))]
    .sort((a, b) => String(a).localeCompare(String(b), 'zh-CN', { numeric: true }));
  const select = $(selector);
  select.innerHTML = `<option value="">${allLabel}</option>`
    + uniq.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
  select.value = uniq.includes(selected) ? selected : '';
  return select.value;
}
function fieldValue(row, column) {
  return (row.fields || {})[column.name] ?? '';
}
function populateFilters() {
  const rows = state.project?.subcompartments || [];
  const townCol = colByKey('township');
  const villageCol = colByKey('village');
  state.filters.township = townCol
    ? setOptions('#filterTownship', rows.map((r) => fieldValue(r, townCol)), state.filters.township, '全部乡镇') : '';
  const villageRows = townCol && state.filters.township
    ? rows.filter((r) => String(fieldValue(r, townCol)) === state.filters.township) : rows;
  state.filters.village = villageCol
    ? setOptions('#filterVillage', villageRows.map((r) => fieldValue(r, villageCol)), state.filters.village, '全部村') : '';
}
function matchingRows() {
  const rows = state.project?.subcompartments || [];
  const townCol = colByKey('township');
  const villageCol = colByKey('village');
  const query = state.filters.search.trim().toLowerCase();
  return rows.filter((row) => {
    if (townCol && state.filters.township && String(fieldValue(row, townCol)) !== state.filters.township) return false;
    if (villageCol && state.filters.village && String(fieldValue(row, villageCol)) !== state.filters.village) return false;
    if (query) {
      const hay = `${row.uid || ''} ${row.natural_key || ''} ${Object.values(row.fields || {}).join(' ')}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });
}
function renderSubcompartments() {
  const rows = matchingRows();
  const project = state.project;
  const hidden = new Set(project.params?.['不显示列'] || []);
  $('#filterCount').textContent = `匹配 ${rows.length} / ${project.subcompartments.length} 个小班`;
  $('#emptySubcompartments').classList.toggle('hidden', rows.length > 0);
  const dataCols = (project.columns || []).filter((column) => {
    if (hidden.has(column.name)) return false;
    if (!project.fid_auto && column.name === project.id_column) return false;
    return true;
  });
  const head = [`<th class="primary-col">${escapeHtml(project.id_column)}</th>`]
    .concat(dataCols.map((column) => `<th>${escapeHtml(column.name)}</th>`))
    .concat(['<th>录入进度</th>', '<th>照片</th>', '<th>轨迹</th>']);
  $('#subcompartmentHead').innerHTML = `<tr>${head.join('')}</tr>`;
  $('#subcompartmentRows').innerHTML = rows.map((row) => {
    const cells = [`<td class="primary-col"><button class="sub-link" type="button" data-sub-id="${row.id}">${escapeHtml(row.uid)}</button></td>`];
    dataCols.forEach((column) => {
      const value = fieldValue(row, column);
      cells.push(`<td>${value === '' || value === null || value === undefined ? '—' : escapeHtml(value)}</td>`);
    });
    cells.push(`<td><span class="status-pill ${row.filled_count >= row.editable_total && row.editable_total ? 'done' : ''}">已填 ${row.filled_count}/${row.editable_total}${row.overridden_count ? ` · 录入 ${row.overridden_count}` : ''}</span></td>`);
    cells.push(`<td><span class="status-pill ${row.photo_count && row.photo_cos_count === row.photo_count ? 'done' : ''}">${row.photo_count} 张${row.photo_count ? `（云 ${row.photo_cos_count}）` : ''}</span></td>`);
    cells.push(`<td><span class="status-pill ${row.track_points ? 'done' : ''}">${row.track_points ? `${row.track_points} 点 · ${(row.track_distance / 1000).toFixed(2)} km` : '无轨迹'}</span></td>`);
    return `<tr data-sub-row="${row.id}">${cells.join('')}</tr>`;
  }).join('');
  $('#subcompartmentRows').querySelectorAll('[data-sub-row]').forEach((tr) => {
    tr.style.cursor = 'pointer';
    tr.addEventListener('click', () => navigate(`#/sub/${tr.dataset.subRow}`));
  });
}

/* ── 小班详情：录入表单 ─────────────────────────────────── */
function editableColumns() {
  return (state.detail?.columns || []).filter((column) => column.editable);
}
function validateFieldClient(column, raw) {
  const value = String(raw ?? '').trim();
  if (value === '') return { ok: true, msg: '' };
  if (value.length > (column.max_len || 200)) return { ok: false, msg: `最多 ${column.max_len} 个字符` };
  if (column.type === 'number' || column.type === 'integer') {
    if (!/^-?\d+(?:\.\d+)?$/.test(value)) return { ok: false, msg: '请输入数字' };
    const num = Number(value);
    if (!Number.isFinite(num)) return { ok: false, msg: '请输入有效数字' };
    if (column.min !== null && column.min !== undefined && num < column.min) return { ok: false, msg: `不能小于 ${column.min}` };
    if (column.max !== null && column.max !== undefined && num > column.max) return { ok: false, msg: `不能大于 ${column.max}` };
    if (column.type === 'integer' && !Number.isInteger(num)) return { ok: false, msg: '必须为整数' };
    if (column.type === 'number' && column.decimals !== null && column.decimals !== undefined) {
      const decimals = (value.split('.')[1] || '').length;
      if (decimals > column.decimals) return { ok: false, msg: `最多 ${column.decimals} 位小数` };
    }
    return { ok: true, msg: '' };
  }
  if (column.type === 'composition') {
    if (/\d/.test(value)) {
      const re = /(\d+(?:\.\d+)?)\s*([^\d\s,，、;；/／|]+)/g;
      let match; let total = 0; let consumed = ''; let count = 0;
      while ((match = re.exec(value)) !== null) {
        total += Number(match[1]);
        consumed += match[0];
        count += 1;
      }
      const stripped = value.replace(/[\s,，、;；/／|]/g, '');
      const compact = consumed.replace(/[\s,，、;；/／|]/g, '');
      if (!count || stripped !== compact) return { ok: false, msg: '格式应为「系数+树种」，如 7杉木3柳杉' };
      if (Math.abs(total - 10) > 1e-6) return { ok: false, msg: `系数合计必须为 10（当前 ${Number(total.toFixed(2))}）` };
      return { ok: true, msg: '' };
    }
    return { ok: true, msg: '' };
  }
  return { ok: true, msg: '' };
}
function suggestionList(column) {
  let list = [...(column.suggestions || [])];
  if (column.key === 'dominant_species') {
    for (const name of (state.detail?.params?.调查树种 || [])) if (!list.includes(name)) list.push(name);
    for (const row of (state.project?.subcompartments || [])) {
      const value = String((row.fields || {})[column.name] || '').trim();
      if (value && !list.includes(value) && list.length < 14) list.push(value);
    }
  }
  return list.slice(0, 12);
}
function renderEntryForm() {
  const detail = state.detail;
  const columns = editableColumns();
  const format = detail.params?.格式 || '';
  const box = $('#entryForm');
  box.innerHTML = columns.map((column, index) => {
    const value = detail.fields?.[column.name] ?? '';
    const isOverride = Object.prototype.hasOwnProperty.call(detail.overrides || {}, column.name);
    const src = isOverride ? ['override', '已录入'] : (String(value).trim() !== '' ? ['base', '底表'] : ['empty', '待填']);
    const inputMode = column.type === 'integer' ? 'numeric' : (column.type === 'number' ? 'decimal' : (column.type === 'composition' ? 'text' : 'text'));
    const suggestions = suggestionList(column);
    const placeholder = suggestions.length ? `选择或输入，如 ${suggestions[0]}`
      : (column.type === 'composition' ? '如 7杉木3柳杉' : (column.type === 'number' || column.type === 'integer' ? '选填数字' : '选填'));
    const chips = suggestions.length
      ? `<div class="field-suggest" data-suggest-for="${index}">${suggestions.map((name) => `<button type="button" class="suggest-chip" data-fill="${escapeHtml(name)}">${escapeHtml(name)}</button>`).join('')}</div>`
      : '';
    return `<label class="field-card" data-field-index="${index}" data-field-name="${escapeHtml(column.name)}">
        <span class="field-head">
          <span class="field-title"><span class="field-no">${String(index + 1).padStart(2, '0')}</span>${escapeHtml(column.name)}</span>
          <span class="field-src ${src[0]}">${src[1]}</span>
        </span>
        <input class="field-input" type="text" inputmode="${inputMode}" autocomplete="off"
          data-name="${escapeHtml(column.name)}" value="${escapeHtml(value ?? '')}"
          placeholder="${escapeHtml(placeholder)}" aria-label="${escapeHtml(column.name)}">
        <span class="field-hint">${escapeHtml(column.hint || '')}${column.key === 'composition' ? '；系数合计须为 10' : ''}</span>
        ${chips}
        <span class="field-error hidden"></span>
      </label>`;
  }).join('');

  box.querySelectorAll('.field-input').forEach((input) => {
    input.addEventListener('input', () => onFieldInput(input));
    input.addEventListener('blur', () => { validateFieldInput(input, true); });
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        const inputs = [...box.querySelectorAll('.field-input')];
        const next = inputs[inputs.indexOf(input) + 1];
        if (next) next.focus(); else input.blur();
      }
    });
  });
  box.querySelectorAll('[data-fill]').forEach((chip) => {
    chip.addEventListener('click', () => {
      const card = chip.closest('.field-card');
      const input = card.querySelector('.field-input');
      const column = columns[Number(card.dataset.fieldIndex)];
      const value = chip.dataset.fill;
      if (column.key === 'composition' && input.value.trim()) {
        input.value = `${input.value.trim()} ${value}`;
      } else {
        input.value = value;
      }
      onFieldInput(input);
      input.focus();
    });
  });
}
function validateFieldInput(input, announce = false) {
  const card = input.closest('.field-card');
  const column = editableColumns()[Number(card.dataset.fieldIndex)];
  const result = validateFieldClient(column, input.value);
  const errorNode = card.querySelector('.field-error');
  card.classList.toggle('invalid', !result.ok);
  errorNode.classList.toggle('hidden', result.ok);
  errorNode.textContent = result.ok ? '' : result.msg;
  if (!result.ok && announce) input.focus();
  return result.ok;
}
function currentSourceTag(input) {
  const card = input.closest('.field-card');
  const name = input.dataset.name;
  const tag = card.querySelector('.field-src');
  const value = input.value.trim();
  const isOverride = Object.prototype.hasOwnProperty.call(state.detail?.overrides || {}, name);
  if (isOverride) {
    tag.className = 'field-src override'; tag.textContent = '已录入';
  } else if (value !== '') {
    tag.className = 'field-src base'; tag.textContent = '底表';
  } else {
    tag.className = 'field-src empty'; tag.textContent = '待填';
  }
}
function onFieldInput(input) {
  validateFieldInput(input, false);
  currentSourceTag(input);
  state.dirty = true;
  setSaveStatus('待保存…', 'saving');
  setBottomStatus('有未保存的修改', 'dirty');
  updateProgressFromInputs();
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => saveSurvey(false), 1200);
}
function updateProgressFromInputs() {
  const inputs = [...document.querySelectorAll('#entryForm .field-input')];
  const total = inputs.length;
  const filled = inputs.filter((input) => input.value.trim() !== '').length;
  $('#progressText').textContent = `已填 ${filled}/${total}`;
  $('#progressBar').style.width = `${total ? Math.round((filled / total) * 100) : 0}%`;
}
function updateProgress() {
  const detail = state.detail;
  const total = detail.editable_total || 0;
  $('#progressText').textContent = `已填 ${detail.filled_count}/${total}`;
  $('#progressBar').style.width = `${total ? Math.round((detail.filled_count / total) * 100) : 0}%`;
}
function collectFields() {
  const fields = {};
  document.querySelectorAll('#entryForm .field-input').forEach((input) => {
    fields[input.dataset.name] = input.value.trim();
  });
  return fields;
}
function validateAllFields() {
  let ok = true; let firstBad = null;
  document.querySelectorAll('#entryForm .field-input').forEach((input) => {
    if (!validateFieldInput(input, false)) { ok = false; if (!firstBad) firstBad = input; }
  });
  if (firstBad) firstBad.scrollIntoView({ block: 'center', behavior: 'smooth' });
  return ok;
}
async function saveSurvey(notify = true) {
  const detail = state.detail;
  if (!detail) return false;
  clearTimeout(state.saveTimer); state.saveTimer = null;
  if (!validateAllFields()) {
    setBottomStatus('有字段未通过校验，请先修正', 'error');
    setSaveStatus('校验未通过', 'error');
    if (notify) toast('有字段未通过校验', true);
    return false;
  }
  if (state.saving) return false;
  state.saving = true;
  $('#saveButton').disabled = true;
  setSaveStatus('正在保存…', 'saving');
  setBottomStatus('正在保存上传…');
  const fields = collectFields();
  try {
    const data = await api(`/api/subcompartments/${detail.id}/survey`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fields }),
    });
    state.detail = data;
    state.dirty = false;
    detail.overrides = data.overrides;
    detail.fields = data.fields;
    detail.filled_count = data.filled_count;
    detail.updated_at = data.updated_at;
    detail.updated_by = data.updated_by;
    document.querySelectorAll('#entryForm .field-input').forEach((input) => {
      const name = input.dataset.name;
      if (Object.prototype.hasOwnProperty.call(fields, name) && String(fields[name]) === String(input.value.trim())) {
        currentSourceTag(input);
      }
    });
    updateProgress();
    const stamp = hhmmss();
    setSaveStatus(`已保存 ${stamp}`, '');
    setBottomStatus(`已保存并上传 ${stamp}`);
    if (state.project) {
      const row = (state.project.subcompartments || []).find((item) => item.id === data.id);
      if (row) {
        row.fields = data.fields; row.overrides = data.overrides;
        row.filled_count = data.filled_count; row.overridden_count = Object.keys(data.overrides || {}).length;
        row.updated_at = data.updated_at; row.updated_by = data.updated_by;
      }
    }
    if (notify) toast('录入已保存');
    return true;
  } catch (error) {
    setSaveStatus('保存失败', 'error');
    setBottomStatus(`保存失败：${error.message}`, 'error');
    if (notify) toast(`保存失败：${error.message}`, true);
    return false;
  } finally {
    state.saving = false;
    $('#saveButton').disabled = false;
  }
}

/* ── 详情加载与渲染 ─────────────────────────────────────── */
async function ensureSubOrder(projectId) {
  if (state.subIds.length && state.project?.id === projectId) return;
  try {
    const project = await api(`/api/projects/${projectId}`);
    state.project = project;
    state.subIds = (project.subcompartments || []).map((item) => item.id);
  } catch (_) { state.subIds = []; }
}
async function loadDetail(subId) {
  showView('detail');
  $('#pageSubtitle').textContent = '小班录入';
  try {
    const detail = await api(`/api/subcompartments/${subId}`);
    state.detail = detail;
    state.dirty = false;
    await ensureSubOrder(detail.project_id);
    renderDetail();
    initTrackMap();
  } catch (error) {
    toast(error.message, true);
    if (state.project) navigate(`#/project/${state.project.id}`); else navigate('#/');
  }
}
function renderDetail() {
  const detail = state.detail;
  const kf = detail.key_fields || {};
  const crumbs = [kf.county, kf.township, kf.village, kf.group].filter(Boolean).join(' · ');
  $('#subcompartmentTitle').textContent = detail.natural_key || kf.number || detail.uid;
  $('#uidChip').textContent = `${detail.id_column}：${detail.uid}`;
  $('#subcompartmentMeta').textContent = crumbs
    + (detail.updated_at ? ` · 最近保存 ${formatDate(detail.updated_at)}${detail.updated_by ? `（${detail.updated_by}）` : ''}` : '');
  $('#uidLabel').textContent = `${detail.editable_total} 项字段`;
  const params = detail.params || {};
  $('#photoCard').classList.toggle('hidden', params.has_photo === false);
  const ctx = PhotoTpl.context(params, kf, new Date());
  $('#photoHint').textContent = `现拍现传：压缩到最长边 ${params.压缩最长边 || 1440}px、质量 ${params.压缩质量 ?? 0.8}，`
    + `水印后上传；相册/归档目录 ${PhotoTpl.albumSubdir(params, ctx)}/，服务器转存 COS（前缀 out-survey/）。`;
  const gap = Number(params.轨迹采样间隔) || 5;
  $('#trackGap').textContent = gap;
  const ruleHint = `在小班号之后按表头逐行录入：共 ${detail.editable_total} 项，输入即校验，停顿 1.2 秒自动保存；留空表示清除录入值（回退到底表值）。`;
  $('#ruleNotice').textContent = ruleHint;
  renderEntryForm();
  updateProgress();
  renderPhotos();
  applyTrackFromDetail();
  updateNavButtons();
  setSaveStatus('', '');
  setBottomStatus(state.dirty ? '有未保存的修改' : '尚未修改', state.dirty ? 'dirty' : '');
  $('#saveStatus').classList.toggle('hidden', true);
}
let ruleHint = '';
function updateNavButtons() {
  const idx = state.subIds.indexOf(state.detail?.id);
  $('#prevSub').disabled = idx <= 0;
  $('#nextSub').disabled = idx < 0 || idx >= state.subIds.length - 1;
  if (state.subIds.length > 1 && idx >= 0) {
    $('#prevSub').textContent = '上一个小班';
    $('#nextSub').textContent = `下一个小班 (${idx + 2}/${state.subIds.length})`;
  } else {
    $('#prevSub').textContent = '上一个小班';
    $('#nextSub').textContent = '下一个小班';
  }
}
async function gotoSub(offset) {
  const idx = state.subIds.indexOf(state.detail?.id);
  const target = state.subIds[idx + offset];
  if (!target) return;
  if (state.dirty || state.saveTimer) { const ok = await saveSurvey(false); if (!ok) return; }
  stopTracking(true);
  navigate(`#/sub/${target}`);
}

/* ── 地图与轨迹（参考 exp-survey：Esri World Imagery + Leaflet）──── */
function trackOnline() { return navigator.onLine !== false; }
function trackCacheKey(subId) { return `out_track_${subId}`; }
function readTrackCache(subId) {
  try { return JSON.parse(localStorage.getItem(trackCacheKey(subId)) || '[]'); } catch (_) { return []; }
}
function writeTrackCache(subId, points) {
  try { localStorage.setItem(trackCacheKey(subId), JSON.stringify(points)); } catch (_) {}
}
function clearTrackCache(subId) {
  try { localStorage.removeItem(trackCacheKey(subId)); } catch (_) {}
}
function initTrackMap() {
  if (typeof L === 'undefined') return;
  if (state.map) { state.map.remove(); state.map = null; }
  const el = $('#trackMap');
  if (!el || el.offsetParent === null) return;
  state.map = L.map('trackMap', { zoomControl: true, attributionControl: true }).setView([24.4, 102.5], 10);
  if (trackOnline()) {
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: 'Esri World Imagery',
    }).addTo(state.map);
  }
  state.polyline = L.polyline([], { color: '#36e27d', weight: 4, opacity: .95 }).addTo(state.map);
  setTimeout(() => state.map?.invalidateSize(), 120);
  if (state.detail) updateTrackUI(true);
}
function trackDistance(points = state.trackPoints) {
  let total = 0;
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1], b = points[i];
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
    const value = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    total += 6371000 * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
  }
  return total;
}
function updateTrackUI(fit = false) {
  if (!state.detail) return;
  const points = state.trackPoints;
  $('#trackPoints').textContent = points.length;
  $('#trackDistance').textContent = (trackDistance() / 1000).toFixed(2);
  const badge = $('#trackBadge');
  badge.textContent = state.recording ? '记录中' : (state.trackDirty ? '待上传' : (points.length ? '已上传' : '未记录'));
  badge.classList.toggle('active', state.recording);
  const btn = $('#toggleTrack');
  btn.textContent = state.recording ? '停止并上传' : (points.length ? '继续记录' : '开始记录');
  btn.classList.toggle('recording', state.recording);
  const link = $('#exportTrack');
  link.classList.toggle('disabled', !points.length);
  link.setAttribute('aria-disabled', points.length ? 'false' : 'true');
  link.href = points.length ? url(`/api/subcompartments/${state.detail.id}/track.gpx`) : '#';
  if (state.polyline && state.map) {
    const latLngs = points.map((p) => [p.lat, p.lng]);
    state.polyline.setLatLngs(latLngs);
    state.markers.forEach((m) => m.remove());
    state.markers = [];
    if (latLngs.length) {
      state.markers.push(L.marker(latLngs[0], { icon: L.divIcon({ className: '', html: '<span class="track-marker">起</span>', iconSize: [22, 22] }) }).addTo(state.map));
      if (latLngs.length > 1) {
        state.markers.push(L.marker(latLngs[latLngs.length - 1], { icon: L.divIcon({ className: '', html: '<span class="track-marker end">终</span>', iconSize: [22, 22] }) }).addTo(state.map));
      }
      if (fit) state.map.fitBounds(state.polyline.getBounds(), { padding: [26, 26], maxZoom: 18 });
    }
  }
}
function applyTrackFromDetail() {
  const detail = state.detail;
  const server = (detail.track || []).slice();
  const cached = readTrackCache(detail.id);
  if (cached.length > server.length) {
    state.trackPoints = cached;
    state.trackDirty = true;
    $('#trackStatus').textContent = `已恢复本机缓存的 ${cached.length} 个未上传轨迹点，请点「保存并上传轨迹」。`;
  } else {
    state.trackPoints = server;
    state.trackDirty = false;
    if (cached.length) clearTrackCache(detail.id);
    const gap = detail.params?.轨迹采样间隔 || 5;
    $('#trackStatus').textContent = trackOnline()
      ? `卫星底图需要网络；每 ${gap} 秒取一个定位点，每 5 个点自动上传。`
      : '当前离线：卫星底图不可用，轨迹点会先存本机并自动缓存，联网后点保存并上传。';
  }
  state.lastTrackAt = 0;
  updateTrackUI(true);
}
function addTrackPoint(position) {
  if (!state.detail) return;
  const gap = (Number(state.detail.params?.轨迹采样间隔) || 5) * 1000;
  const now = Date.now();
  if (state.lastTrackAt && now - state.lastTrackAt < gap) return;
  state.lastTrackAt = now;
  const point = {
    lat: position.coords.latitude, lng: position.coords.longitude,
    timestamp: position.timestamp || now, accuracy: position.coords.accuracy ?? null,
  };
  const previous = state.trackPoints[state.trackPoints.length - 1];
  if (previous && previous.timestamp === point.timestamp) return;
  state.trackPoints.push(point);
  state.trackDirty = true;
  writeTrackCache(state.detail.id, state.trackPoints);
  $('#trackAccuracy').textContent = point.accuracy ? `定位精度 ±${Math.round(point.accuracy)} m` : '定位已更新';
  updateTrackUI(state.trackPoints.length === 1);
  if (state.map && state.trackPoints.length > 1) state.map.panTo([point.lat, point.lng], { animate: true });
  if (state.trackPoints.length % 5 === 0) saveTrack(false, true);
}
function startTracking() {
  if (!navigator.geolocation) { toast('当前浏览器不支持定位', true); return; }
  state.recording = true;
  $('#trackStatus').textContent = '正在获取卫星定位，请保持页面开启并允许定位权限。';
  state.watchId = navigator.geolocation.watchPosition(addTrackPoint, (error) => {
    $('#trackStatus').textContent = `定位失败：${error.message}`;
    toast(`定位失败：${error.message}`, true);
  }, { enableHighAccuracy: true, maximumAge: 1000, timeout: 15000 });
  updateTrackUI();
}
function stopTracking(save = true) {
  if (state.watchId !== null && navigator.geolocation) navigator.geolocation.clearWatch(state.watchId);
  state.watchId = null;
  state.lastTrackAt = 0;
  const wasRecording = state.recording;
  state.recording = false;
  if (state.detail) {
    updateTrackUI();
    if (save && (wasRecording || state.trackPoints.length) && (wasRecording || state.trackDirty)) saveTrack(true);
  }
}
async function saveTrack(notify = true, silent = false) {
  const detail = state.detail;
  if (!detail) return false;
  if (!silent) $('#trackStatus').textContent = '正在保存并上传轨迹…';
  const subId = detail.id;
  try {
    const data = await api(`/api/subcompartments/${subId}/track`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ points: state.trackPoints }),
    });
    if (state.detail?.id !== subId) return true;
    detail.track = data.points;
    detail.track_points = data.points.length;
    detail.track_distance = data.distance;
    detail.track_updated_at = data.track_updated_at;
    detail.revision = data.revision;
    const row = (state.project?.subcompartments || []).find((item) => item.id === subId);
    if (row) { row.track_points = data.points.length; row.track_distance = data.distance; }
    state.trackDirty = false;
    clearTrackCache(subId);
    updateTrackUI();
    const text = `轨迹已保存并上传：${data.points.length} 个点，${(data.distance / 1000).toFixed(2)} km。`;
    $('#trackStatus').textContent = text;
    if (notify) toast('卫星轨迹已上传');
    return true;
  } catch (error) {
    if (state.detail?.id === subId) {
      $('#trackStatus').textContent = `轨迹上传失败（点位已缓存在本机，可重试）：${error.message}`;
      writeTrackCache(subId, state.trackPoints);
    }
    if (notify) toast(`轨迹上传失败：${error.message}`, true);
    return false;
  }
}

/* ── 照片：EXIF / 压缩 / 水印 / 拍照上传 ────────────────── */
function isNativeApp() {
  return !!(window.Capacitor && typeof window.Capacitor.isNativePlatform === 'function' && window.Capacitor.isNativePlatform());
}
function nativePlugin() {
  const plugins = window.Capacitor && window.Capacitor.Plugins;
  return (plugins && plugins.AppPermissions) || null;
}
function blobToDataUrl(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}
function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}
function dataUrlToBlob(dataUrl) {
  const [head, body] = String(dataUrl).split(',');
  const mime = (head.match(/data:([^;]+)/) || [])[1] || 'image/jpeg';
  const binary = atob(body || '');
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}
async function photoExif(file) {
  try {
    if (!(window.piexif && window.PhotoExif && file)) return null;
    if (!/jpe?g/i.test(file.type || file.name || '')) return null;
    return PhotoExif.exifOfDataUrl(await blobToDataUrl(file), window.piexif);
  } catch (_) { return null; }
}
async function keepExif(original, blob) {
  try {
    if (!(window.piexif && window.PhotoExif && original)) return blob;
    if (!/jpe?g/i.test(original.type || original.name || '')) return blob;
    const url = PhotoExif.preserveExifDataUrl(
      await blobToDataUrl(original), await blobToDataUrl(blob), window.piexif);
    return dataUrlToBlob(url);
  } catch (_) { return blob; }
}
async function imageSource(file) {
  if ('createImageBitmap' in window) {
    try { return await createImageBitmap(file, { imageOrientation: 'from-image' }); } catch (_) {}
  }
  const objectUrl = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = objectUrl;
    await image.decode();
    return image;
  } finally { setTimeout(() => URL.revokeObjectURL(objectUrl), 10000); }
}
async function getPosition() {
  return new Promise((resolve) => {
    if (!navigator.geolocation) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy }),
      () => resolve(null),
      { enableHighAccuracy: true, timeout: 3500, maximumAge: 60000 },
    );
  });
}
async function compressPhoto(file, ctx, coordinates) {
  const params = state.detail?.params || {};
  const maxEdge = Number(params.压缩最长边) || 1440;
  const quality = Math.min(1, Math.max(0.3, Number(params.压缩质量) || 0.8));
  const source = await imageSource(file);
  const width = source.width || source.naturalWidth;
  const height = source.height || source.naturalHeight;
  const scale = Math.min(1, maxEdge / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext('2d');
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  if (source.close) source.close();
  const lines = PhotoTpl.watermarkLines(params, ctx, coordinates);
  if (lines.length) {
    let fontSize = Math.max(18, Math.round(canvas.width / 34));
    let lineHeight = Math.round(fontSize * 1.45);
    let padX = Math.round(fontSize * 0.7);
    let padY = Math.round(fontSize * 0.5);
    let margin = Math.round(fontSize * 0.55);
    const maxHeight = canvas.height * 0.55;
    let boxHeight = lines.length * lineHeight + padY * 2;
    if (boxHeight > maxHeight) {
      const ratio = maxHeight / boxHeight;
      fontSize = Math.max(14, Math.round(fontSize * ratio));
      lineHeight = Math.round(fontSize * 1.45);
      padX = Math.round(fontSize * 0.7); padY = Math.round(fontSize * 0.5);
      margin = Math.round(fontSize * 0.55);
      boxHeight = lines.length * lineHeight + padY * 2;
    }
    context.font = `${fontSize}px system-ui,'PingFang SC','Microsoft YaHei',sans-serif`;
    context.textAlign = 'left'; context.textBaseline = 'bottom';
    let textWidth = 0;
    for (const line of lines) textWidth = Math.max(textWidth, context.measureText(line).width);
    const boxWidth = Math.max(Math.round(canvas.width * 0.3),
      Math.min(canvas.width - margin * 2, Math.ceil(textWidth) + padX * 2));
    const boxX = margin;
    const boxY = Math.max(margin, canvas.height - boxHeight - margin);
    const radius = Math.round(fontSize * 0.35);
    context.fillStyle = 'rgba(255,255,255,.62)';
    context.beginPath();
    context.moveTo(boxX + radius, boxY);
    context.lineTo(boxX + boxWidth - radius, boxY);
    context.quadraticCurveTo(boxX + boxWidth, boxY, boxX + boxWidth, boxY + radius);
    context.lineTo(boxX + boxWidth, boxY + boxHeight - radius);
    context.quadraticCurveTo(boxX + boxWidth, boxY + boxHeight, boxX + boxWidth - radius, boxY + boxHeight);
    context.lineTo(boxX + radius, boxY + boxHeight);
    context.quadraticCurveTo(boxX, boxY + boxHeight, boxX, boxY + boxHeight - radius);
    context.lineTo(boxX, boxY + radius);
    context.quadraticCurveTo(boxX, boxY, boxX + radius, boxY);
    context.closePath();
    context.fill();
    context.fillStyle = '#111';
    for (let i = lines.length - 1; i >= 0; i -= 1) {
      const y = boxY + boxHeight - padY - (lines.length - 1 - i) * lineHeight;
      context.fillText(lines[i], boxX + padX, y);
    }
  }
  return new Promise((resolve, reject) => canvas.toBlob(
    (blob) => (blob ? resolve(blob) : reject(new Error('图片编码失败'))), 'image/jpeg', quality));
}
function renderPhotos() {
  const box = $('#photoList');
  const photos = state.detail?.photos || [];
  if (!photos.length) {
    box.innerHTML = '<div class="photo-empty">还没有照片；点「拍照并上传」现拍一张（仅相机，不提供相册旧图）。</div>';
    return;
  }
  const labels = { cos_ok: '已上云', local: '仅本地', cos_failed: '上云失败' };
  box.innerHTML = photos.map((photo) => `
    <div class="photo-item">
      <a href="${url(`/${photo.url}`)}" target="_blank" rel="noopener">
        <img src="${url(`/${photo.url}`)}" alt="${escapeHtml(photo.filename)}" loading="lazy">
      </a>
      <div class="photo-meta">
        <strong>${escapeHtml(photo.filename)}</strong>
        <span>${escapeHtml((photo.taken_at || photo.created_at || '').replace('T', ' '))}${photo.lat != null && photo.lng != null ? ` · ${Number(photo.lat).toFixed(5)}, ${Number(photo.lng).toFixed(5)}` : ''}</span>
        <span class="photo-state ${photo.cos_state}" title="${escapeHtml(photo.cos_error || photo.cos_key || '')}">${labels[photo.cos_state] || photo.cos_state}</span>
        ${photo.cos_error ? `<span>${escapeHtml(photo.cos_error)}</span>` : ''}
      </div>
    </div>`).join('');
}
async function saveAlbum(blob, filename, subdir) {
  const plugin = nativePlugin();
  if (isNativeApp()) {
    if (!plugin || typeof plugin.savePhoto !== 'function') throw new Error('当前 App 版本不支持存相册，请升级 APK');
    await plugin.savePhoto({ base64: await blobToBase64(blob), name: filename, subdir });
    return '已存相册';
  }
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  return '已下载到本机';
}
async function handlePhoto(file) {
  if (!file || !state.detail) return;
  if (!file.type.startsWith('image/')) { toast('请用相机拍照（不支持从相册选旧图）', true); return; }
  const detail = state.detail;
  const subId = detail.id;
  const params = detail.params || {};
  $('#photoStatus').textContent = '正在读取 EXIF 与定位…';
  $('#takePhoto').disabled = true;
  try {
    const meta = await photoExif(file);
    const position = await getPosition();
    const lat = meta?.lat != null ? meta.lat : position?.lat;
    const lng = meta?.lng != null ? meta.lng : position?.lng;
    const accuracy = position?.accuracy ?? null;
    const coordinates = lat != null && lng != null ? `${Number(lat).toFixed(5)}, ${Number(lng).toFixed(5)}` : '';
    const moment = (meta && meta.takenAt) ? meta.takenAt : new Date();
    const ctx = PhotoTpl.context(params, detail.key_fields || {}, moment);
    $('#photoStatus').textContent = '正在压缩并加水印…';
    const blob = await keepExif(file, await compressPhoto(file, ctx, coordinates));
    const fallbackName = `${PhotoTpl.photoName(params, ctx)}.jpg`;
    const fallbackSubdir = PhotoTpl.albumSubdir(params, ctx);
    const form = new FormData();
    form.append('file', blob, fallbackName);
    form.append('ts', String(moment.getTime()));
    form.append('original_size', String(file.size));
    if (lat != null && lng != null) { form.append('lat', String(lat)); form.append('lng', String(lng)); }
    if (accuracy != null) form.append('accuracy', String(accuracy));
    $('#photoStatus').textContent = '正在上传到服务器（并转存 COS）…';
    let uploaded = null; let uploadError = '';
    try {
      uploaded = await api(`/api/subcompartments/${subId}/photos`, { method: 'POST', body: form });
    } catch (error) { uploadError = error.message; }
    const filename = uploaded?.filename || fallbackName;
    const subdir = uploaded?.subdir || fallbackSubdir;
    let albumMsg = '';
    try { albumMsg = await saveAlbum(blob, filename, subdir); } catch (error) { albumMsg = `存相册失败：${error.message}`; }
    if (uploaded && state.detail?.id === subId) {
      state.detail.photos = [uploaded.photo, ...(state.detail.photos || [])];
      state.detail.photo_count = state.detail.photos.length;
      if (state.project) {
        const row = (state.project.subcompartments || []).find((item) => item.id === subId);
        if (row) { row.photo_count += 1; if (uploaded.photo.cos_ok) row.photo_cos_count += 1; }
      }
      renderPhotos();
      const stateText = uploaded.cos_state === 'cos_ok' ? '已上云 COS'
        : (uploaded.cos_state === 'cos_failed' ? `上云失败（${uploaded.cos_error || '可稍后后台重试'}）` : '仅本地');
      $('#photoStatus').textContent = `上传成功 · ${Math.round(blob.size / 1024)} KB · ${albumMsg} · ${stateText}`;
      toast(uploaded.cos_state === 'cos_ok' ? '照片已上传并上云' : '照片已上传（COS 未成功，见状态）');
    } else {
      $('#photoStatus').textContent = `${albumMsg}；但上传服务器失败：${uploadError}`;
      toast(`照片已存本机但上传失败：${uploadError}`, true);
    }
  } catch (error) {
    $('#photoStatus').textContent = error.message;
    toast(`拍照失败：${error.message}`, true);
  } finally {
    $('#takePhoto').disabled = false;
    $('#photoInput').value = '';
  }
}
function withTimeout(promise, ms, message) {
  return Promise.race([promise, new Promise((_, reject) => setTimeout(() => reject(new Error(message)), ms))]);
}
async function photoFromPath(path, plugin) {
  if (!path) throw new Error('相机没有返回照片');
  let blob = null;
  if (plugin && typeof plugin.readPhoto === 'function') {
    try {
      const raw = await plugin.readPhoto({ path });
      const base64 = String((raw && raw.base64) || '');
      if (base64) blob = dataUrlToBlob(`data:image/jpeg;base64,${base64}`);
    } catch (_) { blob = null; }
  }
  if (!blob) {
    try {
      const src = window.Capacitor.convertFileSrc ? window.Capacitor.convertFileSrc(path) : path;
      const candidate = await (await fetch(src)).blob();
      if (candidate.size > 0 && (!candidate.type || candidate.type.startsWith('image/'))) blob = candidate;
    } catch (_) {}
  }
  if (!blob || !blob.size) throw new Error('读取相机照片失败');
  return new File([blob], String(path).split('/').pop() || 'capture.jpg', { type: 'image/jpeg' });
}
async function nativeCapture() {
  const plugin = nativePlugin();
  if (!isNativeApp() || !plugin || typeof plugin.takePhoto !== 'function') return null;
  let shot = null;
  try {
    shot = await withTimeout(plugin.takePhoto({}), 150000, '相机没有返回结果');
  } catch (error) {
    try {
      const last = await plugin.getLastPhoto({ consume: false });
      if (last && last.path) shot = last; else throw error;
    } catch (_) { throw error; }
  }
  if (!shot || !shot.path) throw new Error('相机没有返回照片');
  if (typeof plugin.clearLastPhoto === 'function') { try { await plugin.clearLastPhoto(); } catch (_) {} }
  const file = await photoFromPath(shot.path, plugin);
  if (typeof plugin.removeCacheFile === 'function') { try { await plugin.removeCacheFile({ path: shot.path }); } catch (_) {} }
  return file;
}
const PENDING_CAPTURE_KEY = 'out_pending_capture';
const PENDING_CAPTURE_MS = 15 * 60 * 1000;
async function startPhoto() {
  if (!state.detail) return;
  const plugin = nativePlugin();
  if (isNativeApp() && plugin && typeof plugin.takePhoto === 'function') {
    try { localStorage.setItem(PENDING_CAPTURE_KEY, JSON.stringify({ subId: state.detail.id, at: Date.now() })); } catch (_) {}
    $('#takePhoto').disabled = true;
    $('#photoStatus').textContent = '正在打开相机…';
    try {
      const file = await nativeCapture();
      if (file) await handlePhoto(file);
    } catch (error) {
      $('#photoStatus').textContent = error.message;
      toast(`相机启动失败：${error.message}`, true);
    } finally {
      $('#takePhoto').disabled = false;
      try { localStorage.removeItem(PENDING_CAPTURE_KEY); } catch (_) {}
    }
    return;
  }
  $('#photoInput').click();
}
async function resumePendingCapture() {
  let pending = null;
  try { pending = JSON.parse(localStorage.getItem(PENDING_CAPTURE_KEY) || 'null'); } catch (_) {}
  if (!pending || !isNativeApp()) return;
  if (Date.now() - (pending.at || 0) > PENDING_CAPTURE_MS) {
    try { localStorage.removeItem(PENDING_CAPTURE_KEY); } catch (_) {}
    return;
  }
  const plugin = nativePlugin();
  if (!plugin || typeof plugin.getLastPhoto !== 'function') return;
  try {
    const shot = await plugin.getLastPhoto({ consume: false });
    if (!shot || !shot.path) return;
    try { await plugin.clearLastPhoto(); } catch (_) {}
    try { localStorage.removeItem(PENDING_CAPTURE_KEY); } catch (_) {}
    if (!state.detail || state.detail.id !== pending.subId) {
      navigate(`#/sub/${pending.subId}`);
      for (let i = 0; i < 50; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 120));
        if (state.detail && state.detail.id === pending.subId) break;
      }
    }
    if (!state.detail || state.detail.id !== pending.subId) return;
    toast('正在补存刚才拍摄的照片…');
    const file = await photoFromPath(shot.path, plugin);
    await handlePhoto(file);
    if (typeof plugin.removeCacheFile === 'function') { try { await plugin.removeCacheFile({ path: shot.path }); } catch (_) {} }
  } catch (_) {}
}

/* ── 事件绑定与路由 ─────────────────────────────────────── */
async function leaveDetail() {
  if (!state.detail) return true;
  if (state.dirty || state.saveTimer) {
    const ok = await saveSurvey(false);
    if (!ok && !window.confirm('当前录入未通过校验/未保存，确定离开？')) return false;
  }
  if (state.recording) stopTracking(true);
  else if (state.trackDirty) saveTrack(false, true);
  return true;
}
async function handleRoute() {
  const hash = location.hash || '#/';
  const projectMatch = hash.match(/^#\/project\/([a-f0-9]+)$/);
  const subMatch = hash.match(/^#\/sub\/(\d+)$/);
  if (state.detail && !(subMatch && Number(subMatch[1]) === state.detail.id)) {
    if (state.recording) stopTracking(true);
    else if (state.watchId !== null) stopTracking(false);
  }
  if (subMatch) { await loadDetail(subMatch[1]); return; }
  if (state.detail) {
    stopTracking(false);
    state.detail = null; state.trackPoints = []; state.trackDirty = false;
  }
  if (projectMatch) await loadProject(projectMatch[1]);
  else await loadProjects();
}
$('#backButton').addEventListener('click', async () => {
  if (state.detail) {
    const ok = await leaveDetail();
    if (!ok) return;
    const projectId = state.detail.project_id;
    state.detail = null;
    navigate(projectId ? `#/project/${projectId}` : '#/');
  } else if (state.project) {
    state.project = null;
    navigate('#/');
  } else navigate('#/');
});
$('#logoutButton').addEventListener('click', async () => {
  try {
    const data = await api('/api/logout', { method: 'POST' });
    location.href = OutAuthUrls.authUrl(data.logout_url || '/forest/logout', BASE);
  } catch (error) { location.href = OutAuthUrls.authUrl('/forest/logout', BASE); }
});
$('#filterTownship').addEventListener('change', (event) => {
  state.filters.township = event.target.value;
  populateFilters();
  renderSubcompartments();
});
$('#filterVillage').addEventListener('change', (event) => {
  state.filters.village = event.target.value;
  renderSubcompartments();
});
$('#filterSearch').addEventListener('input', (event) => {
  state.filters.search = event.target.value;
  renderSubcompartments();
});
$('#resetFilters').addEventListener('click', () => {
  state.filters = { township: '', village: '', search: '' };
  $('#filterSearch').value = '';
  populateFilters();
  renderSubcompartments();
});
$('#saveButton').addEventListener('click', () => saveSurvey(true));
$('#prevSub').addEventListener('click', () => gotoSub(-1));
$('#nextSub').addEventListener('click', () => gotoSub(1));
$('#takePhoto').addEventListener('click', startPhoto);
$('#photoInput').addEventListener('change', (event) => handlePhoto(event.target.files[0]));
$('#toggleTrack').addEventListener('click', () => {
  if (state.recording) stopTracking(true); else startTracking();
});
$('#saveTrack').addEventListener('click', () => {
  if (!state.trackPoints.length) { toast('还没有轨迹点，请先开始记录', true); return; }
  saveTrack(true);
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    if (state.dirty && state.detail && !state.saving && validateAllFields()) saveSurvey(false);
    if (state.trackDirty && state.detail) saveTrack(false, true);
  } else if (document.visibilityState === 'visible') {
    resumePendingCapture();
  }
});
window.addEventListener('online', () => {
  if (state.detail && state.trackDirty) saveTrack(false, true);
});
window.addEventListener('hashchange', () => { handleRoute(); });
(async function init() {
  try {
    const me = await api('/api/me');
    state.me = me;
    if (!me.user) { showLogin(me.login_url); return; }
    hideLogin(); updateTopbar();
    await handleRoute();
    resumePendingCapture();
  } catch (error) {
    if (!state.me?.user) showLogin();
  }
})();
