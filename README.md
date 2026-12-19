# Moect 2.0.0 · Linux x86_64

支持连接运行中的 Linux 版微信 4.x，也支持本地已解密的 4.x 备份、演示模式、会话预览、导出和只读 MCP。数据目录结构和使用方法见 [Linux 使用说明](Linux使用说明.txt)。

## 在 Linux 桌面运行源码

使用普通用户、Python 3.12 和 venv。安装依赖需要 C 编译器和 Python 开发头文件。桌面库依赖见 [scripts/control](scripts/control)。源码包带有已构建的 ui-qce，直接运行无需安装 Node.js。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r dependencies.txt
.venv/bin/python app.py --demo
```

常规启动时去掉 `--demo`。如需单独存储测试设置，可加 `--data-dir` 并指定独立目录。只读 MCP 的源码入口是 `mcp_server.py`。

## 连接运行中的 Linux 微信

Linux 默认的 `kernel.yama.ptrace_scope=1` 不允许普通进程读取其它进程的 `/proc/<pid>/mem`。Moect 会先尝试直接读取；被拒绝时自动调用只读扫描助手 `linux_helper/moect_memscan`（只授予 `cap_sys_ptrace`）：

```sh
mkdir -p linux_helper
gcc -O2 -Wall -Wextra -o linux_helper/moect_memscan scripts/moect_memscan.c
sudo setcap cap_sys_ptrace+ep linux_helper/moect_memscan
```

助手只读取微信主进程的可写内存映射，输出匹配 `x'<64~192 hex>'` 的候选字面量，由 Moect 用数据库第一页 HMAC-SHA512 校验；它不会修改微信进程内存，密钥只写入用户数据目录。没有助手时也可以用管理员权限运行 Moect，或临时允许同用户进程读取内存。

扫描不依赖特定版本的对象偏移：Linux 版微信主程序中仍存在 `com.Tencent.WCDB.Config.Cipher` 字符串与和 Windows 相同的 32 字节 XOR 掩码，因此只需扫描明文/掩码 XOR 后的 `x'<key><salt>'` 字面量并做 HMAC 校验。当前在 Linux 微信 4.1.13.23 上验证；微信更新后若加密布局变化，候选校验会失败并提示无法取得凭据。

已知限制：Linux 版尚未移植 `.dat` 图片的账号 AES 密钥扫描（加密图片按缺失/未解密降级，原始文件保留），暂不支持“恢复图片读取”和“刷新资源快照”。

## 修改界面

推荐 Node.js 22.12 及以上的 LTS 版本。在源码根目录执行以下命令以重新生成 ui-qce。导出 HTML 的模板位于 ui 目录。

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

## 检查

```sh
.venv/bin/python -m unittest tests.test_core tests.test_linux_backend tests.test_linux_key tests.test_mcp_server
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python -m unittest discover -s tests
```

完整测试需要将 Node.js 放在 PATH 中。更新测试使用模拟的 GitHub 响应。程序中的版本检查位于 core/online.py，左下角的更新弹窗由 frontend/src/OnlineCenter.tsx 控制。更新按钮打开 Moect 的 GitHub 正式发布页。

## 成品目录

安装版的应用目录为 `/opt/moect`，便携版的应用目录为解压后的顶层目录。目录下的 app 存放桌面应用和已构建界面，runtime 存放独立的 CPython 3.12、Qt 和相关依赖。依赖版本见 dependencies.txt 与 THIRD_PARTY_LICENSES/Linux-runtime.txt。能力助手二进制需在构建 Linux 安装包时编译并设置 `cap_sys_ptrace`；仓库不提交编译产物。

两个原生入口均由 scripts/launcher.c 编译。应分别放置名为 Moect、MoectMCP 的可执行文件，程序根据实际文件名选择对应入口。安装版的两个系统快捷命令分别指向这两个文件。
