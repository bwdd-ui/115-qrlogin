#!/usr/bin/env python3
"""115 网盘扫码登录 → 自动获取 Cookie

原理（纯官方接口，不依赖任何私有协议）：
  1. GET  https://qrcodeapi.115.com/api/1.0/web/1.0/token/
     返回 { uid, time, sign, qrcode }
     qrcode 是一个 https://115.com/scan/dg-<hash> 的短链，内容即二维码

  2. GET  https://qrcodeapi.115.com/get/status/?uid=&time=&sign=
     status  0=等待扫码  1=已扫码待确认  2=已确认  -1=已过期  -2=已取消

  3. POST https://passportapi.115.com/app/1.0/<app>/1.0/login/qrcode/
     body: app=<app>&account=<uid>
     返回 data.cookie = { UID, CID, SEID, KID, ... }

app 可选：web（默认）/ android / ios / tv / alipaymini / wechatmini
不同 app 拿到的 cookie 有效期与用途略有差异。

用法：
  python3 qrlogin.py                     # 扫码登录，cookie 存到 ~/.115-cookies.txt
  python3 qrlogin.py --app android       # 指定客户端类型
  python3 qrlogin.py --out ./my.txt      # 指定输出文件
  python3 qrlogin.py --ascii             # 终端里直接画二维码（不生成图片）
  python3 qrlogin.py --timeout 300       # 扫码超时（秒）

依赖：
  pip install qrcode pillow     # 生成 PNG 二维码所需（--ascii 模式不需要）

注意：
  115 的 WAF 对 `get/status` 带 sign 的请求有时会直接丢弃连接（长时间无响应）。
  脚本已内置重试 + 超时，若持续失败请更换网络出口（手机热点 / 家宽）后重试。
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
      'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

TOKEN_URL = 'https://qrcodeapi.115.com/api/1.0/web/1.0/token/'
STATUS_URL = 'https://qrcodeapi.115.com/get/status/'
LOGIN_URL = 'https://passportapi.115.com/app/1.0/{app}/1.0/login/qrcode/'

APPS = ['web', 'android', 'ios', 'tv', 'alipaymini', 'wechatmini']


def http_json(url, method='GET', data=None, timeout=15, retry=2):
    """带重试的 HTTP 请求，返回解析后的 JSON（失败返回 None）"""
    body = None
    headers = {
        'User-Agent': UA,
        'Referer': 'https://115.com/',
        'Accept': 'application/json, text/plain, */*',
    }
    if data is not None:
        body = urllib.parse.urlencode(data).encode('utf-8')
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    last = ''
    for i in range(retry + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers,
                                         method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode('utf-8', 'replace')
            return json.loads(raw)
        except Exception as e:
            last = f'{type(e).__name__}: {e}'
            if i < retry:
                time.sleep(1.5)
    return {'_error': last}


def fetch_token():
    d = http_json(TOKEN_URL, retry=3)
    if not d or d.get('_error'):
        return None, d.get('_error') if d else 'no response'
    data = d.get('data') or {}
    if not data.get('uid'):
        return None, f"state={d.get('state')} message={d.get('message')}"
    return data, ''


def query_status(tok, timeout=12):
    params = {
        'uid': tok['uid'],
        'time': tok['time'],
        'sign': tok['sign'],
        '_': int(time.time() * 1000),
    }
    url = STATUS_URL + '?' + urllib.parse.urlencode(params)
    d = http_json(url, timeout=timeout, retry=1)
    if not d:
        return None, 'no response'
    if d.get('_error'):
        return None, d['_error']
    data = d.get('data') or {}
    if 'status' in data:
        return int(data['status']), ''
    return None, f"{d.get('message') or d.get('code')}"


def fetch_cookie(uid, app='web'):
    d = http_json(LOGIN_URL.format(app=app), method='POST',
                  data={'app': app, 'account': uid}, retry=2)
    if not d or d.get('_error'):
        return None, (d or {}).get('_error', 'no response')
    data = d.get('data') or {}
    cookie = data.get('cookie') or {}
    if not cookie:
        return None, f"{d.get('message') or d.get('code') or 'no cookie'}"
    return cookie, ''


def cookie_string(cookie: dict) -> str:
    return '; '.join(f'{k}={v}' for k, v in cookie.items())


def save_cookie(text: str, path: str):
    p = os.path.expanduser(path)
    d = os.path.dirname(os.path.abspath(p))
    os.makedirs(d, exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text + '\n')
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    return p


def print_ascii_qr(data: str):
    """终端里用半块字符画二维码（不依赖图片库）"""
    try:
        import qrcode
    except ImportError:
        print('（未安装 qrcode，无法在终端显示二维码）')
        print('  安装：pip install qrcode pillow')
        return False
    qr = qrcode.QRCode(border=1)
    qr.add_data(data)
    qr.make()
    m = qr.modules
    n = len(m)
    print()
    for y in range(0, n, 2):
        line = []
        for x in range(n):
            top = m[y][x]
            bot = m[y + 1][x] if y + 1 < n else False
            line.append('█' if (top and bot) else
                        '▀' if top else
                        '▄' if bot else ' ')
        print('  ' + ''.join(line))
    print()
    return True


def save_qr_png(data: str, path: str):
    try:
        import qrcode
    except ImportError:
        return None
    qr = qrcode.QRCode(box_size=10, border=2,
                       error_correction=qrcode.constants.ERROR_CORRECT_H)
    qr.add_data(data)
    qr.make()
    img = qr.make_image(fill_color='black', back_color='white')
    with open(path, 'wb') as f:
        img.save(f)
    return path


def main():
    ap = argparse.ArgumentParser(
        description='115 网盘扫码登录，自动获取 Cookie')
    ap.add_argument('--app', default='web', choices=APPS,
                    help='登录端类型（默认 web）')
    ap.add_argument('--out', default='~/.115-cookies.txt',
                    help='Cookie 保存路径')
    ap.add_argument('--qr', default='/tmp/115-qr.png',
                    help='二维码图片保存路径')
    ap.add_argument('--ascii', action='store_true',
                    help='在终端直接显示二维码')
    ap.add_argument('--timeout', type=int, default=300,
                    help='扫码总超时秒数（默认 300）')
    ap.add_argument('--interval', type=float, default=2.0,
                    help='轮询间隔秒（默认 2）')
    args = ap.parse_args()

    print('① 请求二维码…')
    tok, err = fetch_token()
    if not tok:
        print(f'✗ 获取二维码失败：{err}')
        print('  若长期失败，请检查网络或稍后重试')
        return 2
    print(f'  uid  = {tok["uid"][:16]}…')
    print(f'  sign = {str(tok.get("sign"))[:16]}…')

    qr_content = str(tok.get('qrcode') or '')
    print(f'  内容 = {qr_content}')

    if args.ascii:
        if not print_ascii_qr(qr_content):
            return 2
    else:
        path = save_qr_png(qr_content, args.qr)
        if path:
            print(f'  二维码已保存：{path}')
            print(f'  → 用 115 手机 App「扫一扫」扫描该图片')
        else:
            print('  （未装 qrcode/pillow，改用终端显示）')
            print_ascii_qr(qr_content)

    print()
    print('② 等待扫码（Ctrl+C 取消）…')
    t0 = time.time()
    last_status = None
    fail_streak = 0
    while time.time() - t0 < args.timeout:
        time.sleep(args.interval)
        st, err = query_status(tok)
        if st is None:
            fail_streak += 1
            if fail_streak in (1, 3, 10):
                print(f'  [warn] 状态查询失败（第 {fail_streak} 次）：{err}')
            if fail_streak >= 20:
                print('  ✗ 连续失败过多，可能被网络风控拦截')
                print('    建议：换网络出口 / 用 Cloudflare Worker 代理后重试')
                return 3
            continue
        fail_streak = 0
        if st != last_status:
            last_status = st
            msg = {0: '等待扫描…', 1: '已扫描，请在手机上确认…',
                   2: '已确认登录', -1: '二维码已过期',
                   -2: '已取消登录'}.get(st, f'未知状态 {st}')
            print(f'  [{st}] {msg}')
        if st == 2:
            break
        if st in (-1, -2):
            print(f'✗ 登录未完成：{msg}')
            return 1
    else:
        print('✗ 等待超时')
        return 1

    print()
    print(f'③ 用 app={args.app} 换取 Cookie…')
    cookie, err = fetch_cookie(tok['uid'], args.app)
    if not cookie:
        print(f'✗ 获取 Cookie 失败：{err}')
        return 2
    text = cookie_string(cookie)
    fields = ', '.join(cookie.keys())
    print(f'  字段：{fields}')
    out = save_cookie(text, args.out)
    print(f'✓ 已保存：{out}')
    print()
    print('Cookie（请妥善保管，等同于账号密码）：')
    print(f'  {text}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('\n已取消')
        sys.exit(130)
