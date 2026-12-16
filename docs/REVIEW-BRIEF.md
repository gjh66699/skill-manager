# Skills Manager 评审简报

> 用途：发给外部模型做独立评审。本文档自包含——评审方看不到这台机器，所有结论都附了实测数据。
> 更新：2026-12-16 第二轮（按外部评审意见完成针对性收尾）
> 评审对象：`catalog.py` / `mcp_server.py` / `mcp_readonly.py` / `sm_lock.py` / `agent-context-protocol`

---

## 1. 这套系统要解决什么问题

一台 Windows 机器上装了 16 个 AI agent（WorkBuddy、Codex、Antigravity、DeepSeek Harness、Cursor、Trae 等），
由 Orca 做多 agent 编排。痛点：同一个技能在多个 agent 目录各存一份、协调者派发时贴整段历史、
技能重复加载、决策只存在于聊天里换模型就丢。

**优先级**：研发质量、任务可靠性、安全性 > token 节省。

---

## 2. 架构

```
中心库（物理存储，唯一真实来源）
  E:\dev_cache\agent\agent-skills\skills\     66 个技能，137 MB
  ~/.agent-skills 是指向它的 symlink
        │ 目录联接（junction），不复制
        ├──→ ~/.dsh/skills / ~/.codex/skills / ~/.workbuddy-ai/skills  逐个 junction
        └──→ ~/.gemini/antigravity/skills                            整目录 junction
```

| 层 | 文件 | 行数 | 职责 |
|---|---|---|---|
| 物理层 | `hub.py` | 3157 | 扫描、junction 管理、诊断、MCP 配置同步、git 备份、HTTP 服务 |
| 逻辑层 | `catalog.py` + `catalog.json` | 2192 | 分类、标签、依赖、上游、版本、校验、去重、冲突、兼容性、项目配置 |
| 锁 | `sm_lock.py` | 114 | 跨进程 + 跨线程互斥 |
| 接口层 | `mcp_server.py`（57 工具：28 只读 / 15 破坏性 / 4 联网 / 10 只增不改）、`mcp_readonly.py`（18 只读） | 1094 / 74 | MCP stdio，零第三方依赖 |
| 协作规范 | 中心库技能 `agent-context-protocol` | — | 简报、渐进加载、账本、凭据 |

**明确不碰**：中心库的 `skills-manager.db` 属于另一个桌面程序，本轮只读不写。

---

## 3. 第一轮已完成能力

渐进式加载三层（L1 发现 / L2 指令 / L3 资源，路径穿越防护）、13 个分类体系、
中英同义词 + 中文二元切分 + 正文索引的搜索、治理四项（校验/去重/依赖/兼容性）、
项目技能配置、只读适配器、上下文协议技能。

---

## 4. 第二轮完成的收尾（按外部评审意见）

### P0 安全性

| 项 | 做了什么 | 证据 |
|---|---|---|
| 自动提交不再吞别人的改动 | `auto_backup(paths=...)` 只 `git add/commit` 本次动作改动的路径；`paths` 为空则完全不提交 | `test_only_touched_paths_are_committed`：其他任务的 `other.txt` 保持未提交 |
| 后台推送默认关闭 | `auto_push_enabled()` 默认 `False`，需 `settings.json {"auto_push": true}` 或环境变量显式开启 | `test_push_disabled_by_default`、`test_push_enabled_by_explicit_setting` |
| `git_backup` 需确认 | 必须传 `confirm=true`，否则直接拒绝，不提交也不推送 | `test_git_backup_requires_confirm` |
| catalog 独立备份 | 每次 `save()` 前快照到 `backup/catalog/`，记 sha256，保留 60 份 | `test_backup_verify_and_rollback` |
| 可验证回滚 | `verify_catalog_backup` 重算 sha256 比对；篡改过的快照拒绝回滚 | `test_tampered_backup_refused` |
| 版本记录 | `revision` 每次写入递增，回滚后继续递增不回退 | `test_revision_increments` |
| 并发保护 | `sm_lock` 跨进程文件锁 + 进程内 RLock；`save()` 检测 revision 不匹配抛 `CatalogConflict` | `test_conflict_rejected`、`test_no_lost_update`、`TestLockSharing` |
| 只读调用链审计 | 25 个只读工具逐个调用，比对中心库/catalog/git HEAD/工作区状态快照 | `tests/test_readonly_audit.py`（5 项断言全过） |

**并发保护的一个坑**（已修）：`python hub.py` 以 `__main__` 运行，而 `catalog.py` 里
`import hub` 会再加载一份 `hub`——同一进程两份实例。锁状态放在 `hub` 里时，两份实例各有一把，
`msvcrt.locking` 对同进程不同句柄锁同一文件直接失败。修法是把锁抽到独立模块 `sm_lock`，
`sys.modules` 里只有一份。

### P1 可用性

| 项 | 做了什么 | 证据 |
|---|---|---|
| 面板逻辑入口 | 新增「逻辑」标签页：分类筛选、元数据覆盖度、技能详情/编辑、项目配置查看/新建、生效检查、冲突展示、备份校验与回滚 | 浏览器实测：13 分类、7 项覆盖度、66 技能、2 项目、8 快照，零报错 |
| 元数据批量补全 | `backfill_metadata` 只写可验证字段（frontmatter / sidecar / 安装记录只读），查不到保持 `unknown`，已有值不覆盖 | 66 个技能全部写入 content_hash；version 30/66、license 21/66、upstream 18/66 |
| 轻量冲突检测 | 三类有明确依据的冲突：重复编排机制、正文互斥声明、project-only 越界 | 实测 2 条：`orca-team-local` 声明不要用 `orchestration`；`saot-research-preflight` 声明 project-only 却挂在 24 个 agent |
| profile 生效验证 | `verify_project_effect` 明确区分逻辑集合与实际加载 | 实测 `mechanism: logical-only`，25 个 agent 全部 `not_enforced` |
| 四框架加载行为 | `check_agent_loading.py` 静态检查目录内容、挂载方式、配置里的技能键 | Antigravity 整目录链接（profile 不可执行）；Codex/WorkBuddy/DSH 逐个 junction（可执行） |
| frontmatter 缓存 | 目录索引按中心库 mtime 缓存，frontmatter 按 mtime+size 缓存 | 搜索 80ms → 49ms |

### P1 上下文协议

| 项 | 做了什么 |
|---|---|
| 简报保留用户约束 | 新增 `user_constraints`（逐条原文 + `source`），不计入长度上限、不得截断 |
| 简报保留 git 状态 | 新增 `git_policy`（`may_commit`/`may_push`/`may_create_branch`/`branch_name`/`commit_message_prefix`）；`may_push` 默认 false |
| 重试保留失败证据 | 新增 `prior_failure`（`failure_evidence` 必须是命令 + 真实输出） |
| 凭据保留测试结果 | 新增 `test_results`（command / exit_code / passed / failed / failures） |
| 凭据保留 git 状态 | 新增 `git_state`（branch / base_commit / commits / pushed / uncommitted） |
| 凭据保留用户约束核对 | 新增 `user_constraints_check`（`honored`/`violated`/`not_applicable`）；`violated` 即 blocker |
| 凭据保留失败证据 | `failure_evidence` 在 `failed`/`blocked` 时必填 |
| 校验器增强 | `check_brief.py` 校验简报与凭据两种文档；`--json` 机器可读；未授权推送、违反约束报 done、失败无证据都被拒 |
| worktree 账本一致性 | `ledger.md` 改为协调者独占，Worker 只写自己的 `tasks/<task_id>.md`；文档说明多 worktree 下的冲突与可见性问题 |
| Orca 集成说明 | 新增 `references/orca-integration.md`：只提供用法，不改 Orca 配置 |

### P2 性能与统计口径

| 项 | 做了什么 |
|---|---|
| 三种口径分别报告 | `measure_loading.py` 报字符数 / UTF-8 字节数 / 估算 Token 区间 |
| 完整流程复现 | `tests/test_p1_p2.py` 跑通发现 → 元数据 → 指令 → 截断续读 → 资源索引 → 资源读取 |
| 续读正确性 | 分段续读拼接结果与完整正文逐字符相等 |
| 不夸大节省 | 文档与脚本都明确声明不能把比值表述为真实 Token 节省 |

**实测数据**（`agent-context-protocol`，含完整流程 6 步）：

| 口径 | 流程合计 | 整库 66 个 SKILL.md |
|---|---|---|
| 字符数 | 13,501 | 786,884 |
| UTF-8 字节 | 14,430 | 924,052 |
| 估算 Token | 3,487 – 5,012 | 213,882 – 337,085 |

**这些不是 Token 节省比例**。原因：① Token 是估算区间，本机没有 tokenizer；
② 实际消耗取决于框架是否真的加载全部技能，取决于运行时行为而非文件体积；
③ 缓存命中会改变真实计费。

---

## 5. 测试证据

```
python -m unittest discover -s tests    # 89 个测试全过
python tests/check_handshake.py         # 57 工具，annotations 全部合法
```

| 测试文件 | 数量 | 覆盖 |
|---|---|---|
| `test_catalog.py` | 20 | frontmatter 解析、路径穿越、原子写入、只读白名单 |
| `test_p0_safety.py` | 13 | 按路径提交、推送默认关闭、catalog 备份/回滚/篡改、并发、锁共享 |
| `test_readonly_audit.py` | 5 | 只读工具无文件改动、无 git 写、无网络 |
| `test_p1_p2.py` | 20 | 三种口径、完整流程、续读拼接、协议字段、校验器拒绝规则 |
| `test_tools.py` | 15 | 工具 schema、annotations、渐进加载工具只读 |
| `check_handshake.py` | — | MCP 协议握手 + 57 工具 |

---

## 6. 未完成能力

| 项 | 状态 | 说明 |
|---|---|---|
| 技能冲突的语义判断 | **不做** | 只识别有明确依据的冲突（声明字段、分类、正文原句）。任意两个技能的指令是否矛盾没有可靠依据，误报会淹没真问题 |
| 版本更新检查 | **未做** | 能读出 30 个技能的 version，但没有上游版本比对。`upstream_ref` 只有 18/66，做不了更新提示 |
| 依赖关系数据 | **空** | 依赖解析代码完整，但 0/66 个技能声明 `depends_on`。不编造依赖 |
| 标签覆盖 | **低** | 5/66。搜索主要靠描述和正文索引，不是标签 |
| 运行时加载行为 | **未验证** | 只做了静态检查（目录内容、挂载方式、配置键）。没有启动模型，因此不能证明框架是否真的把全部 SKILL.md 注入上下文 |
| 协议强制 | **未做** | `agent-context-protocol` 是规范 + 校验脚本，没有运行时强制。Worker 可以不写账本，简报校验只在人工调用时生效 |
| 中心库 git 推送 | **未做** | 有 1 个未推送提交 + 3 个修改 + 5 个未跟踪目录（含新技能）。推送是写操作且影响所有 agent，未经用户同意不执行 |
| Orca 侧接入 | **未做** | 只提供 `orca-integration.md` 说明。是否接入由 Orca 环境维护者决定 |

---

## 7. 剩余限制

1. **元数据覆盖度仍是主要短板**。version 45.5%、license 31.8%、upstream 27.3%、tags 7.6%、
   depends_on 0%。补全逻辑已实现，但只写能验证的字段，查不到就留 `unknown`。

2. **Project Skill Profile 目前只是逻辑集合**。实测 25 个 agent 全部 `not_enforced`：
   agent 仍能看到中心库全部技能。profile 影响的是「协调者写简报时该要求加载哪些技能」，
   不是「agent 实际能看到的范围」。要真正限制可见范围需要 `set_agent_skills`；
   Antigravity 是整目录链接，做不到按技能排除。

3. **安装记录库的哈希口径不可复现**。实测用「SKILL.md 原始字节 / 去空白 / 统一换行 / 整目录」
   四种口径都算不出该库的 `content_hash`。所以只记录两个哈希供人工参考，不做一致性判定。
   自己的 `content_hash` 用自己的口径，只用于前后对比。

4. **并发保护的范围**。`sm_lock` 保护 catalog 写入和 MCP 写工具；`revision` 检测能挡住
   「读到旧值后写回」；但两个进程各自只读后再写，仍要靠锁串行化。

5. **搜索的语义能力有限**。复合词（"单目三维重建"）的语义匹配靠算法调不出来，
   最终靠标签补可发现性。

6. **未验证框架运行时行为**。这是当前最大的未知：静态检查显示四个框架都能看到 65–66 个技能，
   但它们是否在启动时全量注入上下文，没有实测。

---

## 8. 想请评审方继续回答的问题

1. **元数据补全**：tags 7.6%、depends_on 0% 是数据缺口还是设计问题？
   有没有低成本批量补全办法（从 `_skillhub_meta.json` 推、从 SKILL.md 正文抽）？

2. **profile 机制**：既然 `logical-only`，是否应该把它明确定位为「协调者的技能推荐清单」，
   而不是「项目级技能隔离」？或者补一个真正生效的机制？

3. **运行时验证**：有没有不启动模型、不消耗额度就能验证框架加载行为的方法？
   （例如读框架日志、查上下文快照、或看配置文档）

4. **协议强制落点**：在派发链路上强制校验简报会不会和 Orca 调度冲突？更轻量的落点在哪？

5. **更新检查**：`upstream_ref` 只有 18/66 的情况下，做版本更新提示的最小可行方案是什么？

6. **遗漏**：对照任务要求，有哪些自认为做了但实际没到位、或没意识到的缺口？

---

## 9. 可复现的验证命令

```bash
cd D:\devtool-hub

python -m unittest discover -s tests -v      # 89 个测试
python tests/check_handshake.py               # MCP 握手 + 57 工具 annotations

python catalog.py seed                       # 分类种子
python catalog.py categories                 # 分类分布
python catalog.py validate                   # 全库规范校验
python catalog.py duplicates                 # 重复检测
python catalog.py backups                    # catalog 备份列表
python catalog.py verify <id>                # 校验某个快照
python catalog.py rollback <id>              # 回滚到某个快照

python measure_loading.py                    # 三种口径的加载开销
python check_agent_loading.py                # 四框架加载行为静态检查

# 协议校验器（零依赖，可独立运行）
python E:\dev_cache\agent\agent-skills\skills\agent-context-protocol\scripts\check_brief.py --json -
python E:\dev_cache\agent\agent-skills\skills\agent-context-protocol\scripts\check_brief.py --json --receipt -
```

---

## 10. 文件清单

| 文件 | 行数 | 说明 |
|---|---|---|
| `catalog.py` | 2192 | 逻辑元数据层 |
| `catalog.json` | — | 元数据存储，66 技能 + 2 项目配置，revision 13 |
| `hub.py` | 3157 | 物理层 + HTTP 端点 |
| `mcp_server.py` | 1094 | 57 个 MCP 工具 |
| `mcp_readonly.py` | 74 | 18 个只读工具适配器 |
| `sm_lock.py` | 114 | 跨进程 + 跨线程锁 |
| `check_agent_loading.py` | 120 | 框架加载行为静态检查 |
| `measure_loading.py` | 122 | 三种口径测量 |
| `tests/*.py` | 1134 | 89 个测试 |
| 中心库 `agent-context-protocol/` | — | SKILL.md + 5 references + 1 script |

仓库：`github.com/gjh66699/skills-manager`
