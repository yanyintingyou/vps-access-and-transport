# vps-access-and-transport

An agent skill for a VPS that stops answering. Two jobs: find out where the connection dies, and pick a proxy transport that fits what the network passes.

## What it does

**Access.** The skill walks five layers in order: ICMP, TCP ports, external nodes, server state, packet capture. Each layer produces a verdict, so you stop at evidence instead of guessing. A refused port and a silent timeout mean different things and get treated that way. One probe only separates "all open" from "all shut"; the middle case needs repeated probes and a success rate. Three out of ten is packet loss, not blocking, and the two get opposite fixes. When every port is shut, it covers out-of-band entry through the provider console or Tailscale.

**Transport.** Reachability decides the protocol. TCP open: vless-reality. TCP blocked and UDP open: hysteria2. Both blocked: WebSocket behind Cloudflare. CDN is not only a fallback: on a lossy origin link it may be the only path that completes a handshake, because the origin leg runs offshore and never touches your local egress. The references carry working sing-box configs, certificate permissions, obfs setup, and the change procedure that keeps a live service serving: copy the config outside the config directory, run `sing-box check`, then restart. The running service keeps the old config until the check passes.

**IP migration.** When a provider replaces or retires your public IPv4, the work is in the preparation, not in the switch. The procedure sets up out-of-band entry that does not depend on the old address, inventories every place the old address is hardcoded — network config, whitelists, container ports, relay arguments, DNS, CDN origin, client profiles — and fixes the order: switch in the panel, confirm the server's own network first, then change external records, then verify from the inside out. Remote desktop and relay setups get their own step, because both ends can lose each other at the same moment. Listeners bound to all addresses and overlay addresses are left alone.

## Layout

```text
.
├── SKILL.md                  the procedure, layer by layer
├── references/
│   ├── diagnose.md           server and client commands, success-rate probing, Tailscale hole punching
│   ├── patterns.md           thirteen failure signatures and how each one closes
│   └── transport.md          sing-box recipes: reality, hysteria2, CDN fronting, static site
└── scripts/
    └── probe.py              local ICMP and TCP probe
```

## Install

Copy the repository into your agent's skill directory:

- **Claude Code**: `~/.claude/skills/vps-access-and-transport/`
- **OpenAI Codex**: `~/.agents/skills/vps-access-and-transport/`
- **OpenClaw**: `<workspace>/skills/vps-access-and-transport/`
- **Hermes Agent**: `~/.hermes/skills/vps-access-and-transport/`
- **Grok Build**: `~/.grok/skills/vps-access-and-transport/`

The directory name and the `name:` field match, so generic AgentSkills loaders pick it up as `vps-access-and-transport`.

## Probe script

```bash
python scripts/probe.py <host> 22 443 80
python scripts/probe.py <host> 22 443 -r 10    # ten attempts per port
```

It prints ICMP loss, the state of each port, and your egress IP. The three port states are not interchangeable:

| State | Meaning |
|---|---|
| `OPEN` | Handshake completed |
| `REFUSED` | Packet arrived, host answered with RST |
| `TIMEOUT` | No answer, packet dropped somewhere |

Refused plus timeout on the same host tells you the drop is not about the port. The script uses only the Python standard library and ignores `HTTP_PROXY`, so a local proxy cannot fake the result.

With `-r` it repeats each port the given number of times and reports the success count plus mean and max latency of the successful attempts. Anything between zero and all-open is classified as packet loss: an open port no longer implies a TLS handshake will finish, and swapping protocols will not help — only swapping the path will.

## Requirements

Python 3.9 or newer for the probe. sing-box on the server for the transport recipes.

## License

MIT. See [LICENSE](LICENSE).
