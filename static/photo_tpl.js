/* 照片命名 / 目录 / 水印（林地外业调查）
 *
 * 纯逻辑，不碰 DOM：浏览器挂 window.PhotoTpl，node 里 module.exports，
 * 与 photo_names.py 同口径（tests/test_photo_tpl.js 断言）。
 *
 * 占位符：{{项目名称}} {{说明}} {{县}} {{乡镇}} {{村}}/{{村委会}} {{村民小组}}
 *         {{小班号}} {{林班号}} {{样地号}} {{时间}} {{时间显示}}
 * 本表没有的占位符（林班号/样地号）渲染为空，并把连续 - / _ 折叠，避免出现空段。
 * 项目名称留空用 App 名「林地外业调查」兜底。
 */
(function (global) {
  'use strict';

  const APP_NAME = '林地外业调查';
  const ILLEGAL = /[\\/:*?"<>|]+/g;
  const CONTROL = /[\u0000-\u001f\u007f]+/g;

  function text(value) {
    return value == null ? '' : String(value).replace(CONTROL, ' ').trim();
  }

  function pad(n) { return String(n).padStart(2, '0'); }

  function fileStamp(date) {
    return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}`
      + `_${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`;
  }

  function showStamp(date) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
      + ` ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }

  function sanitizeSeg(value, fallback) {
    const cleaned = text(value)
      .replace(ILLEGAL, '_')
      .replace(/\s+/g, '_')
      .replace(/_+/g, '_')
      .replace(/^_+|_+$/g, '');
    return cleaned || (fallback == null ? '' : String(fallback));
  }

  function collapseSep(value) {
    return text(value)
      .replace(/-{2,}/g, '-')
      .replace(/_{2,}/g, '_')
      .replace(/^[-_]+|[-_]+$/g, '');
  }

  function context(params, info, date) {
    const p = params || {};
    const info2 = info || {};
    const moment = (date instanceof Date && !isNaN(date)) ? date : new Date();
    return {
      项目名称: text(p.项目名称) || APP_NAME,
      说明: text(p.说明),
      县: text(info2.county),
      乡镇: text(info2.township),
      村: text(info2.village),
      村委会: text(info2.village),
      村民小组: text(info2.group),
      小班号: text(info2.number),
      林班号: text(info2.compartment),
      样地号: text(info2.plotNo),
      时间: fileStamp(moment),
      时间显示: showStamp(moment),
    };
  }

  function render(template, ctx) {
    return text(template).replace(/\{\{([^{}]*)\}\}/g, (whole, key) => {
      const name = String(key).trim();
      return Object.prototype.hasOwnProperty.call(ctx || {}, name) ? String(ctx[name]) : '';
    });
  }

  function albumSubdir(params, ctx) {
    const raw = render((params || {}).目录 || '{{项目名称}}/{{小班号}}', ctx);
    const segs = raw.split('/')
      .map((seg) => collapseSep(sanitizeSeg(seg)))
      .filter((seg) => seg && seg !== '.' && seg !== '..');
    if (segs.length) return segs.join('/');
    const project = sanitizeSeg(ctx && ctx.项目名称, APP_NAME);
    const number = sanitizeSeg(ctx && ctx.小班号);
    return number ? `${project}/${number}` : project;
  }

  function photoName(params, ctx) {
    const raw = render((params || {}).相片文件名 || '{{项目名称}}_{{小班号}}_{{时间}}', ctx);
    const cleaned = collapseSep(sanitizeSeg(raw));
    if (cleaned) return cleaned;
    const fallback = `${ctx.项目名称}_${ctx.小班号}_${ctx.时间}`;
    return collapseSep(sanitizeSeg(fallback, 'photo'));
  }

  function watermarkLines(params, ctx, coordinates) {
    const marks = (params && Array.isArray(params.水印内容) ? params.水印内容 : []) || [];
    const lines = [];
    if (marks.includes('项目名称')) lines.push(ctx.项目名称);
    if (marks.includes('林班') && ctx.林班号) lines.push(`林班：${ctx.林班号}`);
    if (marks.includes('小班')) {
      const parts = [];
      if (ctx.小班号) parts.push(`小班：${ctx.小班号}`);
      if (ctx.样地号) parts.push(`样地：${ctx.样地号}`);
      if (parts.length) lines.push(parts.join('  '));
    }
    const extras = [['县', '县'], ['乡镇', '乡镇'], ['村', '村'], ['村民小组', '村民小组'],
      ['优势树种', '优势树种'], ['现状地类', '现状地类']];
    for (const [mark, label] of extras) {
      if (marks.includes(mark) && ctx[mark]) lines.push(`${label}：${ctx[mark]}`);
    }
    if (ctx.说明) lines.push(`说明：${ctx.说明}`);
    if (marks.includes('时间')) lines.push(`时间：${ctx.时间显示}`);
    if (marks.includes('坐标')) lines.push(`坐标：${coordinates || '定位未获取'}`);
    return lines;
  }

  const api = {
    APP_NAME, fileStamp, showStamp, sanitizeSeg, collapseSep,
    context, render, albumSubdir, photoName, watermarkLines,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else global.PhotoTpl = api;
})(typeof window !== 'undefined' ? window : globalThis);
