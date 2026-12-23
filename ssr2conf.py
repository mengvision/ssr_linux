#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 ssr:// 链接转换为 shadowsocksr-native 的 config.json

用法:
    ./ssr2conf.py 'ssr://xxxxx'                 # 打印配置
    ./ssr2conf.py 'ssr://xxxxx' -o config.json  # 写入文件
    ./ssr2conf.py 'ssr://xxxxx' --port 1080     # 指定本地 SOCKS5 端口
"""
import argparse
import base64
import binascii
import json
import sys

DEFAULT_LISTEN_PORT = 1080


def b64d(s: str) -> bytes:
    """宽容的 base64 解码: 自动补 padding、兼容 urlsafe 变体。"""
    s = s.strip().replace('-', '+').replace('_', '/')
    s += '=' * (-len(s) % 4)
    try:
        return base64.b64decode(s)
    except (binascii.Error, ValueError) as e:
        raise ValueError('base64 解码失败: %s' % e)


def b64d_str(s: str) -> str:
    if not s:
        return ''
    return b64d(s).decode('utf-8', 'replace')


def parse_query(qs: str) -> dict:
    """解析 obfsparam/prorocolparam/remarks 等参数（值均为 base64）。"""
    out = {}
    if not qs:
        return out
    for pair in qs.split('&'):
        if not pair:
            continue
        if '=' not in pair:
            out[pair] = ''
            continue
        k, v = pair.split('=', 1)
        out[k.lower()] = v
    return out


def parse_ssr(link: str) -> dict:
    link = link.strip()
    if link.lower().startswith('ssr://'):
        link = link[6:]
    raw = b64d(link).decode('utf-8', 'replace').strip()
    # 标准 SSR 格式:
    #   host:port:protocol:method:obfs:base64(password)/?query
    # 也兼容 SS 风格的 user@host 形式
    main, _, query = raw.partition('?')
    main = main.rstrip('/')
    if '@' in main:
        main = main.rsplit('@', 1)[1]

    parts = main.rsplit(':', 5)
    if len(parts) != 6:
        raise ValueError('ssr 链接主体字段数量异常（应为 6 段）: %r' % main)

    host, port, protocol, method, obfs, pwd_b64 = parts
    params = parse_query(query)

    return {
        'host': host.strip('[]'),
        'port': int(port),
        'protocol': protocol,
        'method': method,
        'obfs': obfs,
        'password': b64d_str(pwd_b64),
        'protocol_param': b64d_str(params.get('protoparam', '')),
        'obfs_param': b64d_str(params.get('obfsparam', '')),
        'remarks': b64d_str(params.get('remarks', '')),
    }


def build_config(node: dict, listen_port: int, listen_addr: str = '127.0.0.1',
                 udp: bool = True) -> dict:
    return {
        'password': node['password'],
        'method': node['method'],
        'protocol': node['protocol'],
        'protocol_param': node['protocol_param'],
        'obfs': node['obfs'],
        'obfs_param': node['obfs_param'],

        'udp': udp,
        'idle_timeout': 300,
        'connect_timeout': 6,
        'udp_timeout': 6,

        'server_settings': {
            'listen_address': listen_addr,
            'listen_port': listen_port + 1,
        },

        'client_settings': {
            'server': node['host'],
            'server_port': node['port'],
            'listen_address': listen_addr,
            'listen_port': listen_port,
        },

        'over_tls_settings': {
            'enable': False,
            'server_domain': '',
            'path': '/',
            'root_cert_file': '',
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description='ssr:// 链接 -> config.json')
    ap.add_argument('link', help='ssr:// 链接')
    ap.add_argument('-o', '--output', help='输出文件（默认打印到屏幕）')
    ap.add_argument('-p', '--port', type=int, default=DEFAULT_LISTEN_PORT,
                    help='本地 SOCKS5 监听端口，默认 1080')
    ap.add_argument('--addr', default='127.0.0.1',
                    help='本地监听地址，默认 127.0.0.1（仅本机）；'
                         '需要局域网共享时改 0.0.0.0')
    ap.add_argument('--no-udp', action='store_true', help='关闭 UDP 转发')
    args = ap.parse_args()

    try:
        node = parse_ssr(args.link)
    except Exception as e:
        print('解析失败: %s' % e, file=sys.stderr)
        return 1

    conf = build_config(node, args.port, args.addr, not args.no_udp)
    text = json.dumps(conf, indent=4, ensure_ascii=False)

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
        print('已写入 %s' % args.output)
        print('节点: %s:%d  %s/%s  %s' % (
            node['host'], node['port'], node['method'],
            node['protocol'], node['obfs']))
        if node['remarks']:
            print('备注: %s' % node['remarks'])
    else:
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
