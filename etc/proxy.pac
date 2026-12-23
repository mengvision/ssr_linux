// Firefox PAC：局域网 / 内网直连，其余交给本机 8118 分流。
// 172.16.0.0/12 覆盖 172.16 ~ 172.31，包括本机 172.17 网段。

function FindProxyForURL(url, host) {
    host = host.toLowerCase();

    if (isPlainHostName(host) ||
        host === "localhost" ||
        shExpMatch(host, "*.local") ||
        shExpMatch(host, "*.lan") ||
        shExpMatch(host, "*.internal") ||
        shExpMatch(host, "*.intranet") ||
        shExpMatch(host, "*.corp") ||
        shExpMatch(host, "*.home") ||
        shExpMatch(host, "*.localhost")) {
        return "DIRECT";
    }

    if (/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
        if (isInNet(host, "127.0.0.0", "255.0.0.0") ||
            isInNet(host, "10.0.0.0", "255.0.0.0") ||
            isInNet(host, "172.16.0.0", "255.240.0.0") ||
            isInNet(host, "192.168.0.0", "255.255.0.0") ||
            isInNet(host, "169.254.0.0", "255.255.0.0") ||
            isInNet(host, "100.64.0.0", "255.192.0.0")) {
            return "DIRECT";
        }
    }

    return "PROXY 127.0.0.1:8118";
}
