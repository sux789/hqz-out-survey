/* 林地外业调查 — 管理后台（Excel 上传/覆盖、SHP 下载、COS 存储设置、照片上云状态、审计日志） */
const $ = (selector) => document.querySelector(selector);
const BASE = (document.querySelector('meta[name="out-base"]')?.content || '').replace(/\/+$/, '');
const url = (path) => `${BASE}${path.startsWith('/') ? path : `/${path}`}`;
const state = { projects: [], target: null, file: null, toastTimer: null, storage: null };

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}
function formatTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false });
}
function toast(message, error = false) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.toggle('error', error);
  node.classList.remove('hidden');
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => node.classList.add('hidden'), 4000);
}
async function api(path, options = {}) {
  const response = await fetch(url(path), options);
  const type = response.headers.get('content-type') || '';
  const payload = type.includes('application/json') ? await response.json() : null;
  if (response.status === 401) {
    location.href = payload?.login_url || url('/forest/login');
    throw new Error('请先登录');
  }
  if (!response.ok) throw new Error(payload?.error || `请求失败（${response.status}）`);
  return payload;
}

/* ── 项目列表 ───────────────────────────────────────────── */
function paramSummary(project) {
  const params = project.params || {};
  const columns = project.columns || [];
  const editable = columns.filter((c) => c.editable).length;
  const idText = `${project.id_column}${project.fid_auto ? '（自动生成 FID）' : ''}`;
  const species = (params.调查树种 || []).join('、') || '未配置';
  const hidden = (params.不显示列 || []).length ? ` · 隐藏列 ${params.不显示列.length}` : '';
  return `<strong>${escapeHtml((params.功能 || []).join(' · ') || '拍照')} · ID 列 ${escapeHtml(idText)}</strong>`
    + `<small>项目名称：${escapeHtml(params.项目名称 || '林地外业调查（默认）')}</small>`
    + `<small>字段：${columns.length} 列（可录入 ${editable}）· 调查树种：${escapeHtml(species)}${escapeHtml(hidden)}</small>`
    + `<small>照片压缩：${params.压缩最长边}px / 质量 ${params.压缩质量} · 轨迹采样 ${params.轨迹采样间隔}s</small>`;
}
function projectRow(project) {
  const archived = project.is_active === 0;
  const disabled = archived
    ? 'disabled title="项目已隐藏，请先恢复"'
    : (project.can_overwrite ? '' : 'disabled title="只有上传人本人或管理员可以覆盖"');
  const name = `<strong>${escapeHtml(project.filename)}${archived ? '<span class="tag-hidden">已隐藏</span>' : ''}</strong><small>${escapeHtml(project.id.slice(0, 8))}</small>`;
  const actions = archived
    ? `<button class="button secondary small" type="button" data-restore="${project.id}">恢复显示</button>
       <a class="button secondary small" href="${url(`/admin/api/projects/${project.id}/source`)}">下载源文件</a>
       <a class="button secondary small" href="${url(`/admin/api/projects/${project.id}/export.xlsx`)}">导出 Excel</a>`
    : `<button class="button secondary small" type="button" data-update="${project.id}" ${disabled}>覆盖更新</button>
       <a class="button secondary small" href="${url(`/admin/api/projects/${project.id}/source`)}">下载源文件</a>
       <a class="button secondary small" href="${url(`/admin/api/projects/${project.id}/export.xlsx`)}">导出 Excel</a>
       <a class="button secondary small" href="${url(`/admin/api/projects/${project.id}/export.shp`)}">下载 SHP</a>
       <button class="button danger small" type="button" data-archive="${project.id}">隐藏</button>`;
  return `<tr class="${archived ? 'archived' : ''}">
      <td>${name}</td>
      <td>${project.subcompartment_count}</td>
      <td>${paramSummary(project)}</td>
      <td><strong>${project.photo_count} 张</strong><small>已上云 ${project.photo_cos_count} 张</small></td>
      <td>${escapeHtml(project.uploader || '—')}</td>
      <td>${formatTime(project.uploaded_at)}</td>
      <td><div class="row-actions">${actions}</div></td>
    </tr>`;
}
async function loadProjects() {
  try {
    const data = await api('/admin/api/projects');
    state.projects = data.projects || [];
    $('#projectRows').innerHTML = state.projects.map(projectRow).join('');
    const hidden = state.projects.filter((p) => p.is_active === 0).length;
    const active = state.projects.length - hidden;
    $('#projectCount').textContent = hidden ? `在用 ${active} 个 · 已隐藏 ${hidden} 个` : `${active} 个`;
    $('#emptyProjects').classList.toggle('hidden', state.projects.length > 0);
    document.querySelectorAll('[data-update]').forEach((btn) => btn.addEventListener('click', () => openUpdate(btn.dataset.update)));
    document.querySelectorAll('[data-archive]').forEach((btn) => btn.addEventListener('click', () => archiveProject(btn.dataset.archive)));
    document.querySelectorAll('[data-restore]').forEach((btn) => btn.addEventListener('click', () => restoreProject(btn.dataset.restore)));
  } catch (error) { toast(error.message, true); }
}
async function archiveProject(projectId) {
  const project = state.projects.find((item) => item.id === projectId);
  if (!project) return;
  const typed = window.prompt(
    `隐藏后不会删除任何数据：源文件、小班、录入、照片、轨迹全部保留，\n只是 App 列表与小班页不再显示，随时可「恢复显示」。\n\n请照原样输入项目文件名确认：`);
  if (typed === null) return;
  if (typed.trim() !== project.filename) { toast('确认名称不一致：请照原样输入项目文件名', true); return; }
  const form = new FormData();
  form.append('confirm', typed.trim());
  try {
    await api(`/admin/api/projects/${projectId}/archive`, { method: 'POST', body: form });
    toast('已隐藏：数据保留，可随时恢复');
    await loadProjects();
  } catch (error) { toast(error.message, true); }
}
async function restoreProject(projectId) {
  try {
    await api(`/admin/api/projects/${projectId}/restore`, { method: 'POST' });
    toast('已恢复显示');
    await loadProjects();
  } catch (error) { toast(error.message, true); }
}

/* ── 上传新项目 ─────────────────────────────────────────── */
function bindNewFile() {
  $('#newFile').addEventListener('change', (event) => {
    state.file = event.target.files[0] || null;
    $('#newFileName').textContent = state.file ? state.file.name : '点击选择或拖入 .xlsx 文件';
    $('#uploadBtn').disabled = !state.file;
  });
  ['dragenter', 'dragover'].forEach((name) => $('#dropBox').addEventListener(name, (event) => {
    event.preventDefault(); $('#dropBox').classList.add('dragging');
  }));
  ['dragleave', 'drop'].forEach((name) => $('#dropBox').addEventListener(name, (event) => {
    event.preventDefault(); $('#dropBox').classList.remove('dragging');
  }));
  $('#dropBox').addEventListener('drop', (event) => {
    const file = event.dataTransfer.files[0];
    if (!file) return;
    state.file = file;
    $('#newFileName').textContent = file.name;
    $('#uploadBtn').disabled = false;
  });
  $('#uploadBtn').addEventListener('click', async () => {
    if (!state.file) return;
    const message = $('#uploadMsg');
    message.textContent = `正在上传并解析 ${state.file.name}…`;
    $('#uploadBtn').disabled = true;
    const form = new FormData();
    form.append('file', state.file);
    try {
      const data = await api('/admin/api/projects', { method: 'POST', body: form });
      const p = data.project;
      message.textContent = `已导入 ${p.subcompartment_count} 个小班（ID 列 ${p.id_column}${p.fid_auto ? '，自动生成 FID' : ''}）`;
      toast('上传成功');
      state.file = null; $('#newFile').value = '';
      $('#newFileName').textContent = '点击选择或拖入 .xlsx 文件';
      await loadProjects();
    } catch (error) {
      message.textContent = error.message;
      toast(error.message, true);
    } finally { $('#uploadBtn').disabled = !state.file; }
  });
}

/* ── 覆盖更新 ───────────────────────────────────────────── */
function resetUpdate() {
  state.target = null; state.file = null;
  $('#updateFile').value = '';
  $('#updateFileName').textContent = '选择新的 Excel 文件';
  $('#previewBtn').disabled = true;
  $('#previewBox').classList.add('hidden'); $('#previewBox').innerHTML = '';
  $('#confirmBox').classList.add('hidden');
  $('#confirmName').value = '';
  $('#updateMsg').textContent = '';
  $('#updateError').textContent = '';
}
function openUpdate(projectId) {
  const project = state.projects.find((item) => item.id === projectId);
  if (!project) return;
  resetUpdate();
  state.target = project;
  $('#updateTarget').innerHTML = `目标项目：<strong>${escapeHtml(project.filename)}</strong> · ${project.subcompartment_count} 个小班`;
  $('#updateModal').classList.remove('hidden');
}
function previewHtml(preview) {
  const items = [
    [`按${preview.match_by || preview.id_column}匹配`, preview.matched, '更新底表，保留已录入字段、照片与轨迹'],
    ['新增小班', preview.added, preview.fid_auto ? '自动分配新 FID' : '追加到列表末尾'],
    ['仅旧表有', preview.kept_old, '不会被删除，仍可在 App 查看'],
  ];
  return `<div class="preview-grid">${items.map(([label, count, note]) => `
    <div><span>${escapeHtml(label)}</span><strong>${count}</strong><small>${escapeHtml(note)}</small></div>`).join('')}</div>
    <p class="preview-total">旧 ${preview.old_total} → 新 ${preview.new_total} 条</p>
    ${preview.added_labels?.length ? `<p class="preview-note">新增示例：${preview.added_labels.map(escapeHtml).join('、')}</p>` : ''}
    ${preview.kept_labels?.length ? `<p class="preview-note">仅旧表示例：${preview.kept_labels.map(escapeHtml).join('、')}</p>` : ''}`;
}
function bindUpdate() {
  $('#updateFile').addEventListener('change', (event) => {
    state.file = event.target.files[0] || null;
    $('#updateFileName').textContent = state.file ? state.file.name : '选择新的 Excel 文件';
    $('#previewBtn').disabled = !state.file;
    $('#previewBox').classList.add('hidden');
    $('#confirmBox').classList.add('hidden');
  });
  $('#previewBtn').addEventListener('click', async () => {
    if (!state.file || !state.target) return;
    const message = $('#updateMsg');
    message.textContent = '正在预检…';
    $('#previewBtn').disabled = true;
    const form = new FormData();
    form.append('file', state.file);
    try {
      const data = await api(`/admin/api/projects/${state.target.id}/update?dry=1`, { method: 'POST', body: form });
      $('#previewBox').innerHTML = previewHtml(data.preview);
      $('#previewBox').classList.remove('hidden');
      $('#confirmBox').classList.remove('hidden');
      message.textContent = '预检通过，请输入原文件名确认覆盖';
    } catch (error) {
      message.textContent = error.message;
      $('#updateError').textContent = error.message;
      toast(error.message, true);
    } finally { $('#previewBtn').disabled = !state.file; }
  });
  $('#submitBtn').addEventListener('click', async () => {
    if (!state.file || !state.target) return;
    const message = $('#updateMsg');
    const confirm = $('#confirmName').value.trim();
    if (!confirm) { $('#updateError').textContent = '请照原样输入当前项目文件名'; return; }
    message.textContent = '正在覆盖更新…';
    $('#submitBtn').disabled = true;
    const form = new FormData();
    form.append('file', state.file);
    form.append('confirm', confirm);
    try {
      const data = await api(`/admin/api/projects/${state.target.id}/update`, { method: 'POST', body: form });
      const p = data.preview;
      message.textContent = `更新完成：匹配 ${p.matched}、新增 ${p.added}、保留旧行 ${p.kept_old}；备份 ${data.backup}`;
      toast('覆盖更新成功，已写库前备份');
      $('#updateModal').classList.add('hidden');
      await loadProjects();
    } catch (error) {
      $('#updateError').textContent = error.message;
      message.textContent = error.message;
      toast(error.message, true);
    } finally { $('#submitBtn').disabled = false; }
  });
  $('#updateClose').addEventListener('click', () => $('#updateModal').classList.add('hidden'));
  $('#updateModal').addEventListener('click', (event) => {
    if (event.target === $('#updateModal')) $('#updateModal').classList.add('hidden');
  });
}

/* ── COS 存储设置 ──────────────────────────────────────── */
async function loadStorage() {
  try {
    const data = await api('/admin/api/storage');
    const s = data.storage || {};
    state.storage = s;
    $('#cosEnabled').checked = s.cos_enabled === '1';
    $('#cosSecretId').value = s.cos_secret_id || '';
    $('#cosSecretId').placeholder = s.has_secret_id ? '已保存（留空保持不变）' : '腾讯云 API SecretId';
    $('#cosSecretKey').value = '';
    $('#cosSecretKey').placeholder = s.has_secret_key ? '已保存（留空保持不变）' : '腾讯云 API SecretKey';
    $('#cosBucket').value = s.cos_bucket || '';
    $('#cosRegion').value = s.cos_region || 'ap-guangzhou';
    $('#cosPrefix').value = s.cos_prefix || 'out-survey';
    const badge = $('#storageBadge');
    if (s.cos_enabled === '1' && s.ready) {
      badge.textContent = '已开启 · 已就绪';
      badge.style.color = 'var(--green)';
    } else if (s.cos_enabled === '1') {
      badge.textContent = `已开启但缺配置：${(s.missing_labels || []).join('、')}`;
      badge.style.color = 'var(--red)';
    } else {
      badge.textContent = s.ready ? '未开启（配置齐全）' : '未开启';
      badge.style.color = '';
    }
  } catch (error) { toast(error.message, true); }
}
function bindStorage() {
  $('#storageForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const settings = {
      cos_enabled: $('#cosEnabled').checked ? '1' : '0',
      cos_secret_id: $('#cosSecretId').value.trim(),
      cos_bucket: $('#cosBucket').value.trim(),
      cos_region: $('#cosRegion').value.trim() || 'ap-guangzhou',
      cos_prefix: $('#cosPrefix').value.trim() || 'out-survey',
    };
    const secretKey = $('#cosSecretKey').value.trim();
    if (secretKey) settings.cos_secret_key = secretKey;
    $('#storageMsg').textContent = '正在保存…';
    try {
      const data = await api('/admin/api/storage', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ settings }),
      });
      $('#storageMsg').textContent = '已保存';
      toast('存储设置已保存');
      state.storage = data.storage;
      await loadStorage();
    } catch (error) {
      $('#storageMsg').textContent = error.message;
      toast(error.message, true);
    }
  });
}

/* ── 照片上云状态 ──────────────────────────────────────── */
function photoStatePill(stateName) {
  const labels = { cos_ok: ['已上云', 'done'], local: ['仅本地', ''], cos_failed: ['上云失败', 'err'] };
  const [text, cls] = labels[stateName] || [stateName, ''];
  return `<span class="status-pill ${cls}">${text}</span>`;
}
async function loadPhotos() {
  try {
    const filter = $('#photoStateFilter').value;
    const data = await api(`/admin/api/photos?limit=80${filter ? `&state=${encodeURIComponent(filter)}` : ''}`);
    const rows = data.photos || [];
    $('#photoRows').innerHTML = rows.map((photo) => {
      const actions = [];
      if (photo.local_ok) actions.push(`<a class="button secondary small" href="${url(`/${photo.url}`)}" target="_blank" rel="noopener">查看</a>`);
      if (photo.cos_state !== 'cos_ok') actions.push(`<button class="button secondary small" type="button" data-retry="${photo.id}">重试上云</button>`);
      else actions.push(`<a class="button secondary small" href="${url(`/admin/api/photos/${photo.id}/cos-url`)}" target="_blank" rel="noopener">COS 签名查看</a>`);
      return `<tr>
        <td>${photo.local_ok ? `<img class="photo-thumb" src="${url(`/${photo.url}`)}" alt="">` : '<span class="inline-status">无本地文件</span>'}</td>
        <td><strong>${escapeHtml(photo.project_filename)}</strong><small>${escapeHtml(photo.uid)} · ${escapeHtml(photo.natural_key)}</small></td>
        <td><strong>${escapeHtml(photo.filename)}</strong><small>${escapeHtml(photo.subdir)}</small></td>
        <td>${photoStatePill(photo.cos_state)}<small>${formatTime(photo.created_at)} · ${escapeHtml(photo.uploaded_by || '')}</small></td>
        <td><small>重试 ${photo.retry_count} 次${photo.cos_key ? `<br>${escapeHtml(photo.cos_key)}` : ''}</small></td>
        <td><small>${escapeHtml(photo.cos_error || '—')}</small></td>
        <td><div class="row-actions">${actions.join('')}</div></td>
      </tr>`;
    }).join('');
    const counts = data.counts || {};
    $('#emptyPhotos').classList.toggle('hidden', rows.length > 0);
    $('#emptyPhotos').textContent = Object.keys(counts).length
      ? `当前筛选下没有照片（全部：已上云 ${counts.cos_ok || 0} · 仅本地 ${counts.local || 0} · 上云失败 ${counts.cos_failed || 0}）`
      : '还没有照片。';
    document.querySelectorAll('[data-retry]').forEach((btn) => btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const res = await api(`/admin/api/photos/${btn.dataset.retry}/retry`, { method: 'POST' });
        toast(res.photo.cos_state === 'cos_ok' ? '重试成功：照片已上云' : `重试失败：${res.photo.cos_error || '未知原因'}`, res.photo.cos_state !== 'cos_ok');
        await loadPhotos();
        await loadProjects();
      } catch (error) { toast(error.message, true); } finally { btn.disabled = false; }
    }));
  } catch (error) { toast(error.message, true); }
}

/* ── 审计日志 ──────────────────────────────────────────── */
const ACTION_LABELS = {
  'project.upload': '上传项目', 'project.seed': '初始化导入', 'project.update': '覆盖更新',
  'project.archive': '隐藏项目', 'project.restore': '恢复项目', 'project.source': '下载源文件',
  'project.export_xlsx': '导出 Excel', 'project.export_shp': '导出 SHP',
  'survey.save': '录入保存', 'track.save': '轨迹上传', 'photo.upload': '拍照上传',
  'photo.cos_retry': '重试上云', 'storage.update': '存储设置',
};
function detailText(detail) {
  if (!detail || typeof detail !== 'object') return '';
  return Object.entries(detail).map(([k, v]) => {
    const value = typeof v === 'object' ? JSON.stringify(v) : String(v);
    return `${k}=${value}`;
  }).join(' · ');
}
async function loadLogs() {
  try {
    const data = await api('/admin/api/audit-logs?limit=80');
    const logs = data.logs || [];
    $('#auditRows').innerHTML = logs.map((log) => `<tr>
      <td>${formatTime(log.at)}</td>
      <td>${escapeHtml(log.actor || '—')}</td>
      <td>${escapeHtml(ACTION_LABELS[log.action] || log.action)}</td>
      <td>${escapeHtml(log.target || '—')}</td>
      <td>${escapeHtml(detailText(log.detail))}</td>
    </tr>`).join('');
    $('#emptyLogs').classList.toggle('hidden', logs.length > 0);
  } catch (error) { toast(error.message, true); }
}

$('#logoutButton').addEventListener('click', async () => {
  try {
    const data = await api('/api/logout', { method: 'POST' });
    location.href = data.logout_url || url('/forest/logout');
  } catch (_) { location.href = url('/forest/logout'); }
});
$('#refreshLogs').addEventListener('click', loadLogs);
$('#refreshPhotos').addEventListener('click', loadPhotos);
$('#photoStateFilter').addEventListener('change', loadPhotos);
bindNewFile();
bindUpdate();
bindStorage();
loadProjects();
loadStorage();
loadPhotos();
loadLogs();
