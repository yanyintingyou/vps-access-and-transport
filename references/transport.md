# sing-box 传输配置配方

面向"单机、单人、已有 443 端口"的场景。所有改动都遵循 SKILL.md 里的配置纪律：**备份 → 校验 → 通过才替换 → 最后重启**。

## 0. 先摸清现状

```bash
sing-box version
systemctl cat sing-box | head -15
ls -l /etc/sing-box/
cat /etc/sing-box/config.json
```

三个必看项：

- **安装方式**：`/usr/bin/sing-box` + `/usr/lib/systemd/system/sing-box.service` 说明是包管理器装的，升级用 `dpkg -i`，回滚要备好同版本 deb。
- **启动参数**：`ExecStart=... -C /etc/sing-box run` 表示**目录模式**——该目录下所有 `*.json` 都会被加载并合并。备份文件绝不能命名成 `*.json`，一律放 `/root`。
- **运行用户**：`User=sing-box`。证书、密钥的属主必须跟着它走。

## 1. 凭据怎么来

| 凭据 | 生成方式 | 约束 |
|---|---|---|
| VLESS UUID | `sing-box generate uuid` | 必须是标准 UUID 格式，两端完全一致 |
| Reality 密钥对 | `sing-box generate reality-keypair` | 私钥在服务端、公钥在客户端，数学配对，**不能自己编** |
| hysteria2 密码 | `openssl rand -hex 16` | 无格式要求，纯口令。两端字节级一致即可 |
| obfs 密码 | `openssl rand -hex 16` | 同上 |

密码用 `-hex` 而不是 `-base64`：hex 只含 `0-9a-f`，不会与 shell、sed、JSON 的特殊字符冲突。

## 2. vless-reality 入站（TCP）

```json
{
  "type": "vless",
  "tag": "vless-reality",
  "listen": "::",
  "listen_port": 443,
  "reuse_addr": true,
  "tcp_fast_open": true,
  "users": [{ "uuid": "<生成的UUID>", "flow": "xtls-rprx-vision" }],
  "tls": {
    "enabled": true,
    "alpn": ["h2", "http/1.1"],
    "server_name": "gateway.icloud.com",
    "reality": {
      "enabled": true,
      "handshake": { "server": "gateway.icloud.com", "server_port": 443 },
      "private_key": "<生成的私钥>",
      "short_id": ["<短ID>"]
    }
  }
}
```

要点：

- `server_name` 与 `handshake.server` 用同一个真实站点，且该站点必须支持 TLS 1.3。国内可达的候选：`gateway.icloud.com`、`www.microsoft.com`。
- `flow` 必须两端一致，`xtls-rprx-vision` 与 Reality 是搭配关系。
- `listen: "::"` 在 Linux 默认 `bindv6only=0` 下同时覆盖 IPv4 与 IPv6，不用另开一条。
- **Reality 握手固定 X25519，不支持后量子混合**。想要 PQ 只能换标准 TLS 传输，代价是重新设计抗探测策略，通常不划算。

客户端（mihomo）：

```yaml
- name: "vless-reality"
  type: vless
  server: <服务器IP>
  port: 443
  uuid: <UUID>
  network: tcp
  tls: true
  udp: true
  flow: xtls-rprx-vision
  servername: gateway.icloud.com
  reality-opts:
    public-key: <公钥>
    short-id: <短ID>
  client-fingerprint: chrome
```

## 3. hysteria2 入站（UDP 443，与 vless 共存）

**TCP 443 与 UDP 443 是两个独立端口空间，可以同时监听，不冲突。**

### 3.1 证书

```bash
cd /etc/sing-box
openssl ecparam -genkey -name prime256v1 -out key.pem
openssl req -new -x509 -days 3650 -key key.pem -out cert.pem -subj "/CN=www.bing.com"
chown sing-box:sing-box cert.pem key.pem
chmod 640 key.pem
```

用 ECDSA P-256，别用 Ed25519。**`chown` 不能省**——服务以 `sing-box` 用户运行，读不到私钥就启动失败。

### 3.2 入站配置

```json
{
  "type": "hysteria2",
  "tag": "hy2-in",
  "listen": "::",
  "listen_port": 443,
  "users": [{ "name": "<用户名>", "password": "<密码>" }],
  "masquerade": "https://www.bing.com",
  "tls": {
    "enabled": true,
    "alpn": ["h3"],
    "certificate_path": "/etc/sing-box/cert.pem",
    "key_path": "/etc/sing-box/key.pem"
  }
}
```

要点：

- `masquerade` 字符串形式直接填 URL 即可（`file://` / `http://` / `https://`）。作用是主动探测时返回一个正常网站的响应，不设则返回 404。
- `alpn` 必须是 `h3`。
- **不要加 `up_mbps` / `down_mbps`**。留空走 BBR 自适应；填了会切到 brutal，按声明速率强推，在丢包链路上反而更差。
- `users[].name` 只是日志和统计用的标签，客户端只传 password。

### 3.3 防火墙

```bash
ufw allow 443/udp
```

`Skipping adding existing rule` 说明之前已经放行过，正常。

### 3.4 加 obfs（salamander）

值得做。它把 UDP 载荷整体异或，包头的第一个字节不再是合法 QUIC，DPI 无法按协议分类。

```json
"obfs": { "type": "salamander", "password": "<混淆密码>" }
```

**两端必须同时配。** 一边没配就完全连不上，而且没有明确报错，只会一直卡在连接中。

副作用（见 SKILL.md「一个反直觉的发现」）：obfs 会关掉批量发包路径，因此**在虚拟网卡上跑不通的 QUIC，加 obfs 后可能反而恢复**。

## 4. 客户端配置

### mihomo / Clash

```yaml
- name: "hy2"
  type: hysteria2
  server: <服务器IP>
  port: 443
  password: "<密码>"
  sni: www.bing.com
  alpn: [h3]
  skip-cert-verify: true
  obfs: salamander
  obfs-password: "<混淆密码>"
  # fingerprint: "AB:CD:..."   # 可选：证书指纹固定，替代 skip-cert-verify
```

**测试新传输时 `server` 必须填真实公网 IP，不能填 Tailscale 的 100.x 地址**——否则测的是隧道，不是直连链路。

### sing-box

```json
{
  "type": "hysteria2",
  "tag": "hy2-out",
  "server": "<服务器IP>",
  "server_port": 443,
  "password": "<密码>",
  "obfs": { "type": "salamander", "password": "<混淆密码>" },
  "tls": {
    "enabled": true,
    "server_name": "www.bing.com",
    "alpn": ["h3"],
    "insecure": true
  }
}
```

## 5. 改配置的三种手法

### 手法一：改单个已知值（最简单）

```bash
F=/etc/sing-box/config.json
sed -i 's|"password":"[^"]*"|"password":"新密码"|' "$F"
sing-box check -C /etc/sing-box && systemctl restart sing-box
```

用 `|` 作分隔符可以避开路径里的 `/`。**新值里不能含 `|` `&` `\` 和引号**：`&` 在替换文本里代表"匹配到的整段原文"，会静默地把旧内容插回去。

### 手法二：插入新对象（首选 python 解释器）

正则匹配结构永远不可靠——缩进、折行随时会变，匹配不上时命令返回 0、文件不变，**静默失败**。行号重组能绕开正则，但仍然依赖"那两行恰好是 `],` 和 `"outbounds"`"这个假设，而且文件里只要多一个语法错误，它就会把坏结构原样搬过去。

解释器没有这两个问题：

```bash
F=/etc/sing-box/config.json
cp -p "$F" /root/cfg-$(date +%F).bak

python3 - <<'PY'
import json
p = "/etc/sing-box/config.json"
c = json.load(open(p))                     # 现有文件有语法错就停在这里，不写入
tags = {i.get("tag") for i in c["inbounds"]}

if "hy2-in" not in tags:                   # 幂等：重复执行不会写两遍
    c["inbounds"].append({
        "type": "hysteria2",
        "tag": "hy2-in"
        # ... 其余字段
    })

json.dump(c, open(p, "w"), indent=2, ensure_ascii=False)
print("tags:", [i.get("tag") for i in c["inbounds"]])
PY

sing-box check -C /etc/sing-box && systemctl restart sing-box
```

为什么值得多打这几行：

- **原子性**：解析成功才写，写就是完整文件。`sed` 和 `head`+`tail` 出错时可能留下半个文件。
- **幂等**：按 tag 判断，可以安全重跑。重复 append 会让两个同名 tag 同时存在，sing-box 拒绝启动。
- **可读**：改动在 diff 里看得懂，`sed` 表达式看不懂。

代价是 `json.dump` 会重排整个文件的缩进与键顺序，diff 很大。内容不变，不用处理。

**没有 python 时才退回行号重组：**

```bash
F=/etc/sing-box/config.json
D=$(dirname "$F")
L=$(grep -n '"outbounds"' "$F" | head -1 | cut -d: -f1)
sed -n "$((L-1))p" "$F"          # 确认这一行是 ], 再继续

BLOCK='{"type":"hysteria2","tag":"hy2-in",...}'
{ head -n $((L-2)) "$F"; echo ",$BLOCK],"; tail -n +"$L" "$F"; } > /tmp/cfg.new

grep -c hysteria2 /tmp/cfg.new    # 必须是 1
sing-box check -c /tmp/cfg.new && cp "$F" /root/cfg.bak && mv /tmp/cfg.new "$F" && systemctl restart sing-box
```

原理：把闭合 `inbounds` 数组的那行 `],` 换成 `,{新对象}],`。前导逗号写在插入块开头，就不用改上一行的结尾。

### 手法三：nano 手工改

```bash
nano /etc/sing-box/config.json
```

- `Ctrl+\` 进入替换，输入旧值 → 新值 → `Y` 确认。只替换唯一出现的值最安全。
- **`Ctrl+K` 是剪切整行**，在单行长 JSON 上按下去会整段消失。
- 长行会视觉折行，看起来像多行，**不要按回车去"整理"**，一回车 JSON 就断了。
- `Ctrl+O` 保存（回车确认文件名）、`Ctrl+X` 退出。

## 6. 验证

```bash
# 双协议是否都在监听
ss -tlnp | grep ':443'      # TCP → vless
ss -ulnp | grep ':443'      # UDP → hysteria2

# 实时看连接从哪来（判断客户端实际走的是哪条链路）
journalctl -u sing-box -f | grep hysteria2
# 出现 inbound connection from <IP>：100.x 是经 Tailscale，公网 IP 是直连

# 客户端侧确认出口
curl -x http://127.0.0.1:7897 -s https://api.ipify.org

# 实测带宽
curl -x http://127.0.0.1:7897 -L -s -o /dev/null \
  -w "%{speed_download} B/s  %{time_total}s\n" -m 60 \
  "https://speed.cloudflare.com/__down?bytes=50000000"
```

## 7. 常见错误对照

| 现象 | 原因 |
|---|---|
| 服务启动失败，日志报 permission denied | 证书/私钥属主不是 `sing-box` |
| UDP 443 没有监听 | 入站没写进去、`type` 拼错、或 `check` 没过 |
| 客户端一直握手超时，服务端日志无记录 | UDP 被链路丢弃；换端口（如 8443）再试，或改走 TCP 传输 |
| 客户端连上但打不开网页 | `masquerade` 或证书配置问题，看服务端日志 |
| 加 obfs 后完全连不上 | 两端 obfs 密码不一致，或只有一边开了 |
| `check` 报错但服务还活着 | 正常：文件已改、进程仍持旧配置。修好再重启，或回滚备份 |

## 8. VLESS-WS over Cloudflare（CDN 前置）

适用：IP 的 TCP 已被切断，或者需要一条完全不经过自己 IP 的通道。

### 8.1 边界

| 解决 | 不解决 |
|---|---|
| 客户端到源站不经过被封的 IP | 速度。多一跳 CF 回源，延迟 200ms 起 |
| **绕开低质量的国际出口**：回源段在境外，不受本地链路丢包影响 | 大流量。CF 免费版对视频和长下载不友好 |

**定位随源站链路质量变化，不是固定的"应急通道"。**

- 源站直连健康（延迟低、丢包小）：它是备份，比直连多两跳，日常不用。
- 源站直连只能偶尔建连（部分丢包）：**它可能是唯一能跑完握手的通道**，此时该当主力。判断依据不是"直连还能不能连上"，而是"直连能不能跑完一次完整握手"——端口探测成功不代表 TLS 握手能成。

两种情况下都不要用它跑视频、拉模型、clone 大仓库。

### 8.2 域名

必须有域名。CDN 的本质是"用一个能被 CF 路由的名字代替 IP"，没有名字就没有路由依据。

| 方案 | 成本 | 要改 NS 吗 | 代价 |
|---|---|---|---|
| 免费二级域（DigitalPlat 一类） | 0 | 要 | 每年手动续期，后缀可能被处置 |
| Cloudflare Registrar | 注册局成本价 | 不用，域名本就在 CF 里 | 需要国际支付 |

免费子域的关键是**顺序不能反**：先在 CF 加站点拿到两条 NS，再回注册商后台填。反过来做会卡在没有 NS 可用。

后缀选择上避开用户量最大、滥用最集中的那一个——整个后缀被 ISP 或邮件服务商整体处置的概率，与该后缀的滥用密度正相关。

### 8.3 Cloudflare 侧

DNS 加一条 A 记录指向源站公网 IP，**代理状态必须打开（橙云）**。这是整个方案的核心开关，关掉就退化成"一个指向被封 IP 的普通域名"。

SSL 模式设 **Full**，不是 Full strict。源站用自签证书，Full strict 会校验证书链并返回 526。

必须确认的两项：

| 设置 | 期望值 | 检查端点 |
|---|---|---|
| WebSocket | `on` | `GET /zones/{id}/settings/websockets` |
| SSL 模式 | `full` | `GET /zones/{id}/settings/ssl` |

可选：`PATCH /zones/{id}/settings/0rtt` 设 `on`。收益取决于客户端是否真的发 TLS 1.3 early data——Go 的 TLS 实现默认不启用，很多客户端开了也等于没开。

### 8.4 服务端入站

```json
{
  "type": "vless",
  "tag": "ws-in",
  "listen": "::",
  "listen_port": 8443,
  "users": [{ "uuid": "<UUID>" }],
  "tls": {
    "enabled": true,
    "server_name": "cdn.example.com",
    "alpn": ["http/1.1"],
    "certificate_path": "/etc/sing-box/cert.pem",
    "key_path": "/etc/sing-box/key.pem"
  },
  "transport": { "type": "ws", "path": "/<随机串>" }
}
```

要点：

- **`alpn` 只能写 `["http/1.1"]`。** 允许 h2 会让 CF 协商到 HTTP/2，而 WebSocket 的 Upgrade 在 h2 上不成立，请求会挂到超时且不产生任何错误日志。
- **不要写 `flow`。** Vision 只对 TCP/Reality 有效，写在 WS 上会直接校验失败。
- 证书复用已有的那对自签证书，不用为它单独签。
- `server_name` 可以留空；一旦填了，就必须与客户端 SNI 完全一致，否则 TLS 握手被拒。拿不准就删掉这个字段。
- 端口选 CF 支持的 HTTPS 回源端口之一：443 / 2053 / 2083 / 2087 / 2096 / 8443。
- `path` 用一串随机字符，不要用 `/ws` 这类默认值。

```bash
ufw allow 8443/tcp
sing-box check -C /etc/sing-box && systemctl restart sing-box
ss -lntp | grep 8443
```

### 8.5 客户端

```yaml
- name: "cf-ws"
  type: vless
  server: cdn.example.com
  port: 8443
  uuid: <UUID>
  network: ws
  tls: true
  servername: cdn.example.com
  client-fingerprint: chrome
  ws-opts:
    path: /<随机串>
    headers:
      Host: cdn.example.com
```

`servername` 必须与 `server` 完全一致，CF 靠 SNI 决定回源到哪个 zone。

### 8.6 最大的坑：回源端口

**Cloudflare 默认回源到与客户端请求相同的端口**，不会自动去找你真正在监听的端口。

| 客户端连 | CF 回源到 | 结果 |
|---|---|---|
| 443 | 443 | 撞上跑在同一台机器的 Reality，源站日志刷 `REALITY: processed invalid connection`，客户端 520 或挂死 |
| 8443 | 8443 | 正常 |

所以 `port` 字段必须等于服务端 `listen_port`，两处对齐。

如果确实需要客户端用 443（例如只放行 443 的网络），必须在 CF 上配 Origin Rules 改写 destination port，单改客户端没用。

### 8.7 分层验证

永远从源站往外测，四步。

**第一步，源站本地普通 GET**

```bash
curl -k -i --max-time 8 https://127.0.0.1:8443/<path>
```

期望 `400 Bad Request` + `handshake error: bad "Upgrade" header`。这是**正常**的——说明 WS 层在工作，只是在拒绝非升级请求。

**第二步，源站本地带升级头**

```bash
curl -k -i --max-time 8 \
  -H "Connection: Upgrade" -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  https://127.0.0.1:8443/<path>
```

期望 `101 Switching Protocols`。之后 curl 会超时，因为它不发 VLESS 数据——握手已经成功，这是正常的。

**第三步，经 CF 带升级头**

```bash
curl --noproxy "*" -s -i --max-time 15 \
  -H "Connection: Upgrade" -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  "https://cdn.example.com:8443/<path>"
```

期望 `101` 且响应头含 `Server: cloudflare` 和 `CF-RAY`。这两个头是"确实经过 CF"的证据。

**第四步，客户端实测**

```bash
journalctl -u sing-box --since "5 min ago" --no-pager | grep ws-in
```

出现 `inbound connection from <你的公网IP>` 且随后有 `inbound connection to <目标>`，说明整条链路通了。

失败现象对应：

| 现象 | 位置 | 处理 |
|---|---|---|
| 520 | CF 到了源站，拿到了无效响应 | 多因回源端口撞上同机另一个 inbound |
| 522 | CF 连不上源站端口 | `ss -lntp` 确认监听、`ufw status` 确认放行 |
| 526 | 证书链问题 | SSL 模式从 Full strict 改成 Full |
| 请求 20 秒零字节返回 | WS 升级在 h2 上不成立 | ALPN 限制为 `http/1.1` |
| 101 但客户端超时 | 客户端 UUID 或 path 与源站不一致 | 逐字比对，特别注意 path 有无前导空格 |
| 源站日志完全没有 ws-in 记录 | 请求没到源站 | 查回源端口、查 DNS 是否真的指向 CF |

### 8.8 性能与判读

| 数值 | 含义 |
|---|---|
| 200–250ms | 这条路径的正常水平（中国 → CF 边缘 → 源站，跨境两跳） |
| 800ms 上下 | 偶发拥塞，可接受 |
| 单次 5000ms | 某一段发生了 TCP 重传，不是带宽问题 |
| timeout | 握手某一环丢包 |

不要用 Clash 的延迟测试判断这条通道的质量：它每次新建连接，测的是三段握手的总成本，不是传输速度。真实体验看打开网页和加载小文件。

CF 免费版对中国大陆的路由质量波动明显，晚高峰尤甚。这条通道的价值不在速度，在于**它的失效方式和另外两条不同**。

### 8.9 为什么不再加 gRPC 或 HTTPUpgrade

在"CF 免费版 + sing-box 服务端 + mihomo 客户端"这个约束下，还能选的是 gRPC、HTTPUpgrade、h2（XHTTP 需要 Xray 服务端，sing-box 没有这个 inbound）。

它们全部与 WS 共享同一个 CF 边缘 IP、同一个域名、同一个账户、同一个回源端口。CF 一封全封。叠加第二个传输不增加任何存活概率，只多一个要维护的东西。

唯一值得投入的相邻改动是 Origin Rules 改写回源端口，因为它扩大的是适用面（能进只放行 443 的网络），不是冗余度。

## 9. 与代理共用域名的静态站

用途：给承载代理的域名一个真实内容，让它看起来像正常站点；或者单纯需要一个自己的页面。

### 9.1 位置关系

同一个 zone 下：

| 主机名 | 目标 | 路径 |
|---|---|---|
| 根域名 / 其他子域 | Worker（静态站） | CF 全球网络 |
| 指定子域 | 源站端口（代理） | CF 回源到 VPS |

两者只在 DNS 和证书层有交集。VPS 宕机网站照常。但**整个域名被处置时两者同时失效**——复用域名的固有代价，接受不了就得用第二个域名。

### 9.2 新版 CF 建出来的是 Worker，不是 Pages 项目

从 "Upload your static files" 上传后，产物是一个带静态资产的 Worker，默认域名形如 `xxx.<account-subdomain>.workers.dev`。这个域名在国内不可直连，必须绑定自定义域名才能用。

分辨方法：

```
GET /accounts/{id}/pages/projects    → 空数组
GET /accounts/{id}/workers/scripts   → 有记录
```

### 9.3 绑定自定义域名

```
PUT /accounts/{account_id}/workers/domains
{
  "environment": "production",
  "hostname": "example.com",
  "service": "<worker 名称>",
  "zone_id": "<zone id>"
}
```

CF 会自动创建 `100::` 的 AAAA 占位记录并签发 Universal SSL 证书，不需要手动加 DNS。返回里 `cert_id` 有值即证书已签发。

### 9.4 Git 集成可能根本建不起来

用 API 创建 Pages 项目并接 GitHub 仓库时（`POST /accounts/{id}/pages/projects` 带 `source` 字段），可能返回：

```
401  8000011: There is an internal issue with your Cloudflare Pages Git installation
```

含义是 CF 侧没有 installation 记录。**从 GitHub 侧安装 App 无效**，CF 不认；从 CF 侧重新发起也未必能修好——这是账户级状态问题。

绕开方式，按省事程度排：

1. **手动拖拽**：`Upload your static files`，改内容就重新拖一次。内容不常改的话够用。
2. **GitHub Actions + wrangler-action**：push 自动部署。需要往仓库 Secrets 放 `CLOUDFLARE_API_TOKEN` 和 `CLOUDFLARE_ACCOUNT_ID`。
3. **修 Git 集成**：卸载 App 后完全从 CF 侧重新连接。能不能成看运气。

### 9.5 内容选择的两条原则

**不要用未发表的东西当存在理由。** 一个公开数据源索引页、一个工具页，本身就是完整的东西；塞进研究摘要反而制造「为什么一个未发表的研究要单独建站」这个问题。

**不要放需要频繁更新的内容。** 会议日历要年年改，一过期就显得没人维护。数据源地址几年不变，维护成本接近零。

### 9.6 副产品：代理入口不再孤零零

根域名有了真站点之后，`cdn` 这类子域的存在变得合理——一个有东西要加速的域名挂个 cdn 前缀是常态。

但代理入口本身对普通 GET 仍返回 sing-box 的原文错误（`bad "Upgrade" header`），这是明确指纹。要遮住得在源站前面加 nginx 按 `Upgrade` 头分流：有升级头的转给 sing-box，没有的返回正常网页。

是否值得取决于威胁模型：这个指纹要触发，探测者得先猜到子域、再访问它。个人自用的低频通道，主动探测概率很低，不值得为它加一层组件。
