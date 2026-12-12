# 115 扫码登录取 Cookie

一个**只用官方接口**的 115 网盘扫码登录脚本：拿二维码 → 手机确认 → 直接输出可用的 Cookie。

单文件、无后端、无 Cloudflare Worker 依赖（服务端直接请求，不需要绕 CORS）。

```
┌─────────┐   ① 拿二维码     ┌──────────────────┐
│  本脚本  │ ───────────────▶ │ qrcodeapi.115.com │
│         │ ◀─────────────── │  uid/time/sign    │
│         │                  └──────────────────┘
│         │   ② 你扫码确认
│         │                  ┌──────────────────┐
│         │   ③ 轮询状态     │ qrcodeapi.115.com │
│         │ ◀─────────────── │  status: 0→1→2    │
│         │                  └──────────────────┘
│         │   ④ 换 Cookie    ┌──────────────────────┐
│         │ ───────────────▶ │ passportapi.115.com   │
│         │ ◀─────────────── │ UID/CID/SEID/KID      │
└─────────┘                  └──────────────────────┘
```

## 快速开始

```bash
pip install qrcode pillow     # 仅生成 PNG 二维码需要；用 --ascii 可跳过
python3 qrlogin.py
```

输出示例：

```
① 请求二维码…
  uid  = 485df5769185e0fd…
  sign = 42b6094cfc999547…
  内容 = https://115.com/scan/dg-485df5769185e0fd...
  二维码已保存：/tmp/115-qr.png
  → 用 115 手机 App「扫一扫」扫描该图片

② 等待扫码（Ctrl+C 取消）…
  [0] 等待扫描…
  [1] 已扫描，请在手机上确认…
  [2] 已确认登录

③ 用 app=web 换取 Cookie…
  字段：UID, CID, SEID, KID
✓ 已保存：~/.115-cookies.txt
```

拿到后的 Cookie 形如：

```
UID=12345678_A1_xxxxxxxx; CID=xxxxxxxx; SEID=xxxxxxxx; KID=xxxxxxxx
```

## 参数

| 参数 | 说明 | 默认 |
|---|---|---|
| `--app` | 登录端类型：`web` / `android` / `ios` / `tv` / `alipaymini` / `wechatmini` | `web` |
| `--out` | Cookie 保存路径 | `~/.115-cookies.txt` |
| `--qr` | 二维码 PNG 路径 | `/tmp/115-qr.png` |
| `--ascii` | 在终端直接画二维码（无图片依赖） | 关 |
| `--timeout` | 扫码总超时秒数 | `300` |
| `--interval` | 轮询间隔秒 | `2.0` |

不同 `--app` 拿到的 Cookie 权限/有效期略有差异：

| app | 说明 |
|---|---|
| `web` | 网页端，最通用 |
| `android` / `ios` | 移动端，部分接口权限更宽 |
| `tv` | 电视端，常用于 302 直链场景 |

## 接口说明

三个官方接口，全部公开、无需签名密钥：

### ① 获取二维码

```http
GET https://qrcodeapi.115.com/api/1.0/web/1.0/token/
```

```json
{
  "state": 1,
  "data": {
    "uid":  "485df5769185e0fddf257a67b312f1a11dbfc0d0",
    "time": "1797071306",
    "sign": "42b6094cfc9995472b0a19e3",
    "qrcode": "https://115.com/scan/dg-485df5769185e0fd..."
  }
}
```

`data.qrcode` 字符串本身就是二维码内容，直接编码成二维码即可。

### ② 查询扫码状态

```http
GET https://qrcodeapi.115.com/get/status/?uid=<uid>&time=<time>&sign=<sign>&_=<毫秒时间戳>
```

```json
{ "state": 1, "data": { "status": 0, "msg": "" } }
```

| status | 含义 |
|---|---|
| `0` | 等待扫描 |
| `1` | 已扫描，待手机确认 |
| `2` | 已确认，可以换 Cookie |
| `-1` | 二维码已过期 |
| `-2` | 已取消登录 |

⚠️ `uid`、`time`、`sign` 三个必须**原样**带回，缺一个或改一个都会返回 `key invalid`。

### ③ 换取 Cookie

```http
POST https://passportapi.115.com/app/1.0/<app>/1.0/login/qrcode/
Content-Type: application/x-www-form-urlencoded

app=<app>&account=<uid>
```

```json
{
  "state": 1,
  "data": {
    "cookie": {
      "UID": "12345678_A1_xxxxxxxx",
      "CID": "xxxxxxxx",
      "SEID": "xxxxxxxx",
      "KID": "xxxxxxxx"
    }
  }
}
```

## 已知问题

### `get/status` 请求超时（无响应）

现象：`token` 接口 0.2 秒返回，但带 `sign` 的 `get/status` 请求**长时间挂起直至超时**（WAF 直接丢连接，不是 4xx/5xx）。

原因：115 前置了 WAF（`yundunwaf3.com`），会对部分来源 IP + 该接口组合直接丢包。实测现象：

| 请求 | 结果 |
|---|---|
| `/api/1.0/web/1.0/token/` | ✅ 200，0.25s |
| `/get/status/?uid=xxx` | ✅ 200（返回 key invalid） |
| `/get/status/?uid=xxx&time=xxx&sign=xxx` | ❌ 超时无响应 |

**这不是脚本 bug，是网络层面的拦截。** 可选解法：

1. **换网络出口**：手机热点、家用宽带通常正常；机房/云服务器 IP 更容易被拦
2. **套一层代理**：拿一台能正常访问的机器做中转（见下方 Worker 方案）
3. **重试**：偶发拦截，隔几分钟重试有时能过

### 浏览器直接用（不做代理）会跨域

浏览器请求 `qrcodeapi.115.com` 会被 CORS 拦。如果要做**纯前端页面**，需要一个代理。参考已有的 Worker 方案（只需要转发，不需要任何密钥）。

## 与同类项目的区别

| 项目 | 语言 | 特点 |
|---|---|---|
| **本项目** | Python 3.8+ | 单文件、零第三方依赖（除二维码）、服务端直连不需要代理 |
| [KrxkGit/115-fetch-cookie](https://github.com/KrxkGit/115-fetch-cookie) | 前端 JS | 网页版扫码，需部署 Cloudflare Worker 解决跨域 |
| [ChenyangGao/p115client](https://github.com/ChenyangGao/p115client) | Python 3.12+ | 功能最全的 115 客户端，扫码只是其中一小块 |
| [honorableup/115driver](https://pkg.go.dev/github.com/honorableup/115driver) | Go | Go 版驱动，含扫码登录 |

## 安全提示

- Cookie **等同于账号密码**，拿到即可读写你的网盘
- 脚本以 `0600` 权限写入 Cookie 文件
- 不要提交 Cookie 文件到 Git，不要发到公开群
- 失效后重新跑一次扫码即可（无需登出）

## License

MIT
