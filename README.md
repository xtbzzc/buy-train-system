此系统仅限学术交流使用，可以应付课程作业使用。
# 铁路畅行 · 火车票订票系统

一个可以在手机浏览器里直接使用的火车票订票系统，基于 **Flask + MySQL 8.0**。
前端不依赖任何 CDN 与前端框架，断网环境也能正常显示；余票扣减、支付、退票全部在数据库事务中完成。

> 课程设计项目，用于学习 B/S 开发与数据库设计，**不涉及真实购票与支付**。

---

## 一键启动

> 前提：已安装 **Python 3.14** 和 **MySQL 8.0**（并已启动服务）。

**Windows**：双击 `start.bat`

**Linux / macOS**：

```bash
chmod +x start.sh
./start.sh
```

脚本会自动完成下面五步，全程无需手动改代码：

1. 检查并创建虚拟环境 `venv`
2. 安装 `requirements.txt` 中的依赖（已安装则跳过）
3. 读取 `.env`；首次运行会自动生成模板并提示填写数据库口令
4. 连接 MySQL，**数据库或数据表不存在时自动建库、建表并写入演示数据**
5. 启动服务，浏览器打开 <http://127.0.0.1:5000>

常用参数：

| 命令 | 作用 |
| --- | --- |
| `python bootstrap.py` | 准备环境并启动 |
| `python bootstrap.py --prepare-only` | 只准备环境，不启动 |
| `python bootstrap.py --reset` | 强制重建数据库（**会清空数据**） |

MySQL 没启动、口令不对时，脚本会直接告诉你原因和启动命令，不会只抛一个连接异常。

---

## 配置说明

所有敏感配置放在项目根目录的 `.env`（已加入 `.gitignore`，不会提交）：

```ini
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=你的MySQL口令
DB_NAME=train_ticket

# Flask 会话密钥，部署到公网前务必改成随机字符串
SECRET_KEY=change_me_to_a_random_string

HOST=0.0.0.0
PORT=5000
```

- 首次运行 `bootstrap.py` 会由 `.env.example` 自动生成 `.env`
- **环境变量优先级高于 `.env`**，服务器上可直接注入，不必改文件
- 换机器部署只需复制项目 + 填 `.env`，其余交给脚本

---

## 手动启动（不使用一键脚本）

```bash
# 1. 建库建表并写入演示数据（会清空已有数据）
python init_db.py

# 2. 安装依赖
python -m venv venv
venv\Scripts\activate          # Windows
source venv/bin/activate         # Linux / macOS
pip install -r requirements.txt

# 3. 启动
python wsgi.py                   # 生产模式（waitress），默认 5000 端口
python run_app.py                # 开发模式
```

健康检查：`GET /healthz` 返回 `{"service":"train-ticket","status":"ok"}`。

### 演示账号

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 管理员 | `admin` | `admin123` |
| 乘客 | `zhangsan` | `123456` |

---

## 功能

**乘客端**

- 注册 / 登录（PBKDF2 口令哈希，登录失败锁定）
- 查票：按出发站、到达站、日期查询，支持任意经停站上下车（区间票），同城多站与环线同站
- 筛选排序：只看动车 / 只看绿皮 / 只看有票；按耗时、发时、价格排序
- 车次详情：各席别票价余票；点车次号在卡片内展开经停（出发 / 到达标记、到发时刻、停车时间）
- 中转换乘：同站、同城、同车换乘，可分页浏览全部方案
- 联程下单：两程一次下单、一次支付、两张票，可分别退票
- 选座下单：实名校验、随机分配座位、可选静音车厢
- 支付与超时：余额模拟支付，15 分钟未支付自动取消并回补库存
- 退票 / 改签 / 候补：按开车前时长阶梯计手续费，候补按提交顺序兑现
- 个人中心：实名信息、常用乘车人、充值、界面版本切换（正常 / 关怀大字 / 外籍英文）

**管理员端（`/admin`）**

- 车次、车站、经停、席别与开行日期维护
- 全量订单查询，代为退票、改签
- 统计报表：按日期、车次、席别统计售票量、上座率、候补兑现率
- 操作审计日志

---

## 技术栈

| 层次 | 选型 |
| --- | --- |
| 后端 | Python 3.9+、Flask 3.1、waitress（生产）/ gunicorn |
| 数据库 | MySQL 8.0（InnoDB、utf8mb4） |
| 数据访问 | PyMySQL，手写 SQL + 统一事务封装 |
| 前端 | Jinja2 模板 + 原生 JavaScript + 自研 CSS（无框架、无 CDN） |
| 部署 | waitress / gunicorn，支持 Windows 计划任务或 Linux systemd |

---

## 目录结构

```
bootstrap.py       一键启动：环境自检、建库建表、启动服务
start.bat          Windows 一键启动（双击）
start.sh           Linux / macOS 一键启动
app.py             应用工厂：注册蓝图、模板过滤器、全局上下文
config.py          读取 .env，集中管理数据库与业务常量
db.py              线程级连接复用、query/execute 封装、事务
wsgi.py            生产入口（waitress）
run_app.py         开发入口
init_db.py         建库建表 + 演示数据
utils.py           座位分配、金额与历时格式化、区间票价折算
price_book.py      区间票价真值表：抓取、缓存与查询
station_i18n.py    站名拼音检索（外籍版搜索用）
i18n.py            外籍版英文文案替换
waitlist_service.py 候补排队与兑现
cache.py           进程内缓存与并发闸门
audit.py           操作审计
voice.py           语音识别（本地 Whisper）
ai_service.py      AI 行程规划
routes/            蓝图：main / orders / auth / admin / transfer / waitlist / passengers / voice / ai
templates/         Jinja2 模板
static/            样式、脚本、图标
sql/               建库、约束与迁移脚本
tests/             测试脚本与语音样例
```

---

## 数据说明

车站、车次、经停与票价来自 12306 公开接口，由下列脚本导入，仓库不附带这些数据：

- `import_real_data.py` —— 车站与车次经停
- `import_full.py` —— 批量导入
- `crawl_exec_price.py` / `update_12306_price.py` —— 区间执行票价
- `seed_prices.py` —— 生成初始票价

接口有频率限制，请勿高频请求，仅用于学习研究。

---

## 说明与限制

- 支付为账户余额模拟，未接入真实支付渠道。
- AI 行程规划需要在 `ai_settings` 表中配置模型服务地址与凭据。
- 语音识别人工智能部分依赖本地 Whisper 模型，未随仓库提供。
- 部署到公网前请务必修改 `.env` 中的 `SECRET_KEY` 与数据库口令，并关闭调试输出。

---

## 许可证

本项目仅用于课程学习与技术交流。
