# 本机数据读取

架构范围：ARM64 原有实现与 x86-64 核心路径分别验证，详见 [x86-64 支持矩阵](X86_64.md)。x86-64 不继承本文中 ARM64 专用功能的验证结论。

`get_messages` 在本机读取加密消息数据库与 WAL，不调用微信历史查询接口、不滚动聊天界面，也不启动原生执行器。默认每会话20条，任意正整数自定义，0/null返回全部本机记录。返回格式沿用 `status/result.sessions[].messages`。

## 初始化与查询

首次调用时按实际进程身份和已记录客户端构建，定向只读取得当前账号的数据库密码，并用联系人库首页 HMAC 确认账号。密码与每个 salt 派生的密钥只缓存于 MCP 进程内，退出后不保留，不写配置或磁盘。读取权限不足时明确失败，不调整系统权限。

后续查询读取消息分片与对应 WAL，在 RAM 中验证页 HMAC、解码并装入 SQLite；SQL 连接开启 query_only。源文件不交给 SQLite，不执行源库 checkpoint，不创建源库 journal/shm 或写入原文件。快照读取前后检查文件身份与变更；变化时报告失败，由调用方重新请求。

WAL 解析只应用通过 checksum 且已提交的帧。合并后仅把内存分析图像的日志模式头标记改为独立数据库模式，避免 SQLite 尝试打开外部 WAL。源文件不变。合成测试覆盖提交边界、未提交/损坏/半帧尾部；当前真实验证样本未包含有效提交帧，真实新消息的 WAL 增量可见性仍需验证。

## 消息格式

- 会话 ID 的 MD5 对应 `Msg_` 表；查询合并所有 `message_<数字>.db` 分片。MD5 用于微信已有表映射。
- `svr_id` 为精确 uint64 十进制字符串；没有服务器 ID 时以分片和本地 ID 区分记录。
- 通过消息库 Name2Id 解析发送者，保留未知状态；方向为 `in/out/unknown`。
- `message_type` 与 `message_subtype` 从本机 local_type 拆开。正文支持 UTF-8 与 Zstandard；解析失败明确返回 `content_available=false`。
- 分享消息提供 `share` 的标题、链接、平台等结构字段；`include_xml=true` 保留原始 XML。解析不访问分享链接。
- `local_table_found=false` 表示本机所查消息分片没有该会话表，不代表远端没有历史。

## 模块与适配

`local_keys.py` 负责记录构建的只读密码取得与当前账号缓存；`local_database.py` 负责通用页认证、WAL 和内存 SQLite；`local_history.py` 负责历史查询、消息语义和原有 MCP 返回格式。未来被动事件源可共用数据库层，业务规划仍由调用方负责。

页解码参数为 SQLCipher4 兼容格式：4096字节页、PBKDF2-HMAC-SHA512、256000次、AES-256-CBC、HMAC-SHA512。密码取得目前适配 Linux AArch64 微信4.1.13.26的记录二进制；其他构建需要重新定位字段。没有后台计时查询或原生回退。

默认数据目录为 `~/Documents/xwechat_files`；非标准安装可设置 `WESKILL_DATA_ROOT`。账号由进程打开的数据库路径及密码校验确定，不按目录修改时间猜测。账号切换或微信进程重启后重新取得密码。跨重启密码稳定性与磁盘保存密码均不作为当前实现承诺。
