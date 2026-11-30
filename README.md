# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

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
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口（含证书导入核验）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/calibration_certificate.py  证书导入核验、版本与启用核验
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
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 发生海域、优势藻种、藻密度 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、校准项目、部署日期、启用证书号 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 校准证书 | `calibration_certificate` | 厂商校准证书（准用凭据） | 证书编号、版本号、仪器编号、校准项目、签发日期、有效期至、偏差值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起止日期 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 校准证书导入核验与设备启用

数据校准的手工登记保留不变；仪器厂商证书通过「校准证书」模块导入为设备准用凭据，
不允许走通用登记绕过核验（`POST /api/calibration_certificate` 会被拒绝）。

- 导入接口：`POST /api/calibration_certificate/import`，回执放在响应的 `receipt` 字段。
- 三要素同时核验，任一不通过即拒绝且不落库：
  - 仪器编号必须与设备部署中的设备编号逐字一致，禁止按设备类型代用；
  - 校准项目必须与该设备登记的校准项目一致；
  - 签发有效期（签发日期不晚于有效期至），已过期证书可登记为待核但不能核验为可用。
- 同一证书编号 + 仪器编号的补发证书按版本号递增，旧登记全部保留；
  偏差值不同的新版本进入「待核」并标记 `需补核`，回执与列表明确当前待核/当前可用版本。
- 证书动作「核验通过」后新版本成为当前可用，同序列旧可用版本自动转「已失效」（登记保留）。
- 设备「标记运行」（`POST /api/equipment_deploy/{id}/actions`，可带 `certificate_no`）必须满足：
  证书仪器编号与本设备一致、状态为可用、有效期覆盖设备的部署日期；通过后设备记录落库
  `启用证书号`、`启用证书版本` 和核验说明，回执给出实际使用版本及是否需补核。
- 已过期证书、其他仪器持有的同号证书都不能替当前仪器通过启用核验。
