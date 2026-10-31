---
name: vps-access-and-transport
description: 诊断并修复海外 VPS 的"进不去"与"出不来"两类问题。进不去：分层定位 SSH/代理失联（ICMP、TCP 端口、外部节点、抓包定向、conntrack、fail2ban），用 VNC 或 Tailscale 建立带外通道。出不来：按 TCP/UDP 实际可达性选择并加固代理传输（sing-box 的 vless-reality 与 hysteria2、证书权限、obfs 混淆、CDN 回源端口陷阱、安全改 JSON）。适用于 SSH 超时、PuTTY 连不上、ping 通但端口不通、代理突然失效、Tailscale 节点 offline、需要新增 hy2 传输或 Cloudflare 前置的 WS 通道等场景。
agent_created: true
---

# 海外 VPS：访问与传输

两件事：**进得去**（SSH / 控制台 / 带外通道）、**出得来**（代理传输的选型与加固）。

所有判断建立在同一套分层证据上——先确定丢包发生在哪一层，再决定动哪里。跳过证据直接改配置，是这类问题最常见的失败方式。

## 何时使用

- SSH / PuTTY 连接超时，服务器昨天还正常
- `ping` 通、端口不通；或反过来
- 代理突然失效：国内站正常，国外站全断
- Tailscale 节点显示 `offline`，或 `tailscale ping` 报 `peer's node key has expired`
- 要在 VPS 上新增或调整代理传输（vless-reality、hysteria2）
- 只能通过服务商 VNC / 控制台进入系统

不适用：重装、欠费、密码遗忘这类原因已经明确的情况。

## 四条铁律

1. **先分层，后定性。** 不要一上来就断言"被墙"或"服务商跑路"，每层都有可验证判据。
2. **ping 通不等于网络正常。** ICMP 与 TCP 在过滤设备上是两条独立策略。
3. **TCP 与 UDP 是两条独立的路。** 同一台机器可以出现 TCP 全端口静默超时、UDP 却正常传输的情况。只测 TCP 就断言线路不可用，会错过最省事的解法。
4. **不重装、不重置。** 走到那一步说明判断已经出错。数据完好时，重装只会把可诊断的问题变成不可诊断的问题。

---

# 第一部分：进得去

按顺序执行，任一层得到明确结论即可停止。本机命令用 `scripts/probe.py`，服务器侧命令见 `references/diagnose.md`。

## L0 — ICMP

```
ping -n 15 <ip>
```

- 0% 丢包 → IP 层可达，进 L1
- 100% 丢包 → 整机不可达（关机、null route、上游故障），先看服务商面板

## L1 — TCP 端口（信息量最大，也最常被跳过）

必须测**至少三个端口**，其中包含一个**肯定没有服务监听**的端口。

```
python scripts/probe.py <ip> 22 443 80
```

`timeout` 与 `refused` 语义完全不同：**refused = 包到了、对端回了 RST；timeout = 包被丢弃。** 没有服务监听的端口若也超时，说明连 RST 都回不来，问题与端口号无关。

## L2 — 外部多节点

绕开本地网络，从全球节点测同一端口（命令见 `references/diagnose.md`）。

**这是决定性的分流点**：全球节点通、本机不通 → 服务器无责，问题在链路，L3 可跳过。

## L3 — 服务器内部（仅在 L2 无法证明时）

进系统后查四件事：监听、防火墙、fail2ban、内核丢包指标。

```
ss -tlnp | grep :22
ufw status verbose
fail2ban-client status sshd
dmesg | grep -i conntrack | tail -5
journalctl -u ssh --since "-12h" --no-pager | tail -40
```

判读核心：**日志里有没有出现你的来源 IP**。一次都没有 → 包没到应用层。

## L4 — 抓包定方向（唯一能盖棺的一步）

```
tcpdump -ni any tcp port 22
```

保持运行 → 客户端发起连接 → 等超时 → `Ctrl+C`。

- `In [S]` 与 `Out [S.]` 成对出现、客户端收不到 → **回程被丢**，服务器无责
- 只有 `In` → 本机未应答，回 L3
- 一条都没有 → 去程就被丢了

## 判据矩阵

| 现象 | 结论 | 下一步 |
|---|---|---|
| 端口 refused、秒回 | 包到了，服务没监听或明确拒绝 | 查服务、查 DROP 规则 |
| 单端口 timeout，其他可连 | **端口级**过滤 | 换端口有效 |
| 全端口 timeout，ICMP 正常 | 链路层过滤 | 做 L2、L4 |
| 抓包见 SYN 到达 + SYN-ACK 发出，客户端收不到 | **回程 TCP 被丢** | 换 IP，或改走 UDP / 隧道 |
| 日志中从未出现客户端 IP | 包未到达应用层 | 与服务器无关 |
| fail2ban 名单含客户端 IP | 本机封禁 | `fail2ban-client set sshd unbanip <ip>` |

## 带外通道（先恢复访问，再谈修复）

1. **优先服务商面板 VNC**，不依赖任何端口。
2. 密钥在控制台**无效**——那是 PAM 密码认证。忘了密码只能面板重置，多数实现需重启一次。
3. 纯密钥镜像的 root 密码常被锁成 `!`，此时重置密码是唯一路径。
4. 面板也不可用时才考虑救援模式挂盘改 `/etc/shadow`。
5. 恢复后**立刻建第二通道**：Tailscale 或 Cloudflare Tunnel。单通道 = 单点故障。

Tailscale 细节（密钥过期、登录死循环破局、出口节点、手机端 VPN 槽冲突）见 `references/diagnose.md`。

---

# 第二部分：出得来

## 第一步：测出这台机器哪条路通

在动手改协议之前，先确定事实：

| TCP 全端口 | UDP | 该走哪条 |
|---|---|---|
| 通 | — | **vless-reality（TCP）**，最省事、开销最低 |
| 不通 | 通 | **hysteria2（UDP）**——直连延迟正常时优先选它 |
| 通 | 通 | 两条都配，hy2 主用、vless 备用 |
| 都不通 | 都不通 | **CDN 前置（WS over Cloudflare）**，或隧道（Tailscale）；换 IP 治标 |

**判定 UDP 是否可用**：不要用 `nc -u` 猜。最可靠的办法是把 hy2 起好、拿真实客户端连一次，服务端日志出现 `inbound connection from <你的IP>` 就是通的。

## CDN 前置（第三条独立路径）

TCP 和 UDP 都被处置后，唯一不依赖自己 IP 的方案。客户端连 Cloudflare 的边缘 IP，CF 从境外回源到源站——被封的 IP 从头到尾不出现在国内这一侧。

前提只有一条：CF 能从境外连到你的源站。这是默认成立的，除非源站整机宕机。

完整配方见 `references/transport.md` 第 8 节。三条必须先记住的：

1. **CF 默认回源到与客户端请求相同的端口。** 客户端连 443，CF 就回源 443。如果 443 上住着 Reality，源站日志会刷 `REALITY: processed invalid connection`，而现象是 520 或握手挂死。必须让客户端的端口等于 WS inbound 实际监听的端口，两处对齐才算配置正确。
2. **WebSocket 的 ALPN 只能给 `http/1.1`。** 一旦允许 h2，CF 会协商到 HTTP/2，而 WS 升级在 h2 上不成立，现象是请求发出后零字节返回、一直挂到超时。这个坑没有任何报错，只能靠配置避免。
3. **诊断必须从源站往外测。** 先在本机 curl 拿到 101，再去测经 CF 的 101。跳过第一步直接调 CF 设置，等于在两个未知数之间猜。

**同源冗余不是冗余。** WS、gRPC、HTTPUpgrade 在这条路上共享同一个 CF 边缘 IP、同一个域名、同一个账户、同一个回源端口——CF 一封全封。真正的冗余要求失效方式互不相关：hy2 依赖 UDP 不被针对，Reality 依赖 IP 的 TCP 不被切，CDN 依赖 CF 的共享 IP 不被封，这三者的失效条件才是独立的。在同一层叠加第二个传输，只增加维护点，不增加存活概率。

**域名复用要算清代价。** 在一个域名上同时挂静态站和代理通道是可行的，两者在 DNS 和证书层有交集但路径独立——VPS 宕机网站照常。代价是**整个域名被处置时一起失效**。接受不了这个失效面，就得准备第二个域名。站点的具体做法见 `references/transport.md` 第 9 节。

## 第二步：配置纪律

每一步都按这个顺序，缺一条就可能把线上服务改死：

```
1. cp <config> /root/<name>-$(date +%F).bak     # 备份放 /root，不许放配置目录
2. 改
3. sing-box check -c <改动后的文件>              # 校验在重启之前
4. 通过才 mv 覆盖 + systemctl restart
```

`check` 失败时服务仍在用旧配置跑着，**没有任何中断**——这是这套顺序的全部价值。

## 三个已知的坑

**1. `-C` 目录模式会加载该目录下所有 `*.json`。** 备份文件命名成 `config.backup.json` 会被一起加载，导致端口冲突或校验失败。备份一律放 `/root`。

**2. 证书权限。** 服务以 `User=sing-box` 运行，私钥必须属主可读：

```
chown sing-box:sing-box cert.pem key.pem && chmod 640 key.pem
```

不做的后果是启动即失败。

**3. 改单行 JSON 不能用正则锚点。** 缩进、换行随时会变，`sed 's/\n\],\n"outbounds"/.../'` 这类写法对格式化过的文件永远不匹配，且**静默失败**（文件不变，命令返回 0）。正确做法：`grep -n` 定位行号 → `sed -n` 打印上一行确认结构 → `head`/`tail` 重组。

配置配方（vless-reality、hysteria2、obfs、客户端）见 `references/transport.md`。

## 第三步：加固判断

| 选项 | 判断 |
|---|---|
| obfs（salamander） | **值得做**。UDP 载荷不再是合法 QUIC，躲开 QUIC 指纹识别。代价：两端必须同时改，一边没改就完全连不上 |
| 服务端 `up_mbps` / `down_mbps` | **别填**。留空走 BBR 自适应；填了就切 brutal 强推速率，丢包环境里更糟 |
| 证书指纹 pinning | 可选。防本地中间人，对链路封锁无帮助 |
| 端口跳跃（`ports` / `hop-interval`） | 多数情况不值得。整 IP 级封锁下换端口没用，配置成本却很高 |
| 换 IP | 有效但治标。继续以裸 IP 长期跑代理，新 IP 大概率重演 |
| CDN 的 Origin Rules 改写回源端口 | 需要时再加。能进只放行 443 的网络，但配错会打断现有通道，别为了假设的场景引入故障点 |
| 在 CDN 上叠加 grpc / httpupgrade | **不做**。同层传输共享同一失效面，CF 一封全封，只增加维护点 |

## 一个反直觉的发现

**QUIC 跑在虚拟网卡（Tailscale / WireGuard）上失败时，开 obfs 反而可能修好。**

原因不在带宽，在打包方式：不开混淆时 hysteria2 走批量发包（GSO/USO），把多个 QUIC 包拼成大缓冲交给网卡分段；虚拟网卡不一定支持，大缓冲直接被丢。开了 salamander 必须逐包加密，批量路径被关掉，包退回标准大小，反而能过。

**迁移结论**：以后遇到"UDP 协议在隧道里连不上、但隧道本身正常"，先怀疑包大小与批量发包，别一头钻进防火墙。

---

# 第三部分：客户端

- **系统代理 vs TUN**：系统代理只写应用层设置、不碰路由，可与 Tailscale 共存；TUN 抢默认路由，与 Tailscale 必然冲突，二选一。
- **命令行不读系统代理**：git / pip / conda / huggingface 只认 `HTTP_PROXY` / `HTTPS_PROXY`。小写变量优先级高于大写，排查"设了不生效"先看有没有小写副本。
- **断链顺序**：Clash 没开 → 所有读环境变量的工具报 `connection refused`。先查这个，别去翻配置文件。
- **验证走没走代理**：国内站经代理端口仍在 100ms 量级 → 命中 `GEOIP,CN,DIRECT`，没有绕行。

---

# 常见误判

| 误判 | 事实 |
|---|---|
| "ping 通了说明网络没问题" | ICMP 与 TCP 过滤策略独立，ping 通、TCP 全丢是常见组合 |
| "TCP 不通就是整个 IP 被封了" | 先测 UDP。TCP 单向阻断、UDP 完好是真实存在的形态，此时 hy2 能立刻救回来 |
| "换个端口试试" | 只在单端口不通、其他端口可连时有效；全端口超时时无效 |
| "重启能解决" | 重启只清运行时规则，能解释"重启后恢复"，不能解释"重启后依旧" |
| "conntrack 满了" | 需 `dmesg` 出现 `table full` 才算证据，计数高不等于正在丢包 |
| "密钥登录不了就是密钥坏了" | 控制台走密码认证，密钥在那个界面上不存在 |
| "Tailscale 状态在线就没事" | 状态列有延迟，以 `tailscale ping` 的返回为准 |
| "服务商在坑我" | 先看全球节点是否可连——可连则与服务器无关 |
| "CDN 返回 520 就是 Cloudflare 的问题" | 520 表示 CF 已经到你源站，只是拿到了无效响应。多半是回源端口撞上了同机的另一个 inbound |
| "多配几种传输更保险" | 同层传输共享失效条件。ws、grpc、httpupgrade 在 CF 面前是同一个失效面，不是三条路 |
| "延迟 5000ms 说明带宽不够" | 那是握手重传，不是吞吐。单次延迟测试测的是建连成本，与传输速度无关 |

---

# 资源

- `scripts/probe.py` — 本机侧 L0/L1 探测：ICMP、多端口、timeout/refused 分类、本机出口 IP
- `references/diagnose.md` — 服务器侧 / 客户端 / 外部节点的完整命令与输出判读，含 Tailscale 恢复与出口节点
- `references/transport.md` — sing-box 配置配方：vless-reality、hysteria2、CDN 前置的 WS、共用域名的静态站、证书、obfs、客户端、安全改 JSON
- `references/patterns.md` — 各类故障模式的特征组合与结案依据
