# 航标巡检调度中心

接收巡检任务请求，分配可过期的航道巡检租约并核对完成回执与设备状态上报。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/CounterView.vue        柜台领用凭据办理台
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/counter.py   柜台签出/实际交出/凭据回查
│   ├── app/services/base.py     共享动作规则与动作首办台账骨架
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   └── app/store.py          sqlite 持久化仓库、跨模块事务与动作台账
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
| 航标登记 | `beacon` | 航标 | 航标编号、航标类型、安装位置 |
| 航段划分 | `waterway` | 航段 | 航段名称、起点坐标、终点坐标 |
| 巡检路线 | `route` | 巡检路线 | 路线名称、包含航段、巡检周期 |
| 巡检排期 | `schedule` | 巡检排期 | 计划日期、巡检路线、船员班组 |
| 船员档案 | `crew` | 船员 | 船员姓名、技术等级、证书编号 |
| 巡检报告 | `inspection` | 巡检报告 | 报告日期、巡检路线、巡检结果 |
| 维修记录 | `maintenance` | 维修记录 | 维修日期、维修内容、更换部件 |
| 故障上报 | `fault` | 故障上报 | 故障时间、故障现象、影响范围 |
| 备件管理 | `sparepart` | 备件 | 备件名称、规格型号、现有数量 |
| 气象记录 | `weather` | 气象记录 | 记录日期、风速风向、浪高等级 |
| 船舶轨迹 | `vessel` | 船舶轨迹 | 船舶名称、轨迹时间、途经航段 |
| 航行通告 | `notice` | 航行通告 | 通告编号、发布单位、发布时间 |
| 灯光检测 | `light` | 灯光检测 | 检测日期、光强读数、闪烁频率 |
| 电源状态 | `power` | 电源状态 | 航标编号、电池电压、太阳能板功率 |
| 信号测试 | `signal` | 信号测试 | 测试时间、信号频率、信号强度 |
| 浮标定位 | `position` | 浮标定位 | 浮标编号、当前经度、当前纬度 |
| 塔台巡检 | `tower` | 塔台巡检 | 塔台编号、结构评估、防腐状态 |
| 电池日志 | `battery` | 电池日志 | 电池编号、安装日期、预期寿命 |
| 太阳能板 | `panel` | 太阳能板 | 板体编号、额定功率、清洁日期 |
| 通信检查 | `commcheck` | 通信检查 | 检查时间、通信设备、信号质量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 共用动作规则与动作首办台账

巡检报告、维修记录等模块原本各自重复一遍“查找记录 → 解析动作 → 写入终态”，
现统一收拢到 `app/services/base.py`，领域差异只通过 `_before_status_write` /
`_after_status_write` 钩子保留：

1. 查找记录：查无此记录仍返回原文案失败；
2. 解析动作：动作不在 `ACTION_RULES` 内仍返回原文案失败；
3. 前置校验与领域副作用：各模块在钩子里实现（如巡检的异常项数解析、维修的备件消耗）；
4. 写入终态：统一写 `status/pending/abnormal`，回执仍为 `{ ok, message, entry }`。

同一动作重送只回查首办结果（`store.action_ledger` 表，按 `模块+记录+动作` 唯一），
不重复执行副作用；首办失败（返回失败或抛错）不入台账，可修正后重试。
确认与撤回的生效事实可经 `GET /api/{module}/{id}/receipts` 各自回查。
共用规则不改变原动作的输入、回执字段与各模块领域校验，例如巡检报告
`异常项数` 非数字时仍按原方式返回 500。

## 工器具领用与柜台凭据

- 工作台领用单（`toollending`）：维修班消费维修「确认维修」首办回执获得领用资格；
  另一班可申请同一套，但同一套在交回前只有一张生效单，重复领取被拦截。
- 实际交出（柜台）与工作台关单分属两个终端、分开办理：
  - 工作台 `工作台放行` 留下放行凭据；
  - 柜台 `POST /api/counter/sign-out` 签出可独立回查的凭据（可凭放行凭据，
    也可仅凭待接的原确认独立签出）；
  - 柜台 `POST /api/counter/slips/{id}/hand-over` 登记实际签收；
  - 工作台随后 `登记实领` 补登迟到的实领结果，与当前待办分开，不推进关单。
- 终端掉电重启后数据随 sqlite 保留：已实际交出的凭据不注销，领班可按原单
  `办理交回`；维修撤回时未实领的单据置「已取消」并关闭领用资格、凭据作废，
  已实领的单据转「待交回」，交回前同一套不能再发给另一班。
