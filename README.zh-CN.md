[English](README.md) · **简体中文**

# FirstTape

[![CI](https://img.shields.io/github/actions/workflow/status/NaiL00ng/FirstTape/ci.yml?branch=main&label=CI)](https://github.com/NaiL00ng/FirstTape/actions/workflows/ci.yml)
[![License · MIT](https://img.shields.io/badge/License-MIT-236454)](LICENSE)
[![Python · 3.11](https://img.shields.io/badge/Python-3.11-346998?logo=python&logoColor=white)](requirements-weekly.txt)
[![Typst](https://img.shields.io/badge/Typst-0.15-247785?logo=typst&logoColor=white)](templates/weekly_common.typ)
[![Cloudflare Workers](https://img.shields.io/badge/Cloudflare-Workers-a84e13?logo=cloudflare&logoColor=white)](watchdog/worker.mjs)
[![Bilingual · EN/ZH](https://img.shields.io/badge/Bilingual-EN%20%2F%20ZH-1B365D)](src/language.py)

*FirstTape 是一套优先使用一手信源的无服务器双语金融研究与出版引擎。*

工作日，它从公司披露、官方公告和市场数据中整理美股与 A 股／港股两份日报。周日，它将跨资产表现、美元流动性、新闻和研究摘记编入一份 PDF。表格里的数字由 Python 计算，正式稿中的标题可直达原始证据。

<table>
  <tr>
    <td align="center" valign="top" width="50%">
      <a href="examples/weekly-digest-en-demo.pdf"><img src="docs/assets/weekly-en-p1.png" width="100%" alt="合成周报首页，含 13 条六点迷你面积图及 6 个资金面指标"></a><br>
      <sub><strong>图 1 · 周报首页</strong> — 13 项跨资产指标与美元流动性</sub>
    </td>
    <td align="center" valign="top" width="50%">
      <a href="examples/weekly-digest-en-demo.pdf"><img src="docs/assets/weekly-en-p2.png" width="100%" alt="合成周报第二页，含 26 周流动性、跨资产回报与三条美债曲线"></a><br>
      <sub><strong>图 2 · 周报图表</strong> — 资金面压力与美债收益率曲线</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/daily-en-demo.png" width="800" alt="英文合成美股日报，含七项宏观流动性指标表、SOFR − IORB 利差警戒，以及 L1 系统冲击、L2 基本面与产业修正、L3 前瞻观察各一条新闻"><br>
  <sub><strong>图 3 · 美股日报</strong> — 流动性警戒与 L1–L3 分级新闻</sub>
</p>

**打开合成样刊** · [中文周报 PDF](examples/weekly-digest-zh-demo.pdf) · [英文周报 PDF](examples/weekly-digest-en-demo.pdf) · [中文日报 HTML](examples/daily-brief-zh-demo.html) · [英文日报 HTML](examples/daily-brief-en-demo.html)

样刊中，两年期收益率下行 9 个基点，十年期上行 2 个基点。读者可以在首页表格、第二页曲线和末页摘记中核对同一笔 11 个基点的利差变化。全刊数据与事件均为虚构，每页都有 **SYNTHETIC DEMO** 标识。示例标题跳转到刊内情景说明。打开 HTML 日报样刊，能看到资金面表中的 SOFR − IORB 利差从 +4 bp 升至 +6 bp，越过 +5 bp 警戒线。每条新闻都标明来源和类型，L1、L2 卡片分列「事实与数据」和「潜在传导」，L3 用两句话转述果园实验室的试验进展。

[生成样刊](#生成样刊) · [配置](#配置) · [运行与恢复](#运行与恢复) · [安全政策](SECURITY.md) · [参与贡献](CONTRIBUTING.md)

## 生成样刊

在仓库根目录操作。需要 CPython 3.11 和 [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC) 字体，Ubuntu 可安装 `fonts-noto-cjk`。首次安装需下载依赖。生成样刊可断网运行，无需密钥、模型、投递账户或另装 Typst 命令行工具。

**第一步，建立独立环境。** Windows PowerShell 用户请将第二行替换为 `.\.venv\Scripts\Activate.ps1`。

```sh
python -m venv .venv
source .venv/bin/activate
```

**第二步，按哈希安装依赖。** 周报清单已包含日报依赖和 Typst Python 绑定。

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-weekly.txt
```

**第三步，生成并校验全部六个文件。**

```sh
python scripts/generate_demo.py
```

[生成器](scripts/generate_demo.py) 先在临时目录编译，检查双语周报各为四页，并核对矢量路径、可点击链接、页面边界和语言。成功后将四份样刊写到 `examples/`，两张 216 dpi 预览图写到 `docs/assets/`。行情随机种子和稿件固定，跨平台字体差异可能影响最终渲染。

## 三条产线

| 版本 | GitHub Actions 主任务（UTC） | 可选巡检（UTC） | 内容 |
| --- | --- | --- | --- |
| [美股日报](.github/workflows/daily_brief.yml) | 周一至周五 12:17 | 12:47 | 美元资金面、公司申报、市场事件 |
| [A 股／港股日报](.github/workflows/daily_brief_cn.yml) | 周一至周五 01:23 | 01:53 | 货币市场、部委公告、上市公司披露 |
| [Weekly Digest](.github/workflows/weekly_digest.yml) | 周日 21:17 | 21:47 | PDF 邮件附件与导读 |

三个排期均固定为 UTC。纽约夏令时对应的本地时刻比冬令时晚一小时。工作日排期包含交易所休市日。各产线独立计算期次并分别管理并发组和去重状态。

**日报。** 两份日报都以 Python 计算的资金面表开篇。美股版跟踪 7 项指标，包括 SOFR、IORB、两者利差、美国财政部一般账户（TGA）、隔夜逆回购（ON RRP）、银行准备金和国债隔夜回购量。最后一项用于观察常备回购便利（SRF）的使用情况。A 股／港股版跟踪 6 项境内指标，包括 FDR007、美元兑人民币中间价、10 年期国债收益率、央行隔夜逆回购操作利率、FDR007 与该利率之差，以及隔夜逆回购净投放。净投放在中文版以 `亿元` 列示，英文版自动除以 10，换算为 `CNY bn`。L1、L2 分开呈现已披露的事实和可能的市场影响，点击标题可核对原文。

第一轮审阅最多 40 条核心候选，包括来自 SEC EDGAR、巨潮资讯和港交所披露易的公司公告，以及央行和监管机构发布的消息。第二轮对照已选事件，从广域信源补充遗漏，引用媒体报道时必须注明出处。广域编辑失败时保留核心稿。全刊最多 15 条，按市场影响分为 L1 系统冲击、L2 基本面与产业修正、L3 前瞻观察。平时回看 26 小时，周一核心池扩至 74 小时，广域池扩至 72 小时。链接去重记录保留 14 天。

**周报。** 七天资讯窗口于周日 21:00 UTC 截止。自动化大版面 PDF 排版把 13 项跨资产指标、6 项流动性指标集中在首页。第二页并列展示 26 周资金面、跨资产收益和三期美债曲线，随后是分类新闻与深度摘记。中英文样刊各四页，真实稿件可按内容自然分页。周报链接历史独立保存，最长 365 天，实际时长受缓存淘汰影响。

## 工程设计

| 机制 | 实现与用途 |
| --- | --- |
| **确定性计算与生成式编辑分离** | [Python](src/weekly/metrics.py) 负责观测日对齐、单位换算、利差、收益率和[信号评级](src/weekly/rules.py)。模型只能编辑文字，无权修改表值和图形。 |
| **证据约束与定向修复** | [日报校验器](src/summarizer.py) 逐条绑定原文、核对数字、补齐广域媒体归因，并[定向修复未通过校验的核心稿](#日报缺少新闻时怎么查)。[周报编辑器](src/weekly/editorial.py) 检查摘引、单位和行情方向，局部错误可单独修复。 |
| **出版级 Typst 排版** | [模板](templates/weekly_common.typ) 直接读取 JSON，绘制六点矢量面积图。休市日沿用前一收盘价。[Matplotlib](src/weekly/charts.py) 输出两幅 SVG 分析图。 |
| **独立巡检与漏跑恢复** | [Cloudflare Worker](watchdog/worker.mjs) 核对运行状态和投递回执。明确漏跑才提交一次补发请求。Resend 告警按仓库、市场和期次使用 [24 小时幂等键](https://resend.com/docs/dashboard/emails/idempotency-keys)。 |

```mermaid
flowchart LR
  A[GitHub Actions] --> B[抓取与去重]
  B --> C[Python 指标计算与评价]
  B --> D[原文与证据]
  D --> E[模型编辑与校验]
  C -->|周报事实与信号| E
  C --> F[日报 HTML 或周报 Typst PDF]
  E --> F
  F --> G{允许正式投递吗}
  G -->|否| P[仅预览]
  G -->|是| H[凭期次预留投递]
  H -->|全部成功| J[成功回执与链接缓存]
  W[可选 Worker] -. 核对运行与回执 .-> J
  W -. 确认漏跑才补发 .-> A
  S[离线演示] -->|合成行情与虚构稿| T[仅生成本地样刊]
```

## 配置

离线样刊不需要下列配置。接入真实数据时可使用进程环境变量，或将[空白模板](.env.example)复制为本地 `.env`。进程变量优先。请把密钥留在本机或[GitHub Actions Secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) 中。本地设置不会自动同步到云端。

### 语言和页眉

| 变量 | 默认值 | 配置位置 |
| --- | --- | --- |
| `US_BRIEF_LANGUAGE` | `Mandarin` | [config.yaml](config.yaml) |
| `CN_BRIEF_LANGUAGE` | `Mandarin` | [config.cn.yaml](config.cn.yaml) |
| `WEEKLY_DIGEST_LANGUAGE` | `Mandarin` | [src/weekly/config.py](src/weekly/config.py) |
| `REPORT_LOCATION` | `Global` | [src/weekly/config.py](src/weekly/config.py)，仅影响页眉 |

仅接受 `English` 与 `Mandarin`，会忽略大小写和首尾空格，拒绝 `en`、`zh` 等别名。手动运行的 `language` 选项优先级最高，留空时先看对应仓库变量，再读文件默认值。三条产线可独立设置。更改页眉地点不会改变排期和时区。

```powershell
$env:US_BRIEF_LANGUAGE = 'English'
$env:CN_BRIEF_LANGUAGE = 'Mandarin'
$env:WEEKLY_DIGEST_LANGUAGE = 'English'
$env:REPORT_LOCATION = 'Global'
```

### 密钥与投递

| 用途 | 配置名 | 说明 |
| --- | --- | --- |
| 美国数据 · Secrets | `FRED_API_KEY`、`SEC_USER_AGENT` | [FRED 密钥](https://fred.stlouisfed.org/docs/api/api_key.html) 用于美股日报表格。[EDGAR](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) 请求头应包含应用名称和可联系的邮箱。周报使用公开序列，可复用 SEC 请求头。 |
| 模型 · Secret | `LLM_API_KEY` | 正式编辑需要。建议使用有到期日和预算上限的独立密钥。 |
| 模型 · Variables 或 Secrets | `LLM_PROVIDER`、`LLM_MODEL`、`LLM_BASE_URL` | 日报支持 `openai`、`gemini`、`anthropic`。周报需要支持严格 JSON Schema 的 OpenAI 兼容 Chat Completions 接口。默认 OpenAI 模型为 `gpt-6.2-sol`，请选用账户实际可访问的模型。以上同名项优先读取 Secrets。 |
| 推理强度 · Variables | `DAILY_REASONING_EFFORT`、`WEEKLY_REASONING_EFFORT` | 兼容模型可选 `low`、`medium`、`high`，默认 `medium`。 |
| 邮件 · Secrets | `SMTP_USER`、`SMTP_PASSWORD`、`EMAIL_TO`，可选 `EMAIL_FROM` | SMTP 支持两份日报和周报 PDF。建议使用应用专用密码。多收件人以英文逗号分隔。 |
| SMTP · Variables 或 Secrets | `SMTP_HOST`、`SMTP_PORT` | 默认 `smtp.gmail.com` 和 `465` 隐式 TLS。`587` 使用 STARTTLS。 |
| 日报备用邮件 · Secrets | `RESEND_API_KEY`、`EMAIL_TO`、`EMAIL_FROM` | 使用已验证发件人。SMTP 配置完整时优先使用 SMTP。兼容旧版 `RESEND_TO` 和 `RESEND_FROM`。 |
| 日报附加通道 · Secrets | `TELEGRAM_BOT_TOKEN` 与 `TELEGRAM_CHAT_ID`，或 `DISCORD_WEBHOOK_URL` | 配置完整即启用。所有启用通道均成功后才更新链接历史。超时简讯需要邮件通道。 |
| 运维开关 · Variables | `ENABLE_SCHEDULED_DELIVERY`、`PUBLISH_REPORTS` | 两项均默认关闭。前者设为 `true` 后允许定时及指定日期的自动补发，后者设为 `true` 后才上传含真实资料的报告归档。 |

建议用独立私有部署仓运行正式任务。三条产线共用模型密钥。切换日报供应商时，请先确认周报仍使用兼容的模型、密钥和接口。两份 YAML 中标有 **Example watchlist** 的公司均为示例。替换时保留 CIK 的引号，并核实各交易所发行人标识。

### 真实信源预览

以下命令**会联网**。前两条跳过模型，周报有密钥时会调用模型，无密钥时使用原文摘录。

```sh
python -m src.main --dry-run --no-llm
python -m src.main --config config.cn.yaml --dry-run --no-llm
python -m src.weekly --dry-run
```

本地产物写入 `output/`。在 **Actions → Run workflow** 保持 `dry_run=true` 即可预览，预览步骤不注入投递凭据、不写期次回执和去重缓存。未配置模型密钥的日报预览只显示候选统计。只有合成 Demo 完全离线。开启 `PUBLISH_REPORTS=true` 后，日报预览 Markdown 和周报 PDF／JSON 的云端归档保留 14 天。请先确认数据授权和仓库可见性。

## 运行与恢复

1. 在 `main` 上先预览并检查凭据。手动正式运行有独立入口。日报 `test_delivery=true` 需要同时关闭 `dry_run` 并留空日期，**会发送真实测试邮件**。
2. 在 GitHub 仓库 Variables 中将 `ENABLE_SCHEDULED_DELIVERY` 设为 `true` 才会启用定时投递。工作流根据 `github.repository` 识别当前仓库。新 Fork 默认跳过定时任务。自动投递窗口持续两小时，超时任务可改发一次迟到简讯。
3. 如需补发巡检，在自己的 Cloudflare 账户中部署[可选 Worker](watchdog/wrangler.toml.example)。使用独立 Worker 名称，将 `OWNER/REPO` 换成实际部署仓。`GH_TOKEN` 仅授予该仓库 Actions 读写权限，Worker 密钥单独保存。下列 PowerShell 示例先以关闭巡检的状态部署，确认双方配置齐备后再执行最后一行。

```powershell
if (!(Test-Path watchdog/wrangler.toml)) { Copy-Item watchdog/wrangler.toml.example watchdog/wrangler.toml }
npm ci --prefix watchdog --ignore-scripts
Set-Location watchdog
$env:GITHUB_REPOSITORY = 'OWNER/REPO'
npx --no-install wrangler login
npx --no-install wrangler deploy --var "GITHUB_REPOSITORY:$env:GITHUB_REPOSITORY" --var "ENABLE_SCHEDULED_DELIVERY:false"
npx --no-install wrangler secret put GH_TOKEN
npx --no-install wrangler secret put RESEND_API_KEY
npx --no-install wrangler secret put EMAIL_TO
npx --no-install wrangler secret put EMAIL_FROM
npx --no-install wrangler deploy --var "GITHUB_REPOSITORY:$env:GITHUB_REPOSITORY" --var "ENABLE_SCHEDULED_DELIVERY:true"
```

告警只填一个收件地址。仅使用 Discord 告警时，配置 `ALERT_WEBHOOK_URL` 并省略 Resend 凭据。两者齐备时 Resend 优先。未配置告警时只能查 Worker 日志。将部署变量保存在被忽略的本地配置文件中，或在**每次**部署时传入。最后核对三条触发时间。

### 日报缺少新闻时怎么查

美股和 A 股／港股日报的中英文版本都逐条校验。编辑器会清理正文中的特殊空格和成对加粗标记，保留 `增长率>1%` 这样的金融比较式。原文链接仍须逐字符匹配。

| 遇到的情况 | 处理方式 |
| --- | --- |
| 个别核心条目校验失败 | 保留已通过的条目。对能匹配原文链接的失败条目，Call 1 最多追加一次请求，合并发送这些条目的原始素材与错误信息。修复稿逐条复验。 |
| Call 1 返回了 `items` 数组，但最终没有合格条目 | 时间和信源允许时，Call 2 仍会补充广域新闻。即使修复请求失败，已通过的条目也会保留。 |
| 首次请求失败、超时、输出截断或无法解析出 `items` 数组 | 跳过广域编辑，日志中可查 `reason=core_failure`。 |

在 **Actions** 打开对应日报的运行日志，搜索 `call=Call1` 或 `call=Call2`。校验告警只记录条目位置、字段和违规原因等信息，不打印草稿正文。Call 1 汇总中的 `repair_requested`、`repaired`、`dropped` 分别表示送修、修复成功和丢弃的条数。即使部分新闻缺失，投递成功仍会生成 `-sent` 回执。

### 如果没收到报告

先查 `delivery-<market>-<YYYY-MM-DD>-sent`，再查同一期的 `-attempt` 与 `-late-*`。已有成功回执就结束巡检，任务仍在运行则等待。明确漏跑或有证据证明在预留之前失败时，才可能自动补发。结果不明、步骤信息缺失或匹配的标记已过期时，系统会阻止自动重发。

人工干预前请先核对服务商投递记录。周报的 `recover_run_id` 仅适用于已核对的预留上传失败且 SMTP 步骤明确跳过的情况，须新建不带日期的手动正式运行。切勿删除回执来强行解锁。

## 致谢

FirstTape 的开发离不开 **OpenAI ChatGPT** 和 **Google Gemini**，衷心感谢它们为本项目作出的卓越贡献。

## 数据授权与投资免责声明

离线生成器使用 [PyMuPDF](https://github.com/pymupdf/PyMuPDF#license-and-copyright) 核验 PDF 并生成预览图，该工具另有许可条款。样刊内嵌了 [DejaVu Sans](https://dejavu-fonts.github.io/License.html) 与 [Noto Sans](https://github.com/notofonts/noto-cjk/blob/main/Sans/LICENSE) 字体子集。打包分发工具或字体前，请单独核对相应许可。

> **[MIT 协议](LICENSE)适用于本项目代码和原创材料。** 行情、报道、公告、标识、第三方软件和字体各受其相应条款约束。公开可访问不代表已获再分发授权。请自行核实自动访问、模型处理、存储、公开发表和商业使用的许可范围。未经许可请勿公开真实报告。
>
> 合成样刊全部为虚构。真实报告可能有延迟、遗漏和模型错误，请核对原始资料。本项目仅供研究，不构成投资建议、要约或任何买卖依据。

[安全政策与已知依赖风险](SECURITY.md) · [贡献指南](CONTRIBUTING.md) · [更新记录](CHANGELOG.md)
