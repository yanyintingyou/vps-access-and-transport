# 命令清单与输出判读

## 客户端（Windows / Git Bash）

### 出口与路径

```bash
# 当前公网出口，确认走的是哪条网络
curl -s https://ipinfo.io/json

# 目标路径（ICMP 逐跳，只能看到 IP 层）
tracert -h 15 <ip>
```

`tracert` 最后几跳有响应即说明路由存在，但它对 TCP 的处境没有说明力。

### 端口连通性（区分 refused 与 timeout）

```bash
timeout 8 bash -c '</dev/tcp/<ip>/22' && echo OPEN || echo FAIL
```

只给出通断，不区分原因。要区分请用 PowerShell：

```powershell
foreach ($p in 22,443,80) {
  $c = New-Object System.Net.Sockets.TcpClient
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try {
    $r = $c.BeginConnect("<ip>", $p, $null, $null)
    if ($r.AsyncWaitHandle.WaitOne(5000)) { $c.EndConnect($r); $res = "OPEN" } else { $res = "TIMEOUT" }
  } catch { $res = "REFUSED" } finally { $c.Close(); $sw.Stop() }
  "port {0,-6} {1,-10} {2} ms" -f $p, $res, $sw.ElapsedMilliseconds
}
```

耗时接近超时阈值 → 被丢弃；几十毫秒内返回 → RST 回来了。

### 成功率量化（区分"部分丢包"与"封锁"）

单次探测只说明这一次。判链路质量要连十次，同时记录成功时的延迟——**抖动大小是区分丢包与拥塞的关键**：

```powershell
foreach ($p in 22,443,8443) {
  $ok = 0; $lat = @()
  1..10 | ForEach-Object {
    $c = New-Object System.Net.Sockets.TcpClient
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
      if ($c.ConnectAsync("<ip>", $p).Wait(4000) -and $c.Connected) { $ok++; $lat += $sw.ElapsedMilliseconds }
    } catch {}
    $c.Close(); $sw.Stop()
  }
  $avg = if ($lat.Count) { [int](($lat | Measure-Object -Average).Average) } else { 0 }
  $max = if ($lat.Count) { ($lat | Measure-Object -Maximum).Maximum } else { 0 }
  "port {0,-6} {1}/10  ok-avg {2}ms  ok-max {3}ms" -f $p, $ok, $avg, $max
}
```

读法：

| 成功率 | 成功时的延迟 | 结论 |
|---|---|---|
| 10/10 | 稳定 | 通 |
| 0/10 | — | 不通，回判据矩阵 |
| 3~7 / 10 | 接近健康值，抖动 <20ms | **链路丢包**，不是封锁 |
| 3~7 / 10 | 分布在两簇（如 200ms 与 2000ms） | 丢包触发 TCP 重传，RTO 起步 1 秒 |
| 逐次下降 | 一次比一次慢 | 可能在限速或触发惩罚，看时段规律 |

**这个结果必须和多端口一起看**：同一台机器上 22 / 443 / 8443 的成功率接近 → 问题在整条链路；只有某个端口低 → 端口级处理。

### 绑定指定网卡分别测试

多网卡（有线 + 热点）时，默认路由可能不是你以为的那条：

```powershell
Get-NetIPConfiguration | Where-Object {$_.IPv4DefaultGateway} |
  Select-Object InterfaceAlias, @{n='IPv4';e={$_.IPv4Address.IPAddress}}
```

再用 `TcpClient(New-Object System.Net.IPEndPoint([IPAddress]::Parse("<本机网卡IP>"),0))` 绑定源地址后连接，可分别验证两条出口。

## 外部多节点（绕开本地网络）

```bash
# 发起
curl -s "https://check-host.net/check-tcp?host=<ip>:22&max_nodes=8" \
  -H "Accept: application/json" -H "User-Agent: Mozilla/5.0"
```

返回 JSON 含 `request_id` 与各节点信息。约 30 秒后取结果：

```bash
curl -s "https://check-host.net/check-result/<request_id>" \
  -H "Accept: application/json" -H "User-Agent: Mozilla/5.0"
```

- `{"address":"<ip>","time":0.14}` → 该节点连通，单位秒
- `null` → 仍在执行，继续等
- 无键或空 → 该节点失败

**关键用途**：若多数海外节点可连而本机不可连，则服务器与端口配置均正常，故障在"本机 → 目标"这段路径，无需登录服务器排查。

## 服务器侧（Debian / Ubuntu）

### 服务与监听

```bash
ss -tlnp | grep -E ':22|:2222'
systemctl is-active ssh
sshd -T | grep -iE 'port|listenaddress|allowusers|denyusers|permitrootlogin'
```

`sshd -T` 输出的是**生效配置**，比读 `sshd_config` 可靠（会包含 `Include` 引入的文件）。

### 防火墙

```bash
ufw status verbose
iptables -S
nft list ruleset | head -40
```

`iptables -S` 第一行是默认策略（`-P INPUT DROP`），常被截断，注意往上看。

### fail2ban

```bash
fail2ban-client status sshd
```

同时检查过滤器是否真的在工作：

```bash
journalctl -u fail2ban --since today --no-pager | tail -20
```

若 `Journal matches` 为 `_SYSTEMD_UNIT=sshd.service` 而系统单元名为 `ssh.service`，则该 jail 处于失明状态——`Total failed` 长期为 0，说明它根本没读到日志。修正：

```ini
# /etc/fail2ban/jail.local 的 [sshd] 段
journalmatch = _SYSTEMD_UNIT=ssh.service + _COMM=sshd
```

### 内核丢包指标

```bash
cat /proc/sys/net/netfilter/nf_conntrack_count
cat /proc/sys/net/netfilter/nf_conntrack_max
nstat -az | grep -i listen
dmesg | grep -i conntrack | tail -5
```

判断标准：

- `nf_conntrack_count` 接近 `max` **并且** `dmesg` 出现 `nf_conntrack: table full, dropping packet` → 确实在丢包
- 仅计数高、无 dmesg 记录 → 不是故障原因
- `ListenOverflows` / `ListenDrops` 持续增长 → SYN 队列溢出

### 登录日志

```bash
journalctl -u ssh --since "-12h" --no-pager | tail -40
grep -c "<客户端IP>" /var/log/auth.log 2>/dev/null || echo "无 auth.log（minimized 镜像常见）"
```

在日志中搜索客户端 IP。**搜不到任何一条，说明包未到达应用层**，故障在链路。

### 抓包

```bash
apt update && apt install -y tcpdump
tcpdump -ni any tcp port 22
```

保持运行 → 从客户端发起连接 → 等待超时 → `Ctrl+C`。

读法：

```
10:37:18.829759 eth0 In  IP <client>.8893 > <server>.22: Flags [S]
10:37:18.829821 eth0 Out IP <server>.22 > <client>.8893: Flags [S.]
```

- 两行成对出现 → 服务器已应答，客户端未收到 → **回程被丢**
- 只有 `In` → 本机未应答 → 回到防火墙检查
- 都没有 → 去程被丢

## 代理客户端侧

### 系统代理与监听端口

```powershell
Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings" |
  Select-Object ProxyEnable, ProxyServer
Get-NetTCPConnection -LocalPort 7897 -State Listen
```

### 环境变量代理

```powershell
foreach ($n in "HTTP_PROXY","HTTPS_PROXY","NO_PROXY","http_proxy","https_proxy") {
  "$n = " + [Environment]::GetEnvironmentVariable($n,"User")
}
```

小写变量优先于大写。同时存在时，大写设置会被忽略。

### 验证分流是否生效

```bash
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" https://www.baidu.com
curl -x http://127.0.0.1:7897 -s -o /dev/null -w "%{http_code} %{time_total}s\n" https://www.baidu.com
```

国内站经代理端口访问仍在 100ms 量级 → 命中 `GEOIP,CN,DIRECT`，未绕行。若超过 800ms，说明规则把它推去了远端。

### Clash 规则检查

```bash
# 配置文件位置（Clash Verge）
%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\clash-verge.yaml

# 末尾兜底规则与私有网段
grep -nE "GEOIP,CN|MATCH,|IP-CIDR,(10|172|192|127|100)\." clash-verge.yaml
```

合理的收尾顺序：私有网段直连 → `DOMAIN-SUFFIX,cn,DIRECT` → `GEOIP,CN,DIRECT` → `MATCH,<代理组>`。

自定义规则应写入 profile 的 `prepend` 段，直接改订阅文件会在下次更新时被覆盖。

## 代理服务端（sing-box）

```bash
sing-box version                          # 版本 + 编译时的 Go 版本
systemctl cat sing-box | head -6          # 看 ExecStart（是否 -C 目录模式）与 User
sing-box check -C /etc/sing-box           # 校验，无输出即通过

ss -tlnp | grep ':443'                    # TCP 入站（vless）
ss -ulnp | grep ':443'                    # UDP 入站（hysteria2）

journalctl -u sing-box -n 50 --no-pager
journalctl -u sing-box -f | grep hysteria2
```

`journalctl -f` 那条是最有用的实时证据：客户端发起连接时会出现

```
inbound/hysteria2[hy2-in]: inbound connection from <源IP>:<端口>
```

**源 IP 决定结论**：`100.x` 说明客户端经 Tailscale 进来，公网 IP 说明是直连。测"直连是否恢复"时，如果看到的是 `100.x`，说明客户端的 `server` 字段还指着内网地址，这一轮什么都没验证到。

常见启动失败原因：证书/私钥属主不是 `User=` 指定的用户（见 `transport.md`）。

## Tailscale 出口节点

把服务器变成出口节点，手机或 PC 的全部流量从它出去，绕开被封的路径。三步，缺一步都不生效。

**1. 服务端开转发**

```bash
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-tailscale.conf
echo 'net.ipv6.conf.all.forwarding=1' >> /etc/sysctl.d/99-tailscale.conf
sysctl -p /etc/sysctl.d/99-tailscale.conf
```

**2. 声明自己是出口节点**

```bash
tailscale up --advertise-exit-node --accept-dns=false --operator=<用户名>
```

`tailscale up` 有个硬性规则：**只要这台机器改过非默认设置，就必须把它们全部显式带上**，否则报 `requires mentioning all non-default flags`。报错里会直接给出该用的完整命令，照抄即可。

**3. 放行转发流量**

ufw 默认丢弃转发。不放行时，手机显示"已连接"但完全没有网，且不报任何错。

```bash
ufw route allow in on tailscale0 out on eth0
```

**4. 管理后台批准**

`Routing Settings` → `Exit Node` → `Edit` → 允许。**批准之前，网络里其他任何设备都看不到这个出口节点。**

验证：

```bash
tailscale exit-node list        # 客户端侧能看到节点即批准成功
tailscale debug prefs | grep -A3 AdvertiseRoutes   # 服务端侧应有 0.0.0.0/0 与 ::/0
```

**要点**

- 出口节点是"允许"不是"强制"。批准不会改变任何设备的行为，必须在设备端主动选用。
- 出口节点模式没有国内分流，所有流量绕道海外，国内应用会明显变慢。
- 手机端同一时间只能运行一个 VPN 应用：Tailscale 与代理客户端互斥，只能二选一。

## Tailscale 打洞失败

`tailscale ping` 显示 `via DERP(xxx)` 且结尾是 `direct connection not established`，说明走了中继。按顺序查三件事。

**1. 本机监听端口与公网映射端口是否一致**

```bash
ss -ulnp | grep tailscaled        # 本机实际监听
tailscale netcheck | grep IPv4    # STUN 看到的公网地址
```

两者不一致（例如监听 41641、netcheck 报 33445）说明**机器和公网之间还有一层做端口转换的 NAT**。这时放行 ufw 没有意义——ufw 管的是本机端口，而入站包必须先命中上游 NAT 上那条由出站建立的映射。低价套餐常见，自己改不了。

**2. 防火墙是否放行实际监听端口**

```bash
ufw allow <实际端口>/udp
```

放行后立即重测，不需要重启服务。注意放行的必须是 `ss` 显示的那个端口，不是 netcheck 报的。

**3. 打洞需要同时满足的条件**

| 条件 | 怎么看 | 不满足的后果 |
|---|---|---|
| 双方都是锥形 NAT | `netcheck` 的 `MappingVariesByDestIP: false` | 对称 NAT 基本打不通 |
| 映射端口稳定 | 多次 netcheck 端口是否变化 | 每次变，对端无法预测 |
| 该端口入站可达 | 上面第 1、2 条 | 包被丢，退化为中继 |

`MappingVariesByDestIP: false` 是**必要不充分**条件：它只说明 NAT 类型友好，不说明端口能进来。

**该不该继续修**

先比较延迟。DERP 节点通常按地理位置就近选择，如果它与 VPS 同城，中继和直连的延迟几乎相同（差 10ms 以内）——修直连只改善吞吐。**而如果那条链路本身有 30% 以上丢包，吞吐也改善不了。** 此时瓶颈在链路，不在转发方式，应当收手，把中继当正常通道用，把精力放到换机房或换线路。

一个常见的误判：看到"中继"就认为一定慢。中继多出来的是一次转发开销，不是跨国绕路——DERP 与源站同城时，这条开销可以忽略。
