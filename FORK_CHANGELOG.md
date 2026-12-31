# Fork Changelog（`cnxysoft/FreeHand`）

本文件记录 `cnxysoft/FreeHand`（默认分支 `fork`）相对上游 [`microsoft/FreeHand`](https://github.com/microsoft/FreeHand)
新增和修改的内容。上游不包含本文件，`CHANGELOG.md` 保持原样；上游发布说明仍以官方文件为准。

- **当前上游基线**：`v0.2.2`，标签对象 `cc7061ce5eeae8dd13fcb61cf0d1dd3407d8bbf9`，
  指向的发布提交 `3650ace04a9d71e786bea5e60e77171f7be65fb5`。
- **纯净主线**：`main` 精确指向 `3650ace04a9d71e786bea5e60e77171f7be65fb5`，只在决定采用下一版 Release 时推进。
- **默认维护分支**：`fork`。首个完整验收的源码基线为 `f730117acd35c81213d08266c77de937ddca5f1b`，
  位于 `v0.2.2` 之后 8 个下游提交处（含合并 `625b0d2`）；其上追加 Fork 文档、独立 CI、Windows 安装器验收构件与
  桌面构建依赖审计更新。
- **发布状态**：尚无下游 Git 标签或 GitHub Release；官方 Releases 和上游安装命令不含这里的功能。
  `Fork CI` 的手动安装器验收构件只存于 Actions Artifacts，保留 7 天、未签名，不能当作正式发行包或更新通道。
- **自动复制的旧主线**：GitHub 建 Fork 时自动把当时的上游开发主线 `07b98cca` 放在 `main`。该提交已原样保留到
  非默认分支 `archive/upstream-main-at-fork-20261231`，仅作审计；它不是 `main` 或 `fork` 的祖先或同步来源。
  两支均不包含 `v0.2.2` 之后的上游提交。

## 核心特性总览

### 1. 长会话实时界面：只回收渲染节点，不删除会话历史

长期运行时，Web 界面会在当前对话末尾持续追加已完成的轮次，富 Markdown（代码高亮、链接、表格、列表）使 DOM 和
浏览器原生样式/布局内存持续增长；进程并不崩溃，但重排、缩放和窗口布局越来越慢，重启界面又会恢复，而 Agent 后端正常。

定位阶段的合成压力基线（**旧提交 `455669e` 的测量，不是 `f730117` 的实测**）在 Edge headless + CDP、隔离临时数据目录中
连续渲染 300 轮合成富 Markdown：DOM 节点约 1,027 → 139,131，Edge 进程树 Private Bytes 约 335.8 → 15,984.0 MiB，
交替调整视口宽度的单次约 28 → 2,200–2,400 ms；同期 JS heap 仅数 MiB。这说明问题主要是浏览器原生排版与 DOM，
不能靠清理 JS 缓存、删历史或压缩模型上下文解决。

`fork` 当前行为：

- 在实时对话满足“空闲、位于底部、无正在发送/编辑/工具/排队/重试、搜索栏未查询、流连接正常”等条件时，读取最近的
  一页历史并核验之后，仅移除最早的一段实时轮次节点、在原位置保留/插入 Earlier 按钮；仍在阅读的新节点不整页重建。
- 自动回收的对象是最近 **8 轮实时页面**；历史分页与输入框召回页仍默认 **32 轮**。8 轮不是全时硬上限：正在生成、
  已向上阅读、搜索或主动点 Earlier 时可以超过它，回到空闲且底部后继续回收。搜索结束或清空后也会恢复检查。
- 仅影响界面挂载的节点。会话 journal、磁盘历史、导出的消息和模型上下文都不被截断、归档或压缩；点 Earlier 可恢复更早
  消息，输入框上翻仍可召回更早的 32 轮，时间线标记与搜索会随节点更新。

### 2. 本地、另一写入方与混合事件路径保持一致

- **显式小窗请求**：仅在实时刷新查询使用 `history=recent&turns=8`；历史打开/分页默认仍为 32 轮，服务端只接受
  ASCII 整数且在 `1..TURNS` 的显式页大小，拒绝与 `before`/`sent` 混用或非法值。
- **外部写入也回收**：默认 journal watcher 的 `external` 通知更新脏标记并走同一回收逻辑，不再把完整历史无限追加；
  SSE 的精确 `seq` 与已应用事件对齐后才接受快照，领先的事件先记为脏并由后续同步补齐，不整页回退重绘。
- **同序号尾部必有渲染凭据**：另一写入方可能在同一个 SSE `seq` 下扩充 journal，快照先于事件到达时不能把尚未显示的
  回复、便签或回执标记成已渲染。`46529a5` 先校验可见助手尾；`46fb724` 中间版本只允许纯文本尾，误挡了正常附注；
  `9738b73` 改为只统计由历史/回放渲染并带有 `data-history-type` 的 shared、compaction、context_edit、changes、非空
  finish 节点，再核对助手原文、工具步骤与轮次结束状态。未标记的实时警告不能冒充历史节点；普通文件修改等附注轮次
  仍能回收，真正缺失的尾部留待事件到达后补齐。
- **本地与外部混写不重放或吞消息**：`6e060e4` 在历史前缀一致且存在本地流式渲染时，只追加第一条尚未挂载的用户事件及其
  后续事件；以实际挂载节点身份和顺序判断边界，不做答案文本去重，也不丢弃外部通知。搜索期间本地回答结束、随后外部续写
  的场景不再把同一答案显示两次，聊天的正常历史仍由 journal 完整保存。
- **时间线刷新无空窗**：`f730117` 让 `refresh()` 同步清除旧 rail 标记，再在下一动画帧按新节点重建，避免点到已失效
  的标记后没有动作；`toBottom()` 同时取消尚未完成的平滑跳转。

### 3. 轮内插话与提问回执不被误判为“未渲染的尾部”

`f730117` 将实时证明扩展到验收中发现的真实交互，而不是放宽检查或删除断言：

- 已投递的 queued steer 成为带原始文本的历史用户行，按顺序和文本校验，允许连续两次内容相同的插话；不再被当作未知事件。
- `request_user_input` 得到回答后，工具步骤会被选答回执替代：主问题边界只数普通 `.you`，不把 `data-asked` 的回执
  当作新一轮。证明要求回执数量、题目、所选答案、Skipped 标记与对应工具事件一致；未回答的卡片仍是工具步骤。
- 按 id 等待后跳过的卡片，历史工具参数只有 `request_id`；证明从与渲染器相同的 `view.asks` 索引取回原题目标题，
  不退化成“空题目”或接受任意回执。

### 4. 输入提示的小型样式优化

`b2fe59b` 将下一题提示显示时的输入框占位符选择器，从 `:has(...)` 改为语义等价的
`#input[aria-describedby~="next-question-text"]::placeholder`。建议按钮只在显示提示时添加并移除该关系，
占位符隐藏/恢复、IMEs、接受与取消、附件、忙碌状态和 `next_question=false` 由浏览器用例覆盖。此处只改选择器，
不改变提示文案或接受建议的行为。

### 5. 上游 v0.2.2 与独立 Fork CI

- `625b0d2` 合并的是 `v0.2.2` 标签指向的 `3650ace`（不是标签对象，也不是之后的 `upstream/main`）。上游自带的
  多语言、回退、快照、运行时和界面功能归微软上游，发布说明见其 `CHANGELOG.md` 与 `docs/releases/0.2.2.md`，不计入本地功能；
  冲突解决保留了上游的 `view.phase` 与本地的实时窗口状态/测试，两者并存。
- `4c9b017` 新增独立 `.github/workflows/fork-ci.yml`，不改上游 `ci.yml`/`ci.py`，不在 `main` 上增加下游文件，也不推标签或
  创建 Release。下游工作流只在个人 Fork 的 `fork` 分支运行：复用同一提交的上游 CI，并另跑 Windows 真浏览器专项。
- `87a8e35` 接入随交付提供的 `FH-fork-ci-installer.zip` 安装器验收扩展（工作流与 `FH-fork-installer.patch` 结果逐字
  一致）：手动触发 `build_installer` 时用 `freehandDevelopment=true`、关闭自动更新构建 x64 NSIS，并由仓库已有的
  `windows_installer.ps1` 在全新 runner 上安装、启动渲染、保留设置重装、卸载，再核对 CLI 指向安装包。上传的 Actions
  Artifact 仅含安装器、SHA256SUMS 与提交号，保留 7 天且未签名；沿用上游 app ID，不要当正式发行包。普通 push/PR 不上传
  安装器；`build_windows` 开发目录构建仍可选，也不发布。
- `6d1351b` 将桌面开发依赖 `js-yaml` 从 4.3.2 升到 4.3.3 并同步 lockfile：新披露的 GHSA-2xrw-5p2q-h55j（high）
  令下游首轮 CI 的 `upstream / desktop-dependencies` npm audit 失败。此提交不改运行时代码或上游 `CHANGELOG.md`。

## 变更日志

### Unreleased — 上游 `v0.2.2` 之上的下游源码

- `f730117` — **Keep steers and answered cards through live-window folding**：校验已投递插话、已回答/跳过的提问回执与
  `view.asks` 标题补全；加入同文插话、未见卡片、按 id 跳过、Earlier 恢复等回归；刷新时间线时同步清除旧标记。
- `9738b73` — **Tag rendered history notes for snapshot proofs**：为历史渲染的附注打标并计数，恢复普通附注轮次的回收，
  同时保留未显示尾部拒绝和实时警告不可冒充的边界。
- `46fb724` — **Require plain tails for stale snapshot proofs**：中间收紧版本，只接受纯尾部；该限制会阻止正常附注轮次
  回收，已由 `9738b73` 取代，保留为开发和复核历史，不是当前行为。
- `46529a5` — **Guard live snapshots against unseen tail events**：在同一 `seq` 快照夹带未到事件的尾部时拒绝将其登记为
  已渲染基线，并加确定性回归。
- `625b0d2` — **Merge upstream v0.2.2 into desktop UI stability branch**：把 `3650ace` 并入已验收的稳定性分支；
  保留此前本地修复，并为跟随宿主机语言的上游界面固定浏览器测试语言，使回归用例不依赖执行机器语言。
- `6e060e4` — **Avoid replaying live turns in watcher snapshots**：本地/外部混写时只追加未挂载的新尾部，不重播本地
  回答；覆盖搜索期间外部写入的回归。
- `b2fe59b` — **Converge the live UI history window across event paths**：加入外部 watcher、精确序号、显式分页上限、
  搜索感知与返回底部后继续回收，恢复32轮阅读/召回页；修复占位符 `:has` 选择器并补充 IME/附件等覆盖。
- `03c0843` — **Keep live web history to a bounded window**：首个有界实时窗口实现，仅回收最早节点、保留 Earlier，
  并加入真实浏览器的窗口行为用例。后续提交修正了它仅覆盖本地事件路径、原生样式内存仍持续增长及多条正确性边界；早期版本不可当作最终实现。
- `98ce0d1` — **Document the FreeHand fork and its release baseline**：新增中英文 Fork 说明与本独立更新日志；
  不改变运行时代码或上游 `CHANGELOG.md`。
- `4c9b017` — **Add an independent Fork CI for Windows live history**：加入独立 Fork CI、Windows 真浏览器专项与
  JUnit 无跳过门槛；不改上游工作流，不配置自动同步、定时真实供应商任务或发布。
- `87a8e35` — **Add an installer acceptance package to Fork CI**：增加手动 `build_installer` 的 NSIS 构建、全新 runner
  安装/重装/卸载检查与 7 天 Actions Artifact；仅验收用，不是 Release。
- `6d1351b` — **Update js-yaml for the desktop npm audit gate**：将直接开发依赖及 lockfile 更新到 4.3.3，修复新披露
  高阶公告导致的桌面依赖审计红；重新安装依赖后 `npm audit` 检查通过。

### 验收证据与边界

- `f730117` 冻结后在隔离环境运行的受影响浏览器套件共 **87 passed**（Windows 本机 Edge，`--require-browser`），覆盖
  `tests/test_web_e2e.py`、`test_web_timeline.py`、`test_web_mixed_review.py`、`test_web_suggestions.py`、
  `test_web_card_review.py`、`test_web_steer_keys.py`、`test_web_steer_review.py`。独立复核者的插话、卡片和按键脚本在旧
  版本上能红，在修复上为 6/6；最终汇总的独立复核为 29/29。
- `9738b73` 的后端回归为 **96 passed, 1 skipped**，`test_web_suggestions.py` 浏览器回归为 20 passed；`f730117`
  未再改后端。加入同份额外约束后的专项本地预检为 **23 passed, 0 skipped**；云端 Windows 结果以该提交的 `Fork CI`
  `Windows live history` 附件为准，不能用本地数字替代。
- `f730117` 另有从干净源码重新打包的 Electron 隔离短程验收：正常托盘模式，临时数据目录，合成 12 轮本地会话和 2 轮外部
  写入，真实鼠标选择卡片、真实按键发送入插话，两轮隐藏/恢复与重启；**88/88** 检查通过，恢复后完整消息、3 次插话、3 张
  已答卡片及 Earlier 全量恢复一致，忙碌退出受保护，空闲退出草稿可恢复。另有 40 轮打包冒烟和独立 300 轮源码压力复测；
  完整性能矩阵测的是较早候选 `625b0d2`，不能冒充 `f730117` 的数字，也不能把旧基线或早期版本的 300 轮结果移植过来。
- 以上均为合成数据与隔离配置，未读取真实私有会话。短程正常模式验收不等同于数日长稳、真实供应商成本/质量或正式发行包验收；
  真实日常使用仍需观察，尤其是超长多模态、工具输出密集及多窗口场景。`Fork CI` 手动安装器验收另行在全新 runner 上安装、
  重装、渲染并卸载；其 Actions Artifact 仅有 7 天有效期，实际哈希与运行记录以该次 Fork CI 页面为准，不是正式发行资产。

## 合并上游提示

### 分支和发布节奏

1. 平时只用 `main`（纯净 Release 提交）与默认 `fork`（同基线下游）；不要用 GitHub 的 Sync fork，不跟踪滚动的
   `upstream/main`，不把本仓库的 Fork 文档/CI 推到微软上游。
2. 决定采用下一版时，先取该 Release 标签指向的**提交**，在现有 `fork` 上开独立候选合并并完成验收；`main` 暂时保持原 Release。
3. 只有验收通过，才把 `main` 推进到选定标签提交，把 `fork` 推进到同一基线的候选，两支同步更新（支持的远端用一次原子推送）；
   任一步未过则两支保持原位。不推标签、不创建下游二进制 Release，除非另有明确发布决定。

```sh
git switch -c merge/upstream-vNEXT fork
git fetch upstream tag vNEXT
git merge --no-ff vNEXT^{commit}
# 验收通过后，以实际提交 SHA 同时更新两支；任一步失败则维持旧位置。
git push --atomic origin <new-main-sha>:refs/heads/main <new-fork-sha>:refs/heads/fork
```

### 先看行为，再决定补丁是否退役

重点不是永远保留某份实现，而是以下可观察行为在升级后仍然成立：

- 长会话富 Markdown 下空闲且底部时实时 DOM 有界，窗口缩放保持及时；按页查看更早历史、输入召回仍可用，journal、磁盘历史与
  模型上下文不被删除/压缩。请用独立配置与合成数据做真实浏览器回归，长稳需单独采样，不能只看 JS heap。
- 本地流式、watcher 外部写入、二者混合及相同 `seq` 下“快照先于事件”的尾部均不缺、不重、不误把未显示内容当成已渲染；同时
  验证已有附注轮次/普通文件修改轮次仍可回收。只有上游已提供等价保证、且官方测试覆盖这些路径时，才考虑删除本地形状/附注标记
  与自定义同步逻辑；否则保留并重新核对。
- 轮内插话（包括同文重复）、已回答和跳过的提问卡、搜索期间追加变化、Earlier 与时间线跳转、IME 输入、附件/忙碌状态和
  本地化占位符显示都按行为验收，不按内部类名或英文文案写死断言。

常用本地验收入口（必须实际驱动浏览器，不能用缺浏览器后的 skipped 当通过）：

```sh
uv run --no-sync pytest -q --require-browser \
  tests/test_web_e2e.py tests/test_web_timeline.py tests/test_web_mixed_review.py \
  tests/test_web_suggestions.py tests/test_web_card_review.py tests/test_web_steer_keys.py \
  tests/test_web_steer_review.py
uv run --no-sync pytest -q tests/test_session_history.py tests/test_server.py
```

CI 变更还要重查 `workflow_call`、Windows 选择项/JUnit 的 23 项门槛（非空且无 skipped）以及手动打包分支的 `dev-app.js` 行为。
若上游原生实现已覆盖且更简洁，可退役对应的本地补丁或证明辅助；若只有上游部分覆盖，保留有证据的最小修复，不要删除断言、
隐藏警告或为了绿色而跳过测试。参与上游 PR 前另按上游贡献规则提交，本 Fork 的默认分支与 CI 不代替官方接受。
