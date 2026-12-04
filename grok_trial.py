#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
grok_trial.py — Grok $0 试用订阅（单文件自包含版）
=================================================
给自己有权限的账号开 SuperGrok Premium 的 7 天免费试用。默认 **只跑到"绑卡"为止不扣款**，
必须显式加 --commit 才会真正提交（试用应为 $0）。

依赖：pip install curl_cffi
（不需要浏览器、不需要打包其他文件；本文件不包含任何账号、卡号、代理凭据）

用法
----
1) 先只验资格，不建卡（推荐第一步）
   python grok_trial.py --sso <SSO_JWT> --check-only

2) 完整流程到"绑卡"为止（不扣款）
   python grok_trial.py --sso <SSO_JWT> ^
       --card 4111111111111111 --exp 07/31 --cvc 123 ^
       --name "ZHANG SAN" --line1 "6540 Bancroft Ave" --city Oakland ^
       --state CA --zip 94605
   （Windows 用 ^ 续行，其他 shell 用反斜杠，或干脆写成一整行）

3) 确认无误后真提交（试用应为 $0）
   ... 同上加 --commit

卡与账单信息也可以整行放 txt 里（一行一张；---- / 竖线 / 逗号 / 冒号 分隔都行）
   --card-file cards.txt    # 卡号----月----年----CVV----姓名----地址行1----城市----州----邮编
   --card-index 0           # 文件里有多张时取第几张（从 0 开始）
   # 也认 key=value：card=.. exp=12/30 cvc=.. name=.. line1=.. city=.. state=.. zip=..
   # 命令行参数优先，文件里缺的项由命令行补（反之亦然）

不填账单地址：**实测行不通**（服务端返回 ADDRESS_REQUIRED，必须按卡发行国给地址）
   --no-address       仅用于复现该结论；正式跑请填 country/zip/state/line1/city



代理（可选，但国内/机房 IP 基本需要）
   --proxy http://user:pass@host:port
   --proxy-file proxies.txt        # 一行一条
   --no-proxy                      # 直连

批量模式：账号 txt 丢进去，逐个试到订阅成功
   --acct-file 台账.txt     # 逐行抽 sso（邮箱----密码----sso----uid 也认）
   --max-tries 10           # 本轮最多试几个号
   --start 0                # 从第几个号开始（0 起）
   --out trial_success.txt  # 成功后把 账号 / sso / [7][8] 追加写入这个 txt
   判定：无试用资格 / 非 $0  → 换下一个号
         建卡或绑卡被拒、提交结果不确定 → 立即停（问题在卡，换号无用）
   成功即停，并打印成功账号、sso 与 [7]/[8] 结果

退出码
------
  0 成功 / 已完成检查     2 参数或前置不满足     3 Acquire 结果不确定（勿重试）
  4 扣款被拒（未产生扣费）   1 批量模式跑完但没成功

提交保护（⑦ 这一步）
-------------------
* 提交前先用同一代理做连通性预检，不通就换一个；避免"包发出去了、回包丢了"。
* 提交后若网络中断，自动回读一次订阅状态：
    已 ACTIVE/TRIALING  → 按成功继续核验（服务端其实已生效）
    仍为 free          → 明确告诉你没生效，可换代理重跑同一张卡
    读不到状态          → 提示先人工确认，别直接重跑
* 一次试用只认一张卡：返回 TRIAL_CARD_ALREADY_USED 就换卡，别反复撞同一张。

注意
----
* sso 等同于账号登录凭据：不要贴到公开渠道；本脚本不记录、不上传。
* --out 写出的 txt 里含 sso，按凭据对待：文件自己留着，别外发、别提交到仓库。
* 试用只认卡（服务端规则：CARD_NEW_METHOD_REQUIRED，支付宝/钱包不可用于 free trial）。
* 【一卡一次试用】同一张卡只能开一次免费试用；被记走后返回 TRIAL_CARD_ALREADY_USED，
  再撞同一张没有任何意义 —— 直接换卡（卡文件里用 --card-index 切下一张）。
  换号不解决问题：额度记在卡上，不记在账号上。
* 试用只存在于 Premium 档；Plus/Super/Ultra 没有试用。
* 账单地址请填与卡一致的地址，否则可能 AVS 拒付。

常见错误码
----------
  PAYMENT_METHOD_NOT_VERIFIED      发卡行拒付（余额不足/风控/跨境限制）→ 换卡，别连试同一张
  CARD_NEW_METHOD_REQUIRED         该支付方式不能用于 free trial（支付宝/钱包）→ 必须用卡
  PROMO_CODE_INVALID               促销码无效 → 去掉 --promo-code
  PLATFORM_NOT_IN_SESSION          会话平台与购物车不一致 → 用默认参数重跑
  PAYMENT_METHOD_ALREADY_ATTACHED  该 pm 已绑过不能复用 → 重新建卡
  ADDRESS_REQUIRED                 服务端至少要 country（实测：不传地址 → 建卡成功但绑卡被拒）
                                   → 必须按【卡发行国】填 country/zip/city/line1/state
  TRIAL_CARD_ALREADY_USED          该卡的试用额度已被用掉（一次试用一卡）→ 换卡
  HTTP 403 / "Just a moment..."    Cloudflare 拦截 → 换代理 IP
  "该号没有试用资格"               会话里没下发试用权益 → 换号

分三步跑（推荐）
--------------
  1) --check-only                 只验资格与 $0 应付（不建卡、不扣款）
  2) 带 --card/--exp/--cvc/地址     跑到"绑卡"为止（仍不扣款）
  3) 再加 --commit                真正提交（试用应为 $0）
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import sys
import time
import uuid
from urllib.parse import urlencode

try:
    from curl_cffi import requests as cf
except ImportError:
    sys.exit('缺少依赖：pip install curl_cffi')

GROK = 'https://grok.com'
PK = 'pk_live_51PksddHJohyvID2czYoS55WPrVoy5tQ2a6QqoEFqeZV85CCGShKYpZ6rn5wzdY1HhNzcttFdZuTsCrwip8Qp3PSN00boS3LmEd'
STRIPE_VERSION = '2026-03-25.dahlia'
STRIPE_UA = 'stripe.js/a085eabb77; stripe-js-v3/a085eabb77; payment-element; deferred-intent'
RETURN_URL = 'https://grok.com/plans?mwbv=true&handoff=app-paywall'
SKU_PREMIUM = 'sku_iFHd43ge7daR'
PRODUCT_XPASS = 'dynamic::productType::PRODUCT_TYPE_XPASS'
PLATFORMS_IOS = '01'                  # billingPlatforms 含 1(iOS) 才会下发试用权益
TRIAL_MARK = 'xpass-ios-handoff-ft-7d'

GRPC_HEADERS = {
    'accept': '*/*',
    'content-type': 'application/grpc-web+proto',
    'x-grpc-web': '1',
    'x-user-agent': 'connect-es/2.1.1',
    'origin': GROK,
    'sec-fetch-dest': 'empty',
    'sec-fetch-mode': 'cors',
    'sec-fetch-site': 'same-origin',
    'accept-language': 'zh-CN,zh-Hans;q=0.9',
}
STRIPE_HEADERS = {
    'accept': 'application/json',
    'content-type': 'application/x-www-form-urlencoded',
    'origin': 'https://js.stripe.com',
    'referer': 'https://js.stripe.com/',
    'sec-fetch-site': 'same-site',
    'sec-fetch-mode': 'cors',
    'sec-fetch-dest': 'empty',
    'accept-language': 'zh-CN,zh-Hans;q=0.9',
}

SSO_RE = re.compile(r'eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{43}')
ENTRY_RE = re.compile(r'(?:ben|sku|price|cat|ses)_[A-Za-z0-9]+|xpass-[A-Za-z0-9_-]+|unify-[A-Za-z0-9_-]+')


# ────────────────────────── protobuf / grpc-web ──────────────────────────

def enc_varint(n: int) -> bytes:
    out = b''
    while n > 0x7f:
        out += bytes([(n & 0x7f) | 0x80])
        n >>= 7
    return out + bytes([n & 0x7f])


def dec_varint(b: bytes, i: int):
    shift, val = 0, 0
    while i < len(b):
        c = b[i]
        i += 1
        val |= (c & 0x7f) << shift
        if c < 0x80:
            return val, i
        shift += 7
        if shift > 63:
            raise ValueError('varint too long')
    raise ValueError('truncated varint')


def f_ld(field: int, data: bytes) -> bytes:
    return enc_varint((field << 3) | 2) + enc_varint(len(data)) + data


def f_vint(field: int, n: int) -> bytes:
    return enc_varint((field << 3) | 0) + enc_varint(n)


def frame(payload: bytes) -> bytes:
    return b'\x00' + len(payload).to_bytes(4, 'big') + payload


def parse_grpc_web(body: bytes):
    data, trailers, i = b'', [], 0
    while i + 5 <= len(body):
        flag = body[i]
        ln = int.from_bytes(body[i + 1:i + 5], 'big')
        i += 5
        chunk = body[i:i + ln]
        i += ln
        if flag & 0x80:
            trailers.append(chunk.decode('utf-8', 'replace'))
        else:
            data += chunk
    return data, trailers


def grpc_status(trailers) -> str:
    for t in trailers:
        m = re.search(r'grpc-status:\s*(\d+)', t)
        if m:
            return m.group(1)
    return '(none)'


def walk(buf: bytes):
    out, i = [], 0
    while i < len(buf):
        try:
            key, i = dec_varint(buf, i)
        except ValueError:
            break
        field, wire = key >> 3, key & 7
        if wire == 0:
            v, i = dec_varint(buf, i)
            out.append((field, 0, v))
        elif wire == 2:
            ln, i = dec_varint(buf, i)
            out.append((field, 2, buf[i:i + ln]))
            i += ln
        elif wire == 5:
            out.append((field, 5, buf[i:i + 4]))
            i += 4
        elif wire == 1:
            out.append((field, 1, buf[i:i + 8]))
            i += 8
        else:
            break
    return out


def first(buf: bytes, field: int, default=None):
    for f, w, v in walk(buf):
        if f == field:
            return v
    return default


def err_of(data: bytes):
    """从响应里取 (code, message)，兼容 f1/f3/f5/f6 几种容器。"""
    for top in (1, 3, 5, 6):
        blob = first(data, top)
        if isinstance(blob, bytes):
            c, m = first(blob, 1), first(blob, 2)
            if isinstance(c, bytes) and isinstance(m, bytes):
                cs_, ms_ = c.decode('utf-8', 'replace'), m.decode('utf-8', 'replace')
                if re.match(r'^[A-Z][A-Z0-9_]{3,}$', cs_):
                    return cs_, ms_
    return None, None


# ────────────────────────── 客户端 ──────────────────────────

class Client:
    def __init__(self, sso: str, proxy=None):
        self.sso = sso
        self.cookies = {'sso': sso, 'sso-rw': sso}
        self.proxy = proxy.replace('socks5://', 'socks5h://') if proxy and proxy.startswith('socks5://') else proxy

    def grpc(self, path: str, payload: bytes, referer: str = RETURN_URL):
        r = cf.post(GROK + path, headers=dict(GRPC_HEADERS, referer=referer),
                    cookies=self.cookies, data=frame(payload), impersonate='chrome131',
                    timeout=30, proxy=self.proxy, default_headers=False)
        if r.status_code in (403, 429) and 'grpc' not in (r.headers.get('content-type') or ''):
            raise RuntimeError(f'被 Cloudflare 拦截 (HTTP {r.status_code})；请换代理/IP 重试')
        if r.status_code != 200:
            raise RuntimeError(f'{path} HTTP {r.status_code}: {(r.text or "")[:160]!r}')
        data, trailers = parse_grpc_web(r.content)
        st = grpc_status(trailers)
        if st not in ('0', '(none)'):
            c, m = err_of(data)
            raise RuntimeError(f'{path} grpc-status={st} {c or ""} {m or ""}'.strip())
        return data

    def get(self, path: str, timeout: int = 25):
        r = cf.get(GROK + path, headers={'accept': '*/*', 'origin': GROK, 'referer': GROK + '/'},
                   cookies=self.cookies, impersonate='chrome131', timeout=timeout, proxy=self.proxy)
        if r.status_code in (403, 429):
            raise RuntimeError(f'/rest 被 Cloudflare 拦截 (HTTP {r.status_code})；换代理/IP')
        return r.status_code, (r.text or '')

    def subscriptions(self) -> str:
        return self.get('/rest/subscriptions')[1]

    def profile(self):
        st, body = self.get('/rest/plan/profile')
        try:
            return json.loads(body)
        except Exception:
            return None

    # ① 建单
    def create_session(self, region: str = 'US', platforms: str = PLATFORMS_IOS,
                       handoff: bool = True, promo_code: str = None):
        payload = (f_ld(1, PRODUCT_XPASS.encode()) + f_ld(2, region.encode())
                   + f_ld(3, bytes.fromhex(platforms)))
        if handoff:
            payload += f_ld(8, f_ld(1, b'grok') + f_vint(2, 1))
        if promo_code:
            payload += f_ld(7, promo_code.encode())
        data = self.grpc('/commerce.prepurchase.v1.PrePurchaseService/CreateCheckoutSession',
                         payload, referer=GROK + '/plans')
        inner = first(data, 2) or b''
        token = exp = None
        for f, w, v in walk(inner):
            if f == 1 and w == 2 and v.startswith(b'pps-session.v1.'):
                token = v.decode()
            elif f == 2 and w == 2:
                exp = first(v, 1)
        if not token:
            c, m = err_of(data)
            raise RuntimeError(f'建单失败: {c} {m}' if c else '建单响应里没有 pps-session')
        return token, exp

    # ② 购物车
    def cart(self, pps: str, sku: str = SKU_PREMIUM, anon: str = None):
        ident = (f_ld(1, b'grok') + f_ld(2, (anon or str(uuid.uuid4())).encode())
                 + f_ld(3, b'web') + f_vint(4, 1) + f_vint(5, 1))
        payload = (f_ld(1, pps.encode())
                   + f_ld(2, f_ld(1, sku.encode()) + f_ld(3, f_vint(1, 1) + f_vint(2, 2)))
                   + f_vint(3, 1) + f_ld(5, ident) + f_ld(10, str(uuid.uuid4()).encode()))
        data = self.grpc('/commerce.prepurchase.v1.PrePurchaseService/GetCartForSession',
                         payload, referer=GROK + '/plans')
        cart_id = first(data, 1)
        if not cart_id:
            c, m = err_of(data)
            raise RuntimeError(f'购物车失败: {c} {m}' if c else '没拿到 cart')
        money = first(data, 2) or b''
        due = first(data, 4) or b''
        return {
            'id': cart_id.decode(),
            'currency': (first(money, 1) or b'').decode() or None,
            'total': first(money, 2),
            'due': first(due, 2),
        }

    # ③ 绑卡
    def attach(self, cart_id: str, pm: str, addr: dict, idem: str = None):
        payload = (f_vint(1, 1) + f_ld(2, pm.encode())
                   + f_ld(3, (idem or str(uuid.uuid4())).encode())
                   + f_ld(6, RETURN_URL.encode()) + (f_ld(7, enc_address(addr)) if addr else b''))
        data = self.grpc('/commerce.billing.v1.AcquisitionService/AttachPaymentMethod',
                         payload, referer=RETURN_URL)
        rec = first(data, 1) or b''
        if not rec:
            c, m = err_of(data)
            raise RuntimeError(f'绑卡失败: {c} {m}' if c else '绑卡无回执')
        return {'pm': (first(rec, 1) or b'').decode(),
                'brand': (first(rec, 3) or b'').decode(),
                'last4': (first(rec, 4) or b'').decode(),
                'country': (first(rec, 9) or b'').decode()}

    # ④ 扣款
    def acquire(self, cart_id: str, pm: str, addr: dict):
        payload = (f_ld(1, cart_id.encode()) + f_ld(2, f_ld(1, pm.encode()))
                   + f_ld(4, str(uuid.uuid4()).encode())
                   + (f_ld(7, enc_address(addr)) if addr else b'') + f_ld(10, RETURN_URL.encode()))
        data = self.grpc('/commerce.billing.v1.AcquisitionService/Acquire',
                         payload, referer=RETURN_URL)
        err = first(data, 5) or b''
        return {
            'ok': first(data, 1) == 1,
            'crec': (first(data, 2) or b'').decode(errors='replace') or None,
            'csub': (first(data, 3) or b'').decode(errors='replace') or None,
            'code': (first(err, 1) or b'').decode(errors='replace') or None,
            'msg': (first(err, 2) or b'').decode(errors='replace') or None,
        }


def enc_address(a: dict) -> bytes:
    return (f_ld(1, a['country'].encode()) + f_ld(2, a['zip'].encode())
            + f_ld(3, a['state'].encode()) + f_ld(4, a['line1'].encode())
            + f_ld(5, a['city'].encode()))


# ────────────────────────── Stripe（建卡） ──────────────────────────

def stripe_fingerprint(proxy=None):
    for _ in range(4):
        try:
            r = cf.post('https://m.stripe.com/6',
                        headers={'origin': 'https://js.stripe.com',
                                 'referer': 'https://js.stripe.com/', 'accept': '*/*'},
                        data='', impersonate='chrome131', timeout=20, proxy=proxy)
            j = r.json()
            if j.get('guid') and j.get('muid') and j.get('sid'):
                return j['guid'], j['muid'], j['sid']
        except Exception:
            pass
    return (uuid.uuid4().hex[:24] + '987feb',
            uuid.uuid4().hex[:24] + '138118',
            uuid.uuid4().hex[:24] + '64af92')


def elements_session(proxy=None):
    q = [('deferred_intent[mode]', 'setup'), ('deferred_intent[currency]', 'usd'),
         ('deferred_intent[setup_future_usage]', 'off_session'),
         ('deferred_intent[allowed_payment_method_types][0]', 'card'),
         ('deferred_intent[payment_method_creation_manual]', 'true'),
         ('currency', 'usd'), ('key', PK), ('_stripe_version', STRIPE_VERSION),
         ('elements_init_source', 'stripe.elements'), ('referrer_host', 'grok.com'),
         ('stripe_js_id', str(uuid.uuid4())), ('locale', 'en'),
         ('browser_timezone', 'America/New_York'), ('type', 'deferred_intent')]
    url = 'https://api.stripe.com/v1/elements/sessions?' + urlencode(q)
    for _ in range(4):
        try:
            r = cf.get(url, headers=STRIPE_HEADERS, impersonate='chrome131',
                       timeout=30, proxy=proxy)
            if r.status_code == 200:
                j = r.json()
                return j.get('session_id'), j.get('config_id')
        except Exception:
            pass
    return None, None


def create_pm(card, exp_m, exp_y, cvc, name, addr, ses_id, cfg_id, guid, muid, sid, proxy=None):
    data = {
        'billing_details[name]': name,
        'type': 'card', 'card[number]': card, 'card[cvc]': cvc,
        'card[exp_year]': exp_y, 'card[exp_month]': exp_m,
        'allow_redisplay': 'unspecified',
        'payment_user_agent': STRIPE_UA,
        'referrer': 'https://grok.com',
        'time_on_page': str(random.randint(40000, 120000)),
        'client_attribution_metadata[client_session_id]': str(uuid.uuid4()),
        'client_attribution_metadata[merchant_integration_source]': 'elements',
        'client_attribution_metadata[merchant_integration_subtype]': 'payment-element',
        'client_attribution_metadata[merchant_integration_version]': '2021',
        'client_attribution_metadata[payment_intent_creation_flow]': 'deferred',
        'client_attribution_metadata[payment_method_selection_flow]': 'merchant_specified',
        'client_attribution_metadata[merchant_integration_additional_elements][0]': 'payment',
        'guid': guid, 'muid': muid, 'sid': sid, 'key': PK,
        '_stripe_version': STRIPE_VERSION,
    }

    if addr:                     # --no-address 时整块不发送
        data.update({
            'billing_details[address][country]': addr['country'],
            'billing_details[address][postal_code]': addr['zip'],
            'billing_details[address][state]': addr['state'],
            'billing_details[address][line1]': addr['line1'],
            'billing_details[address][line2]': '',
            'billing_details[address][city]': addr['city'],
        })
    if ses_id:
        data['client_attribution_metadata[elements_session_id]'] = ses_id
    if cfg_id:
        data['client_attribution_metadata[elements_session_config_id]'] = cfg_id
    last = None
    for _ in range(3):
        try:
            r = cf.post('https://api.stripe.com/v1/payment_methods', headers=STRIPE_HEADERS,
                        data=data, impersonate='chrome131', timeout=30, proxy=proxy)
            j = r.json()
            return j.get('id'), j
        except Exception as e:
            last = e
    return None, {'error': {'message': f'网络失败: {str(last)[:120]}'}}


# ────────────────────────── 主流程 ──────────────────────────

def die(code, stage, msg):
    print(f'\n✗ [{stage}] {msg}')
    sys.exit(code)


def load_proxies(path):
    if not path or not os.path.exists(path):
        return []
    return [l.strip() for l in open(path, encoding='utf-8') if l.strip() and not l.startswith('#')]


def proxy_alive(proxy=None, tries=2):
    """轻量连通性预检：打 m.stripe.com/6，通了才算这个代理能用。"""
    for _ in range(tries):
        try:
            r = cf.get('https://m.stripe.com/6',
                       headers={'origin': 'https://js.stripe.com',
                                'referer': 'https://js.stripe.com/', 'accept': '*/*'},
                       data='', impersonate='chrome131', timeout=15, proxy=proxy)
            if r.status_code == 200:
                return True
        except Exception:
            pass
    return False


CARD_SEPS = ('----', '|', ';', '\t', ',', ':')
KV_KEYS = {'card', 'number', 'num', 'pan', 'exp', 'expiry', 'mm', 'yy', 'year', 'cvc',
           'cvv', 'cv2', 'name', 'holder', 'line1', 'addr', 'address', 'city',
           'state', 'zip', 'postal', 'postcode', 'country', 'region'}


def _card_tokens(line: str):
    """按 ---- / | / ; / 制表 / 逗号 / 冒号 切；都不是就按空白切。'#' 之后视为注释。"""
    line = line.split('#', 1)[0].strip()
    if not line:
        return []
    for sep in CARD_SEPS:
        if sep in line:
            return [p.strip() for p in line.split(sep) if p.strip()]
    if '=' in line:                      # key=value 行：只在 "键=" 前切，保住值里的空格
        return [p for p in re.split(r'\s+(?=[A-Za-z_]+\s*=)', line) if p]
    return [p for p in re.split(r'\s+', line) if p]


def parse_card_line(line: str):
    """解析一行卡信息，返回 dict（card/exp_m/exp_y/cvc/name/line1/city/state/zip/country）。

    标准序：卡号----月----年----CVV----姓名----地址行1----城市----州----邮编
    也接受：卡号|12/30|cvv|姓名|地址|城市|州|邮编（有效期合并写法）
    任意字段可用 key=value 覆盖：name=.. zip=.. exp=12/30 ...
    """
    toks = _card_tokens(line)
    if not toks:
        return None
    kv, pos = {}, []
    for t in toks:
        m = re.match(r'^([A-Za-z_]+)\s*=\s*(.+)$', t)
        if m and m.group(1).lower() in KV_KEYS:
            kv[m.group(1).lower()] = m.group(2).strip()
        else:
            pos.append(t)

    out = {}
    card = exp_m = exp_y = cvc = None
    rest = []
    for t in pos:
        d = re.sub(r'\D', '', t)
        if card is None and re.fullmatch(r'[\d \-]{13,25}', t) and 13 <= len(d) <= 19:
            card = d
            continue
        m = re.fullmatch(r'(\d{1,2})\s*[/\-.]\s*(\d{2,4})', t)
        if exp_m is None and m:
            exp_m, exp_y = m.group(1), m.group(2)
            continue
        rest.append(t)

    # 拆开的 月 / 年
    if exp_m is None and len(rest) >= 2:
        if re.fullmatch(r'\d{1,2}', rest[0]) and 1 <= int(rest[0]) <= 12 \
                and re.fullmatch(r'\d{2}|\d{4}', rest[1]):
            exp_m, exp_y = rest[0], rest[1]
            rest = rest[2:]
    # CVV
    if cvc is None and rest and re.fullmatch(r'\d{3,4}', rest[0]):
        cvc = rest[0]
        rest = rest[1:]

    if card:
        out['card'] = card
    if exp_m:
        out['exp_m'], out['exp_y'] = exp_m, exp_y
    if cvc:
        out['cvc'] = cvc

    # 余下 5 段按标准序；不足 5 段则按形状猜（邮编/州/街道/姓名/城市）
    if len(rest) >= 5:
        for k, v in zip(('name', 'line1', 'city', 'state', 'zip'), rest):
            out[k] = v
        if len(rest) >= 6:
            out['country'] = rest[5]
    else:
        for t in rest:
            if 'zip' not in out and re.fullmatch(r'\d{5}(-\d{4})?', t):
                out['zip'] = t
            elif 'state' not in out and re.fullmatch(r'[A-Za-z]{2}', t):
                out['state'] = t
            elif 'line1' not in out and re.search(r'\d', t) and re.search(r'[A-Za-z]', t):
                out['line1'] = t
            elif 'name' not in out:
                out['name'] = t
            elif 'city' not in out:
                out['city'] = t

    kvmap = {'number': 'card', 'num': 'card', 'pan': 'card', 'holder': 'name',
             'addr': 'line1', 'address': 'line1', 'postal': 'zip',
             'postcode': 'zip', 'cvv': 'cvc', 'cv2': 'cvc'}
    for k, v in kv.items():
        k = kvmap.get(k, k)
        if k == 'exp':
            m = re.fullmatch(r'(\d{1,2})\s*[/\-.]\s*(\d{2,4})', v)
            if m:
                out['exp_m'], out['exp_y'] = m.group(1), m.group(2)
        elif k == 'mm':
            out['exp_m'] = v
        elif k == 'yy':
            out['exp_y'] = v
        elif k == 'year':
            out['exp_y'] = v
        else:
            out[k] = v
    if out.get('card'):
        out['card'] = re.sub(r'\D', '', out['card'])
    return out


def load_card_file(path, index=0):
    """读卡文件，返回 (第 index 张卡的 dict, 文件里解析出的总张数)。"""
    if not os.path.exists(path):
        die(2, '参数', f'卡文件不存在: {path}')
    cards = []
    for _n, line in enumerate(open(path, encoding='utf-8-sig'), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        c = parse_card_line(line)
        if c and c.get('card'):
            cards.append(c)
    if not cards:
        die(2, '参数', f'{path} 里没解析出卡号。格式：卡号----月----年----CVV'
                      f'----姓名----地址行1----城市----州----邮编')
    if not 0 <= index < len(cards):
        die(2, '参数', f'--card-index {index} 越界，文件里共 {len(cards)} 张（从 0 开始）')
    return cards[index], len(cards)

def save_success(path, email, src, sso, last4, lines):
    """把一次成功记录追加到 txt。注意：文件里含 sso（等同登录凭据），不要外发。"""
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    block = [f'# {now}',
             f'账号 : {email or "(单号模式未标注)"}',
             f'来源 : {src or "-"}',
             f'sso  : {sso}',
             f'卡   : ****{last4}' if last4 else '卡   : (未记录)', '']
    block += [f'  {str(l).strip()}' for l in lines if str(l).strip()]
    block.append('-' * 44)
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write('\n'.join(block) + '\n')
        return os.path.abspath(path)
    except Exception as e:
        print(f'  ! 写结果文件失败: {str(e)[:80]}')
        return None


def load_accounts(path):
    """逐行抽账号：返回 [{line, email, sso}]。台账那种 邮箱----密码----sso----uid 也认。"""
    if not os.path.exists(path):
        die(2, '参数', f'账号文件不存在: {path}')
    out = []
    for n, line in enumerate(open(path, encoding='utf-8-sig', errors='replace'), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        seg = [x.strip() for x in s.split('----')]
        m = SSO_RE.search(re.sub(r'-{2,}', '-', s))
        if m:
            out.append({'line': n, 'email': seg[0] if seg else '', 'sso': m.group(0)})
    if not out:
        die(2, '参数', f'{path} 里没找到任何 sso')
    return out


_BATCH = {'active': False}      # 批量模式下由外层统一写结果文件，避免重复记录


def run_batch(a):
    """批量模式：台账里逐个号跑到底，成功即停。

    继续 / 停止的判据：
      没有试用资格 或 应付≠0   → 换下一个号（问题在号）
      建卡 / 绑卡 / 支付被拒    → 立即停（问题在卡，换号无用）
      提交结果不确定           → 立即停（避免重复扣款 / 烧掉卡额度）
      网络或前置失败           → 换下一个号
    """
    accts = load_accounts(a.acct_file)
    start = max(0, a.start or 0)
    limit = a.max_tries or 10
    sel = accts[start:start + limit]
    if not sel:
        die(2, '参数', f'--start {start} 超出范围，文件里共 {len(accts)} 个号')

    skip = {'--acct-file', '--max-tries', '--start'}
    cleaned, i = [], 0
    for t in sys.argv[1:]:
        if t in skip:
            i += 1
            continue
        if i:
            i -= 1
            continue
        if any(t.startswith(k + '=') for k in skip):
            continue
        cleaned.append(t)

    print(f'批量模式：文件里 {len(accts)} 个号；本轮{"检查" if a.check_only else "试"}第 {start + 1}–{start + len(sel)} 个')
    check_stats = {'eligible': [], 'active': [], 'ineligible': [], 'failed': []}
    for idx, acc in enumerate(sel, start + 1):
        tag = (acc['email'] or f"第{acc['line']}行")[:34]
        sys.argv = ['grok_trial.py'] + cleaned + ['--sso', acc['sso']]

        buf, real = io.StringIO(), sys.stdout
        try:
            sys.stdout = buf
            try:
                _BATCH['active'] = True
                try:
                    code = main()
                finally:
                    _BATCH['active'] = False
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        finally:
            sys.stdout = real
        out = buf.getvalue()
        lines = [l for l in out.strip().splitlines() if l.strip()]

        if a.check_only:
            if '已有 ACTIVE/TRIALING 订阅' in out:
                print(f'[{idx}/{len(accts)}] {tag} → 已有 ACTIVE/TRIALING 订阅')
                check_stats['active'].append(tag)
            elif code == 0:
                print(f'[{idx}/{len(accts)}] {tag} → ✓ 有 $0 试用资格')
                check_stats['eligible'].append(f'{tag}（第 {acc["line"]} 行）')
            elif '没有试用资格' in out or ('应付' in out and '≠ 0' in out):
                print(f'[{idx}/{len(accts)}] {tag} → ✗ 无试用资格 / 非 $0')
                check_stats['ineligible'].append(tag)
            else:
                reason = lines[-1].strip()[:60] if lines else f'exit={code}'
                print(f'[{idx}/{len(accts)}] {tag} → ! 检查失败（{reason}）')
                check_stats['failed'].append(tag)
            continue

        if code == 0 and '已有 ACTIVE/TRIALING 订阅' in out:
            print(f'[{idx}/{len(accts)}] {tag} → 已有 ACTIVE/TRIALING 订阅，换下一个')
            continue

        if code == 0:
            picks = [l.strip() for l in lines
                     if l.strip().startswith(('[7]', '[8]'))
                     or 'periodEnd' in l or 'dominantPlan' in l]
            m4 = re.search(r'\*{4}(\d{4})', out)
            saved = save_success(a.out, acc['email'], f"第 {acc['line']} 行", acc['sso'],
                                 m4.group(1) if m4 else '', picks)
            print(f'[{idx}/{len(accts)}] {tag} → ✓ 订阅成功')
            print(f'    账号 : {acc["email"] or "?"}（文件第 {acc["line"]} 行）')
            print(f'    sso  : {acc["sso"]}')
            for l in picks:
                print(f'    {l}')
            print(f'    → 已追加到 {saved}' if saved else '    → 结果文件写入失败（见上方提示）')
            print('\n成功即停，其余账号未再尝试。')
            return 0

        if '没有试用资格' in out or ('应付' in out and '≠ 0' in out):
            print(f'[{idx}/{len(accts)}] {tag} → 无试用资格 / 非 $0，换下一个')
            continue

        if code == 3:
            print(f'[{idx}/{len(accts)}] {tag} → 提交结果不确定，立即停止')
            for l in lines[-16:]:
                print(f'    {l.strip()}')
            return 3

        if code == 4 or '建卡' in out or '绑卡' in out:
            print(f'[{idx}/{len(accts)}] {tag} → 卡/支付被拒，立即停止（换号无用）')
            for l in lines[-16:]:
                print(f'    {l.strip()}')
            return code or 4

        print(f'[{idx}/{len(accts)}] {tag} → 网络/前置失败，换下一个'
              + (f'（{lines[-1].strip()[:50]}）' if lines else ''))

    if a.check_only:
        print(f'\n批量验资格完成：共检查 {len(sel)} 个 | '
              f'有资格 {len(check_stats["eligible"])} | '
              f'已有订阅 {len(check_stats["active"])} | '
              f'无资格 {len(check_stats["ineligible"])} | '
              f'失败 {len(check_stats["failed"])}')
        if check_stats['eligible']:
            print('有 $0 试用资格的账号：')
            for item in check_stats['eligible']:
                print(f'  ✓ {item}')
        return 0

    print('\n本轮没有成功；可调大 --max-tries 或用 --start 往后翻。')
    return 1


def resolve_sso(a):
    if a.sso:
        m = SSO_RE.search(re.sub(r'-{2,}', '-', a.sso.strip()))
        return m.group(0) if m else a.sso.strip()
    if a.sso_file:
        for line in open(a.sso_file, encoding='utf-8-sig'):
            if line.strip():
                m = SSO_RE.search(re.sub(r'-{2,}', '-', line))
                if m:
                    return m.group(0)
        die(2, '参数', f'{a.sso_file} 里没找到 sso')
    die(2, '参数', '需要 --sso 或 --sso-file')


def main():
    ap = argparse.ArgumentParser(description='Grok $0 七天试用（默认不扣款）')
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--sso', help='sso JWT 串')
    src.add_argument('--sso-file', help='从文件里取第一行里的 sso')
    src.add_argument('--acct-file', help='账号台账/任意 txt：逐行抽 sso，逐个试到订阅成功（批量模式）')
    ap.add_argument('--check-only', action='store_true', help='只验资格与 $0 应付，不建卡')
    ap.add_argument('--card')
    ap.add_argument('--card-file', help='卡文件：卡号----月----年----CVV----姓名----地址行1----城市----州----邮编'
                                        '（也认 | , : 分隔与 key=value；一行一张）')
    ap.add_argument('--card-index', type=int, default=0,
                    help='卡文件里取第几张（从 0 开始，默认 0）。一卡一次试用，被拒就换下一张')
    ap.add_argument('--no-address', action='store_true',
                    help='不提供账单地址（实测服务端会拒 ADDRESS_REQUIRED；仅用于复现结论）')
    ap.add_argument('--exp', help='MM/YY')
    ap.add_argument('--cvc')
    ap.add_argument('--name', help='持卡人姓名（与卡一致）')
    ap.add_argument('--country', default='US')
    ap.add_argument('--zip', help='账单邮编（与卡一致）')
    ap.add_argument('--state', help='账单州/省（与卡一致）')
    ap.add_argument('--line1', help='账单地址行1（与卡一致）')
    ap.add_argument('--city', help='账单城市（与卡一致）')
    ap.add_argument('--region', default='US', help='地区码（默认 US）')
    ap.add_argument('--sku', default=SKU_PREMIUM, help='SKU（试用只有 Premium 有）')
    ap.add_argument('--promo-code', help='促销码（无效会返回 PROMO_CODE_INVALID）')
    ap.add_argument('--commit', action='store_true', help='真提交（试用应为 $0）')
    ap.add_argument('--proxy', help='单个代理，如 http://u:p@host:port')
    ap.add_argument('--proxy-file', help='代理池文件，一行一条')
    ap.add_argument('--no-proxy', action='store_true', help='强制直连')
    ap.add_argument('--retries', type=int, default=4, help='网络失败换代理重试次数')
    ap.add_argument('--max-tries', type=int, default=10,
                    help='批量模式：本轮最多试几个号（默认 10）')
    ap.add_argument('--start', type=int, default=0,
                    help='批量模式：从第几个号开始（0 起，默认 0）')
    ap.add_argument('--out', default='trial_success.txt',
                    help='成功后把账号 / sso / [7][8] 结果追加写到这个 txt（默认 trial_success.txt）')
    a = ap.parse_args()

    if a.acct_file:
        return run_batch(a)

    sso = resolve_sso(a)
    if not SSO_RE.match(sso):
        die(2, '参数', '--sso 看起来不是合法 JWT')

    pool = [] if a.no_proxy else load_proxies(a.proxy_file)
    if a.proxy and not a.no_proxy:
        pool = [a.proxy]

    def pick():
        return random.choice(pool) if pool else None

    def call(fn, stage, n=None):
        last = None
        for _ in range(n or a.retries):
            cli = Client(sso, proxy=pick())
            try:
                return cli, fn(cli)
            except Exception as e:
                last = e
        die(2, stage, f'重试后仍失败: {str(last)[:200]}')

    print(f'账号 sso 已载入（长度 {len(sso)}）  | 代理: '
          f'{"池 " + str(len(pool)) if pool else ("单个" if a.proxy else "直连")}')

    # ① 是否已订阅
    cli, body = call(lambda c: c.subscriptions(), '前置')
    if 'SUBSCRIPTION_STATUS_ACTIVE' in body or 'SUBSCRIPTION_STATUS_TRIALING' in body:
        print('  [1] 该号已有 ACTIVE/TRIALING 订阅 → 无需再开')
        return 0
    print('  [1] 未订阅 ✓')

    # ② 建单，必须带试用权益
    import base64

    def mint(c):
        pps, exp = c.create_session(a.region, PLATFORMS_IOS, True, a.promo_code)
        b = pps.split('.')[2]
        b += '=' * (-len(b) % 4)
        ents = set(ENTRY_RE.findall(base64.urlsafe_b64decode(b).decode('latin1')))
        if TRIAL_MARK not in ents:
            die(2, '建单', f'该号没有试用资格（会话里没有 {TRIAL_MARK}）')
        return pps

    cli, pps = call(mint, '建单')
    print(f'  [2] 试用会话 ✓ 含 {TRIAL_MARK}')

    # ③ 购物车，应付必须为 0
    cli, c = call(lambda x: x.cart(pps, a.sku), '购物车')
    print(f'  [3] cart={c["id"]}  总额={c["currency"]} {c["total"]}  '
          f'应付={"无金额(=0)" if c["due"] is None else c["due"]}')
    if c['due']:
        die(2, '购物车', f'应付 {c["due"]} ≠ 0，不是 $0 试用，已停止')

    if a.check_only:
        print('\n✓ 检查通过：有试用资格且应付 $0（未建卡、未扣款）')
        return 0

    # 卡与账单信息：命令行优先，缺的项由 --card-file 补
    cf = {}
    if a.card_file:
        cf, total = load_card_file(a.card_file, a.card_index)
        print(f'  卡文件 {a.card_file} 共 {total} 张，取第 {a.card_index} 张')
    for k in ('name', 'line1', 'city', 'state', 'zip'):
        if not getattr(a, k) and cf.get(k):
            setattr(a, k, cf[k])
    if not a.card and cf.get('card'):
        a.card = cf['card']
    if not a.cvc and cf.get('cvc'):
        a.cvc = cf['cvc']
    if not a.exp and cf.get('exp_m'):
        a.exp = f'{cf["exp_m"]}/{cf["exp_y"]}'
    if a.country == 'US' and cf.get('country'):
        a.country = cf['country']

    need = ['card', 'exp', 'cvc', 'name']
    if not a.no_address:
        need += ['zip', 'state', 'line1', 'city']
    missing = [k for k in need if not getattr(a, k)]
    if missing:
        die(2, '参数', '继续需要这些参数（命令行或 --card-file）: '
                      + ', '.join('--' + m for m in missing))

    m = re.match(r'\s*(\d{1,2})\s*[/\-.]\s*(\d{2,4})', a.exp)
    if not m:
        die(2, '参数', '有效期需 MM/YY 或 MM/YYYY')
    exp_m, exp_y = m.group(1), m.group(2)
    if len(exp_y) == 2:
        exp_y = '20' + exp_y
    card = re.sub(r'\D', '', str(a.card))
    cvc = re.sub(r'\D', '', str(a.cvc))
    if not 13 <= len(card) <= 19:
        die(2, '参数', f'卡号位数不对（{len(card)} 位），应为 13–19 位数字')
    if not re.fullmatch(r'\d{3,4}', cvc):
        die(2, '参数', 'CVC 应为 3–4 位数字')
    if a.no_address:
        print(f'  用卡 ****{card[-4:]}  {int(exp_m):02d}/{exp_y}  {a.name} | 地址: 不提供')
        addr = {}
    else:
        print(f'  用卡 ****{card[-4:]}  {int(exp_m):02d}/{exp_y}  '
              f'{a.name} | {a.line1}, {a.city}, {a.state} {a.zip} {a.country}')
        addr = {'country': a.country, 'zip': a.zip, 'state': a.state,
                'line1': a.line1, 'city': a.city}

    # ④ 指纹
    guid, muid, sid = stripe_fingerprint(pick())
    print(f'  [4] Stripe 指纹 ✓ guid={guid[:8]}…')

    # ⑤ 建卡（网络类失败换代理重试；业务类拒绝如 decline 不重试，避免同一张卡连撞）
    ses_id, cfg_id = elements_session(pick())
    tries = max(3, a.retries)
    pm, j = None, {}
    for k in range(tries):
        pm, j = create_pm(card, exp_m, exp_y, cvc, a.name, addr, ses_id, cfg_id,
                          guid, muid, sid, pick())
        if pm:
            break
        err = (j or {}).get('error') or {}
        if err.get('code'):           # 有 Stripe 错误码 = 业务性结果，不再重试
            break
        print(f'  [5] 网络类失败，换代理重试 {k + 1}/{tries}: '
              f'{str(err.get("message"))[:90]}')
    if not pm:
        err = (j or {}).get('error') or {}
        die(4, '建卡', f'{err.get("code")} {err.get("message")} (decline={err.get("decline_code")})')
    ci = j.get('card') or {}
    print(f'  [5] pm={pm}  {ci.get("brand")} ****{ci.get("last4")} '
          f'{ci.get("country")}/{ci.get("funding")} ✓')

    # ⑥ 绑卡
    cli, rec = call(lambda x: x.attach(c['id'], pm, addr), '绑卡')
    print(f'  [6] 绑卡 ✓ ****{rec["last4"]} {rec["brand"]} {rec["country"]}')

    if not a.commit:
        print('\n⏸ 已到绑卡为止（未提交、无扣款）。确认无误后加 --commit 真正提交。')
        return 0

    # ⑦ 提交
    #   提交前先确认代理真的通（断连一次就可能白烧掉这张卡的试用额度）
    #   提交后若断连，立刻核对订阅状态，把"到底有没有生效"讲清楚
    def subs_state():
        for _ in range(3):
            try:
                body = Client(sso, proxy=pick()).subscriptions()
            except Exception:
                continue
            if 'SUBSCRIPTION_STATUS_ACTIVE' in body or 'SUBSCRIPTION_STATUS_TRIALING' in body:
                return 'active'
            if '"subscriptions"' in body:
                return 'free'
        return None

    def pick_alive(tries=8):
        """挑一个预检通过的代理；都没有就返回 None（直连/原代理继续）"""
        for _ in range(tries):
            p = pick()
            if p is None:
                return None
            if proxy_alive(p, tries=1):
                print(f'  [7] 代理预检 ✓ {p.split("@")[-1]}')
                return p
            print(f'  [7] 代理预检 ✗ {p.split("@")[-1]}，换下一个')
        return None

    gp = pick_alive()
    acli = Client(sso, proxy=gp) if gp else cli
    try:
        res = acli.acquire(c['id'], pm, addr)
    except Exception as e:
        print(f'  [7] ✗ 提交中断（不重试，避免重复扣款）: {str(e)[:140]}')
        st = subs_state()
        if st == 'active':
            print('      复核：订阅已是 ACTIVE/TRIALING → 服务端其实已生效，按成功处理')
            print('      （若你也不想留这个订阅，可到 grok.com 订阅页取消，取消后本周期内仍可用）')
            res = {'ok': True, 'crec': None, 'csub': None, 'code': None, 'msg': None}
        elif st == 'free':
            print('      复核：订阅仍为 free → 本次没建立订阅。可换代理重跑同一张卡；')
            print('      若重跑返回 TRIAL_CARD_ALREADY_USED，说明这张卡的试用额度已被记走，只能换卡。')
            return 3
        else:
            print('      复核失败（读不到订阅状态）→ 先别用同一张卡重跑，去 grok.com 订阅页确认后再决定。')
            return 3

    v_line = (f'[7] verdict={"成功" if res["ok"] else "失败"} crec={res["crec"]} '
              f'csub={res["csub"]} err={res["code"]}/{res["msg"]}')
    print('  ' + v_line)
    if not res['ok']:
        if (res['code'] or '') == 'TRIAL_CARD_ALREADY_USED':
            print('\n  这张卡的试用额度已被用掉（一卡一次试用；额度记在卡上，不记在号上）。')
            print('  换卡重跑：把新卡加进 --card-file，用 --card-index 指到它，其余参数不变。')
        return 4

    # ⑧ 核验（结果同时落到 --out 指定的 txt）
    time.sleep(5)
    rec = [v_line]
    cli, body = call(lambda x: x.subscriptions(), '核验')
    try:
        s0 = (json.loads(body).get('subscriptions') or [{}])[0]
        off = s0.get('activeOffer') or {}
        l8 = (f'[8] status={s0.get("status")} tier={s0.get("tier")} '
              f'offer={off.get("type")} trialDays={(off.get("freeTrial") or {}).get("trialDays")}')
        l8b = f'periodEnd={s0.get("billingPeriodEnd")}'
        print('  ' + l8)
        print('      ' + l8b)
        rec += [l8, l8b]
    except Exception:
        print('  [8] 订阅解析失败:', body[:120])
        rec.append(f'[8] 订阅解析失败: {body[:120]}')
    cli, prof = call(lambda x: x.profile(), '核验')
    if prof:
        p = prof.get('profile') or {}
        lp = (f'dominantPlan={p.get("dominantPlan")} '
              f'rank={((p.get("limits") or {}).get("plan.rank") or {}).get("count")}')
        print('      ' + lp)
        rec.append(lp)

    if _BATCH['active']:          # 批量模式：结果文件由 run_batch 统一写，避免重复记录
        print('\n✓ 完成')
        return 0
    saved = save_success(a.out, '', '--sso 单号模式', sso, card[-4:], rec)
    print('\n✓ 完成' + (f'；结果已追加到 {saved}' if saved else ''))
    return 0


if __name__ == '__main__':
    if len(sys.argv) == 1:          # 不带参数：直接打印用法，方便别人第一次打开
        print(__doc__)
        print('\n（加上 --help 看完整参数表）')
        sys.exit(0)
    sys.exit(main() or 0)
