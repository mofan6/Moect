# Moect 2.0.1 · Mac 本地备份预览版

适用于 macOS 14 或更高版本的 M 系列 Mac。如需直接使用，从 [发布页](https://github.com/mofan6/Moect/releases/tag/v2.0.0) 下载 `Moect-2.0.0-macOS-arm64.zip`，解压后将 `Moect.app` 拖入「应用程序」。窗口左下角可检查新版本，再前往 GitHub 下载。应用使用临时签名，未经过 Apple 公证。

## 能打开什么

| 手头的资料 | 在 Moect 里选哪个文件夹 | 能做什么 |
| --- | --- | --- |
| 已完成、未加密的 iPhone 访达备份 | 含 `Manifest.db` 的那一层 | 预览、筛选、批量导出会话和备份中可读取的附件 |
| 已解密的电脑微信 4.x 数据库 | 含 `session/session.db` 和 `message/message_*.db` 的那一层 | 会话导出。若带有相应数据库，也能导出朋友圈、表情包和收藏 |
| 带本地媒体的 4.x 账号备份 | 同时包含 `db_storage` 或 `decrypted` 和 `msg` 的账号文件夹 | 可同时匹配该账号目录下的图片、文件等资源 |

Mac 版暂时不能直接连接正在运行的微信，也不支持加密的 iPhone 备份、加密的电脑数据库或微信「迁移与备份」生成的专用备份包。请保留原有备份的加密保护。只使用你有权访问的资料。

## 第一次在 Mac 上构建

1. 在 Mac 上解压源码包，放到可写的本地目录。不要在备份文件夹里构建。
2. 安装原生支持 Apple Silicon 的 Python 3.11。可用 [Python 官方 macOS universal2 安装包](https://www.python.org/downloads/release/python-3119/)。如果使用官方安装包，按安装提示完成证书配置。
3. 打开「终端」，运行 `xcode-select --install`，等命令行工具装好。已经装过就跳过。
4. 双击源码文件夹里的 **Build-Mac.command**。脚本会联网安装所需的 Python 依赖。已附带编译好的前端，无需安装 Node.js。
5. 脚本会先用临时样本跑测试，再构建应用、检查本地签名、媒体转换、ZIP、窗口和 MCP。过程中会短暂打开演示窗口，自动预览和导出两段虚构会话，请等它自动关闭。通过后访达会打开 `dist` 文件夹。

如果解压工具没有保留执行权限，可以在终端输入 `cd `，把解压后的源码文件夹拖进终端，按回车，再运行 `bash Build-Mac.command`。

构建成功后，使用 `dist/Moect.app`。同目录下的 `Moect-2.0.1-macOS-arm64.zip` 是应用压缩包。再次构建前请先移走这两个文件。此工具使用本机临时签名，未使用 Developer ID，也未经过 Apple 公证。请勿作为已公证的安装包分发。

## 打开资料并导出

- 没有备份也可以先在「概览」点「体验演示」，试一次预览和导出。
- **iPhone** 连接 Mac 后，在访达侧栏选中设备，在「通用」里点「管理备份」。右键已有的备份，点「在访达中显示」。回到 Moect，点「打开备份」，选择对应目录。若有多个账号，先选一个，打开后用会话内容确认。部分备份缺少联系人资料，会显示会话编号。
- **电脑微信 4.x** 选择一份已解密的单账号资料。建议核对「本人 UID」，用来区分本人发出的消息和筛选自己的朋友圈。朋友圈、表情包和收藏分别需要 `sns/sns.db`、`emoticon/emoticon.db` 和 `favorite/favorite.db`。请保留原有的 `business`、`cache`、`msg` 等媒体目录结构。
- 在「会话」里选一个好友或群聊，点「预览」，再点「导出」。也可以多选会话，设置时间范围和压缩包。可选 HTML、TXT、Markdown、JSON、JSONL、CSV、Excel 和 SQLite。
- 在「任务」里点「打开文件位置」，访达会选中导出结果。移动 HTML 时请带上整个归档目录。备份中缺失、加密或只有缩略图的资源未必能还原成原件，请查看任务的资源详情。

## 文件与隐私

- 备份数据库按只读方式打开。为避免数据变化，导出时不要同步或覆盖这份备份。
- 默认导出到 `~/Documents/Moect/exports`。设置和缓存默认在 `~/Library/Application Support/Moect`。启用压缩包密码记忆时使用 macOS 登录钥匙串保护本地保存的密码。
- 首次读取受保护的文件夹时，macOS 可能要求授权。若没有权限，可以改用你有权读取的本地备份副本。
- 点击左下角「检查更新」即可查询 GitHub 最新正式版。有新版时，点击「前往 GitHub 发布页」，下载对应的 Mac 版。软件不会自动下载或安装。
- 公告、部分头像和可联网补充的资源可能产生网络请求。
- MCP 为可选的本地只读接口。在「设置 → 使用帮助 → MCP接口教程」可复制本机配置。接入在线模型前，请确认允许客户端把所读的聊天内容发给模型服务。
- Mac 和 Windows 共用界面与导出代码。Mac 的操作和支持范围以本文件为准。

## 开发和排查

在源码根目录执行以下命令。后两条需要已经装好构建依赖。

```bash
python3.11 scripts/build_macos.py --check-input
.venv-mac/bin/python -m unittest tests.test_macos tests.test_mcp_server
.venv-mac/bin/python edge_app.py --demo
```

构建中断时，终端会保留出错步骤。反馈时附上系统版本、芯片型号、失败步骤和脱敏的错误信息即可。无需提供个人备份、聊天内容或密码。
