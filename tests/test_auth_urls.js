// auth_urls 纯逻辑断言：Web 前缀 vs APK 内置页绝对地址、登录 next 带 from_app=1
const assert = require('assert');
const { authUrl, loginUrl } = require('../static/auth_urls.js');

const BASE = 'https://forest.bibook.top/out-survey';

// Web 在线版（BASE 为站内前缀）：相对地址原样保留
assert.strictEqual(authUrl('/forest/logout', '/out-survey'), '/forest/logout');
assert.strictEqual(authUrl('/out-survey/admin/', ''), '/out-survey/admin/');
assert.strictEqual(loginUrl('/forest/login?next=/out-survey/', '/out-survey'),
  '/forest/login?next=/out-survey/');
assert.strictEqual(loginUrl('', ''), '/forest/login');

// 已绝对地址不改写
assert.strictEqual(authUrl('https://www.bibook.top/x', BASE), 'https://www.bibook.top/x');
assert.strictEqual(authUrl('', BASE), '');

// APK 内置页（BASE 为绝对地址）：相对地址改写为站点绝对地址
assert.strictEqual(authUrl('/forest/logout', BASE), 'https://forest.bibook.top/forest/logout');
assert.strictEqual(authUrl('/out-survey/admin/', BASE), 'https://forest.bibook.top/out-survey/admin/');
assert.strictEqual(loginUrl('/forest/login?next=/out-survey/', BASE),
  'https://forest.bibook.top/forest/login?next=%2Fout-survey%2F%3Ffrom_app%3D1');

console.log('auth_urls: 9 项断言通过');
