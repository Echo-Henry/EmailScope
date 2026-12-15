# 简历素材与面试准备

> ⚠️ 标注 `【填】` 的地方请替换为你自己掌握的真实数字/场景；不确定的指标宁可写区间，也不要编造。

---

## 〇、对外表述口径（先定这个，再填数字）

这个项目在公司内部开发，公开版本是**脱敏技术展示版**。三种表述口径，按你的实际情况选一种，**前后一致**：

| 口径 | 简历写法 | 适用 |
|---|---|---|
| A. 内部项目（最稳妥） | 「**公司内部项目**（已脱敏开源）· 企业邮箱智能核验系统」 | 公司允许个人开源；对外说明时强调是公司项目、自己主导哪部分 |
| B. 个人主导模块 | 「在公司内部项目中**独立负责** XX 模块的设计与实现」 | 真实情况是你一个人从 0 写的，就强调模块归属，别包装成整个系统 |
| C. 独立项目 | 不建议 | 与事实不符，背调风险高 |

**面试口径准备**：被问到「这是公司项目，你个人做了什么」时，标准答法是
> 「这是我在 XX 公司内部搭建的一套工具。我负责的是整个后端架构和规则引擎部分——
> 探测调度、缓存设计、命名规律自学习这些。业务场景是外呼团队找对邮箱，工具上线后日均处理 XX 条线索。」
然后立刻把话题拉回技术：探测调度为什么要分桶打散、置信度公式怎么来的。

**能公开的部分**：技术方案、架构设计、算法思路、踩过的坑 —— 这些是你的能力证明。
**不能公开的部分**：真实客户名单、探测数据、SQL 中的业务表结构截图、内部域名。

---

## 一、项目名称（可选）

| 版本 | 名称 |
|---|---|
| 中文 | 企业邮箱智能核验与候选生成系统（EmailScope） |
| 英文 | EmailScope — Enterprise Email Verification & Candidate Generation Hub |
| 短名 | EmailScope |

---

## 二、简历条目（中文，3 条版）

**项目名称**：企业邮箱智能核验与候选生成系统（EmailScope） | 个人开发 / 【填：主导 or 参与】

- **自研企业邮箱核验中枢**，基于 FastAPI + PostgreSQL 架构，支持 CSV 批量投递、SMTP 可达性探测与结果看板；将单条线索找邮箱的人工试错流程自动化，【填：累计处理 XX 万条线索 / 命中有效邮箱 XX%】。
- **设计域名级「命名规律自学习」规则库**：从已验证邮箱反推命名模板并按样本量计算置信度（`min(0.9, 0.5+0.05n)`，≥0.7 采纳），配合 catch-all / M365 防护域的域名级熔断，使候选邮箱命中率随数据积累持续提升。
- **实现反风控的批量探测调度**：按目标域名分桶打散探测顺序，保证相邻 SMTP 握手不落在同一域名，并叠加 1.5~3.0s 随机节拍与每日 2000 次配额限流，显著降低邮箱服务商封禁与账号信誉损失风险。

---

## 三、简历条目（英文，3 条版）

- Built **EmailScope**, an enterprise email verification hub (FastAPI + PostgreSQL + vanilla-JS SPA) that automates lead-to-email matching for a B2B outbound team — from CSV ingestion and SMTP reachability probing to a live task-queue dashboard; processed **【fill】** leads end-to-end.
- Designed a **self-learning naming-pattern engine**: verified emails are reverse-engineered into per-domain templates scored by a confidence model (`min(0.9, 0.5 + 0.05n)`, adopted at ≥0.7), with domain-level circuit breaking for catch-all and Microsoft-365 protected domains — continuously improving candidate hit rate.
- Engineered an **anti-blocking probe scheduler**: domain-bucketed shuffling guarantees consecutive SMTP handshakes never target the same domain, combined with 1.5–3.0s randomized pacing and a 2,000-probe/day quota — measurably reducing provider-side bans and sender-reputation damage.

---

## 四、一句话自我介绍（面试开场）

> "我做的是一个给 B2B 外呼团队用的**企业邮箱核验系统**。核心洞察是：找一个人在哪家公司用什么邮箱，本质是一个可以沉淀的**规则问题**——同一家公司的人名拼写高度一致。所以我把系统做成了三段：**用 SMTP 探测判定邮箱真伪**，**用命名模板生成候选**，再把**验证过的邮箱反哺成域名规则库**，让命中率随使用数据自我迭代。另外，批量探测最大的风险是被邮件服务商风控，所以我做了域名级熔断和分桶打散调度。"

---

## 五、技术亮点清单（简历/面试素材池）

| 维度 | 亮点 |
|---|---|
| **架构** | 前后端分离但零构建：FastAPI 挂载 StaticFiles 直接托管原生 JS 单页，无 Node 工具链 |
| **异步** | `asyncio` + `httpx.AsyncClient` 探测；`asyncio.Queue` 全局串行 worker 保证探测节流有序 |
| **并发控制** | 单消费者队列 + 每行进度实时落库，看板 2s 轮询可见；队列位置与 ETA 提前计算 |
| **数据建模** | 3 张核心表（缓存 / 任务 / 规则）职责清晰；JSONB 存统计与样本，TTL 索引支撑按时间范围查缓存 |
| **算法** | 姓名解析兼容称谓/括号英文名/中英序歧义；10 模板 × 姓名变体矩阵展开候选并排序 |
| **机器学习式设计** | 置信度公式 + 阈值采纳 + 冷启动兜底，属于轻量版的「基于反馈的规则自举」 |
| **稳定性** | 熔断机制避免对已判定域名重复试探；探测异常分类为 `error_*` 不污染统计 |
| **安全** | 三档鉴权分层、口令常量时间比较、密钥全量环境变量化、默认 fail-closed |
| **工程细节** | 零依赖 xlsx 解析（zipfile + ElementTree）、CSV 多编码自适应、Excel 导入兼容中英文字段名 |
| **可观测** | `data_source` 字段区分 `cache_hit` / `live_probe` / `rule_filter`，结论可回溯 |

---

## 六、面试问答准备（自问自答要点）

**Q：怎么判断一个企业邮箱「可用」？**
A：调外部探测引擎做 SMTP 握手，拿 `is_reachable` + `smtp.is_catch_all` + MX 记录三个信号做映射：
`safe`（可送达）、`catch_all_risky`（域全收，发信必到但人未必存在）、`outlook_protected`（M365 防探测，需谨慎节奏）、`invalid`（无效）。
最终结果落 `email_verification_cache`，365 天 TTL 内直接复用，避免重复探测浪费配额。

**Q：为什么候选邮箱要按域名打散？**
A：连续对同一域做多次 SMTP 握手极易被该域的邮件服务商识别为探测行为并封禁。
我的做法是按目标域名分桶、桶内随机、桶间按规模降序轮询，保证任意相邻两次探测落在不同域名，同时导出 CSV 仍保持原始行序。

**Q：规则库怎么保证不被垃圾规则污染？**
A：三重约束——① 只有 `safe` 的邮箱才会被反推成模板样本；② 置信度随样本数线性增长，达到 0.7 才允许被采纳为已知规则，否则走冷启动通用模板；③ `catch_all` / `outlook_protected` 的域名不参与学习，而是被打上熔断标记降级处理。

**Q：catch-all 和 invalid 有什么区别，为什么要分开？**
A：catch-all 域会接受任何本地部分的邮件，SMTP 握手必然成功，所以从「技术可达」看是通的，但对应的人可能根本不存在——发出去是浪费且伤信誉，所以标为 `risky` 而不是 `safe`。invalid 是握手明确被拒，可以直接从候选序列剔除并继续试下一个格式。

**Q：系统怎么保证不让用户无限探测？**
A：三层。① 每日配额 2000 次，超限返回 429，看板实时展示剩余量；② 队列串行 + 每行探测前 1.5~3.0s 随机延迟，主动降速；③ 域名级熔断——一次判定的坏域名，后续所有行只试 1 个候选。

**Q：如果让你重做，会怎么改？**
A：① 队列换成 Redis + Celery，支持多副本横向扩展；② 把进程内缓存换成 Redis + PostgreSQL 双层，热点走 Redis、PG 只做审计；③ 规则学习从固定线性公式换成基于历史命中率的离线回测选参；④ 前端抽掉 innerHTML 注入和重复 id，改成组件化模板并补上 XSS 转义；⑤ 加一套基于历史数据的回归测试集，保证规则改动不引入命中率回退。

---

## 七、面试官可能追问的“真实性校验点”

以下问题用来验证你确实是自己写的、真的理解，建议提前把答案想清楚：

1. `email_verification_cache` 的 TTL 为什么设 365 天？过期了会怎样？（→ 重新探测并刷新 `updated_at`）
2. `domain_patterns.pattern` 为什么用逗号分隔存多个模板而不是行存多行？（→ 同域名规则只追加不覆盖，追加式写入避免竞态）
3. 为什么 `confidence` 上限是 0.9 而不是 1.0？（→ 样本再多也只是启发式推断，不做绝对断言）
4. 批量作业为什么是全局串行而不是并发？（→ 探测风控与配额控制，需要全局节流）
5. `outlook_protected` 为什么要单独分一档而不是并入 `catch_all`？（→ 处置策略不同：M365 是防探测机制，需要放慢节奏而不是直接换格式）
6. 缓存表用 `ON CONFLICT (email) DO UPDATE` 而不是先查后写，为什么？（→ 避免 TOCTOU 竞态，原子 upsert）
7. 前端为什么用 Tailwind CDN 而不是本地打包？（→ 交付物是内网工具，避免引入 Node 构建链；同时需注意 CDN 会向第三方发起请求，生产环境应本地化）

---

## 八、面试自检清单

- [ ] 能不看文档画出三层架构图和批量作业数据流
- [ ] 能口述置信度公式与阈值、熔断触发条件、分桶打散的作用
- [ ] 能说出数据库 3 张表各自的职责与索引设计意图
- [ ] 准备好 1～2 个真实故障案例（如某域被封禁、某次批量任务超时），用 STAR 讲
- [ ] 把 `【填】` 处的真实数字补齐，并确认口径一致（处理量 / 命中率 / 节省时长）
