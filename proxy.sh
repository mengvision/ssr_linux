#!/usr/bin/env bash
# 代理开关：为当前 shell 设置/清除代理环境变量
#
#   source ~/ssr/proxy.sh on       仅当前终端开启代理变量
#   source ~/ssr/proxy.sh off      仅当前终端关闭代理变量
#   source ~/ssr/proxy.sh status   查看当前状态
#
# 完整开关（停/启 SSR，并改 Firefox 与新终端）请用:
#   ~/ssr/ssr.sh on
#   ~/ssr/ssr.sh off
#   或在终端里执行 proxyon / proxyoff
#
# 注意：必须用 source 执行（或 . ~/ssr/proxy.sh on），否则环境变量不会留在当前 shell。
#
# Cursor CLI / Node.js 只认 http:// 代理，所以 HTTPS_PROXY 指向本机 8118。
# 8118 再转到 SSR 的 SOCKS5 1080。

SSR_SOCKS_HOST="${SSR_SOCKS_HOST:-127.0.0.1}"
SSR_SOCKS_PORT="${SSR_SOCKS_PORT:-1080}"
SSR_HTTP_PORT="${SSR_HTTP_PORT:-8118}"
SSR_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

_ssr_load_no_proxy() {
    local file="$SSR_ROOT/etc/no-proxy.txt"
    local line
    local items=()
    if [ ! -f "$file" ]; then
        echo "localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
        return 0
    fi
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%%#*}"
        line="${line#"${line%%[![:space:]]*}"}"
        line="${line%"${line##*[![:space:]]}"}"
        [ -n "$line" ] || continue
        items+=("$line")
    done < "$file"
    local IFS=,
    echo "${items[*]}"
}

_ssr_proxy_on() {
    local http_url="http://${SSR_SOCKS_HOST}:${SSR_HTTP_PORT}"
    export HTTP_PROXY="$http_url"
    export HTTPS_PROXY="$http_url"
    export http_proxy="$http_url"
    export https_proxy="$http_url"
    export ALL_PROXY="$http_url"
    export all_proxy="$http_url"
    export no_proxy="$(_ssr_load_no_proxy)"
    export NO_PROXY="$no_proxy"
    export NODE_USE_ENV_PROXY=1
    echo "代理已开启 -> $http_url  (局域网/内网/大陆直连，海外走 socks5://${SSR_SOCKS_HOST}:${SSR_SOCKS_PORT})"
}

_ssr_proxy_off() {
    unset ALL_PROXY all_proxy http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
    unset no_proxy NO_PROXY NODE_USE_ENV_PROXY
    echo "代理已关闭"
}

_ssr_proxy_status() {
    if [ -n "${HTTPS_PROXY:-${https_proxy:-}}" ]; then
        echo "代理状态: 开启 (${HTTPS_PROXY:-$https_proxy})"
        if command -v curl >/dev/null 2>&1; then
            local code
            code="$(curl -sS -m 10 -o /dev/null -w '%{http_code}' https://www.google.com 2>/dev/null)"
            [ "$code" = "200" ] && echo "连通性: 正常 (HTTP $code)" || echo "连通性: 异常 (HTTP ${code:-超时})"
        fi
    else
        echo "代理状态: 关闭"
    fi
}

case "${1:-status}" in
    on)     _ssr_proxy_on ;;
    off)    _ssr_proxy_off ;;
    status) _ssr_proxy_status ;;
    *)      echo "用法: source $0 {on|off|status}" ;;
esac
