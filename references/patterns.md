# 典型故障模式

每种模式给出「特征组合」，用于快速对号入座。特征全部命中才成立，只命中一部分说明还没查清。

---

## 一、TCP 回程单向阻断（最常见，也最容易被误判成"整 IP 被封"）

**特征**

- ICMP 0% 丢包、延迟稳定
- 全部 TCP 端口 timeout，包括没有服务监听的端口（无 RST）
- 全球多节点可连，本机不可连
- 服务器抓包：`In [S]` 与 `Out [S.]` 成对出现，客户端收不到
- **UDP 正常**——同一 IP 的 UDP 端口可以跑满带宽

**本质**：SYN 到达服务器，SYN-ACK 在返程被丢弃。服务器侧没有任何问题。过滤是按协议下的手，不碰 ICMP、不碰 UDP。

**处理顺序**（按成本从低到高）

1. **改走 UDP 传输**（hysteria2）。如果 UDP 通，这是零成本方案，不用换 IP。
2. 走隧道（WireGuard / Tailscale），把流量变成"双方主动向外连接"。
3. 换 IP。治标：继续以裸 IP 长期跑代理，新 IP 大概率重演。

**换端口无效**——已经开着的两个 TCP 端口一起超时，说明与端口号无关。

---

## 二、端口级封锁

**特征**

- 某个端口 timeout，**另一个端口能完成握手或返回 RST**
- ICMP 正常

**关键区分**：必须测一个肯定没有服务监听的端口。若该端口返回 RST（秒回、refused），说明回程通畅，问题只针对特定端口。

**处理**：换高位端口有效。改 `sshd_config` 的 `Port` 后，保留旧端口同时监听，验证新端口可用再关闭旧的。

**注意**：开了两个端口（如 22 与 2222）都 timeout，则不是端口级问题，回到模式一。

---

## 三、整机不可达（null route / 关机）

**特征**

- ICMP 也 100% 丢包
- 全球节点同样不可达
- 服务商面板显示运行中

**处理**：面板确认是否有滥用停机、DDoS null-route 通知；必要时开工单。这种情况服务器内部排查没有意义，因为进不去。

---

## 四、fail2ban 误封

**特征**

- `fail2ban-client status sshd` 的 `Banned IP list` 含当前客户端 IP 或其所属网段
- 服务器日志有大量来自其他 IP 的 `Failed password`
- 重启后恢复（运行时 iptables 规则被清空）

**处理**

```bash
fail2ban-client set sshd unbanip <ip>
```

长期处理是在 `jail.local` 的 `ignoreip` 中加入自己的地址段（动态 IP 用 CIDR），并把 `journalmatch` 修正为实际的 systemd 单元名，否则过滤器失明、封禁逻辑失效。

**误判提示**：密钥登录不会产生密码失败记录。名单里出现自己，通常是被同网段的其他设备牵连，或历史遗留。

---

## 五、Tailscale 密钥过期

**特征**

- `tailscale status` 中该节点显示 `offline, last seen <N>d ago`
- `tailscale ping <100.x>` 返回 `peer's node key has expired`
- 状态列显示在线也可能已经过期，**以 `ping` 的返回为准**

**处理**：在节点上 `tailscale up`，浏览器确认登录。无法登录（账号绑定的身份提供方本身不可达）时，用另一台海外机器起 SOCKS 跳板完成认证：

```bash
ssh -D 1080 -N root@<另一台海外机器>
chrome.exe --proxy-server="socks5://127.0.0.1:1080" --user-data-dir=%TEMP%\profile
```

**根治**：管理后台对该节点 `Disable key expiry`，并保存一个无过期的 reusable auth key。密钥过期是这类故障最常见的诱因，且发生时不报错、只显示离线。

---

## 六、sshd 未运行或端口被改

**特征**

- 端口返回 refused（不是 timeout）
- 全球节点同样 refused
- 有机房维护、升级、误改配置的历史

**处理**：带外通道进入后 `sshd -T | grep port` 查看实际端口，`systemctl restart ssh` 恢复服务。

**判别要点**：refused 意味着内核活着并回了 RST，机器没挂；timeout 才是"包被丢"。

---

## 七、conntrack 或 SYN 队列打满

**特征**

- 新连接随机失败，已有连接正常
- `nf_conntrack_count` 接近 `max`，且 `dmesg | grep conntrack` 有 `table full` 记录
- 或 `nstat -az | grep -i listen` 的 `ListenOverflows` 持续增长

**处理**

```bash
sysctl -w net.netfilter.nf_conntrack_max=262144
echo net.netfilter.nf_conntrack_max=262144 > /etc/sysctl.d/99-conntrack.conf
```

同时排查是谁占满了表——大量来自陌生 IP 的 established 连接意味着机器被当作攻击源或被入侵。

**误判提示**：计数高但无 dmesg 记录时不是故障原因。稳定运行的空闲机器也可能有数万条历史条目。

---

## 八、本机代理配置干扰

**特征**

- 同一目标在另一台机器上正常，本机异常
- 时间点与安装/切换代理客户端吻合
- TUN 模式下 Tailscale 掉线，或 `HTTP_PROXY` 指向未启动的端口

**常见组合**

| 组合 | 症状 |
|---|---|
| Clash TUN + Tailscale | Tailscale 直连断开，退回 DERP 或彻底不通 |
| 全局 `HTTP_PROXY` 指向已关闭端口 | git/pip/conda 全部 `connection refused` |
| 同时存在大小写代理变量 | 小写生效，大写被忽略，表现为"设了没用" |
| 系统代理开启但命令行工具不走 | 浏览器正常，命令行超时 |

**处理**：系统代理与 Tailscale 可共存；TUN 与 Tailscale 必然冲突，二选一。命令行工具用独立的环境变量配置，不要依赖系统代理。

---

## 九、QUIC 在虚拟网卡上握手失败

**特征**

- 同一个 hysteria2 服务，用公网 IP 直连正常，改用 Tailscale / WireGuard 内网地址连不上
- 客户端一直"连接中"或握手超时
- **服务端日志里一条该来源的记录都没有**（包没到应用层）
- 隧道本身正常：`tailscale ping` 通、SSH 能连

**本质**：不是带宽，是打包方式。不开混淆时 hysteria2 走批量发包（GSO/USO），把多个 QUIC 包拼成大缓冲交给网卡分段；虚拟网卡不一定支持，大缓冲直接被丢。

**处理**

1. **开 obfs（salamander）**。逐包加密会关掉批量路径，包退回标准大小，往往直接恢复。
2. 或干脆放弃这条路径——QUIC 套进 WireGuard 是双层封装，收益本来就低。

**迁移结论**：遇到"UDP 协议在隧道里连不上、但隧道正常"，先怀疑包大小与批量发包，别先查防火墙。

---

## 十、配置改动静默失败

**特征**

- 改了配置文件，`grep` 找不到新内容
- 命令没有报错，退出码 0
- 服务重启后行为没变

**四类原因**

| 原因 | 表现 | 正确做法 |
|---|---|---|
| 正则锚点对缩进敏感 | `sed 's/\n\],\n"outbounds"/.../'` 对格式化过的文件永不匹配 | `grep -n` 定位行号，`head`/`tail` 按行重组 |
| 密码含 `|` `&` `\` | 替换表达式被截断，或 `&` 把旧内容插回去 | 凭据一律 `openssl rand -hex 16` |
| 备份文件命名成 `*.json` | `-C` 目录模式把它一起加载，端口冲突/校验失败 | 备份放 `/root` |
| 改了文件但没重启 | 进程仍持旧配置 | `systemctl restart`，并用 `ss -ulnp` 确认新监听 |

**验证原则**：每次改动后必须有一条"能证明改成功"的命令（`grep -c` 计数、`ss` 看监听、`journalctl` 看日志），不能只看命令有没有报错。

---

## 十一、UDP 通道也被处置（退化路径）

**特征**

- 原本可用的 hysteria2 突然全部超时
- 服务端日志里没有任何新的 `inbound connection from`
- TCP 依旧不通（或同样恶化）
- 换端口无效

**处理顺序**

1. 先确认不是本机问题：换网络（手机热点）、换运营商测一次。
2. 退回隧道：vless over Tailscale 仍然可用，运维不受影响。
3. 换 IP。
4. 长期方案：不在裸 IP 上跑代理，改 CDN 前置或隧道前置。

**判断价值**：UDP 通不通是这台机器"还剩多少路"的晴雨表。hy2 挂了但 Tailscale 通，说明只是 UDP 被处置；两者同时挂，才需要怀疑整机。

---

## 十二、CDN 前置通道建不起来

**特征**（按出现频率排序）

| 现象 | 原因 | 处理 |
|---|---|---|
| 520 | CF 回源到了错误端口，撞上同机另一个 inbound | 客户端端口改成 WS inbound 的监听端口 |
| 522 | CF 连不上源站端口 | `ss -lntp`、`ufw status` |
| 526 | 自签证书配了 Full strict | SSL 模式改 Full |
| 请求 20 秒零字节返回 | WS 升级在 HTTP/2 上不成立 | ALPN 限制为 `http/1.1` |
| 101 但客户端 timeout | UUID 或 path 两端不一致 | 逐字比对，注意 path 有无前导空格 |
| 200ms 正常但偶发 5 秒 | 握手重传 | 正常现象，不是配置错误 |

**诊断顺序：永远从源站本地开始，不要先怀疑 Cloudflare。**

```bash
curl -k -i --max-time 8 \
  -H "Connection: Upgrade" -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  https://127.0.0.1:<port>/<path>
```

- 拿到 `101` → 源站正常，问题在 CF 配置或客户端
- 拿不到 → 源站的问题，碰 CF 没有意义

**日志判据**：源站 `journalctl` 里出现来自 Cloudflare 段的连接（`162.158.x`、`104.23.x`、`172.68.x`、`188.114.x`），说明 CF 确实回源到了。接着看这些连接打进的是哪个 inbound——打进 Reality 而不是 WS，就是回源端口配错了。

**最容易误判的一点**：把 520 当成 CF 的故障去调 CF 设置。520 恰恰证明 CF 已经到达源站，剩下的问题全在源站侧。

---

## 组合判据速查

| ICMP | TCP 全端口 | UDP | 全球节点 | 结论 |
|---|---|---|---|---|
| 通 | timeout | **通** | 通 | TCP 回程单向阻断 → **改走 hy2，不必换 IP** |
| 通 | timeout | 不通 | 通 | 整 IP 双向阻断 → **CDN 前置**，或隧道；换 IP 治标 |
| 通 | timeout | 不通 | 不通 | 端口/整机被处置，查服务商 |
| 通 | 部分 refused | — | 通 | 服务未监听，查 sshd |
| 通 | 部分 refused | — | 部分 refused | 端口级封锁 → 换端口 |
| 不通 | timeout | 不通 | 不通 | 整机不可达 → 面板 + 工单 |
| 通 | 通但应用层失败 | 通 | 通 | 认证或应用配置问题，与网络无关 |
