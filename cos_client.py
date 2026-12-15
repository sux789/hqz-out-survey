# -*- coding: utf-8 -*-
"""腾讯云 COS 客户端（纯标准库，XML API v5 签名）。

只做本项目需要的三个动作：PUT 对象、DELETE 对象、拼公开 URL。
签名算法见 https://cloud.tencent.com/document/product/436/7778：
    sign_key     = HMAC-SHA1(SecretKey, key_time)
    http_string  = method\\npath\\nparams\\nheaders\\n
    string_sign  = "sha1"\\nkey_time\\nSHA1(http_string)\\n
    signature    = HMAC-SHA1(sign_key, string_sign)   （hex 小写）

凭证不进代码：由后台「同步设置」写入 settings 表（见 sync_cloud.COS_DEFAULTS）。
"""
import hashlib
import hmac
import time
import urllib.error
import urllib.parse
import urllib.request


class CosError(Exception):
    """COS 请求失败（带 HTTP 状态与响应片段）。"""


def _sha1_hex(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _hmac_sha1_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode('utf-8'), hashlib.sha1).hexdigest()


def sign(secret_id: str, secret_key: str, method: str, path: str, host: str,
         start: int = None, ttl: int = 3600) -> str:
    """生成 Authorization 头。

    `path` 用**未编码**的原始路径（含中文/空格）；实测 COS 按 URL 解码后的路径
    计算签名（编码后的 %E4%B8%AD 会 SignatureDoesNotMatch），但请求 URL 仍须编码。
    """
    start = int(start or time.time())
    key_time = f'{start};{start + ttl}'
    sign_key = _hmac_sha1_hex(secret_key.encode('utf-8'), key_time)
    http_string = f'{method.lower()}\n{path}\n\nhost={host.lower()}\n'
    string_sign = f'sha1\n{key_time}\n{_sha1_hex(http_string.encode("utf-8"))}\n'
    signature = _hmac_sha1_hex(sign_key.encode('utf-8'), string_sign)
    return ('q-sign-algorithm=sha1'
            f'&q-ak={secret_id}'
            f'&q-sign-time={key_time}'
            f'&q-key-time={key_time}'
            '&q-header-list=host'
            '&q-url-param-list='
            f'&q-signature={signature}')


class CosClient:
    def __init__(self, secret_id: str, secret_key: str, bucket: str,
                 region: str, timeout: int = 60):
        self.secret_id = (secret_id or '').strip()
        self.secret_key = (secret_key or '').strip()
        self.bucket = (bucket or '').strip()
        self.region = (region or '').strip() or 'ap-guangzhou'
        self.timeout = timeout
        if not (self.secret_id and self.secret_key and self.bucket):
            raise CosError('COS 配置不完整（缺 SecretId / SecretKey / Bucket）')
        self.host = f'{self.bucket}.cos.{self.region}.myqcloud.com'

    def _path(self, key: str) -> str:
        return '/' + urllib.parse.quote((key or '').lstrip('/'), safe='/')

    def _request(self, method: str, key: str, data: bytes = None,
                 mime: str = None) -> bytes:
        enc_path = self._path(key)
        raw_path = '/' + (key or '').lstrip('/')
        url = f'https://{self.host}{enc_path}'
        headers = {
            'Authorization': sign(self.secret_id, self.secret_key, method, raw_path, self.host),
            'User-Agent': 'hqz-out-survey/1.0',
        }
        if mime:
            headers['Content-Type'] = mime
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            body = b''
            try:
                body = e.read()
            except Exception:
                pass
            snippet = body.decode('utf-8', 'replace')[:300]
            raise CosError(f'COS {method} {key} 失败：HTTP {e.code} {snippet}'.strip())
        except urllib.error.URLError as e:
            raise CosError(f'COS {method} {key} 网络错误：{e.reason}')

    def put_bytes(self, key: str, data: bytes, mime: str = 'application/octet-stream') -> None:
        if not data:
            raise CosError('COS 上传内容为空')
        self._request('PUT', key, data=data, mime=mime)

    def delete(self, key: str) -> None:
        self._request('DELETE', key)

    def signed_url(self, key: str, ttl: int = 600) -> str:
        """私有桶临时直链：查询参数签名 GET，默认 10 分钟有效。"""
        raw_path = '/' + (key or '').lstrip('/')
        auth = sign(self.secret_id, self.secret_key, 'get', raw_path, self.host, ttl=ttl)
        return f'https://{self.host}{self._path(key)}?{auth}'

    def url(self, key: str) -> str:
        return f'https://{self.host}{self._path(key)}'
