# vps-access-and-transport

给 agent 用的 VPS 排障 skill。服务器突然连不上时，先定位丢包发生在哪一层；要重配传输时，按实测可达性选协议。

## 它做什么

**访问。** 按五层顺序走：ICMP、TCP 端口、外部节点、服务器内部、抓包。每层给一个结论，拿到证据就停，不靠猜。端口返回 RST 和静默超时是两回事，这里分得清。单次探测只分得清全通和全断，中间那一档要重复探测算成功率：十次里成功三五次是链路丢包，不是封锁，两者处置完全不同。所有端口都不通时，走服务商控制台或 Tailscale 建立带外通道。

**传输。** 可达性决定协议：TCP 通就走 vless-reality，TCP 不通而 UDP 通就走 hysteria2，两条都不通就走 Cloudflare 前置的 WebSocket。CDN 不只是应急手段：源站线路丢包严重时，它可能是唯一能跑完握手的通道，因为回源那一程在境外，不受本地出口影响。references 里放着能直接用的 sing-box 配置、证书权限、obfs，以及改配置的顺序：备份放到配置目录外，先跑 `sing-box check`，通过了再重启。check 期间服务照旧用旧配置跑，不会中断。

**IP 迁移。** 服务商更换或退租公网 IPv4 时，工作量在准备阶段，不在切换本身。流程先建立不依赖旧地址的带外通道，再盘清旧地址的硬编码位置——网络配置、白名单、容器端口、中继启动参数、DNS、CDN 回源、客户端配置——然后按固定顺序执行：面板切换，先确认服务器自身网络，再改外部记录，最后由内到外验证。远程桌面和中继单独一节，因为控制端和被控端可能同时失联。监听全地址的服务和覆盖网络地址不用动。

## 目录结构

```text
.
├── SKILL.md                  按层走的主流程
├── references/
│   ├── diagnose.md           服务端与客户端命令、成功率统计、Tailscale 打洞排查
│   ├── patterns.md           十三类故障的特征组合与结案依据
│   └── transport.md          sing-box 配置：reality、hysteria2、CDN 前置、静态站
└── scripts/
    └── probe.py              本机 ICMP 与 TCP 探测
```

## 安装

把仓库复制到对应 agent 的 skill 目录：

- **Claude Code**：`~/.claude/skills/vps-access-and-transport/`
- **OpenAI Codex**：`~/.agents/skills/vps-access-and-transport/`
- **OpenClaw**：`<workspace>/skills/vps-access-and-transport/`
- **Hermes Agent**：`~/.hermes/skills/vps-access-and-transport/`
- **Grok Build**：`~/.grok/skills/vps-access-and-transport/`

目录名和 `name:` 字段一致，通用 AgentSkills 加载器按 `vps-access-and-transport` 识别。

## 探测脚本

```bash
python scripts/probe.py <host> 22 443 80
python scripts/probe.py <host> 22 443 -r 10    # 每端口连 10 次
```

输出 ICMP 丢包、每个端口的状态、本机出口 IP。三种端口状态不能混着看：

| 状态 | 含义 |
|---|---|
| `OPEN` | 握手完成 |
| `REFUSED` | 包到了，对端回了 RST |
| `TIMEOUT` | 没有回应，包在途中被丢弃 |

同一台机器上既有 refused 又有 timeout，说明丢包与端口号无关。脚本只用 Python 标准库，并且忽略 `HTTP_PROXY`，本地代理伪造不出结果。

加 `-r` 时每个端口重复连指定次数，输出成功次数和成功那几次的延迟均值、最大值。成功率落在零和全通之间，脚本会直接判定为链路丢包——这一档下端口能连不代表 TLS 握手能跑完，换协议没用，得换路径。

## 环境要求

探测脚本要 Python 3.9 以上；传输配置需要服务器上装了 sing-box。

## 许可

MIT，见 [LICENSE](LICENSE)。
