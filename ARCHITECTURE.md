# EmailScope 架构说明（前端 / 后端 / 数据库三层梳理）

> 本文对系统的分层结构、数据流、核心算法与接口清单做完整梳理，可直接作为技术方案文档与面试讲解底稿。

---

## 一、系统定位

**EmailScope** 是一套面向 B2B 外呼场景的**企业邮箱智能核验与候选生成中枢**：

| 能力 | 说明 |
|---|---|
| 邮箱核验 | 对目标企业邮箱做 SMTP 握手可达性探测，并分档为 `safe` / `catch_all_risky` / `outlook_protected` / `invalid` |
| 候选生成 | 依据「人名 + 企业域名 + 该域名历史命名规律」自动生成候选邮箱并排序 |
| 规则沉淀 | 把已验证邮箱反哺为「域名 → 命名格式」规则库，置信度随样本量提升 |
| 样本库 | 批量导入已确认的真实邮箱样本，直接转成规则库条目 |
| 批量作业 | CSV 批量投递 → 全局串行队列 → 进度看板 → 结果导出 |

**系统边界**：本项目是「决策与调度中枢」，真正的 SMTP 探测由外部引擎 [Reacher](https://github.com/D4Vinci/EmailHunter)（`127.0.0.1:8080/v0/check_email`）承担，本系统负责**编排、缓存、规则、节流与可视化**。

---

## 二、总体架构

```
┌──────────────────────────────────────────────────────────────────┐
│  前端层  原生 HTML + ES2015 + Tailwind(CDN) + Tailwind 原子类样式   │
│  index.html（单页双视图 + 4 弹窗） / mode1~4.js（运行时注入面板）      │
│  鉴权：X-Access-Token（localStorage）+ db_password（sessionStorage） │
└───────────────┬──────────────────────────────────────────────────┘
                │ fetch / FormData / JSON
                ▼
┌──────────────────────────────────────────────────────────────────┐
│  后端层  FastAPI (Python 3.10+)                                  │
│  ┌────────────┬───────────────┬──────────────┬────────────────┐  │
│  │  app.py    │ email_finder  │ mode1~4      │ init_db /      │  │
│  │ 应用外壳    │ 核心算法库     │ 业务路由      │ init_patterns  │  │
│  │ 鉴权/队列   │ 姓名解析/模板  │ 4 个模式 API  │ 建表 + 存量回溯 │  │
│  │ 缓存/看板   │ 规则学习/熔断  │              │                │  │
│  └────────────┴───────────────┴──────────────┴────────────────┘  │
│         │ psycopg3 / httpx                                  │     │
└─────────┼───────────────────────────────────────────────────┼─────┘
          ▼                                                   ▼
┌───────────────────────────┐              ┌──────────────────────────┐
│  PostgreSQL (3 核心表)     │              │  Reacher 探测引擎 (8080)  │
│  email_verification_cache │              │  MX 解析 + SMTP 握手      │
│  batch_tasks              │              │  返回 is_reachable / mx   │
│  domain_patterns          │              └──────────────────────────┘
│  (+ daily_probe_usage)    │
└───────────────────────────┘
```

---

## 三、数据库设计

### 3.1 ER 关系

```
domain_patterns.domain  ──┐
                          │  规则匹配（domain='null' 为全局兜底）
email_verification_cache ─┘  按 email 主键缓存探测结果（TTL 365 天）

batch_tasks  ── 独立：一次批量作业的进度与结果索引（result_csv_path 指向导出文件）
daily_probe_usage ── 独立：每日实时探测配额计数
```

### 3.2 表结构

**① `email_verification_cache` —— 探测结果缓存（核心）**

| 字段 | 类型 | 说明 |
|---|---|---|
| `email` | VARCHAR(255) PK | 归一化后的小写邮箱，全局唯一主键 |
| `verify_status` | VARCHAR(64) | `safe` / `catch_all_risky` / `outlook_protected` / `invalid` |
| `is_catch_all` | BOOLEAN | 该域名是否全收（catch-all） |
| `mx_records` | TEXT | MX 记录串，分号分隔 |
| `updated_at` | TIMESTAMPTZ | 最后一次结论刷新时间，TTL 判定依据 |

索引：`idx_email_cache_updated_at (updated_at)`。

**② `batch_tasks` —— 批量任务表**

| 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | VARCHAR(64) PK | `yyyyMMdd_HHmmss_<6位hex>` |
| `filename` / `status` | VARCHAR | `queued` / `running` / `completed` / `failed` |
| `total_rows` / `processed_rows` | INTEGER | 总行数 / 已处理行数 |
| `pending_probe_rows` / `cache_hit_rows` | INTEGER | 待实时探测行数 / 缓存命中行数 |
| `stats_json` | JSONB | 各状态计数，供看板直接渲染 |
| `out_fields` | JSONB | 导出列顺序（原始列 + 追加 5 列） |
| `result_csv_path` | TEXT | 结果文件绝对路径 |
| `created_at` / `finished_at` | TIMESTAMPTZ | 排队位置与 ETA 的计算依据 |

索引：`idx_batch_tasks_created_at (created_at DESC)`。

**③ `domain_patterns` —— 域名命名规则库**

| 字段 | 类型 | 说明 |
|---|---|---|
| `domain` | VARCHAR(255) PK | 企业域名；`'null'` 表示全局兜底规则 |
| `pattern` | VARCHAR(64) | 命名模板，多个模板以英文逗号分隔累积 |
| `sample_count` | INTEGER | 支撑该规则的样本数 |
| `confidence` | NUMERIC(4,2) | 置信度，公式 `min(0.9, 0.5 + 0.05n)`，≥0.7 才被采纳 |
| `domain_status` | VARCHAR(32) | `normal` / `catch_all_risky` / `outlook_protected` / `manual_override` / `global_default` |
| `sample_emails` | JSONB | 支撑样本（用于规则自举与审计） |
| `updated_at` | TIMESTAMPTZ | 最近变更时间 |

**④ `daily_probe_usage`（运行时自建）**

`usage_date DATE PK` + `probe_count INTEGER`，配合 `batch_tasks` 汇总出当日已用配额。

### 3.3 建表与存量回溯

- `init_db.py`：建前两张表 + 从 `verified_leads.csv` 回灌历史缓存（`ON CONFLICT DO UPDATE`）。
- `init_patterns.py`：建规则表，并从 `email_verification_cache` 反向回溯——`safe` 的邮箱按 local 段反推模板并累加置信度，`catch_all` / `outlook_protected` 的域名直接落成熔断态。

---

## 四、后端层

### 4.1 模块职责

| 文件 | 职责 | 关键点 |
|---|---|---|
| `app.py` | 应用外壳 | 鉴权、配置、CSV/Excel 解析、缓存读写、探测编排、队列 worker、看板与配额 |
| `email_finder.py` | **核心算法库** | 姓名解析、模板渲染、规则学习、域名熔断、候选排序、单联系人"生成+核验"闭环 |
| `mode1_verify.py` | 模式一 | `/api/find-email`、`/api/patterns` |
| `mode2_generate.py` | 模式二 | 公司名→域名解析（规则库匹配 → 联网检索 → DNS MX 校验）、批量生成任务 |
| `mode3_samples.py` | 模式三 | 样本库导入（CSV/XLSX/粘贴文本）→ 推断模板 → 写规则库 |
| `mode4_patterns.py` | 模式四 | 命名格式配置：模板归一化、预设映射、`*` 通配展开、逗号累积、管理员鉴权 |

### 4.2 批量作业数据流

```
① POST /api/upload
   └─ read_csv_bytes()  自适应编码(utf-8-sig/gb18030/gbk/latin1) + 零依赖 xlsx 解析
   └─ extract_candidates() 逐行提取候选邮箱
        ├─ 已有邮箱（分号/逗号/空白分隔）→ 过滤聚合平台域名
        └─ 仅「全名 + 企业域名」→ 按规则库生成候选
   └─ db_get_cache_map()  批量查缓存（365 天 TTL）
        ├─ 100% 命中 → 秒级出结果，不进队列
        └─ 部分未命中 → 入全局串行队列
② queue_worker（单消费者，全局串行）
   └─ 第一遍：能靠缓存/规则直接定论的行先落定
   └─ 第二遍：interleave_pending_indices() 按目标域名分桶打散后逐个探测
        └─ 每次探测前 random.uniform(1.5, 3.0) 秒节拍
        └─ 明确结论立即 upsert 缓存 + 触发规则学习/熔断
   └─ 写结果 CSV（原始列 + 追加 5 列）
   └─ db_update_task() 每行刷新进度（前端 2 秒轮询可见）
```

导出的 5 个追加列：`verified_email`、`verify_status`、`is_catch_all`、`mx_records`、`data_source`。
`data_source` 取值：`cache_hit` / `live_probe` / `rule_filter`，可直接用于回溯每行结论的来源。

### 4.3 核心算法

**① 姓名解析 `parse_apac_name()`**
面向亚太区姓名习惯，产出最多 2 组「名/姓」变体：
- 剥离称谓（Mr / Dr / 陈总… → `TITLE_WORDS` 过滤）与括号内的英文名；
- NFKD 归一化去音标，仅保留 ASCII 字母；
- 2 词 → 正序；3 词 → 同时给出「西式（名+中间名=姓）」与「中式（姓+名）」两种切分；
- 单词 → 视为名，姓留空。

**② 候选生成 `generate_ranked_candidates()`**
- 冷启动：无历史规则时用 `COLD_START_TOP6`（`{first}.{last}`、`{first}{last}`、`{f}{last}`、`{first}`、`{first}_{last}`、`{f}.{last}`）；
- 热启动：命中规则库（`domain_status='normal'` 且 `confidence ≥ 0.7`）时，把该模板提到首位，后接 3 条通用兜底；
- 姓名变体 × 模板矩阵展开，最多输出 6 个候选，按优先级排序；
- `*` 表示「可有可无的分隔符」，在配置侧展开为 `.`/``/`_`/`-` 四种组合。

**③ 置信度模型 `_calc_confidence_from_samples()`**
`confidence = min(0.9, 0.5 + 0.05 × 样本数)`。样本数 ≥4 时达到 0.7 阈值，规则才开始被采纳；
手动配置的规则直接写入 `confidence = 0.98`（单域名）/ `0.95`（全局）。

**④ 域名级熔断 `db_mark_domain_circuit_break()`**
某个域名一旦被判为 `catch_all_risky` 或 `outlook_protected`（典型如 M365 防护域），状态落到 `domain_patterns.domain_status`。
后续该域名的行**只保留 Top1 候选**，不再做多候选试探 —— 一次探测即可判定整域，避免对同域反复握手。

**⑤ 探测顺序打散 `interleave_pending_indices()`**
按目标域名分桶 → 桶内随机打乱 → 桶间按规模降序轮询。
效果：相邻两次 SMTP 握手必然落在**不同域名**，显著降低被同一邮件服务商风控/封禁的概率，同时不改变最终导出的行顺序。

**⑥ 探测结果映射 `probe_single_email()`**
| Reacher 返回 | 附加判据 | 系统状态 |
|---|---|---|
| `is_reachable = safe` | — | `safe` |
| `is_reachable = risky` | `smtp.is_catch_all=true` | `catch_all_risky` |
| `is_reachable = risky` | MX 含 `outlook.com` / `protection.outlook.com` | `outlook_protected` |
| `is_reachable = invalid` | — | `invalid` |
| 其它/异常 | MX 为微软域 | `outlook_protected`，否则 `invalid` / `error_*` |

**⑦ 公司名 → 域名解析（模式二）**
1. 归一化公司名：繁简转换表 + 行业/地区通用词剔除（Group / Limited / Holdings / 中国 / 香港…）；
2. 提取域名核心词，构造精确匹配 / 首字母缩写匹配，与规则库中已有域名做打分匹配；
3. 未命中则联网检索（DuckDuckGo → Bing 回退），并用 DNS MX / A 记录校验可达性；
4. 命中后回写「公司名 ↔ 域名」对照，供后续复用。

### 4.4 接口清单

| 方法 | 路径 | 用途 | 鉴权 |
|---|---|---|---|
| GET | `/` | 返回单页前端 | — |
| POST | `/api/verify-token` | 校验团队访问口令 | 口令本身 |
| GET | `/api/dashboard` | 看板：缓存分布、任务队列、ETA、引擎存活、日配额 | `X-Access-Token` |
| POST | `/api/upload` | CSV 批量投递（`force_recheck` 需管理员口令） | Token + 管理员口令 |
| POST | `/api/quick-probe` | 单邮箱极速直测并实时入库 | `X-Access-Token` |
| POST | `/api/import-cache` | 管理员批量覆盖缓存库 | Token + 管理员口令 |
| GET | `/api/download/{task_id}` | 下载结果 CSV | Token |
| POST | `/api/find-email` | 模式一：姓名+域名 → 生成并核验 | `X-Access-Token` |
| GET | `/api/patterns` | 模式一：规则库列表 | `X-Access-Token` |
| POST | `/api/generate-candidates` | 模式二：单条生成 | `X-Access-Token` |
| POST | `/api/generate-batch-csv` | 模式二：直接返回生成 CSV | `X-Access-Token` |
| POST | `/api/gen-batches` | 模式二：创建批量生成任务 | `X-Access-Token` |
| GET | `/api/gen-batches` | 模式二：批量任务列表 | `X-Access-Token` |
| GET | `/api/gen-batches/{batch_id}` | 模式二：批量任务进度 | `X-Access-Token` |
| POST | `/api/admin/import-safe-samples` | 模式三：导入有效邮箱样本 | Token + 库管理员口令 |
| POST | `/api/admin/import-historical-patterns` | 模式三：导入公司-域名对照表 | Token + 库管理员口令 |
| GET | `/api/manual-patterns` | 模式四：读取全局/最近命名格式 | `X-Access-Token` |
| POST | `/api/manual-patterns` | 模式四：写入命名格式（追加不覆盖） | Token + 库管理员口令 |

### 4.5 安全设计

- **三档鉴权**：团队访问口令（`X-Access-Token`，覆盖全部业务接口）→ 管理员口令（强制重测 / 覆盖缓存）→ 数据库管理员口令（写规则库 / 导入样本）。
- **管理员口令不落库**：`ADMIN_PASSWORD` 未配置时，敏感写接口直接返回 **503 拒绝写入**，默认安全。
- **口令存储**：管理员口令只落 `sessionStorage`（会话级），团队口令落 `localStorage`。
- **口令比较**：样本库侧使用 `hmac.compare_digest` 做常量时间比较，防时序侧信道。
- **配额限流**：每日 2000 次实时探测上限，超出返回 429；估算排队 ETA 提前告知用户。

---

## 五、前端层

### 5.1 技术选型

原生 HTML + ES2015 + Tailwind（Play CDN，运行时编译）+ 原生 `fetch`。**无框架、无构建工具、无 npm 依赖**，
所有资源由 FastAPI 的 `StaticFiles` 直接托管。

### 5.2 页面结构

单页双视图，通过 `switchWorkspace('verify' | 'generate')` 切换：

```
<header>  模式一 / 模式二 切换按钮 · 样本库管理 · 命名格式配置 · 配额徽章 · 引擎存活指示
├─ <main id="viewVerify">    模式一：邮箱核验
│    ├─ 5 张指标卡（总缓存 / safe / catch_all / outlook / invalid）
│    ├─ 单邮箱极速直测
│    ├─ CSV 拖拽投递（强制重测开关 + 管理员口令）
│    └─ 实时任务队列表
├─ <main id="viewGenerate">  模式二：邮箱生成
│    ├─ 单条生成（全名 + 公司名/域名）
│    ├─ 批量生成（拖表 + 兜底规则条数）
│    └─ 结果预览 → 一键推送回模式一核验
└─ 弹窗层：口令认证 · CSV 列名规范 · 同步缓存库 · 样本库管理 · 命名格式配置 · 使用说明
```

### 5.3 脚本组织与挂载机制

| 文件 | 职责 |
|---|---|
| `index.html` | 内联 5 段 script：模式一全部逻辑、视图切换与模式二、样本库弹窗、顶栏布局、弹窗兜底重建 |
| `mode1_verify.js` | 模块标记（模式一逻辑已内联，保留扩展位） |
| `mode2_generate.js` | 批量生成任务：创建 → 1.5s 轮询进度 → 渲染进度条；覆盖同名内联函数 |
| `mode3_samples.js` | 样本库双视图工作台（已知有效邮箱直录 / 公司-域名表导入） |
| `mode4_patterns.js` | 命名格式配置面板：预设下拉、`*` 通配实时预览、全局/单域名作用域、写库 |
| `manual_guide.js` | 使用说明弹窗 |

模式三/四的面板由 JS 在运行时注入（`createElement` + `innerHTML`），依赖 `MutationObserver` + 定时器双保险完成挂载 —— 这是无框架环境下处理动态面板的典型做法，也是本项目后续可演进为组件化的方向。

### 5.4 前后端交互与实时性

| 场景 | 机制 | 频率 |
|---|---|---|
| 看板（缓存分布 / 队列 / ETA / 配额） | `GET /api/dashboard` | 页面加载起 **2s** 轮询 |
| 批量生成进度 | `GET /api/gen-batches/{id}` | **1.5s** 轮询 |
| 批量核验进度 | `GET /api/dashboard` | **2s** 轮询 |

### 5.5 前端健壮性改造建议（已知的可优化点）

1. `index.html` 中样本入库请求读取的 localStorage key 与写入的 key 不一致，导致该请求实际未携带鉴权头；
2. 下载接口把访问口令放在 URL query，会进入浏览器历史与服务器访问日志；
3. 若干处 `innerHTML` 直接拼接后端返回值，存在存储型 XSS 面（模式二侧已做转义，可复用同一工具函数）；
4. `adminSafeModal` 存在重复 id，靠中文文案定位 DOM，文案变更即失效 —— 建议改为显式 data 属性选择器。

---

## 六、可扩展性设计

| 维度 | 当前实现 | 演进方向 |
|---|---|---|
| 队列 | 进程内 `asyncio.Queue` 单消费者 | 换 Redis / Celery 支持多副本横向扩展 |
| 缓存 | PostgreSQL 单表 + TTL | 引入 Redis 做热点缓存，PG 保留审计 |
| 探测引擎 | 单个 Reacher 实例 | 引擎池 + 按健康度路由 |
| 规则学习 | 置信度线性公式 | 引入贝叶斯/逻辑回归，用历史命中数据回测 |
| 前端 | 原生 DOM + innerHTML 注入 | 抽离为组件模板，消除重复 id 与文案定位 |
| 部署 | systemd + `/opt/email-verifier/` | 容器化，`APP_BASE_DIR` 已抽象为环境变量 |

---

## 七、本地运行

```bash
# 1. 准备 PostgreSQL 并建库
createdb email_cache
pip install -r requirements.txt
cp .env.example .env      # 按需修改 DATABASE_URL / ACCESS_TOKEN / ADMIN_PASSWORD

# 2. 建表 + 回灌样本
python init_db.py         # 建缓存表 / 任务表，并从 samples/verified_leads_sample.csv 导入
python init_patterns.py   # 建规则表，并从缓存回溯沉淀域名规则

# 3. 启动探测引擎（可选，缺失时探测接口返回错误态，其余功能可用）
#    Reacher: http://127.0.0.1:8080

# 4. 启动应用
uvicorn app:app --host 0.0.0.0 --port 8000
```

打开 `http://127.0.0.1:8000` 即可访问。

**测试数据**：`samples/crm_leads_sample.csv`（20 行全合成 CRM 名单）、`samples/verified_leads_sample.csv`（核验结果样例）。
