# openvpn2socks

Connect to an OpenVPN server and expose **SOCKS5** and **HTTP CONNECT** proxies on localhost, without routing your entire system through the VPN.

OpenVPN runs inside a dedicated Linux network namespace. Your host routing table stays unchanged; only traffic sent through the proxies uses the VPN tunnel.

## Requirements

- Linux with `ip` (iproute2)
- OpenVPN (`openvpn` in PATH)
- Python 3.10+
- Root privileges (`sudo`) for TUN devices and network namespaces

## Install

```bash
cd openvpn2socks
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Usage

```bash
sudo .venv/bin/openvpn2socks --config /path/to/client.ovpn
```

Optional flags:

```bash
sudo openvpn2socks \
  --config client.ovpn \
  --auth-file credentials.txt \
  --socks-port 1080 \
  --http-port 8080 \
  --listen 127.0.0.1
```

When connected:

- **SOCKS5 proxy:** `socks5://127.0.0.1:1080`
- **HTTP proxy:** `http://127.0.0.1:8080`

Configure your browser, `curl`, or apps to use these proxies. Everything else on your system keeps using your normal network connection.

### Examples

```bash
# curl via SOCKS5
curl --proxy socks5h://127.0.0.1:1080 https://ifconfig.me

# curl via HTTP CONNECT
curl --proxy http://127.0.0.1:8080 https://ifconfig.me
```

### Auth file

If your OpenVPN server requires username/password:

```text
myusername
mypassword
```

Pass it with `--auth-file credentials.txt`.

## How it works

1. Creates network namespace `openvpn2socks` with a veth link to the host.
2. Starts OpenVPN inside the namespace (VPN routes apply only there).
3. Runs SOCKS5 and HTTP CONNECT servers inside the namespace.
4. Forwards `127.0.0.1` ports on the host into the namespace.

On exit (Ctrl+C), the namespace and temporary iptables NAT rule are cleaned up.

## License

MIT
