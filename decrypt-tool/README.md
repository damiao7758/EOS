# EOS 客户端文件加解密工具

《灵魂回响》(EOS) 客户端资源文件的加解密与文本汉化工具。图形界面，支持批量处理 `.u` 资源包与 `.int/.ini` 配置文件，可导出名称表 CSV、改完再回填加密。

- 语言：Python 3（tkinter）+ Rust（核心）
- 平台：Windows x64
- 作者：damiao

## 功能

| 功能 | 说明 |
|---|---|
| 加密 / 解密 | 按固定分块加解密，任意长度无损往返；加密产物带 `.enc` 后缀 |
| 自动处理 | 自动识别当前是加密还是明文，选对方向最省事 |
| 解析为 CSV | 解密后的 `.u` 资源包 → 导出名称/文本表，便于用 Excel 查看 |
| CSV 回填 + 加密 | 改好的 CSV 写回 `.u`，重新生成客户端可用的加密文件，全程自检 |
| 拖拽 / 批量 | 支持多文件、文件夹拖入，进度条显示总体与单文件进度 |

详细使用说明见 [python/加解密工具说明.md](python/加解密工具说明.md)。

## 目录结构

```
decrypt-tool/
├── python/                    # 原始 Python 版本（自包含，可直接运行）
│   ├── EOS加解密工具.pyw        # GUI 主程序（双击运行）
│   ├── eos_crypto.py          # 加解密核心（ctypes 调用 Windows CryptoAPI）
│   ├── u_package.py           # .u 资源包解析
│   ├── u_patch.py             # 名称表定位与安全回填
│   ├── icon_data.py           # 内嵌图标数据
│   ├── 自测_加解密往返.py         # 往返自测脚本
│   └── 加解密工具说明.md
├── rust-core/                 # 加固版原生产物（Rust，可选）
│   ├── src/                   # lib / core / crypto / package / csvio / obf / guard / capi / ffi
│   ├── tests/                 # 端到端夹具测试（需自行生成夹具）
│   ├── leak_tokens.txt        # 产物明文泄露扫描的敏感项清单
│   └── Cargo.toml
└── fixtures/
    └── make_fixtures.py       # 夹具生成脚本（不含游戏资源）
```

## 直接使用（预编译版）

`release/` 内为已编译好的单文件程序，双击即可运行，无需 Python 环境：

| 文件 | 大小 | 说明 |
|---|---|---|
| `EOS加解密工具.exe` | 7.2 MB | Nuitka onefile，随包携带 `ecq.dll` |
| `ecq.dll` | 1.2 MB | Rust 加固核心，已随 exe 打包；单独保留仅供核对/二次加壳。界面默认使用 Python 内置实现 |

## 运行（Python 版）

```bash
pip install tkinterdnd2        # 可选，用于拖拽；不装也能用“添加文件”
python python/EOS加解密工具.pyw
```

`python/` 目录下的文件需保持在同一目录，不要单独拷走 `.pyw`。

## 构建（Rust 核心，可选）

```bash
cd rust-core
cargo build --release           # 产物：target/release/ecq.dll（导出 ec_run）
```

- 默认开启温和用户态反调试（`anti-debug`）；本地排错可 `--no-default-features` 关闭。
- 需要单步时序检测时 `--features anti-timing`（默认关闭，避免慢机器误伤）。

Rust 端与 Python 端算法等价，`cargo test` 可验证（端到端夹具需先运行 `fixtures/make_fixtures.py`，仓库不附带游戏资源）。

## 加固设计

`python/` 是自包含的原始版本；`rust-core/` 是同一算法的原生加固实现，可编成 `ecq.dll` 供替换：

- 敏感常量（魔数、盐、异或值、密钥容器名、提供程序名）静态 XOR 存储，运行时解码；
- 解码函数 `#[inline(never)]` + `std::hint::black_box`，防止编译期折叠回明文；
- LTO + 单 codegen-unit + `strip`，只导出一个无语义入口 `ec_run`；
- 内置分层反调试（PEB / `NtQueryInformationProcess` / `CheckRemoteDebuggerPresent`，API 名同样混淆），命中返回中性错误码，不弹窗、不破坏数据。

## 注意

- 所有输出均为**新文件**，不会覆盖或删除原始文件。
- 本工具用于个人学习与私服资源汉化；游戏资源版权归原厂所有，请勿用于商业分发。
