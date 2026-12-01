# EOS 修复开放外网工具

给《灵魂回响》(EOS) 服务端 `SBServer.exe` 打补丁，让服务端向 WorldListServer 宣告**公网 IP**，解决外网玩家在选服后无法进入游戏（卡 11000 端口）的问题。

- 语言：Python 3（tkinter）+ Rust（核心）
- 平台：Windows x64
- 作者：damiao

## 原理

服务端启动时会把自己的监听地址注册到 WorldListServer，客户端据此连接 11000 端口。默认它上报的是内网地址，外网客户端连不上。

工具对 `SBServer.exe` 做两处最小修改（另存为新文件，不动原文件）：

1. 把构造宣告地址的指令改为直接写入指定公网 IP；
2. 取消后续用网卡地址覆盖该值的逻辑。

打完补丁后，WorldListServer 日志应显示 `Address[公网IP:11000]`。

## 目录结构

```
repair-tool/
├── python/
│   └── EOS修复开放外网工具.py    # GUI（不含任何偏移/签名，全部调用原生核心）
├── rust-core/
│   ├── src/lib.rs              # 补丁核心：校验 → 改写 → 原子另存
│   ├── src/guard.rs            # 分层反调试
│   ├── src/main.rs             # 命令行冒烟入口（--features cli）
│   ├── python_binding/eos_native.py
│   ├── tests/                  # ctypes 端到端与反调试触发验证
│   └── Cargo.toml
├── release/                    # 预编译 exe + dll
└── docs/
    └── 灵魂回响外网架设补充说明.md   # 完整的外网架设步骤（改 json、放行端口等）
```

## 直接使用（预编译版）

`release/` 内为已编译好的单文件程序，双击即可运行，无需 Python 环境：

| 文件 | 大小 | 说明 |
|---|---|---|
| `EOS修复开放外网工具.exe` | 6.8 MB | Nuitka onefile，内嵌 Rust 核心与反调试 |
| `eos_core.dll` | 0.9 MB | Rust 核心，已内嵌进 exe，单独保留仅供核对/二次加壳 |

## 使用

```bash
pip install tkinterdnd2        # 可选，拖拽支持
python python/EOS修复开放外网工具.py
```

选择 `SBServer.exe`、填写公网 IP、点击修复，会在同目录生成 `SBServer_repair.exe`。把原 `SBServer.exe` 备份后替换即可。

外网架设的完整步骤（配置文件里的 `listen_address`、`url`、端口放行）见 [docs/灵魂回响外网架设补充说明.md](docs/灵魂回响外网架设补充说明.md)。

## 构建核心

```bash
cd rust-core
cargo build --release          # 产物 eos_core.dll，与 Python 脚本同目录
cargo test                     # 等价性单测
```

- 默认开启温和用户态反调试（`anti-debug`），本地排障可 `--no-default-features`。
- 单步时序检测需 `--features anti-timing`（默认关闭）。
- 命令行试跑：`cargo run --features cli -- SBServer.exe 101.42.168.230`

## 安全校验

补丁前会做多重校验，任一不通过即中止且**不产生任何修改**：

- 文件长度下限；
- 两个 bind/listen 守卫点必须为 `FF 15`；
- A/B 两处原始指令签名必须匹配，或已处于可再次修补的状态（支持换 IP 重复处理）；
- 校验全部通过后才写临时文件并原子 rename，原文件永不改动。

## 加固设计

- 偏移、指令签名、输出后缀等敏感常量全部 XOR 存储、运行时解码；
- 核心不包含任何中文提示或作者信息，只返回稳定错误码，文案留在界面层；
- 只导出无语义入口 `ec_run`；
- 内置分层反调试（PEB / `NtQueryInformationProcess` / `CheckRemoteDebuggerPresent`），入口、参数解析后、写盘前三道布防，命中返回中性错误码 6。

## 注意

- 仅适用于对应版本的 `SBServer.exe`；版本不符会明确提示并中止。
- 本工具仅修改 IP 宣告逻辑，不包含任何破解或绕过授权功能。
- 请在自己拥有/有权管理服务端上使用。
