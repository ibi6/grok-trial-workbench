#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Grok Trial 工作台后端服务
仅监听 127.0.0.1 本地回环地址，零第三方额外依赖（仅复用 grok_trial.py 的解析与代理检测能力）。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'data'
WEB_DIR = BASE_DIR / 'web'
SCRIPT_PATH = BASE_DIR / 'grok_trial.py'
SUCCESS_FILE = DATA_DIR / 'trial_success.txt'
ACCOUNTS_FILE = DATA_DIR / 'accounts.txt'
CARDS_FILE = DATA_DIR / 'cards.txt'
PROXIES_FILE = DATA_DIR / 'proxies.txt'

DATA_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR))
try:
    import grok_trial as gt
except Exception as exc:
    gt = None
    print(f'[WARN] 无法导入 grok_trial.py: {exc}')


class TaskRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.running = False
        self.logs: list[str] = []
        self.exit_code: int | None = None
        self.started_at: str | None = None
        self.ended_at: str | None = None
        self.stage: str = ''
        self.mode: str = ''
        self.cmd_preview: str = ''

    def append_log(self, line: str) -> None:
        with self._lock:
            self.logs.append(line.rstrip('\r\n'))
            if len(self.logs) > 5000:
                self.logs = self.logs[-4000:]

    def state(self) -> dict:
        with self._lock:
            return {
                'running': self.running,
                'pid': self.proc.pid if self.proc and self.running else None,
                'exit_code': self.exit_code,
                'started_at': self.started_at,
                'ended_at': self.ended_at,
                'stage': self.stage,
                'mode': self.mode,
                'cmd_preview': self.cmd_preview,
                'log_count': len(self.logs),
            }

    def get_logs(self, offset: int = 0) -> dict:
        with self._lock:
            offset = max(0, offset)
            return {
                'offset': offset,
                'next': len(self.logs),
                'lines': self.logs[offset:],
                'running': self.running,
                'exit_code': self.exit_code,
            }

    def start(self, cmd: list[str], cmd_preview: str, mode: str, stage: str) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return False, '当前已有任务正在运行，请先等待结束或点击停止'
            self.logs = []
            self.exit_code = None
            self.started_at = time.strftime('%Y-%m-%d %H:%M:%S')
            self.ended_at = None
            self.stage = stage
            self.mode = mode
            self.cmd_preview = cmd_preview
            self.running = True

            env = os.environ.copy()
            env['PYTHONUNBUFFERED'] = '1'
            env['PYTHONIOENCODING'] = 'utf-8'

            self.proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
                env=env,
            )

        self.append_log(f'>>> 启动任务 [{self.started_at}] 模式={mode} 阶段={stage}')
        self.append_log(f'>>> 命令: {cmd_preview}')
        self.append_log('-' * 60)

        t = threading.Thread(target=self._reader, daemon=True)
        t.start()
        return True, 'ok'

    def _reader(self) -> None:
        proc = self.proc
        if not proc or not proc.stdout:
            return
        try:
            for line in proc.stdout:
                self.append_log(line)
        except Exception as exc:
            self.append_log(f'[工作台] 读取输出异常: {exc}')
        finally:
            code = proc.wait()
            with self._lock:
                self.exit_code = code
                self.running = False
                self.ended_at = time.strftime('%Y-%m-%d %H:%M:%S')
            self.append_log('-' * 60)
            self.append_log(f'>>> 任务结束 [{self.ended_at}] 退出码={code}')

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            if not self.running or not self.proc:
                return False, '当前没有运行中的任务'
            proc = self.proc
        try:
            proc.terminate()
            self.append_log('[工作台] 已发送终止信号，正在停止任务...')
            return True, '已发送停止信号'
        except Exception as exc:
            return False, f'停止失败: {exc}'


RUNNER = TaskRunner()


def mask_card(num: str) -> str:
    d = re.sub(r'\D', '', num or '')
    if len(d) < 4:
        return '****'
    return '*' * max(4, len(d) - 4) + d[-4:]


def preview_cards(text: str) -> list[dict]:
    items = []
    for idx, raw in enumerate((text or '').splitlines()):
        s = raw.strip()
        if not s or s.startswith('#'):
            continue
        parsed = gt.parse_card_line(raw) if gt else None
        if not parsed or not parsed.get('card'):
            items.append({
                'index': len(items),
                'line': idx + 1,
                'valid': False,
                'raw_hint': s[:20] + ('...' if len(s) > 20 else ''),
                'error': '未解析出有效卡号',
            })
            continue
        exp = ''
        if parsed.get('exp_m') and parsed.get('exp_y'):
            exp = f"{parsed['exp_m']}/{parsed['exp_y']}"
        items.append({
            'index': len(items),
            'line': idx + 1,
            'valid': True,
            'card_masked': mask_card(parsed.get('card', '')),
            'exp': exp,
            'has_cvc': bool(parsed.get('cvc')),
            'name': parsed.get('name', ''),
            'address': ', '.join(
                x for x in [parsed.get('line1'), parsed.get('city'), parsed.get('state'), parsed.get('zip'), parsed.get('country')]
                if x
            ),
        })
    return items


def count_accounts(text: str) -> int:
    if not text:
        return 0
    cnt = 0
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        if gt and gt.SSO_RE.search(re.sub(r'-{2,}', '-', s)):
            cnt += 1
    return cnt


def count_proxies(text: str) -> int:
    return sum(1 for l in (text or '').splitlines() if l.strip() and not l.strip().startswith('#'))


def parse_success_records() -> list[dict]:
    if not SUCCESS_FILE.exists():
        return []
    content = SUCCESS_FILE.read_text(encoding='utf-8', errors='replace')
    blocks = [b.strip() for b in content.split('-' * 44) if b.strip()]
    records = []
    for b in reversed(blocks):
        rec = {'time': '', 'account': '', 'source': '', 'sso': '', 'card': '', 'details': []}
        for line in b.splitlines():
            ls = line.strip()
            if ls.startswith('# '):
                rec['time'] = ls[2:].strip()
            elif ls.startswith('账号 :'):
                rec['account'] = ls.split(':', 1)[1].strip()
            elif ls.startswith('来源 :'):
                rec['source'] = ls.split(':', 1)[1].strip()
            elif ls.startswith('sso  :'):
                rec['sso'] = ls.split(':', 1)[1].strip()
            elif ls.startswith('卡   :'):
                rec['card'] = ls.split(':', 1)[1].strip()
            elif ls:
                rec['details'].append(ls)
        if rec['sso'] or rec['details']:
            records.append(rec)
    return records


def read_text_safe(path: Path) -> str:
    if not path.exists():
        return ''
    return path.read_text(encoding='utf-8', errors='replace')


def build_command(payload: dict) -> tuple[list[str], str, str, str]:
    mode = payload.get('mode', 'single')
    stage = payload.get('stage', 'check')  # check | attach | commit
    if mode not in ('single', 'batch'):
        raise ValueError('无效的运行模式')
    if stage not in ('check', 'attach', 'commit'):
        raise ValueError('无效的执行阶段')

    cmd = [sys.executable, '-u', str(SCRIPT_PATH)]
    preview = ['python', 'grok_trial.py']

    # 账号来源
    if mode == 'single':
        sso = (payload.get('sso') or '').strip()
        if not sso:
            raise ValueError('单号模式下必须填写 sso JWT')
        cmd += ['--sso', sso]
        preview += ['--sso', f'{sso[:16]}...{sso[-8:]}' if len(sso) > 28 else '***']
    else:
        accounts_text = payload.get('accounts_text') or ''
        if not accounts_text.strip():
            raise ValueError('批量模式下账号列表不能为空')
        ACCOUNTS_FILE.write_text(accounts_text, encoding='utf-8')
        start = max(0, int(payload.get('start') or 0))
        max_tries = max(1, int(payload.get('max_tries') or 10))
        cmd += ['--acct-file', str(ACCOUNTS_FILE), '--start', str(start), '--max-tries', str(max_tries)]
        preview += ['--acct-file', 'data/accounts.txt', '--start', str(start), '--max-tries', str(max_tries)]

    # 输出文件统一落到 data/trial_success.txt
    cmd += ['--out', str(SUCCESS_FILE)]
    preview += ['--out', 'data/trial_success.txt']

    # 通用参数
    region = (payload.get('region') or 'US').strip() or 'US'
    retries = max(1, min(20, int(payload.get('retries') or 4)))
    cmd += ['--region', region, '--retries', str(retries)]
    preview += ['--region', region, '--retries', str(retries)]

    promo = (payload.get('promo_code') or '').strip()
    if promo:
        cmd += ['--promo-code', promo]
        preview += ['--promo-code', promo]

    # 代理参数
    proxy_mode = payload.get('proxy_mode', 'none')
    if proxy_mode == 'none':
        cmd.append('--no-proxy')
        preview.append('--no-proxy')
    elif proxy_mode == 'single':
        proxy_single = (payload.get('proxy_single') or '').strip()
        if not proxy_single:
            raise ValueError('已选择单个代理，但代理地址为空')
        cmd += ['--proxy', proxy_single]
        preview += ['--proxy', proxy_single.split('@')[-1] if '@' in proxy_single else proxy_single]
    elif proxy_mode == 'pool':
        proxies_text = payload.get('proxies_text') or ''
        if not count_proxies(proxies_text):
            raise ValueError('已选择代理池，但代理列表为空')
        PROXIES_FILE.write_text(proxies_text, encoding='utf-8')
        cmd += ['--proxy-file', str(PROXIES_FILE)]
        preview += ['--proxy-file', 'data/proxies.txt']

    # 执行阶段与卡信息
    if stage == 'check':
        cmd.append('--check-only')
        preview.append('--check-only')
    else:
        card_mode = payload.get('card_mode', 'form')
        if card_mode == 'pool':
            cards_text = payload.get('cards_text') or ''
            parsed = preview_cards(cards_text)
            valid_cards = [c for c in parsed if c.get('valid')]
            if not valid_cards:
                raise ValueError('卡池中没有解析出有效卡号')
            CARDS_FILE.write_text(cards_text, encoding='utf-8')
            card_index = max(0, int(payload.get('card_index') or 0))
            if card_index >= len(valid_cards):
                raise ValueError(f'--card-index {card_index} 越界，有效卡共 {len(valid_cards)} 张（从 0 开始）')
            cmd += ['--card-file', str(CARDS_FILE), '--card-index', str(card_index)]
            preview += ['--card-file', 'data/cards.txt', '--card-index', str(card_index)]
            # 若卡池该行未带账单地址，自动用表单里的免税州地址补齐
            sel_card = valid_cards[card_index]
            if not sel_card.get('address'):
                cf = payload.get('card_form') or {}
                for flag, key in (('--country', 'country'), ('--state', 'state'),
                                  ('--city', 'city'), ('--zip', 'zip'), ('--line1', 'line1')):
                    val = (cf.get(key) or '').strip()
                    if val:
                        cmd += [flag, val]
                        preview += [flag, val]
        else:
            cf = payload.get('card_form') or {}
            card = re.sub(r'\D', '', str(cf.get('card') or ''))
            exp = (cf.get('exp') or '').strip()
            cvc = re.sub(r'\D', '', str(cf.get('cvc') or ''))
            name = (cf.get('name') or '').strip()
            no_addr = bool(cf.get('no_address'))
            if not (card and exp and cvc and name):
                raise ValueError('单卡模式下必须填写卡号、有效期、CVC 和持卡人姓名')
            cmd += ['--card', card, '--exp', exp, '--cvc', cvc, '--name', name]
            preview += ['--card', mask_card(card), '--exp', exp, '--cvc', '***', '--name', name]
            if no_addr:
                cmd.append('--no-address')
                preview.append('--no-address')
            else:
                country = (cf.get('country') or 'US').strip() or 'US'
                zip_code = (cf.get('zip') or '').strip()
                state = (cf.get('state') or '').strip()
                city = (cf.get('city') or '').strip()
                line1 = (cf.get('line1') or '').strip()
                if not (zip_code and state and city and line1):
                    raise ValueError('请完整填写账单地址（国家/州/城市/街道/邮编）')
                cmd += [
                    '--country', country,
                    '--zip', zip_code,
                    '--state', state,
                    '--city', city,
                    '--line1', line1,
                ]
                preview += ['--country', country, '--zip', zip_code, '--state', state, '--city', city]

        if stage == 'commit':
            cmd.append('--commit')
            preview.append('--commit')

    return cmd, ' '.join(preview), mode, stage


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, format: str, *args) -> None:
        return  # 保持控制台干净

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, path: Path) -> None:
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND, 'index.html not found')
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        ln = int(self.headers.get('Content-Length') or 0)
        if ln <= 0:
            return {}
        raw = self.rfile.read(ln)
        return json.loads(raw.decode('utf-8'))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ('/', '/index.html'):
            self._send_html(WEB_DIR / 'index.html')
            return

        if parsed.path == '/api/state':
            accts = read_text_safe(ACCOUNTS_FILE)
            cards = read_text_safe(CARDS_FILE)
            proxies = read_text_safe(PROXIES_FILE)
            self._send_json({
                'task': RUNNER.state(),
                'counts': {
                    'accounts': count_accounts(accts),
                    'cards': len([c for c in preview_cards(cards) if c.get('valid')]),
                    'proxies': count_proxies(proxies),
                },
                'success_records': parse_success_records(),
            })
            return

        if parsed.path == '/api/logs':
            qs = parse_qs(parsed.query)
            offset = int((qs.get('offset') or ['0'])[0])
            self._send_json(RUNNER.get_logs(offset))
            return

        if parsed.path == '/api/lists':
            cards = read_text_safe(CARDS_FILE)
            self._send_json({
                'accounts_text': read_text_safe(ACCOUNTS_FILE),
                'cards_text': cards,
                'proxies_text': read_text_safe(PROXIES_FILE),
                'cards_preview': preview_cards(cards),
            })
            return

        self.send_error(HTTPStatus.NOT_FOUND, 'Not Found')

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            payload = self._read_json()
        except Exception as exc:
            self._send_json({'ok': False, 'error': f'JSON 解析失败: {exc}'}, 400)
            return

        if parsed.path == '/api/preview-cards':
            text = payload.get('cards_text') or ''
            items = preview_cards(text)
            self._send_json({'ok': True, 'items': items})
            return

        if parsed.path == '/api/save-lists':
            if 'accounts_text' in payload:
                ACCOUNTS_FILE.write_text(payload['accounts_text'] or '', encoding='utf-8')
            if 'cards_text' in payload:
                CARDS_FILE.write_text(payload['cards_text'] or '', encoding='utf-8')
            if 'proxies_text' in payload:
                PROXIES_FILE.write_text(payload['proxies_text'] or '', encoding='utf-8')
            accts = read_text_safe(ACCOUNTS_FILE)
            cards = read_text_safe(CARDS_FILE)
            proxies = read_text_safe(PROXIES_FILE)
            self._send_json({
                'ok': True,
                'counts': {
                    'accounts': count_accounts(accts),
                    'cards': len([c for c in preview_cards(cards) if c.get('valid')]),
                    'proxies': count_proxies(proxies),
                },
                'cards_preview': preview_cards(cards),
            })
            return

        if parsed.path == '/api/test-proxy':
            if not gt:
                self._send_json({'ok': False, 'error': 'grok_trial 模块未加载'}, 500)
                return
            proxies = [l.strip() for l in (payload.get('proxies') or []) if l and l.strip() and not l.strip().startswith('#')]
            if not proxies:
                # 直连测试
                alive = gt.proxy_alive(None, tries=1)
                self._send_json({'ok': True, 'results': [{'proxy': '直连', 'alive': alive}]})
                return

            def check_one(p: str) -> dict:
                norm = p.replace('socks5://', 'socks5h://') if p.startswith('socks5://') else p
                t0 = time.time()
                ok = gt.proxy_alive(norm, tries=1)
                ms = int((time.time() - t0) * 1000)
                label = p.split('@')[-1] if '@' in p else p
                return {'proxy': label, 'raw': p, 'alive': ok, 'ms': ms}

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(proxies))) as ex:
                results = list(ex.map(check_one, proxies[:30]))
            self._send_json({'ok': True, 'results': results})
            return

        if parsed.path == '/api/run':
            try:
                cmd, preview, mode, stage = build_command(payload)
            except Exception as exc:
                self._send_json({'ok': False, 'error': str(exc)}, 400)
                return
            ok, msg = RUNNER.start(cmd, preview, mode, stage)
            if not ok:
                self._send_json({'ok': False, 'error': msg}, 409)
                return
            self._send_json({'ok': True, 'cmd_preview': preview})
            return

        if parsed.path == '/api/stop':
            ok, msg = RUNNER.stop()
            self._send_json({'ok': ok, 'message': msg}, 200 if ok else 400)
            return

        if parsed.path == '/api/clear-success':
            if SUCCESS_FILE.exists():
                bak = DATA_DIR / f'trial_success.bak.{int(time.time())}.txt'
                SUCCESS_FILE.replace(bak)
            self._send_json({'ok': True})
            return

        self.send_error(HTTPStatus.NOT_FOUND, 'Not Found')


def main() -> None:
    ap = argparse.ArgumentParser(description='Grok Trial 工作台')
    ap.add_argument('--port', type=int, default=8765, help='监听端口（默认 8765）')
    ap.add_argument('--no-open', action='store_true', help='启动时不自动打开浏览器')
    args = ap.parse_args()

    url = f'http://127.0.0.1:{args.port}'
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Grok Trial 工作台已启动: {url}')
    print('按 Ctrl+C 停止服务')
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n正在关闭工作台...')
        server.shutdown()


if __name__ == '__main__':
    main()
