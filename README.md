# 灵魂回响 (EOS) 工具集

《灵魂回响》(EOS) 私服相关的三个自用工具，均采用 **Python 界面 + Rust 原生核心** 的分层架构：

- **GM 工具 / 修复工具**：业务逻辑全部下沉到加混淆、带反调试的原生 DLL，Python 只做界面与错误码映射，由 ctypes 调用；
- **加解密工具**：Python 版保留完整算法、可独立运行；另附一份等价的 Rust 加固核心（`ecq.dll`），供追求更强防护时替换使用。

作者：damiao　|　Copyright (C) 2026 damiao　|　License: GPL-3.0

> 仅用于个人学习、私服架设与资源汉化。游戏资源与商标版权归原厂所有，请勿用于官方服务器或未经授权的用途。

## 工具一览

| 目录 | 工具 | Python | Rust 核心 | 说明 |
|---|---|---|---|---|
| [decrypt-tool](decrypt-tool/) | EOS 客户端文件加解密工具 | tkinter GUI | `ecq`（可选） | `.u` 资源包 / `.int` 配置的加解密、名称表导出与回填 |
| [gm-tool](gm-tool/) | EOS GM 工具（70 级） | tkinter GUI | `msvcp140r` | 角色/背包/邮件/BUFF/传送/封停/网页账号，直连 SQL Server + MySQL |
| [repair-tool](repair-tool/) | EOS 修复开放外网工具 | tkinter GUI | `eos_core` | 给 `SBServer.exe` 打补丁，把宣告地址改为公网 IP |

## 目录结构

```
EOS_MD/
├── README.md
├── LICENSE              # GNU GPL v3.0
├── SHA256SUMS.txt       # 预编译产物校验值
├── .gitignore
├── decrypt-tool/
│   ├── python/          # 原始 Python 源码（自包含可运行）
│   ├── rust-core/       # Rust 加固核心（可选）
│   ├── fixtures/        # 夹具生成脚本（不含游戏资源）
│   ├── release/         # 预编译 exe + dll
│   └── README.md
├── gm-tool/
│   ├── python/          # 界面 + 数据库层 + 桥接
│   ├── rust-core/       # 凭据 / 口令摘要 / 随机令牌 / 反调试
│   ├── docs/            # 使用说明、技术报告、加固说明
│   ├── release/         # 预编译 exe + dll + ITEM.txt
│   └── README.md
└── repair-tool/
    ├── python/          # 界面（零补丁逻辑）
    ├── rust-core/       # 补丁核心 + 反调试 + 测试
    ├── docs/            # 外网架设说明
    ├── release/         # 预编译 exe + dll
    └── README.md
```

## 共同的加固架构

适用于 GM 工具与修复工具（加解密工具另有自包含的 Python 版）：

```
┌────────────────────────────┐
│  Python（tkinter 界面）      │  文案、布局、拖拽、错误码映射
│  不承载偏移/签名/凭据        │
└────────────┬───────────────┘
             │ ctypes，只调用 ec_run
┌────────────▼───────────────┐
│  Rust 原生核心 (.dll)        │  真正的业务逻辑
│  敏感常量 XOR + 运行时解码    │
│  LTO / strip / 单次 codegen  │
│  分层反调试 + 单点无语义导出    │
└────────────────────────────┘
```

加解密工具的 Python 版因需自包含可运行，其 `eos_crypto.py` 保留算法常量与 CryptoAPI 调用；
其 Rust 核心是同一算法的加固实现，常量同样 XOR 存储。

要点：

1. **机密逻辑下沉**（GM / 修复工具）：偏移、字节签名、口令盐等全部在 Rust 内，以密文形式存在，运行时解码；解码函数禁止内联并用 `black_box` 阻止编译期折叠。
2. **单一无语义导出**：每个 DLL 只导出 `ec_run`，没有业务命名可供定位。
3. **分层反调试**：GS 段读 PEB（`BeingDebugged` / `NtGlobalFlag`）、动态解析 `NtQueryInformationProcess`（DebugPort / DebugFlags / DebugObject）与 `CheckRemoteDebuggerPresent`；这些 API 名同样 XOR 混淆，模块基址靠遍历 PEB→Ldr、导出地址靠手解析导出表取得，导入表中不出现反调试 API。
4. **多点布防**：入口、参数解析后、写回/写盘前各检一次，命中统一返回中性错误码 `6`，不弹窗、不说明原因、不破坏数据。
5. **默认不反虚拟机**：真实用户可能就在云服务器里运行，避免误伤。
6. **可选 OLLVM**：GM 工具提供 Nuitka + Hikari(bcf/cff/sub/strcry) 构建脚本。

需要说明的是，用户态反调试可被 ScyllaHide/TitanHide 之类的工具绕过，它的作用是抬高逆向门槛，而不是绝对防护。

## 环境要求

- Windows x64
- Python 3.12（GUI 依赖 `tkinter`；拖拽可选 `tkinterdnd2`）
- Rust stable（构建核心；无 MSVC 时可用 `x86_64-pc-windows-gnu` 工具链）
- GM 工具另需 `pymssql`、`PyMySQL`

各工具的依赖与构建命令见子目录 README。

## 下载

不想碰源码的话，直接去 [**Releases**](https://github.com/damiao7758/EOS/releases/latest) 下载（均为单文件，双击即用，无需 Python 环境）：

| 下载 | 大小 | 对应源码 |
|---|---|---|
| [EOS_GM_Tool_70.exe](https://github.com/damiao7758/EOS/releases/latest/download/EOS_GM_Tool_70.exe) | 48.8 MB | `gm-tool/release/EOS_GM_Tool_70.exe` |
| [ITEM.txt](https://github.com/damiao7758/EOS/releases/latest/download/ITEM.txt) | 1.4 MB | `gm-tool/release/ITEM.txt`（**必须与 GM exe 同目录**） |
| [EOS_Decrypt_Tool.exe](https://github.com/damiao7758/EOS/releases/latest/download/EOS_Decrypt_Tool.exe) | 7.2 MB | `decrypt-tool/release/EOS加解密工具.exe` |
| [EOS_Repair_Tool.exe](https://github.com/damiao7758/EOS/releases/latest/download/EOS_Repair_Tool.exe) | 6.8 MB | `repair-tool/release/EOS修复开放外网工具.exe` |

> Release 附件用了纯 ASCII 文件名（`EOS_Decrypt_Tool.exe` / `EOS_Repair_Tool.exe`），
> 因为 GitHub 上传接口对中文附件名的处理不稳定；文件内容与 `release/` 下的中文名产物完全一致。

## 预编译产物

三个工具均已编译好，放在各自目录的 `release/` 下，解压即可直接运行，无需 Python 环境：

| 产物 | 大小 | 说明 |
|---|---|---|
| `decrypt-tool/release/EOS加解密工具.exe` | 7.2 MB | Nuitka 单文件，随包携带 Rust 核心 `ecq.dll` |
| `gm-tool/release/EOS_GM_Tool_70.exe` | 48.8 MB | Nuitka + OLLVM 混淆单文件，内嵌 `msvcp140r.dll` |
| `gm-tool/release/ITEM.txt` | 1.4 MB | GM 工具必需外置数据，须与 exe 同目录 |
| `repair-tool/release/EOS修复开放外网工具.exe` | 6.8 MB | Nuitka 单文件，内嵌 `eos_core.dll` |

`release/` 中的 `.dll` 均已打包在对应 exe 内，单独保留仅供核对与二次加壳使用；分发时只需 exe（GM 另需 `ITEM.txt`）。
加解密工具的界面默认走 Python 内置实现，`ecq.dll` 为等价的 Rust 加固核心，供需要时替换。

校验值见 [SHA256SUMS.txt](SHA256SUMS.txt)。

> 单文件 exe 采用自解压运行，首次启动较慢属正常；若被 Windows SmartScreen 或杀软拦截，
> 这是因为自解压 + 反调试触发了启发式规则，可自行添加信任或改用源码运行。

## 数据库与凭据说明

- GM 工具内置的数据库账号/口令与网页口令盐，是该私服模板的通用默认值，按原样保留，开箱即可连默认环境的本地库；
- 若你的服务器改过默认值，修改 `gm-tool/rust-core/src/lib.rs` 顶部的密文常量后重新编译
  （明文逐字节 XOR `0x5A`；改盐后需同步更新 `web_hash_matches_php` 测试向量）；
- Python 界面默认只填 `127.0.0.1`，不预置远程地址；
- 对外发布的测试用地址均为已公开的示例地址。

`.gitignore` 已排除 `target/`、`__pycache__/`、构建中间目录与夹具，但**保留** `*/release/` 下的预编译 exe/dll。

## 免责声明

本项目仅供学习交流与自建服务器运维使用。请勿用于：
- 官方服务器或任何未经授权的服务器；
- 侵犯游戏厂商合法权益的用途。

因使用本工具产生的一切后果由使用者自行承担。

## 许可证

代码部分以 **GNU General Public License v3.0** 发布，全文见 [LICENSE](LICENSE)。

分发或修改本项目的二进制/源码时，必须保留版权声明与许可证，并以相同许可证开放对应源码。
商业分发本身不禁止，但不得在上述 GPL 条款之外附加限制，也不得去除作者署名。

游戏资源、商标及名称表的权利仍归原厂所有，不因本许可证而改变。
