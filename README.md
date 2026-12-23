# SSR 客户端（shadowsocksr-native）

已编译安装的 C 版 SSR 客户端，位于本目录。

## 目录结构

```
bin/ssr-client          编译好的客户端（3.2MB，静态链接依赖）
etc/config.json         节点配置（导入链接后生成，不入库）
etc/config.template.json 配置模板
src/                    上游源码（git submodule）
ssr.sh                  管理脚本
ssr2conf.py             ssr:// 链接转配置工具
http2socks.py           HTTP 代理（8118）转到 SOCKS5（1080）
proxy.sh                终端代理开关
run/                    运行时 pid 与日志
```

`etc/config.json` 含节点地址和密码，只留在本机，不要提交到 Git。

## 快速开始

```bash
# 1. 导入你的 ssr:// 链接
./ssr.sh import 'ssr://xxxxxxxx'

# 2. 打开（启动客户端，并让浏览器/终端走代理）
./ssr.sh on

# 3. 测试连通性
./ssr.sh test
```

启动后本地会监听 `127.0.0.1:1080` 的 SOCKS5 代理。

## 管理命令

| 命令 | 作用 |
|------|------|
| `./ssr.sh on` | 打开 SSR，并让浏览器/终端走代理 |
| `./ssr.sh off` | 关闭 SSR，并恢复直连上网 |
| `./ssr.sh start` | 仅启动客户端进程 |
| `./ssr.sh stop` | 仅停止客户端进程 |
| `./ssr.sh restart` | 重启客户端 |
| `./ssr.sh status` | 查看状态 |
| `./ssr.sh test` | 测试代理能否上网 |
| `./ssr.sh log [行数]` | 查看日志 |
| `./ssr.sh import 'ssr://...' [端口]` | 导入节点（可指定本地端口） |

日常开关请用 `on` / `off`。只执行 `stop` 时，浏览器和终端仍会去连已经关掉的 `8118`/`1080`，看起来会像断网。

## 全局代理（已配置好）

打开后，新开的终端会自动走代理。需要直连时用完整关闭，不要只停进程。

### 开关命令

```bash
proxyon          # 打开 SSR，并让当前终端走代理
proxyoff         # 关闭 SSR，并让当前终端改回直连
proxystat        # 查看状态 + 连通性检测

~/ssr/ssr.sh on  # 同上，打开
~/ssr/ssr.sh off # 同上，关闭
```

关闭后：
- SSR 进程会停掉
- 新开的终端不再设置代理
- Firefox 改为直连（已打开的窗口需要重启）
- 已经打开的 Cursor / CLI 仍保留启动时的代理环境，需要重启后才会直连

然后再打开时，执行 `proxyon` 或 `~/ssr/ssr.sh on`，并重启 Firefox / Cursor。

### 配置写在哪

| 文件 | 作用 |
|------|------|
| `~/ssr/proxy.sh` | 代理开关脚本本体 |
| `~/ssr/http2socks.py` | 本机 HTTP 代理 `127.0.0.1:8118`，转到 SOCKS5 `1080` |
| `~/ssr/etc/no-proxy.txt` | 不走代理的本机/局域网/内网地址 |
| `~/ssr/etc/proxy.pac` | Firefox 用的分流脚本，局域网和内网直连 |
| `~/.profile` | **关键**：登录 shell 生效，非交互程序（Cursor CLI、后台任务）靠这里 |
| `~/.bashrc` | 交互式终端生效，并提供 `proxyon`/`proxyoff` 命令 |
| `~/.mozilla/firefox/*/user.js` | Firefox 使用 `proxy.pac`：局域网/内网直连，其余走 `8118`；`off` 时改为直连 |
| `~/ssr/run/proxy-mode` | 记录当前是打开还是关闭，新终端按这个决定是否设置代理 |
| `~/.proxychains/proxychains.conf` | proxychains4 配置，指向 1080 |

> 为什么两个文件都要写：`~/.bashrc` 开头有「非交互 shell 直接 return」的保护，
> 所以 `bash -lc "某命令"` 这种调用根本读不到 `.bashrc` 里的设置。
> 要让 Cursor CLI 这类程序走代理，必须写在 `~/.profile`。

### 不认环境变量的程序

有些程序忽略 `http_proxy` 等变量，用 proxychains 强制接管：

```bash
proxychains4 某命令
proxychains4 curl https://www.google.com
```

### 单次临时使用

```bash
# 只让这一条命令走代理，不影响当前 shell
https_proxy=socks5h://127.0.0.1:1080 curl https://www.google.com

# 只用 curl 自带参数
curl --socks5-hostname 127.0.0.1:1080 https://www.google.com
```

### 验证出口

```bash
curl https://api.ipify.org     # 应显示节点 IP，而不是本机真实 IP
```

### 已设置的环境变量

```
HTTP_PROXY / HTTPS_PROXY / http_proxy / https_proxy / ALL_PROXY / all_proxy
  = http://127.0.0.1:8118

NODE_USE_ENV_PROXY=1

no_proxy / NO_PROXY
  = 见 ~/ssr/etc/no-proxy.txt
    含本机、局域网、内网：
    10.0.0.0/8
    172.16.0.0/12    （172.16 ~ 172.31，含本机 172.17 网段）
    192.168.0.0/16
    169.254.0.0/16
    100.64.0.0/10
```

Cursor CLI 和 Node.js **不支持** `socks5://` 代理，所以环境变量必须指向 HTTP 代理 `8118`。
Firefox 用 `~/ssr/etc/proxy.pac`：局域网和内网直连，其余交给 `8118`。

这台机器上的 curl 7.68 / wget / Python 3.8 不识别 `no_proxy` 里的 CIDR。这些程序访问局域网时仍会先到本机 `8118`，再由分流规则直连，不会进入 SSR。

改完代理后，需要**重新启动**已经打开的 Cursor CLI，旧进程不会自动读到新环境变量。

## 手动改配置

编辑 `etc/config.json`，常用字段：

- `client_settings.server` / `server_port` —— 服务端地址与端口
- `password` —— 密码
- `method` —— 加密方式，如 `aes-256-cfb`、`chacha20-ietf`
- `protocol` —— 协议插件，如 `auth_aes128_md5`、`auth_chain_a`
- `obfs` —— 混淆插件，如 `tls1.2_ticket_auth`、`http_simple`
- `client_settings.listen_port` —— 本地 SOCKS5 端口

改完执行 `./ssr.sh restart`。

## 支持的协议与混淆

- 协议：`origin`、`verify_simple`、`auth_simple`、`auth_sha1`、`auth_sha1_v2`、
  `auth_sha1_v4`、`auth_aes128_md5`、`auth_aes128_sha1`、
  `auth_chain_a/b/c/d/e/f`
- 混淆：`plain`、`http_simple`、`http_post`、`http_mix`、
  `tls1.2_ticket_auth`、`tls1.2_ticket_fastauth`

## 编译说明（如需重编）

源码在 `src/`，注意以下两个坑：

1. 上游 `CMakeLists.txt` 声明的 cmake 最低版本过旧，需要加参数：
   ```bash
   cmake .. -DCMAKE_POLICY_VERSION_MINIMUM=3.5
   ```

2. **不能用默认的 Release 构建**。`struct obfs_t` 里的 `auth_success`
   字段被 `#if !defined(NDEBUG)` 包着，而 `server.c`、`auth_chain.c`
   仍在无条件访问它。开启 `NDEBUG` 会导致结构体布局不一致，
   只要用到 `auth_*` 系列协议就段错误。所以必须保留 NDEBUG 未定义：

   ```bash
   mkdir -p build && cd build
   cmake .. -DCMAKE_BUILD_TYPE=Release \
            -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
            -DCMAKE_C_FLAGS_RELEASE="-O2 -UNDEBUG"
   make -j$(nproc) ssr-client
   cp src/ssr-client ../../bin/
   ```

## 已知问题

`auth_chain_f` + `http_mix` 组合会触发 buffer overflow（上游代码缺陷），
其余组合均已验证可用。
