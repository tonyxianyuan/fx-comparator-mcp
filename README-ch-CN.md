# fx-comparator-mcp

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#快速开始与-mcp-客户端集成)
[![uv](https://img.shields.io/badge/managed%20with-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![MCP](https://img.shields.io/badge/MCP-mcp%20%3E%3D%202.4.1-6E56CF)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Tests: offline deterministic](https://img.shields.io/badge/tests-offline%20deterministic-brightgreen)](docs/benchmark.md)

一个只读、无状态的 **Model Context Protocol (MCP)** 服务端，用于对比跨境汇款的真实成本。它在 **LLM 语义解析**与**确定性 `decimal.Decimal` 金融算术**之间划出了清晰边界：模型仅负责提取用户意图（金额、币种、时效要求、计算模式），而所有汇率、手续费、点差与实际到手金额均由纯 Python 精确计算。

> [!NOTE]
> **教育学习项目，非实时报价。** 本项目为本科金融科技课程作业，采用带日期的公开参考汇率与**模拟**渠道费率。它不提供任何金融、外汇、税务或法律建议，也不生成实时可执行报价。在依赖任何数值前，请先阅读[完整免责声明](#免责声明)。

## 为什么做这个项目

**LLM 擅长理解意图，不擅长做外汇算术。** 让模型心算汇率、阶梯手续费和点差会导致结果不可审计、前后不一致且无法复现。在本架构中，LLM 只负责理解自然语言并调用工具；所有金额运算均由纯 Python 使用 `Decimal` 与 `ROUND_HALF_UP` 确定性执行。

**原始异常会破坏 Agent 的自愈能力。** 当遇到小写货币代码或存在歧义的 `¥` 符号时，直接抛出未处理异常会让调用方 Agent 只能盲猜。因此，本项目将每一项业务校验失败都返回为结构化、无状态的 `validation_error` 信封：要么给出一条可直接执行的确定性修正调用，要么明确指引 Agent 向用户反问确认。

```mermaid
flowchart LR
    U["用户自然语言输入"] --> A["LLM Agent：仅提取意图"]
    A --> T["MCP 工具调用<br/>宽松字符串参数，amount: Any"]
    T --> V{"无状态校验器"}
    V -- "非法" --> E["validation_error 信封<br/>error_code, field, received,<br/>valid_options, retry_instruction"]
    E -- "action: retry（仅限一次）" --> T
    E -- "action: ask_user" --> A
    V -- "合法" --> C["纯 Decimal 计算引擎<br/>正向汇出报价 / 反向到账反推"]
    C --> D["确定性成本拆解<br/>+ 渠道对比 + 数据溯源 + 免责声明"]
    D --> A
```

### 核心工程保障

- **计算引擎零二进制浮点数。** `calculator.py` 全程使用 `Decimal` 与 `ROUND_HALF_UP`；AST 静态检查测试（`tests/test_no_float_calculator.py`）会禁止浮点字面量、`float()` 调用、浮点除法以及非纯计算导入。
- **无状态且只读。** 无网络请求、无文件写入、无真实支付行为。所有工具均标注 `read_only_hint=True`、`destructive_hint=False`、`idempotent_hint=True`、`open_world_hint=False`。
- **确定性离线 CI。** 默认测试套件完全离线运行；线上漂移检查为显式可选（opt-in），在 CI 中默认跳过。
- **数值完全可复现。** 所有金额字段均以纯十进制字符串输出（绝不使用 JSON 浮点数），返回结果中的 10 位小数中间价即该次报价运算实际采用的唯一汇率。

## 核心功能与明确边界

- **支持 6 种货币**：`USD`、`JPY`、`CNY`、`EUR`、`GBP`、`HKD`。
- **建模 4 个渠道**：`bank_wire`、`wise`、`credit_card`、`paypal_xoom`。
- **正反双计算模式**：`calc_mode="send"`（默认）按给定汇出金额计算实际到手金额；`calc_mode="receive"` 按目标到手金额反推所需汇出的最小源币种金额。
- **时效感知对比**：支持可选参数 `max_delivery_days`（`[0, 365]` 区间整数），过滤符合时效的渠道并给出明确的排除原因。
- **零天渠道排除规则**：`credit_card`（`card_non_delivery`，0 天）在到账时效对比中永远不具备入选资格——即使未设截止时间或传入 `max_delivery_days: 0`——并始终以 `DELIVERY_NOT_APPLICABLE` 出现在 `excluded` 列表中；但它在 `list_supported_options` 中仍可见，且可在 `calculate_channel_detail` 中单独查询。
- **显性与隐性成本拆解**：将汇率点差造成的隐性汇损与固定费、中转费、比例费分开列示。

### 支持的货币

| 代码 | 中文名 | 无歧义符号 | 最小货币单位 | 别名 |
| --- | --- | --- | --- | --- |
| `USD` | 美元 | `US$` | 2 | `美金`, `US dollar`, `US-dollar` |
| `JPY` | 日元 | `JP¥`, `円` | 0 | `日圆`, `Japanese yen`, `yen` |
| `CNY` | 人民币 | `CN¥`, `元` | 2 | `RMB`, `CN-yen`, `Chinese yuan`, `yuan` |
| `EUR` | 欧元 | `€` | 2 | `euro` |
| `GBP` | 英镑 | `£` | 2 | `British pound`, `pound sterling` |
| `HKD` | 港币 | `HK$` | 2 | `港元`, `Hong Kong dollar`, `HK dollar` |

有歧义的符号被有意**禁止**自动映射：`¥` / `￥` 可能指代 `JPY` 或 `CNY`，`$` 可能指代 `USD` 或 `HKD`。遇到此类符号时会返回 `AMBIGUOUS_CURRENCY`，由 Agent 向用户确认。

### 建模渠道（模拟费率）

| 渠道 ID | 显示名称 | 类别 | 固定费 (USD) | 中转费 (USD) | 阶梯比例费（基于扣固定费后的美元等值金额） | 汇率点差 | 到账天数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bank_wire` | Bank wire (SWIFT) | `delivery` | 25.00 | 15.00 | 0.00% | 0.80% | 2–5 |
| `wise` | Wise | `delivery` | 1.50 | 0.00 | ≤1,000 收 0.65%；≤10,000 收 0.45%；超过部分档位 0.32% | 0.00% | 1–2 |
| `credit_card` | Credit card | `card_non_delivery` | 0.00 | 0.00 | 1.50% | 0.50% | 0 |
| `paypal_xoom` | PayPal/Xoom | `delivery` | 4.99 | 0.00 | 0.00% | 3.00% | 0–1 |

### 不在范围内（Out of Scope）

- 实时汇率抓取、第三方报价 API 或 API Key 配置。
- 真实支付执行、账户接入或发起汇款。
- 在到账时效对比中将 0 天 `credit_card` 扣款视为到账汇款渠道。
- 列表之外的货币、加密货币或贵金属。
- Web 前端界面、持久化存储或用户账户体系。
- 税务、监管、信用卡返现或合规规则。
- 声称与任何服务商的实时报价完全一致。

## 金融计算规范（摘要）

所有公式与边界条件的唯一权威来源为 [`docs/spec.md`](docs/spec.md)。若代码与规范存在分歧，则必有一方存在缺陷。

- **汇率表**：`rates[code]` 表示每 1 美元对应的 `code` 单位数，且 `rates["USD"] = 1`。货币对中间价为 `mid_rate = quantize_10dp(rates[target] / rates[source])`（`ROUND_HALF_UP`），该量化后的 10 位小数值既是输出值也是计算唯一使用的汇率。
- **扣费顺序（`send` 正算模式）**：
  1. **固定费**：按中间价将 `fixed_fee_usd` 折算为源币种，量化至源币种最小单位，并以剩余余额为上限。
  2. **中转费**：执行相同的折算、量化与余额封顶。
  3. **阶梯比例费**：选取首个满足 `up_to_usd` 为 `null` 或 `basis_usd <= up_to_usd` 的档位，其中 `basis_usd = post_fixed_balance / rates[source]`（上界含等号）。收取 `quantize_source(balance * rate_percent / 100)`，并以剩余余额为上限。
  4. **外汇换算**：`hidden_fx_loss = quantize_source(residual * spread_percent / 100)`，`net_target = quantize_target(residual * mid_rate * (1 - spread_percent / 100))`。
- **衍生指标**：
  - `explicit_fees_total = fixed_fee + intermediary_fee + percentage_fee`
  - `total_cost = explicit_fees_total + hidden_fx_loss`（源币种计价）
  - `all_in_percentage = quantize_6dp(total_cost / amount_source * 100)`
  - `effective_rate = quantize_8dp(net_target / amount_source)`
- **舍入与精度**：全程使用 `ROUND_HALF_UP`。中间价 10 位小数；金额取各自货币最小单位（`JPY` 0 位，其余 2 位）；有效汇率 8 位小数；综合费率 6 位小数。
- **`receive` 反算模式**：求解满足正向 `send` 报价输出 `net_target >= requested_target` 的**最小正源币种最小单位金额 `S`**。按费率阶梯分段求逆，向源币种最小单位**向上取整**，并以正向公式回代验证；返回值中会同时包含 `requested_target` 与实际 `net_target`。同一档位内的超额受舍入约束；若目标金额落在阶梯边界空隙内，结果可能会跳至更高档位的第一个刻度（详见 [`docs/decisions/spike-receive-inversion.md`](docs/decisions/spike-receive-inversion.md)）。
- **对比规则**：`eligible` 仅包含 `delivery_days_max <= max_delivery_days` 的 `delivery` 渠道（未指定期限时包含全部 `delivery` 渠道），按 `net_target` 降序排列，相同时按渠道 ID 升序排列。`savings` 为最佳入选渠道与最差入选渠道的 `net_target` 差额（仅 1 个入选时为 `"0"`，无入选时为 `null`），并附带 `savings_note`。

## MCP 接口（Resources 与 Tools）

### Resources（均为 `application/json`，只读）

| URI | 内容 |
| --- | --- |
| `fx://currencies` | 6 种货币（代码、中文名、符号、最小单位、别名）、歧义符号表、`as_of`、`verification_date`、`source`、`demo_data`、`disclaimer`。 |
| `fx://rates/mid-market` | 以 USD 为锚的十进制字符串中间价、`base_currency`、`as_of`、`verification_date`、`source`、`source_url`、`derivation`、`demo_data`、`disclaimer`。 |
| `fx://channels` | 4 个渠道的费率结构（`fee_order`、`rounding_rule`、`tier_basis`、固定费/中转费、阶梯、点差、到账天数、类别、各渠道 `source_url`、`verified_at`、`fees_simulated`、`fees_note`）、日期/溯源信息与 `disclaimer`。 |

### Tools（只读、非破坏性、幂等、封闭世界）

| Tool 名称 | 关键参数 | 行为说明 |
| --- | --- | --- |
| `compare_transfer_channels` | `amount: Any`（JSON 数字或十进制字符串）；`source_currency: str`；`target_currency: str`；`max_delivery_days: Any = None`（0–365 整数或 null）；`calc_mode: str = "send"`（`send` / `receive`） | 计算全部 4 个渠道。返回排序后的 `eligible`、`excluded`（含 `reason_code`：`DELIVERY_NOT_APPLICABLE` 或 `TOO_SLOW` 与说明文本）、`savings`、`savings_currency`、`savings_note`、`mid_rate`、溯源信息、`fees_simulated`、`fees_note` 与 `disclaimer`。`receive` 模式下每个条目还包含 `requested_target`。 |
| `calculate_channel_detail` | `amount: Any`；`source_currency: str`；`target_currency: str`；`channel_id: str`（`bank_wire`、`wise`、`credit_card`、`paypal_xoom`）；`calc_mode: str = "send"` | 返回单一渠道的完整拆解：`channel`、`amount_source`、`net_target`、`requested_target`（仅 receive 模式）、`mid_rate`、`breakdown`（`fixed_fee`、`intermediary_fee`、`percentage_fee`、`tier_rate_percent`、`explicit_fees_total`、`residual_principal`、`fx_spread_percent`、`hidden_fx_loss`、`total_cost`、`all_in_percentage`、`effective_rate`）、溯源信息、`fees_simulated`、`fees_note` 与 `disclaimer`。 |
| `list_supported_options` | 无参数 | 返回 6 种货币、歧义符号表、可用渠道、`as_of`、`source`、`source_url`、`demo_data` 与 `disclaimer`。用于需要用户做选择时展示合法选项。 |

所有金额字段以及 `mid_rate`、`all_in_percentage`、`effective_rate` 均为十进制字符串；所有成功响应均包含 `status: "ok"`。

## 自愈式校验契约（Self-Healing Validation Contract）

MCP 边界的工具参数有意保持宽松：`source_currency`、`target_currency`、`channel_id` 与 `calc_mode` 均为普通 `str`（不使用 Enum 或 Literal）；`amount` 与 `max_delivery_days` 类型为 `Any`，以确保布尔值、null 与集合等非法输入能够进入校验器，而不是被框架静默转换。（缺失必填参数或向字符串参数传入非字符串等结构性 Schema 错误仍会在工具执行前被框架拒绝，详见 [`docs/decisions/probe-mcp-argument-validation.md`](docs/decisions/probe-mcp-argument-validation.md)。）

业务校验失败一律**返回**而非抛出异常：`status: "validation_error"`，包含 `error_code`、`field`、`received`、`message`、`valid_options` 与 `retry_instruction`：

- `retry_instruction.action == "retry"`：存在确定性修复方案，`corrected_call` 可直接执行，仅重试**一次**。
- `retry_instruction.action == "ask_user"`：需要用户决策，`corrected_call` 为 `null`，`alternative_calls` 为每个候选项提供一条就绪调用，`clarification_question` 可直接向用户提问。
- 若单次重试后仍返回 `validation_error`，停止循环并携带 `valid_options` 向用户确认。

### 封闭错误码枚举

| `error_code` | 触发场景 | 恢复方式 |
| --- | --- | --- |
| `INVALID_CURRENCY` | 未知货币文本。小写/混合大小写的 3 位代码（如 `usd`）返回确定性 `retry` 至 `USD`；其他未知值返回包含 6 种货币的 `ask_user`。 | `retry` 或 `ask_user` |
| `AMBIGUOUS_CURRENCY` | 共享符号（`¥`、`￥` -> `JPY`/`CNY`；`$` -> `USD`/`HKD`）。永不猜测。 | 附带候选项的 `ask_user` |
| `INVALID_CHANNEL` | 未知渠道 ID（如 `alipay`）-> 包含 4 个渠道的 `ask_user`；大小写不规范的有效 ID（如 `WISE`）-> `retry` 至 `wise`。 | `retry` 或 `ask_user` |
| `INVALID_AMOUNT` | 布尔值、`null`、列表/对象、NaN/Infinity、零、负数、格式错误字符串（含符号、逗号、指数）、超过 `1000000000`，或小数位数超过对应货币最小单位（send 模式看源币种，receive 模式看目标币种）。 | `ask_user` |
| `SAME_CURRENCY` | 源币种与目标币种解析为同一货币。 | 附带其余 5 种货币的 `ask_user` |
| `INVALID_CALC_MODE` | 非 `send` 或 `receive`；混合大小写（如 `SEND`）返回确定性 `retry`，否则 `ask_user`。 | `retry` 或 `ask_user` |
| `INVALID_DELIVERY_DAYS` | 非 `[0, 365]` 区间整数（不含 `null`/省略）。数字字符串（如 `"3"`）返回确定性 `retry` 至 `3`；布尔值、小数和越界值返回 `ask_user`。 | `retry` 或 `ask_user` |

注意，`美金` 是 **`USD` 的合法别名**，因此作为 `source_currency` 传入会成功解析。下面的真实校验信封展示的是将 `美金` 作为 `source_currency`、将歧义符号 `¥` 作为 `target_currency` 时的返回结果：

```json
{
  "status": "validation_error",
  "error_code": "AMBIGUOUS_CURRENCY",
  "field": "target_currency",
  "received": "¥",
  "message": "Ambiguous currency symbol '¥' for target_currency: it could mean JPY (日元), CNY (人民币). The symbol is never guessed; ask the user to choose an explicit code.",
  "valid_options": [
    {
      "code": "JPY",
      "chinese_name": "日元",
      "symbols": ["JP¥", "円"],
      "minor_unit": "0",
      "aliases": ["日圆", "Japanese yen", "yen"]
    },
    {
      "code": "CNY",
      "chinese_name": "人民币",
      "symbols": ["CN¥", "元"],
      "minor_unit": "2",
      "aliases": ["RMB", "CN-yen", "Chinese yuan", "yuan"]
    }
  ],
  "retry_instruction": {
    "action": "ask_user",
    "message": "Ask the user to choose one of JPY (日元), CNY (人民币), then call the tool with that code using the matching entry in alternative_calls. If a retry also returns validation_error, stop retrying and ask the user to choose from valid_options.",
    "corrected_call": null,
    "alternative_calls": [
      {
        "tool": "compare_transfer_channels",
        "arguments": {
          "amount": 5000,
          "source_currency": "USD",
          "target_currency": "JPY",
          "max_delivery_days": 3,
          "calc_mode": "send"
        }
      },
      {
        "tool": "compare_transfer_channels",
        "arguments": {
          "amount": 5000,
          "source_currency": "USD",
          "target_currency": "CNY",
          "max_delivery_days": 3,
          "calc_mode": "send"
        }
      }
    ],
    "clarification_question": "Which currency did you mean by '¥': JPY (日元), CNY (人民币)?"
  }
}
```

## 快速开始与 MCP 客户端集成

### 环境要求

- Python **3.11 或更高版本**（CI 与 `.python-version` 固定为 3.13）。
- [`uv`](https://docs.astral.sh/uv/)。

```bash
uv sync --frozen
```

通过 stdio 启动服务端：

```bash
uv run fx-comparator-mcp
```

控制台脚本 `fx-comparator-mcp` 指向 `fx_comparator_mcp.server:main`。服务启动时一次性加载打包内的 JSON 数据集，不执行任何网络、文件写入或支付操作。

### MCP Inspector

Inspector 依赖 Node.js / `npx`。在 Windows 下：

```bash
uv sync --frozen
npx @modelcontextprotocol/inspector .venv/Scripts/fx-comparator-mcp.exe
```

在 macOS 或 Linux 下请使用 `.venv/bin/fx-comparator-mcp`。命令行无头检查：

```bash
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method tools/list
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method resources/list
```

### Claude Desktop / Cursor / 其他 `mcpServers` 宿主

请先执行一次 `uv sync --frozen`，再将 `/path/to/fx-comparator-mcp` 替换为仓库本地绝对路径：

```json
{
  "mcpServers": {
    "fx-comparator": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/fx-comparator-mcp",
        "fx-comparator-mcp"
      ]
    }
  }
}
```

也可直接将宿主指向已安装的控制台脚本（macOS/Linux 为 `.venv/bin/fx-comparator-mcp`，Windows 为 `.venv\Scripts\fx-comparator-mcp.exe`），并将 `args` 留空。

> **Agent 调用经验法则：** 只提取意图，所有数字都交由工具计算；确定性 `retry` 最多执行一次；`ask_user` 场景直接询问用户；并向用户如实转达溯源字段（`as_of`、`source`、`source_url`、`demo_data`、`fees_simulated`、`disclaimer`）。

## 可复现的端到端演示

```bash
uv run python scripts/demo.py
```

该脚本通过脚本化的桩 Agent 驱动真实的内存态 MCP 服务端，若任何固定基准值发生漂移则返回非零退出码。演示覆盖两条流程：

1. **带时效约束的学费汇款** — *“我想把 5,000 美元换成日元交学费，且必须在 3 天内到账。”* 以 `amount=5000`、`source_currency="USD"`、`target_currency="JPY"`、`max_delivery_days=3` 调用 `compare_transfer_channels`。预期结果：**Wise** 排名第 1（到手 `804932` JPY，命中 `0.45%` 档位，总成本 `23.99` USD，隐性汇损 `0.00`）；**PayPal/Xoom** 排名第 2（到手 `783765` JPY，总成本 `154.84` USD）。**Bank wire (SWIFT)** 因 `TOO_SLOW` 被排除（最长 5 天，超出 3 天期限 2 天），**Credit card** 因 `DELIVERY_NOT_APPLICABLE` 被排除，差额节省为 `21167` JPY。随后对 `wise` 调用 `calculate_channel_detail`，返回固定费 `1.50`、比例费 `22.49`、总成本 `23.99`、综合费率 `0.479800%`、有效汇率 `160.98640000` 与到手 `804932` JPY，与对比结果逐字段一致。
2. **中文别名自愈** — *“把 5,000 美金换成 ¥，告诉我哪个渠道到手最多。”* `美金` 解析为 `USD`；`¥` 在 `target_currency` 上触发 `AMBIGUOUS_CURRENCY`，返回候选 `JPY` 与 `CNY`、`action: "ask_user"` 及各自就绪的替代调用。用户选择 `JPY` 后重试即得到与上文相同的结果（Wise，`804932` JPY，节省 `21167` JPY）。另一场景传入 `usd` -> `usd`：首次失败在 `source_currency` 上返回确定性 `retry` 至 `USD`；当这一次重试在 `target_currency` 上失败时，Agent 停止循环并展示 6 种合法选项供用户选择。

**`receive` 反算模式**（未包含在 `scripts/demo.py` 中，可在 Inspector 或任意 MCP 宿主中手动测试）— *“为了让收款人通过 Wise 正好收到 800,000 日元，我需要汇出多少美元？”* 以 `amount=800000`、`source_currency="USD"`、`target_currency="JPY"`、`channel_id="wise"`、`calc_mode="receive"` 调用 `calculate_channel_detail`。预期结果：`amount_source` 为 `4969.38` USD，`requested_target` 与 `net_target` 均为 `800000` JPY，总成本 `23.86` USD，综合费率 `0.480140%`，有效汇率 `160.98587751`。

手动宿主验收清单见 [`docs/agent-host-checklist.md`](docs/agent-host-checklist.md)。

## 数据溯源、基准测试与验证

### 打包数据集（`src/fx_comparator_mcp/data/`）

- `currencies.json`：`as_of` 与 `verification_date` 为 `2026-12-23`，`source` 为 *"ISO 4217 currency metadata with curated Chinese names, aliases and unambiguous symbols"*，`demo_data: true`。
- `mid_market_rates.json`：**2026-12-23** 欧洲央行（ECB）欧元外汇参考汇率，并换算为 USD 基准。记录的 ECB 原始汇率：`EUR/USD = 1.0678`，`EUR/JPY = 172.73`；推导 `USD/JPY = 172.73 / 1.0678 = 161.7625023413`（10 位小数，`ROUND_HALF_UP`）。打包汇率：`USD 1`、`JPY 161.7625023413`、`CNY 6.7030342761`、`EUR 0.9365049635`、`GBP 0.7835737029`、`HKD 7.8371417869`。这些均为带日期的公开参考值，并非实时报价。
- `channels.json`：`as_of` 与 `verification_date` 为 `2026-12-23`，`source` 为 *"Manually maintained simulated channel fee schedule calibrated against publicly published pricing pages"*，`demo_data: true`。每个渠道均包含官方费率参考 URL、`verified_at` 日期与 `fee_note`；所有费用、点差与到账窗口均为模拟值。

### 基准快照（Snapshot-as-Oracle）

- 文件：`tests/fixtures/benchmark_usd_jpy_2026-12-23.json`（`fixture_id`：`benchmark-usd-jpy-2026-12-23`，`recorded_at`：`2026-12-24T00:25:22+08:00`，`reference_date`：`2026-12-23`［周三工作日］，`review_by`：`2027-03-23`）。
- 金额矩阵：`100 / 1000 / 5000 / 10000 / 25000` USD -> JPY，使用记录的 ECB 中间价 `161.7625023413` 与模拟 Wise 渠道（固定费 1.50 USD，阶梯 0.65% / 0.45% / 0.32%，点差 0%）。预期输出在离线测试中按**零容差**断言（`tests/test_benchmark_offline.py`）。
- 于 2026-12-23 单次抓取了一份 Wise 公开比价页样本（页面中间价 `161.92`）用于校准参考。各档位下模拟值与公开样本的到手差额分别为 `+46`、`-274`、`-456`、`-1,977` 与 `-1,292` JPY。**本项目不声称与 Wise 实时定价一致**；快照结构与更新流程详见 [`docs/benchmark.md`](docs/benchmark.md)。

### 验证命令

```bash
uv sync --frozen                                    # 从已提交的 uv.lock 安装依赖
uv run pytest                                       # 运行全部测试；opt-in 联网检查默认跳过
uv run pytest -q -m "not live"                      # 仅运行离线测试套件（与 CI 一致）
uv run ruff check .                                 # 代码风格检查
uv run mypy                                         # src/ 严格类型检查
uv run pytest -q tests/test_no_float_calculator.py  # 静态无 float AST 检查
RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q       # 可选的联网漂移检查（不进入 CI）
uv lock --check                                     # 校验已提交的 lockfile 是否最新
```

在 PowerShell 中，请先设置 `$env:RUN_LIVE_BENCHMARK = "1"` 再运行联网检查命令。若 ECB 中间价漂移超过 5%、Wise 公开报价漂移超过 10% 或已超过 `review_by` 日期，联网检查将失败。

### 测试接缝（Testing Seams）

- **纯计算接缝** — 确定性单元测试、黄金用例测试与属性测试直接调用 `calculate_send_quote`、`calculate_receive_quote` 与 `compare_channels`。
- **协议接缝** — `tests/mcp_helpers.py` 通过内存态 `mcp.Client` 驱动 `build_server()`，验证工具名、资源 URI、结构化载荷与 `validation_error` 信封。
- **静态无 float 守卫** — `tests/test_no_float_calculator.py` 使用 `ast` 解析 `calculator.py`，拒绝浮点/复数字面量、`float`/`round`/`complex` 调用、常量真除法及非纯导入。

CI（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）会依次执行 `uv lock --check`、`uv sync --frozen --python 3.13`、`ruff check .`、`mypy`、`pytest -q tests/test_no_float_calculator.py` 以及带 `--offline --no-sync` 的 `pytest -q -m "not live"`。

## 免责声明、商标声明与开源协议

### 免责声明

本项目为**本科金融科技课程作业**，开源仅供学习与交流使用。本项目**不构成**任何金融、外汇、税务或法律建议，其输出结果亦不构成报价、换汇要约或实时可执行价格。汇率数据为**带日期的静态公开参考汇率**（ECB 每日参考快照），不会自动更新，可能已经过时；渠道手续费、点差及到账周期均为学习用途的**模拟估算值**，可能与服务商实际定价存在显著差异。本服务器无法控制上游 LLM 客户端或模型如何转述、展示其输出或是否省略免责声明。本软件按**“现状（as is）”**提供，不附带任何明示或默示担保；作者不对依据本工具输出做出的任何真实汇款或交易决策所产生的损失承担责任。发起真实汇款前，请务必直接向对应服务商核实实时汇率与费用。工具返回载荷中的单行免责声明为：*"Learning-project demo: fees are simulated, rates are dated public reference values, not a quote or financial advice; channel names are used nominatively only."*

### 商标声明

本仓库提及的渠道与机构名称——包括 **Wise**、**PayPal/Xoom**、**Wells Fargo**、**SWIFT** 以及 **European Central Bank**——均为各自所有者的商标或名称。此处仅作**指示性引用（nominative use）**，用于描述教学对比场景与公开定价参考，不暗示亦不声称与上述任何机构存在隶属、赞助、合作或背书关系。基准快照中的任何公开定价样本均为一次性带日期参考值，本项目不声称与任何服务商的实时定价一致。

### 开源协议

本仓库中的原创代码、文档与脚本基于 **MIT License** 开源，版权归 2026 YUAN Xiangtong 所有，完整文本见 [`LICENSE`](LICENSE)。**MIT 协议不涵盖第三方商标、引用的参考汇率数据或一次性公开价格样本**，上述内容仍归各自权利人所有并受其原有条款约束。