# Moect 2.2.0 · Linux x86_64

支持本地已解密的 4.x 备份、演示模式、会话预览、导出和 MCP 聊天记录查询。数据目录结构和使用方法见 [Linux 使用说明](Linux使用说明.txt)。

## 在 Linux 桌面运行源码

使用普通用户、Python 3.12 和 venv。安装依赖需要 C 编译器和 Python 开发头文件。桌面库依赖见 [scripts/control](scripts/control)。源码包带有已构建的 ui-qce，直接运行无需安装 Node.js。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r dependencies.txt
.venv/bin/python app.py --demo
```

常规启动时去掉 `--demo`。如需单独存储测试设置，可加 `--data-dir` 并指定独立目录。MCP 的源码入口是 `mcp_server.py`。

## 修改界面

推荐 Node.js 22.12 及以上的 LTS 版本。在源码根目录执行以下命令以重新生成 ui-qce。导出 HTML 的模板位于 ui 目录。

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

## 检查

```sh
.venv/bin/python -m unittest tests.test_core tests.test_linux_backend tests.test_mcp_server
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python -m unittest discover -s tests
```

完整测试需要将 Node.js 放在 PATH 中。更新测试使用模拟的 GitHub 响应。程序中的版本检查位于 core/online.py，左下角的更新弹窗由 frontend/src/OnlineCenter.tsx 控制。更新按钮打开 Moect 的 GitHub 正式发布页。

## 成品目录

安装版的应用目录为 `/opt/moect`，便携版的应用目录为解压后的顶层目录。目录下的 app 存放桌面应用和已构建界面，runtime 存放独立的 CPython 3.12、Qt 和相关依赖。依赖版本见 dependencies.txt 与 THIRD_PARTY_LICENSES/Linux-runtime.txt。

两个原生入口均由 scripts/launcher.c 编译。应分别放置名为 Moect、MoectMCP 的可执行文件，程序根据实际文件名选择对应入口。安装版的两个系统快捷命令分别指向这两个文件。

发行版的应用模块由 CPython 3.12 编译为与源码同目录布局的字节码，两个启动入口分别加载 app.pyc、mcp_server.pyc。直接运行源码仍使用 .py 文件。
