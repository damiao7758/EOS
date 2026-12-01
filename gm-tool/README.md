# EOS GM 工具（70 级服务端）

《灵魂回响》(EOS) 70 级服务端的可视化 GM 工具。Python 3.12 + tkinter 实现，同时直连两套数据库：

- **SQL Server 2008 R2（GameDB）**：角色、物品、背包、BUFF、传送、封停、邮件，驱动 `pymssql`；
- **MySQL / MariaDB（admin_eos_api）**：网页账号、灵魂币 balance、登录 token，驱动 `PyMySQL`。

- 平台：Windows x64
- 作者：damiao

## 直接使用（预编译版）

`release/` 内为已编译好的混淆版，解压后直接双击运行，无需 Python：

| 文件 | 大小 | 说明 |
|---|---|---|
| `EOS_GM_Tool_70.exe` | 48.8 MB | Nuitka + OLLVM(Hikari) 混淆单文件，已内嵌原生核心 |
| `ITEM.txt` | 1.4 MB | 物品 ID→中文名，**必须与 exe 同目录** |
| `msvcp140r.dll` | 0.9 MB | 原生核心，已内嵌进 exe，单独保留仅供核对/二次加壳 |

首次启动较慢属正常（onefile 解压 + 控制流混淆）。

## 功能

| 页签 | 能力 |
|---|---|
| 账号角色 | 搜索/过滤账号，切换角色，刷新 |
| 发物品 / 金币 | 直接写角色背包：自动堆叠、跨扩展包分槽、装备带耐久，事务包裹失败回滚 |
| 邮件 | 加载并硬删除异常邮件（连带附件） |
| 角色 / GM / 货币 | 设置/取消 GM(builder)，增减金币与灵魂币，可同步网页 balance |
| BUFF | 增删/查看 BUFF，内置可主动施加增益字典 |
| 传送点 | 按区域 ID 开放/查看传送 |
| 封停 / 解封 | 对当前角色账号加/解限制 |
| 网页账号 | 注册、重置密码、改余额、签发长期登录 token |
| GM 命令速查 | 547 条真实 `//` 命令，双击复制 |

完整用法见 [docs/使用说明.md](docs/使用说明.md)，实现细节见 [docs/技术报告.md](docs/技术报告.md)，加固方案见 [docs/加固说明.md](docs/加固说明.md)。

## 目录结构

```
gm-tool/
├── python/                    # 界面 + 数据库层（加固版，机密逻辑调用原生核心）
│   ├── app.py                 # GUI 主程序（8 个功能页签）
│   ├── db.py                  # GameDatabase(SQLServer) / WebDatabase(MySQL)
│   ├── gamedata.py            # 物品 / BUFF / 区域静态数据
│   ├── gm_commands.py         # GM 命令速查表
│   ├── corebridge.py          # ctypes 桥接原生核心
│   ├── build_obfuscated.bat   # Nuitka + OLLVM 混淆构建脚本
│   ├── items.csv / buffs.csv / regions.csv
│   ├── ITEM.txt               # 物品 ID→中文名（外置，运行时同目录读取）
│   └── app.ico / app.png
├── rust-core/                 # 原生机密核心（Rust）
│   ├── src/lib.rs             # 凭据保管 / SHA-512 口令摘要 / 安全随机 token
│   ├── src/guard.rs           # 分层反调试
│   └── Cargo.toml
└── docs/
    ├── 使用说明.md
    ├── 技术报告.md
    └── 加固说明.md
```

## 运行

```bash
pip install -r python/requirements.txt   # pymssql, PyMySQL
# 先构建并放置原生核心（见下），再：
python python/app.py
```

`ITEM.txt` 必须与程序同目录。

## 构建

### 1) Rust 核心

```bash
cd rust-core
cargo build --release        # 产物 msvcp140r.dll（导出 ec_run）
```

把产物放到 `python/` 目录（与 `app.py` 同级）。

> 内置的数据库账号/口令与网页口令盐是该私服模板的通用默认值（`sa` / `root` + 默认口令），
> 开箱即可连本地默认库。若你的环境改过默认值，修改 `rust-core/src/lib.rs` 顶部的密文常量后重新编译：
> 对明文逐字节 XOR `0x5A` 得到密文；改盐后需同步更新 `web_hash_matches_php` 测试向量。

### 2) Python 单文件（可选混淆）

```bash
cd python
build_obfuscated.bat         # 需先装 Nuitka；OLLVM 工具链路径按本机修改
```

不使用 OLLVM 时，普通构建：

```bash
python -m nuitka --mingw64 --onefile --windows-console-mode=disable ^
  --enable-plugin=tk-inter --include-data-files="items.csv=items.csv" ^
  --include-data-files="buffs.csv=buffs.csv" --include-data-files="regions.csv=regions.csv" ^
  --include-data-files="app.png=app.png" --include-data-files="msvcp140r.dll=msvcp140r.dll" ^
  --windows-icon-from-ico=app.ico app.py
```

## 加固设计

1. **机密移入原生 DLL**：数据库默认口令、网页账号口令盐在 Rust 中 XOR 存储、运行时解码，二进制无明文；
2. **算法原生化**：网页 `hash_pass`（SHA-512 + 盐 + 去前导 0 + 大写）为 Rust 零依赖实现，含 NIST 标准向量对拍；
3. **随机源原生化**：登录 token 使用 `BCryptGenRandom`（失败回退 `SystemFunction036`），API 名混淆、PEB 遍历动态解析；
4. **分层反调试**：PEB 标志、`NtQueryInformationProcess`（DebugPort/DebugFlags/DebugObject）、`CheckRemoteDebuggerPresent`，入口/解析后/写回前三道布防，命中统一返回中性码 6；
5. **Python 层混淆**：Nuitka onefile + OLLVM(Hikari) 的 bcf / cff / sub / strcry；
6. 对外只导出一个无语义入口 `ec_run`。

## 注意

- 所有写库操作建议在角色离线或可小退刷新时进行，避免在线内存数据覆盖。
- 发物品前确认 ID 来自 `ITEM.txt`，无效 ID 会被拦截。
- 界面默认连接 `127.0.0.1`；数据库账号/口令使用模板默认值（由原生核心提供），改过默认值需重新编译核心。
- 仅用于自建服务器运维与学习，请勿用于官方服务器或获利。
