# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## R7 历史报告号迁移切换窗口

归档库迁移历史报告号时，存量归档逐步绑定当时实际使用的报告版本；旧客户端继续按报告号
查原档案，新版确认后回滚旧接口仍能查到具体原件。该能力是一套独立的迁移切换子系统：

- 后端领域逻辑：`backend/app/services/archive_migration.py`
- 场景种子数据：`backend/app/scenario_r7.py`（由 `app/seed.py` 挂载到 `archive_cutover` 模块，
  并向 `data_archive` / `survey_report` / `quality_check` 写入 R7 旧客户端镜像行）
- 路由：`backend/app/routers/migration.py`（在 `app/routers/__init__.py` 中先于通用资源路由注册）
- 前端窗口：`frontend/src/views/ArchiveMigrationView.vue`，侧边导航「R7迁移切换窗口」，
  路由 `/migration-cutover`；API 封装 `frontend/src/api/archive-migration.ts`

### 预置 R7 场景（全新启动即可见）

| 对象 | 编号 | 初始状态 / 说明 |
| --- | --- | --- |
| 旧版版本 | `R7-V0-2008` | 已归档，图纸含 `R7-图-01/02/03` |
| 旧版版本 | `R7-V1-2015` | 已归档，图纸 `R7-图-01~05、R7-图-08` |
| 新版版本 | `R7-V2-2026` | 签审中（审定环节），图纸 `R7-图-01~07`，新增 `R7-图-06/07` |
| 旧备份包（可确认来源） | `BK-R7-2015-01` | 已确认绑定 `R7-V1-2015`，回执 `HZ-R7-2015-007`，原借阅号 `JY-R7-2015-001` |
| 旧备份包（待补证） | `BK-R7-2015-02` | 待核；旧回执 `OLD-RC-R7-2015-02` 记载原图号 `R7-图-08`；原借阅号 `JY-R7-2015-021` |
| 旧备份包（验收包） | `BK-R7-2015-03` | 同号无法确证出处，始终待核；原借阅号 `JY-R7-2015-033` |

关键规则：库管补交的原始图纸编号必须**恰好归属一个已记录归档版本且未被其他备份占用**
才允许补确认（`R7-图-03` 同时归属 V0/V1 会被拒绝；`R7-图-08` 唯一归属 V1 可通过）；
补确认后用原借阅号对照接出实际备份；其他同号待核材料（`BK-R7-2015-03`）保持待核，
绝不默认指向当前 `R7-V2-2026`。

### 接口一览

新切换窗口接口（动作类接口业务失败仍返回 HTTP 200 + `{ok:false,code,message}`，
资源不存在返回 404）：

```text
GET  /api/migration/window?report_no=R7                 同窗口聚合（旧备份+新版本+回执+事件+统计）
GET  /api/migration/interface/status                    当前接口模式 legacy/cutover/new
POST /api/migration/interface/switch   {mode|target}    切换模式（支持“恢复旧接口”等中文别名）
POST /api/migration/rollback                            恢复旧接口（回滚）
GET  /api/migration/versions[/{ref}]                    已记录归档版本
GET  /api/migration/backups[?report_no=&verify_status=]
GET  /api/migration/backups/{ref}                       ref 可为 id / 备份编号 / 原借阅号
POST /api/migration/backups/{ref}/supplement            {drawing_no, operator} 补交图号并唯一校验补确认
POST /api/migration/backups/{ref}/retrieve              {borrow_no, operator} 原借阅号对照接出
POST /api/migration/backups/{ref}/actions               {action, ...} 中文动作分派
GET  /api/migration/receipts[/{ref}]                    归档回执
POST /api/migration/reports/R7/archive                  {operator} 新窗口确认归档明确版本（幂等出回执）
```

旧客户端兼容接口（只读查询不改变待核状态；与既有 `/api/data_archive` 镜像同一份事实）：

```text
GET /api/legacy/archive/by-report/R7                    旧客户端按报告号查全部原档案（含回滚后的新归档）
GET /api/legacy/archive/backups/BK-R7-2015-03          旧接口查备份详情（重复刷新仍为待核）
GET /api/legacy/archive/receipts/HZ-R7-2015-007        从归档回执读取实际关联的历史图纸
GET /api/legacy/archive/borrow/JY-R7-2015-021           按原借阅号对照查询备份
GET /api/data_archive?keyword=R7                        原有通用旧接口同样可查 R7 镜像行
```

每次写操作在单个 sqlite 事务内更新迁移聚合文档并同步 `data_archive` 镜像，因此切换/回滚
恢复旧接口后，升级期间已成功答复的归档仍可按报告号或回执查到具体图纸与材料明细。

### 场景验收脚本

`scripts/verify_r7_scenario.py` 仅用 Python 标准库，按任务叙事顺序执行 60+ 项断言
（先旧接口查验收包并刷新仍待核 → 读可确认回执历史图纸 → 唯一性拒绝分支 → 补交唯一图号
补确认 → 原借阅号接出 → 新 R7 归档出回执 → 回滚后新旧旧接口核对原件）：

```bash
# 先启动后端（默认 127.0.0.1:8000）
cd backend && ./run.sh
# 另开终端
BASE_URL=http://127.0.0.1:8000 python3 ../scripts/verify_r7_scenario.py
```

