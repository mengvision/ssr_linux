#!/usr/bin/env bash
# SSR 客户端管理脚本
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$ROOT/bin/ssr-client"
CONF="$ROOT/etc/config.json"
PIDFILE="$ROOT/run/ssr-client.pid"
LOGFILE="$ROOT/run/ssr-client.log"
HTTP_PIDFILE="$ROOT/run/http2socks.pid"
HTTP_LOGFILE="$ROOT/run/http2socks.log"
MODEFILE="$ROOT/run/proxy-mode"
FIREFOX_DIR="$HOME/.mozilla/firefox"
SOCKS_PORT="${SOCKS_PORT:-1080}"
HTTP_PORT="${HTTP_PORT:-8118}"
PROXY_URL="http://127.0.0.1:$HTTP_PORT"
NO_PROXY_FILE="$ROOT/etc/no-proxy.txt"
PAC_FILE="$ROOT/etc/proxy.pac"
PROXY_ENV_VARS="HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy NO_PROXY no_proxy NODE_USE_ENV_PROXY"

load_no_proxy_list() {
    local file="$1"
    local line
    local items=()
    [ -f "$file" ] || { echo "localhost,127.0.0.1,::1"; return 0; }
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

NO_PROXY_LIST="$(load_no_proxy_list "$NO_PROXY_FILE")"
FIREFOX_NO_PROXY="$(echo "$NO_PROXY_LIST" | sed 's/,/, /g')"

mkdir -p "$ROOT/run"

c_green() { printf '\033[32m%s\033[0m\n' "$*"; }
c_red()   { printf '\033[31m%s\033[0m\n' "$*"; }
c_info()  { printf '\033[36m%s\033[0m\n' "$*"; }

running_pid() {
    [ -f "$PIDFILE" ] || return 1
    local pid
    pid="$(cat "$PIDFILE" 2>/dev/null)"
    [ -n "${pid:-}" ] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    echo "$pid"
}

http_running_pid() {
    [ -f "$HTTP_PIDFILE" ] || return 1
    local pid
    pid="$(cat "$HTTP_PIDFILE" 2>/dev/null)"
    [ -n "${pid:-}" ] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    echo "$pid"
}

proxy_mode() {
    local mode="on"
    if [ -f "$MODEFILE" ]; then
        mode="$(tr -d '[:space:]' < "$MODEFILE" 2>/dev/null || true)"
    fi
    case "$mode" in
        off|OFF|0) echo off ;;
        *)         echo on ;;
    esac
}

set_proxy_mode() {
    printf '%s\n' "$1" > "$MODEFILE"
}

write_firefox_user_js() {
    local mode="$1"
    local prefs dir
    [ -d "$FIREFOX_DIR" ] || return 0
    for prefs in "$FIREFOX_DIR"/*/prefs.js; do
        [ -f "$prefs" ] || continue
        dir="$(dirname "$prefs")"
        if [ "$mode" = "on" ]; then
            cat > "$dir/user.js" <<EOF
// Firefox 代理配置（由 /home/bi/ssr 管理）
// PAC：局域网/内网直连，其余交给本机 8118。
// 8118 再按白名单 / 中国大陆直连，海外走 SSR。

user_pref("network.proxy.type", 2);
user_pref("network.proxy.autoconfig_url", "file://$PAC_FILE");

user_pref("network.proxy.http", "127.0.0.1");
user_pref("network.proxy.http_port", $HTTP_PORT);
user_pref("network.proxy.ssl", "127.0.0.1");
user_pref("network.proxy.ssl_port", $HTTP_PORT);
user_pref("network.proxy.share_proxy_settings", true);

user_pref("network.proxy.socks", "");
user_pref("network.proxy.socks_port", 0);
user_pref("network.proxy.socks_version", 5);
user_pref("network.proxy.socks_remote_dns", false);

user_pref("network.proxy.no_proxies_on", "$FIREFOX_NO_PROXY");

// 关闭 DoH，避免绕过本地分流
user_pref("network.trr.mode", 5);
EOF
        else
            cat > "$dir/user.js" <<'EOF'
// Firefox 代理配置（由 /home/bi/ssr 管理）
// SSR 已关闭，浏览器直连。

user_pref("network.proxy.type", 0);
user_pref("network.proxy.http", "");
user_pref("network.proxy.http_port", 0);
user_pref("network.proxy.ssl", "");
user_pref("network.proxy.ssl_port", 0);
user_pref("network.proxy.socks", "");
user_pref("network.proxy.socks_port", 0);
user_pref("network.trr.mode", 5);
EOF
        fi
    done
}

apply_session_proxy() {
    local mode="$1"
    local var
    if [ "$mode" = "on" ]; then
        systemctl --user set-environment \
            HTTP_PROXY="$PROXY_URL" HTTPS_PROXY="$PROXY_URL" \
            http_proxy="$PROXY_URL" https_proxy="$PROXY_URL" \
            ALL_PROXY="$PROXY_URL" all_proxy="$PROXY_URL" \
            NO_PROXY="$NO_PROXY_LIST" no_proxy="$NO_PROXY_LIST" \
            NODE_USE_ENV_PROXY=1 >/dev/null 2>&1 || true
        if command -v dbus-update-activation-environment >/dev/null 2>&1; then
            dbus-update-activation-environment --systemd \
                HTTP_PROXY="$PROXY_URL" HTTPS_PROXY="$PROXY_URL" \
                http_proxy="$PROXY_URL" https_proxy="$PROXY_URL" \
                ALL_PROXY="$PROXY_URL" all_proxy="$PROXY_URL" \
                NO_PROXY="$NO_PROXY_LIST" no_proxy="$NO_PROXY_LIST" \
                NODE_USE_ENV_PROXY=1 >/dev/null 2>&1 || true
        fi
    else
        # shellcheck disable=SC2086
        systemctl --user unset-environment $PROXY_ENV_VARS >/dev/null 2>&1 || true
        if command -v dbus-update-activation-environment >/dev/null 2>&1; then
            dbus-update-activation-environment --systemd \
                HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= \
                ALL_PROXY= all_proxy= NO_PROXY= no_proxy= \
                NODE_USE_ENV_PROXY= >/dev/null 2>&1 || true
        fi
        for var in $PROXY_ENV_VARS; do
            unset "$var" || true
        done
    fi
}

apply_system_proxy() {
    local mode="$1"
    set_proxy_mode "$mode"
    write_firefox_user_js "$mode"
    apply_session_proxy "$mode"
}

remind_reload_apps() {
    local mode="$1"
    echo
    if [ "$mode" = "on" ]; then
        c_info "当前终端如需立刻走代理，请执行: proxyon"
    else
        c_info "当前终端如需立刻直连，请执行: proxyoff"
    fi
    echo "  新开的终端会自动跟随当前开关。"
    if pgrep -x firefox >/dev/null 2>&1 || pgrep -x firefox-bin >/dev/null 2>&1; then
        echo "  Firefox 正在运行，请重启后才会改用新的代理设置。"
    else
        echo "  Firefox 下次启动会自动跟随当前开关。"
    fi
    echo "  已经打开的 Cursor / CLI 仍使用启动时的环境，需要重启后才会切换。"
}

start_http_proxy() {
    local pid
    if pid="$(http_running_pid)"; then
        return 0
    fi
    nohup python3 "$ROOT/http2socks.py" --port "$HTTP_PORT" --socks-port "$SOCKS_PORT" \
        >> "$HTTP_LOGFILE" 2>&1 &
    local pid=$!
    echo "$pid" > "$HTTP_PIDFILE"
    sleep 0.4
    if kill -0 "$pid" 2>/dev/null; then
        return 0
    fi
    rm -f "$HTTP_PIDFILE"
    return 1
}

stop_http_proxy() {
    local pid
    if pid="$(http_running_pid)"; then
        kill "$pid" 2>/dev/null
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.1
        done
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$HTTP_PIDFILE"
}

cmd_start() {
    if pid="$(running_pid)"; then
        c_info "已在运行，PID=$pid"
        start_http_proxy || c_red "HTTP 代理启动失败，见 $HTTP_LOGFILE"
        return 0
    fi
    [ -x "$BIN" ] || { c_red "找不到可执行文件: $BIN"; return 1; }
    [ -f "$CONF" ] || { c_red "找不到配置文件: $CONF"; return 1; }

    nohup stdbuf -oL -eL "$BIN" -c "$CONF" >> "$LOGFILE" 2>&1 &
    local pid=$!
    echo "$pid" > "$PIDFILE"
    sleep 1

    if kill -0 "$pid" 2>/dev/null; then
        if start_http_proxy; then
            c_green "已启动，PID=$pid  SOCKS5: 127.0.0.1:$SOCKS_PORT  HTTP: 127.0.0.1:$HTTP_PORT"
        else
            c_green "已启动，PID=$pid  SOCKS5: 127.0.0.1:$SOCKS_PORT"
            c_red "HTTP 代理启动失败，见 $HTTP_LOGFILE"
        fi
        return 0
    fi
    c_red "启动失败，日志："
    tail -n 20 "$LOGFILE"
    rm -f "$PIDFILE"
    return 1
}

cmd_stop() {
    stop_http_proxy
    if pid="$(running_pid)"; then
        kill "$pid" 2>/dev/null
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.2
        done
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
        c_green "已停止，PID=$pid"
    else
        c_info "未在运行"
    fi
    rm -f "$PIDFILE"
    if [ "$(proxy_mode)" = "on" ]; then
        c_info "浏览器和终端仍指向本机代理。若要直连上网，请用: $0 off"
    fi
}

cmd_status() {
    local mode
    mode="$(proxy_mode)"
    if [ "$mode" = "on" ]; then
        c_green "代理开关: 开启"
    else
        c_info "代理开关: 关闭（浏览器和终端直连）"
    fi
    if pid="$(running_pid)"; then
        c_green "运行中，PID=$pid"
        echo "  配置文件: $CONF"
        echo "  SOCKS5: socks5://127.0.0.1:$SOCKS_PORT"
        echo "  HTTP  : http://127.0.0.1:$HTTP_PORT"
        if ss -ltn 2>/dev/null | grep -q ":$SOCKS_PORT "; then
            echo "  SOCKS 端口: 已监听"
        else
            c_red "  SOCKS 端口: 未监听（可能配置端口不同）"
        fi
        if http_running_pid >/dev/null && ss -ltn 2>/dev/null | grep -q ":$HTTP_PORT "; then
            echo "  HTTP  端口: 已监听"
        else
            c_red "  HTTP  端口: 未监听"
        fi
    else
        c_red "未在运行"
        return 1
    fi
}

cmd_on() {
    cmd_start || return 1
    apply_system_proxy on
    c_green "SSR 已打开，系统代理已启用"
    remind_reload_apps on
}

cmd_off() {
    apply_system_proxy off
    cmd_stop
    c_green "SSR 已关闭，网络访问改为直连"
    remind_reload_apps off
}

cmd_proxy_enabled() {
    [ "$(proxy_mode)" = "on" ]
}

cmd_test() {
    c_info "通过本地代理测试连通性..."
    local code
    code="$(curl -sS -m 15 -o /dev/null -w '%{http_code}' \
        --socks5-hostname "127.0.0.1:$SOCKS_PORT" https://www.google.com 2>&1)"
    if [ "$code" = "200" ] || [ "$code" = "301" ] || [ "$code" = "302" ]; then
        c_green "代理可用 (HTTP $code)"
        echo -n "  出口 IP: "
        curl -sS -m 15 --socks5-hostname "127.0.0.1:$SOCKS_PORT" \
            https://api.ipify.org 2>/dev/null || echo "获取失败"
        echo
        local http_code
        http_code="$(curl -sS -m 15 -o /dev/null -w '%{http_code}' \
            -x "http://127.0.0.1:$HTTP_PORT" https://www.google.com 2>&1)"
        if [ "$http_code" = "200" ] || [ "$http_code" = "301" ] || [ "$http_code" = "302" ]; then
            c_green "HTTP 代理可用 (HTTP $http_code)"
        else
            c_red "HTTP 代理不可用: $http_code"
            return 1
        fi
    else
        c_red "代理不可用: $code"
        return 1
    fi
}

cmd_import() {
    local link="${1:-}"
    if [ -z "$link" ]; then
        c_red "用法: $0 import 'ssr://xxxxx' [本地端口]"
        return 1
    fi
    local port="${2:-$SOCKS_PORT}"
    local was_running=0
    running_pid >/dev/null && was_running=1

    python3 "$ROOT/ssr2conf.py" "$link" -o "$CONF" --addr 127.0.0.1 -p "$port" || return 1
    c_green "配置已更新"

    if [ "$was_running" = "1" ]; then
        cmd_stop
        sleep 1
        cmd_start
    fi
}

cmd_log() { tail -n "${1:-40}" "$LOGFILE" 2>/dev/null || c_info "暂无日志"; }

cmd_reload() {
    if pid="$(http_running_pid)"; then
        kill -HUP "$pid" 2>/dev/null && c_green "已重新加载分流规则" && return 0
    fi
    start_http_proxy && c_green "HTTP 代理已启动并加载分流规则"
}

cmd_route() {
    local host="${1:-}"
    if [ -z "$host" ]; then
        c_red "用法: $0 route <域名或IP>"
        return 1
    fi
    python3 "$ROOT/http2socks.py" --decide "$host"
}

cmd_direct() {
    local action="${1:-list}"
    local item="${2:-}"
    local list="$ROOT/etc/direct-list.txt"
    touch "$list"
    case "$action" in
        list)
            grep -vE '^\s*(#|$)' "$list"
            ;;
        add)
            [ -n "$item" ] || { c_red "用法: $0 direct add <域名或IP>"; return 1; }
            if grep -qxF "$item" "$list"; then
                c_info "已在白名单中: $item"
            else
                printf '%s\n' "$item" >> "$list"
                c_green "已加入白名单: $item"
            fi
            cmd_reload
            ;;
        del)
            [ -n "$item" ] || { c_red "用法: $0 direct del <域名或IP>"; return 1; }
            if grep -qxF "$item" "$list"; then
                grep -vxF "$item" "$list" > "$list.tmp" && mv "$list.tmp" "$list"
                c_green "已从白名单删除: $item"
                cmd_reload
            else
                c_info "白名单中没有: $item"
            fi
            ;;
        *)
            c_red "用法: $0 direct {list|add|del} [域名或IP]"
            return 1
            ;;
    esac
}

cmd_update_china_ip() {
    local tmp="$ROOT/run/china-cidr.txt.tmp"
    c_info "正在更新中国大陆 IP 段..."
    if curl -fsSL -m 30 -x "http://127.0.0.1:$HTTP_PORT" \
        -o "$tmp" "https://raw.githubusercontent.com/17mon/china_ip_list/master/china_ip_list.txt" \
        || curl -fsSL -m 30 -o "$tmp" "https://ispip.clang.cn/all_cn.txt"; then
        local n
        n="$(grep -cE '^[0-9]' "$tmp" || true)"
        if [ "${n:-0}" -lt 100 ]; then
            c_red "下载结果异常，已放弃替换"
            rm -f "$tmp"
            return 1
        fi
        mv "$tmp" "$ROOT/etc/china-cidr.txt"
        c_green "已更新中国 IP 段，共 $n 条"
        cmd_reload
    else
        c_red "更新失败，请检查网络"
        rm -f "$tmp"
        return 1
    fi
}

case "${1:-}" in
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_stop; sleep 1; cmd_start ;;
    on)      cmd_on ;;
    off)     cmd_off ;;
    status)  cmd_status ;;
    test)    cmd_test ;;
    log)     shift; cmd_log "${1:-40}" ;;
    import)  shift; cmd_import "$@" ;;
    reload)  cmd_reload ;;
    route)   shift; cmd_route "${1:-}" ;;
    direct)  shift; cmd_direct "$@" ;;
    update-china-ip) cmd_update_china_ip ;;
    proxy-enabled) cmd_proxy_enabled ;;
    *) cat <<EOF
SSR 客户端管理

用法: $0 <命令>

  on                 打开 SSR，并让浏览器/终端走代理
  off                关闭 SSR，并恢复直连上网
  start              仅启动客户端进程
  stop               仅停止客户端进程
  restart            重启客户端
  status             查看运行状态
  test               测试代理连通性
  log [行数]         查看日志（默认 40 行）
  import <ssr链接> [端口]
                     导入 ssr:// 链接并生成配置（运行中会自动重启）
  reload             重新加载直连白名单和中国 IP 段
  route <主机>       查看某个域名/IP 会直连还是走代理
  direct list        查看直连白名单
  direct add <主机>  把域名/IP 加入直连白名单
  direct del <主机>  从直连白名单删除
  update-china-ip    更新中国大陆 IP 段

日常开关请用 on / off。只执行 stop 时，浏览器和终端仍会去连已经关掉的代理。

配置文件: $CONF
白名单:   $ROOT/etc/direct-list.txt
EOF
    ;;
esac
