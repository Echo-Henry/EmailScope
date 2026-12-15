# EmailScope · 企业邮箱智能核验与候选生成中枢

> 面向 B2B 外呼场景，通过 **SMTP 可达性探测 + 域名命名规律自学习**，把「猜对邮箱」这件事从人工试错变成可复用、可度量的工程化流程。
> 纯后端零构建前端：FastAPI + PostgreSQL + 原生 JS，Docker 一键可跑。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-14%2B-336791.svg)](https://www.postgresql.org/)

---

## 界面预览

> 以下截图使用**合成演示数据**渲染，不含任何真实客户信息。

**① 模式一 · 邮箱核验看板**（缓存分布 / 单发直测 / 批量投递 / 实时队列）

![核验看板](docs/screenshot-dashboard.png)

**② 模式二 · 候选邮箱生成工作台**（单条生成 / 批量生成 / 一键推送核验）

![候选生成](docs/screenshot-generate.png)

**③ 命名格式配置**（全局兜底 / 单域名规则 / `*` 通配分隔符实时预览）

![命名格式配置](docs/screenshot-patterns.png)

---

## 一、它解决什么问题

外呼/BD 团队拿到一份 CRM 名单时，最耗时的一步往往是「**这个人到底用哪个邮箱**」。
公司邮箱有几十种拼写规则（`first.last` / `firstlast` / `flast` / `first_last` …），
人工猜 + 逐个试，单个联系人平均要花 10 分钟以上，且大量无效地址会污染发信信誉。

EmailScope 把这件事拆成三层能力：

| 模块 | 能力 |
|---|---|
| **核验** | 对候选邮箱做 SMTP 握手探测，分档为 `safe` / `catch_all_risky` / `outlook_protected` / `invalid` |
| **生成** | 依据「人名 + 企业域名 + 该域名历史命名规律」自动生成并排序候选邮箱 |
| **自学习** | 已验证邮箱反哺为「域名 → 命名格式」规则库，置信度随样本量提升，越用越准 |

---

## 二、技术架构

```
前端 (原生 HTML/ES2015 + Tailwind CDN，无构建)
   │  fetch / FormData / JSON
   ▼
后端 (FastAPI + psycopg3 + httpx)
   ├── app.py         应用外壳：鉴权、批量队列 Worker、缓存、看板、配额
   ├── email_finder.py 核心算法：姓名解析 / 模板渲染 / 规则学习 / 域名熔断
   ├── mode1~4.py     四个业务模式的 API 路由
   └── init_db.py / init_patterns.py  建表 + 存量规则回溯
   │
   ├──► PostgreSQL：email_verification_cache / batch_tasks / domain_patterns
   └──► Reacher (127.0.0.1:8080)：MX 解析 + SMTP 握手探测
```

📖 完整的三层梳理（数据流、算法原理、库表设计、接口清单、安全设计）见 **[ARCHITECTURE.md](ARCHITECTURE.md)**。

---

## 三、核心设计（面试可讲的四个点）

### 1. 规则库 + 置信度模型，让系统越用越准

每次探测出 `safe` 邮箱，就反推其命名模板写回 `domain_patterns` 表：

```
confidence = min(0.9, 0.5 + 0.05 × 样本数)
```

样本数 ≥ 4 时置信度达到 0.7 阈值，该域名规则才开始被采纳；置信度不足则回退到冷启动的通用模板 Top6。
手动配置的单域名规则直接置 0.98，全局兜底规则置 0.95。

### 2. 域名级熔断，避免对同域反复试探

某域名一旦判定为 `catch_all_risky`（全收）或 `outlook_protected`（M365 防探测），
状态落入 `domain_patterns.domain_status`，**该域名后续所有行只保留 Top1 候选** —— 一次探测即可定论整域。

### 3. 探测顺序按域名分桶打散

批量探测按目标域名分桶 → 桶内随机打乱 → 桶间按规模降序轮询。
相邻两次 SMTP 握手必然落在不同域名，显著降低被同一邮件服务商风控封禁的概率；同时严格保持导出 CSV 的原始行顺序。

### 4. 三档鉴权 + 每日配额

团队口令（`X-Access-Token`）→ 管理员口令（强制重测 / 覆盖缓存）→ 数据库管理员口令（写规则库 / 导入样本）。
管理员口令使用 `hmac.compare_digest` 常量时间比较；未配置时敏感写接口默认返回 503 拒绝写入。
每日 2000 次实时探测上限，超限返回 429 并在看板展示剩余配额与排队 ETA。

---

## 四、快速开始

### 依赖

- Python 3.10+
- PostgreSQL 14+
- （可选）Reacher 探测引擎，默认地址 `http://127.0.0.1:8080`

### 启动

**方式一：Docker（推荐，一条命令起库 + 起服务）**

```bash
docker compose up -d
# 应用: http://127.0.0.1:8000    数据库: postgres://verifier:verifier@localhost:5432/email_cache
docker compose exec app python init_db.py          # 建表 + 导入合成样例
docker compose exec app python init_patterns.py    # 建规则表 + 回溯沉淀域名规则
```

**方式二：本地 Python**

```bash
pip install -r requirements.txt

cp .env.example .env       # 配置 DATABASE_URL / ACCESS_TOKEN / ADMIN_PASSWORD

createdb email_cache
python init_db.py          # 建表 + 导入合成样例
python init_patterns.py    # 建规则表 + 从缓存回溯沉淀域名规则

uvicorn app:app --host 0.0.0.0 --port 8000
```

打开 `http://127.0.0.1:8000`。

> 若本机没有探测引擎，核验类接口会返回 `error_*` 状态；规则库、样本库、命名格式配置、看板等功能不受影响。

### 配置项

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `postgresql://verifier:verifier@127.0.0.1:5432/email_cache` | PostgreSQL 连接串 |
| `ACCESS_TOKEN` | 空（免密） | 团队访问口令，前端以 `X-Access-Token` 提交 |
| `ADMIN_PASSWORD` | 空（禁用写操作） | 管理员口令，用于强制重测 / 覆盖缓存 |
| `DB_ADMIN_PASSWORD` | 空 | 库管理员口令，用于写规则库 / 导入样本 |
| `REACHER_URL` | `http://127.0.0.1:8080/v0/check_email` | 探测引擎地址 |
| `APP_BASE_DIR` | 代码目录 | 静态资源 / 上传 / 结果根目录 |

---

## 五、目录结构

```
.
├── app.py                  # 应用入口：鉴权、队列 Worker、缓存、看板、批量编排
├── email_finder.py         # 核心算法库：姓名解析 / 模板渲染 / 规则学习 / 熔断
├── mode1_verify.py         # 模式一：邮箱核验 API
├── mode2_generate.py       # 模式二：邮箱生成 API（公司名→域名解析）
├── mode3_samples.py        # 模式三：样本库导入 API
├── mode4_patterns.py       # 模式四：命名格式配置 API
├── init_db.py              # 建表 + 历史结果回灌
├── init_patterns.py        # 规则表构建 + 存量规则回溯
├── static/                 # 前端：单页 + 4 个模式脚本（无构建工具）
├── samples/                # 合成演示数据（CRM 名单 / 核验结果样例）
├── docs/                   # 界面截图
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── LICENSE
├── ARCHITECTURE.md         # 前端 / 后端 / 数据库 三层架构说明
└── RESUME.md               # 简历描述与面试讲解要点
```

---

## 六、数据与合规说明

本仓库为**公司内部工具的脱敏技术展示版本（已完成凭据、客户数据与品牌信息移除），仅用于技术交流。**，与任何具体企业无关：

- 代码中不含任何真实口令、内网地址、数据库凭据，全部走环境变量 / `.env`；
- 仓库内所有 CSV / 邮箱 / 域名 / 公司名均为**合成样例**（`example` / `acme-*` 风格），不含真实自然人信息；
- `docs/` 下的界面截图使用**合成演示数据**渲染；
- `mode2_generate.py` 中的 `_KNOWN_MAJOR_BRANDS` 为**公开品牌名 → 官方域名**对照表（用于公司名反查域名），仅含公开信息；
- 原始业务数据、导出结果与数据库备份均未纳入版本控制。

> 界面与数据均为脱敏演示用途，不构成任何真实业务结论。

---

## English Summary

**EmailScope** — an email verification & candidate-generation hub for B2B outbound teams.

- **Backend**: FastAPI + psycopg3 + PostgreSQL; async batch pipeline with a global serialized worker, TTL-based verification cache (365d), and a daily probe quota (2000/day).
- **Core algorithm**: parses APAC-style names (titles, parenthetical English names, CJK order), renders 10 corporate email templates, and **self-learns per-domain naming patterns** with a confidence model (`min(0.9, 0.5 + 0.05n)`, adopted at ≥0.7).
- **Anti-blocking**: domain-level circuit breaking (catch-all / M365 protected domains), plus domain-bucketed shuffling so consecutive SMTP handshakes never hit the same target domain.
- **Frontend**: zero-build vanilla JS SPA (Tailwind CDN), 2s/1.5s polling for live task queue and generation progress.
- **Security**: three-tier auth (team token → admin password → DB admin password, constant-time comparison), plus env-driven secrets with fail-closed defaults.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full design and [RESUME.md](RESUME.md) for résumé bullets.
