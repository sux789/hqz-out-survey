/* 登录 / 链接地址解析（Web 在线版与 APK 内置页共用；纯函数，可被 node 单测）
 *
 * Web 在线版：BASE 是站内前缀（如 /out-survey 或 ''），相对链接按原样使用。
 * APK 内置页：BASE 是绝对地址（https://forest.bibook.top/out-survey），页面源是
 * https://localhost —— 相对的 /forest/login、admin/ 会落到 localhost 报 Not Found。
 * 因此内置页统一改写为远程站点绝对地址；登录 next 带 from_app=1，登录成功页据此跳回本地页面。
 */
(function (root) {
  function isHttpUrl(value) { return /^https?:\/\//i.test(String(value || '')); }
  function isBundledBase(base) { return isHttpUrl(base); }

  function authUrl(url, base) {
    if (!url) return '';
    if (isHttpUrl(url)) return url;
    if (isBundledBase(base)) {
      try { return new URL(base).origin + (url.startsWith('/') ? url : `/${url}`); } catch (_) {}
    }
    return url;
  }

  function loginUrl(serverLoginUrl, base) {
    if (isBundledBase(base)) {
      try {
        const site = new URL(base);
        const nextPath = `${site.pathname.replace(/\/+$/, '')}/?from_app=1`;
        return `${site.origin}/forest/login?next=${encodeURIComponent(nextPath)}`;
      } catch (_) {}
    }
    return serverLoginUrl || '/forest/login';
  }

  const api = { authUrl, loginUrl };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.OutAuthUrls = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
