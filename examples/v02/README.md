# A2H v0.2 签名示例

本目录是 `a2h/0.2` 的虚构完整示例，使用一次性的 Ed25519 测试密钥签发后丢弃私钥；这里只保留公钥信任清单与已签名的 transcript。不要用于真实数据或生产身份。

- `trust.json`：固定信任清单（两个 Agent，每个 Agent 有 `message`、`human`、`policy` 三类 Ed25519 公钥）
- `happy-path.jsonl`：15 条签名消息，包含 1 份 `policy` 授权回执（`msg_004`）和 3 份 `human` 授权回执（`msg_006`、`msg_011`、`msg_012`）
- 信任清单规范指纹（SHA-256）：`7fc995892616d48f8cd0176ec259ab51850bf6b7ad4bec26c11515df100b7c62`

离线验证：

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json --trust-sha256 7fc995892616d48f8cd0176ec259ab51850bf6b7ad4bec26c11515df100b7c62
```

说明：`trust.json` 中的公钥只对应本示例的临时密钥；真实部署必须通过独立可信渠道核验信任清单指纹，并从受保护的本地存储或审批进程持有私钥。
