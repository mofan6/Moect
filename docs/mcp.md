# MCP 查询服务

`mcp_server.py` 把 Moect 的只读归档查询暴露给支持 [Model Context Protocol](https://modelcontextprotocol.io/) 的客户端（Claude Code、Codex、IDE 插件等）。它通过 stdin/stdout 通信，不需要启动桌面界面，不监听端口，不访问网络，也不会写入微信数据库或 Moect 配置。

## 前提

- 已用桌面端连接微信或打开过备份：Moect 的 `%LOCALAPPDATA%\Moect\config.json` 中保存了聊天库位置。
- 或者用 `--archive` 指向一个已解密的备份目录（包含 `session`、`contact`、`message` 子目录）。
- Python 依赖与源码运行一致，见[构建指南](build.md)。

安装包当前不包含 MCP 入口；请从源码运行。

## 启动

```powershell
# 使用桌面端最近连接的聊天库
python mcp_server.py

# 指定 Moect 数据目录（便携版或自定义 --data-dir）
python mcp_server.py --data-dir "D:\MoectData"

# 直接读取已解密备份，不依赖 config.json
python mcp_server.py --archive "D:\WeChatBackup\decrypted"
```

`--verbose` 把请求方法写到 stderr，便于排查。stdout 只输出 MCP 协议行。

## 客户端配置

以通用 `mcpServers` 配置为例，把仓库路径换成实际位置：

```json
{
  "mcpServers": {
    "moect": {
      "command": "python",
      "args": ["C:\\path\\to\\Moect\\mcp_server.py", "--archive", "D:\\WeChatBackup\\decrypted"]
    }
  }
}
```

不传 `--archive` 时读取桌面端的数据库位置，但不会创建新快照；桌面端重新连接后，MCP 进程需要重启才能看到新快照。

## 工具

| 工具 | 用途 | 主要参数 |
| --- | --- | --- |
| `moect_status` | 聊天库、账号、会话数量、只读状态 | 无 |
| `moect_list_sessions` | 列出会话，按显示名或 wxid 过滤 | `query`、`limit`（默认 50，上限 200） |
| `moect_search_messages` | 搜索消息正文与发送者，按日期/类型过滤 | `session`、`query`、`start`、`end`、`kind`、`limit`（默认 20，上限 100）、`before` |
| `moect_get_messages` | 查看某条消息之前的一页上下文 | `session`（必填）、`before`、`start`、`end`、`kind`、`query`、`limit`（默认 30，上限 100） |

- `session` 是 `moect_list_sessions` 返回的 `username`。省略时 `moect_search_messages` 搜索整个聊天库，此时必须提供 `query` 或 `start`/`end`。
- `start`、`end` 为北京时间日期 `YYYY-MM-DD`，包含当天。
- `kind` 支持 `all`、`text`、`image`、`voice`、`video`、`file`、`link`、`system`。
- 搜索结果按时间倒序返回，每条带 `cursor`；把它作为 `before` 传给 `moect_get_messages` 可查看更早的消息，翻页游标为 `next_before`。
- 同一秒内的消息按分片和 local_id 排序，跨分片的先后顺序不保证与微信界面完全一致。
- 正文截断到 2000 字符；媒体只返回占位文本，不读取图片、视频或附件内容。

## 安全边界

- 数据库连接以只读方式打开（`PRAGMA query_only=ON`），MCP 不提供导出、连接、删除或发送能力。
- 不检查更新、不访问 CDN，头像与媒体不会下载。
- 全库搜索会顺序扫描会话；没有关键词或日期范围时直接拒绝，避免无界扫描。
- 输出可能包含聊天正文。只把 MCP 提供给本机可信客户端，不要通过隧道或共享配置暴露给他人。

## 验证

```powershell
python -m unittest tests.test_mcp_server
```

测试使用合成数据库，覆盖协议握手、工具列表、正文解压、日期过滤、游标翻页、错误返回和真实 stdio 往返。
