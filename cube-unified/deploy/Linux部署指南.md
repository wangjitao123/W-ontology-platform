# ============================================================
# BI 看板问数统一部署 — Linux 部署指南
#
# 一个统一 Cube（:4000，五套模型共存）+ 五个 MCP
#   销售 MCP :8504   库存 MCP :8506   财务 MCP :8502   应收 MCP :8508   资金 MCP :8510
# ============================================================

## 一、前置条件

| 项 | 要求 |
|---|---|
| 系统 | Linux x86_64（root） |
| Python | 3.10+ 且有 venv |
| Node.js | **18+**（Cube 依赖） |
| 网络 | npm 源可达；Doris `<your-doris-host>:9030`；LLM `<your-llm-host>:8000` |
| 端口 | 4000 / 8502 / 8504 / 8506 / 8508 / 8510 空闲 |

## 二、部署

```bash
tar xzf /tmp/bi-qa-unified-<日期>.tar.gz -C /tmp/
cd /tmp/bi-qa
sudo bash deploy/install.sh
# npm 慢：NPM_REGISTRY=https://registry.npmmirror.com sudo -E bash deploy/install.sh
```

install.sh 会：检查环境 → 建用户 biqa → 代码到 /opt/bi-qa → venv 装依赖 →
npm install → 生成两份 .env（随机 secret 写两边）→ 装 8 个 systemd 服务 →
启动 Cube 并等就绪 → 启动 5 个 MCP → 打印接入地址。

## 三、目录与配置

```
/opt/bi-qa/
├── cube/          统一 Cube（model/cubes/ 下五套 yml）
├── sales/  inventory/  finance/  ar/  fund/     各项目 Python 侧
├── venv/          共用虚拟环境
├── .env           ★ 共享配置（LLM / CUBE_API_URL / secret）
└── deploy/
```

- `/opt/bi-qa/.env`：LLM 地址、CUBE_API_URL、secret（四个 MCP 共用）
- `/opt/bi-qa/cube/.env`：Doris 连接、`PORT=4000`（★ 必须是 PORT，CUBEJS_PORT 不生效）
- 两边 secret 必须一致（install.sh 自动保证）

## 四、验证

```bash
# Cube 就绪（16 个 cube）
curl -s -H "Authorization: <secret>" http://127.0.0.1:4000/cubejs-api/v1/meta | head -c 200

# 四套对账（财务跑 run_eval.py，需要 LLM）
cd /opt/bi-qa/sales     && ../venv/bin/python verify_metrics.py    # 9/9
cd /opt/bi-qa/inventory && ../venv/bin/python verify_metrics.py    # 10/10
cd /opt/bi-qa/ar        && ../venv/bin/python verify_metrics.py    # 18/18
cd /opt/bi-qa/fund      && ../venv/bin/python verify_metrics.py    # 19/19
cd /opt/bi-qa/finance   && ../venv/bin/python run_eval.py          # 7/7

# Dify 接入（传输: Streamable HTTP）
#   销售 http://<IP>:8504/mcp   库存 http://<IP>:8506/mcp
#   财务 http://<IP>:8502/mcp   应收 http://<IP>:8508/mcp
#   资金 http://<IP>:8510/mcp
```

## 五、改口径 / 更新模型

改口径永远在各项目的语义 YAML（开发机）→ `build_cube_model.py` → 同步到
`/opt/bi-qa/cube/model/cubes/<x>.yml`（scp 覆盖）→ `systemctl restart bi-qa-cube`。
**五套共用实例，重启一次全部生效，改 yml 前先确认语法**（一份坏文件五套一起挂）。

## 六、安全

- Cube dev 模式无鉴权：**4000 绝不对外放行**
- 防火墙只开：8502 / 8504 / 8506 / 8508 / 8510（Dify 调用）
- Doris 账号只读；LLM 不写 SQL（各 MCP 内部护栏：预检/白名单/校验）
