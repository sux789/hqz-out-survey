/* photo_tpl.js 纯逻辑断言（node tests/test_photo_tpl.js） */
const assert = require('assert');
const Tpl = require('../static/photo_tpl.js');

const params = {
  项目名称: '2026年度威信县中幼林抚育',
  说明: '',
  目录: '{{项目名称}}/{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}',
  相片文件名: '{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}_样地{{样地号}}_{{时间}}',
  水印内容: ['项目名称', '林班', '小班', '时间', '坐标'],
  压缩最长边: 1440,
  压缩质量: 0.8,
  调查树种: ['杉木', '柳杉', '其他阔叶'],
};
const info = { county: 'aa', township: 'bb', village: 'cc', group: 'dd', number: 'xb-01' };
const when = new Date(2026, 11, 15, 12, 30, 0);
const ctx = Tpl.context(params, info, when);

assert.strictEqual(ctx.项目名称, '2026年度威信县中幼林抚育');
assert.strictEqual(ctx.乡镇, 'bb');
assert.strictEqual(ctx.村, 'cc');
assert.strictEqual(ctx.村委会, 'cc');
assert.strictEqual(ctx.小班号, 'xb-01');
assert.strictEqual(ctx.林班号, '');
assert.strictEqual(ctx.样地号, '');
assert.strictEqual(ctx.时间, '20261215_123000');
assert.strictEqual(ctx.时间显示, '2026-12-15 12:30:00');

// 目录：Provider 里带空占位符（林班号）→ 折叠连续 -，不留空段
assert.strictEqual(Tpl.albumSubdir(params, ctx), '2026年度威信县中幼林抚育/bb-cc-xb-01');
// 文件名：空占位符折叠后为 bb-cc-xb-01_样地_20261215_123000（与 photo_names.py 一致）
assert.strictEqual(Tpl.photoName(params, ctx), 'bb-cc-xb-01_样地_20261215_123000');

// 项目名称留空 → App 名兜底
const ctx2 = Tpl.context({}, { number: '1' }, when);
assert.strictEqual(ctx2.项目名称, '林地外业调查');
assert.strictEqual(Tpl.albumSubdir({}, ctx2), '林地外业调查/1');
assert.strictEqual(Tpl.photoName({}, ctx2), '林地外业调查_1_20261215_123000');

// 默认模板（无参数）
assert.strictEqual(Tpl.photoName({ 相片文件名: '{{项目名称}}_{{小班号}}_{{时间}}' }, ctx),
  '2026年度威信县中幼林抚育_xb-01_20261215_123000');

// 水印：默认五项，林班号为空不占行；坐标是最后一行
assert.deepStrictEqual(Tpl.watermarkLines(params, ctx, '24.12345, 102.54321'), [
  '2026年度威信县中幼林抚育',
  '小班：xb-01',
  '时间：2026-12-15 12:30:00',
  '坐标：24.12345, 102.54321',
]);
// 去掉坐标：不写定位行
assert.deepStrictEqual(Tpl.watermarkLines({ ...params, 水印内容: ['项目名称', '小班', '时间'] }, ctx), [
  '2026年度威信县中幼林抚育', '小班：xb-01', '时间：2026-12-15 12:30:00',
]);
// 说明有值才占一行；林班有值才占一行
const ctx3 = { ...ctx, 说明: '外业现地调查', 林班号: 'L-9' };
assert.deepStrictEqual(Tpl.watermarkLines(params, ctx3, ''), [
  '2026年度威信县中幼林抚育', '林班：L-9', '小班：xb-01', '说明：外业现地调查',
  '时间：2026-12-15 12:30:00', '坐标：定位未获取',
]);
// 新增可选用水印项：县/乡镇/村/村民小组
assert.deepStrictEqual(
  Tpl.watermarkLines({ ...params, 水印内容: ['小班', '县', '乡镇', '村', '村民小组'] }, ctx, ''),
  ['小班：xb-01', '县：aa', '乡镇：bb', '村：cc', '村民小组：dd'],
);
// 非法字符清洗
assert.strictEqual(Tpl.sanitizeSeg(' a/b:c*d?e"f<g>h|i '), 'a_b_c_d_e_f_g_h_i');
assert.strictEqual(Tpl.collapseSep('a--b__c_-'), 'a-b_c');
// 占位符未知 → 空串（参数解析阶段已拒收，这里兜底）
assert.strictEqual(Tpl.render('x{{不存在}}y', ctx), 'xy');
// 文件时间戳
assert.strictEqual(Tpl.fileStamp(when), '20261215_123000');
assert.strictEqual(Tpl.showStamp(when), '2026-12-15 12:30:00');
console.log('photo_tpl 测试通过：26 项断言');
