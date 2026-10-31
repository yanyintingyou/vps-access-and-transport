# vps-access-and-transport

给 agent 用的 VPS 排障 skill。服务器突然连不上时，先定位丢包发生在哪一层；要重配传输时，按实测可达性选协议。

## 它做什么

**访问。** 按五层顺序走：ICMP、TCP 端口、外部节点、服务器内部、抓包。每层给一个结论，拿到证据就停，不靠猜。端口返回 RST 和静默超时是两回事，这里分得清。所有端口都不通时，走服务商控制台或 Tailscale 建立带外通道。

**传输。** 可达性决定协议：TCP 通就走 vless-reality，TCP 不通而 UDP 通就走 hysteria2，两条都不通就走 Cloudflare 前置的 WebSocket。references 里放着能直接用的 sing-box 配置、证书权限、obfs，以及改配置的顺序：备份放到配置目录外，先跑 `sing-box check`，通过了再重启。check 期间服务照旧用旧配置跑，不会中断。

## 目录结构

```text
.
├── SKILL.md                  按层走的主流程
├── references/
│   ├── diagnose.md           服务端与客户端命令、Tailscale 出口节点
│   ├── patterns.md           各类故障的特征组合与结案依据
│   └── transport.md          sing-box 配置：reality、hysteria2、CDN 前置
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
```

输出 ICMP 丢包、每个端口的状态、本机出口 IP。三种端口状态不能混着看：

| 状态 | 含义 |
|---|---|
| `OPEN` | 握手完成 |
| `REFUSED` | 包到了，对端回了 RST |
| `TIMEOUT` | 没有回应，包在途中被丢弃 |

同一台机器上既有 refused 又有 timeout，说明丢包与端口号无关。脚本只用 Python 标准库，并且忽略 `HTTP_PROXY`，本地代理伪造不出结果。

## 环境要求

探测脚本要 Python 3.9 以上；传输配置需要服务器上装了 sing-box。
