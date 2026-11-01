# 本地消息探测器

架构范围：ARM64 原有实现与 x86-64 核心路径分别验证，详见 [x86-64 支持矩阵](X86_64.md)。x86-64 不继承本文中 ARM64 专用功能的验证结论。

实测：PCD → “weskill群管理测试”的 `weskill test 1022A` 已捕获一次，重复文件通知与重启均未重复发布。31 项相关测试通过。私聊/好友申请暂缺真实样本。完整记录：`/home/orangepi/Development/we-Agent/docs/wechat-message-detector-validation.md`。

2026-10-22。入口：`python -m weskill.message_detector`。这是显式启动的独立组件，尚未接入 MCP 默认服务或 we-Agent 自动任务。

## 数据流

```text
先建立 inotify watch → 首次已提交快照基线（不输出历史）
文件变化 → 150ms 有界合并 → 只读取变化的消息分片/general.db
→ 验证 SQLCipher 页与 WAL 最后有效提交 → 内存 SQLite
→ 全会话记录差异 → 指纹与事件同一 SQLite 事务提交
→ 消费者按 sequence 重放事件
```

空闲时阻塞等待文件通知，不定时查询微信，不调用 native/UI，不安装 Frida Hook。首次密码获取复用现有只读进程内存实现；密钥仅留在 RAM。数据库仍需按变化分片完整解密，不是 WAL 增量页解密。

## 启动与读取

在源码仓库中：

```sh
PYTHONPATH=src .venv/bin/python -m weskill.message_detector \
  --state-dir /absolute/private/message-detector

# 有限测试窗口：基线就绪后监听 120 秒
PYTHONPATH=src .venv/bin/python -m weskill.message_detector \
  --state-dir /absolute/private/message-detector --duration 120

# 只读持久队列，不访问微信；消费者保存最后成功处理的 sequence
PYTHONPATH=src .venv/bin/python -m weskill.message_detector \
  --state-dir /absolute/private/message-detector --read-after 0 --limit 100
```

stderr 输出 ready、snapshot、gap、error 和停止状态，不输出消息正文。私有目录 `events.sqlite3` 保存事件正文，权限由目录 0700 和进程 umask 0077 限制。默认不清理事件；消费者负责保留期限。`Ctrl-C`/SIGTERM 关闭文件监听、进程通知 fd 和本地数据库。单一状态目录使用 flock 排除多个写入者。

启动报 error/非零退出时不能认定“没有消息”。失败源不推进状态；修复原因后使用同一目录重启，会比较已有状态。退出期间发生又被覆盖的中间状态不可恢复。

## 事件语义

事件含 `sequence, account, source, identity, operation, observed_at, semantics, record`。`operation` 为 insert/update/delete，`semantics` 固定为 `committed_snapshot_difference`。

- `record.kind=message`：包括 chat_id、sender_id、direction、local_id、svr_id、时间、正文及状态。群和私聊都从 Name2Id → MD5 → Msg_ 表映射，不依赖打开聊天窗口。当前目标实际 34 个消息表全部可映射。
- `record.kind=friend_request_record`：来自 `general.db / FMessageTable`，保留 type/is_sender 等原始字段，**不把未经样本确认的类型值解释成待接受、已同意等状态**。不输出 ticket、加密用户名或 detail buffer。
- delete 只携带定位字段，不重复历史正文。它表示快照中记录消失，不能自动解释成远端撤回。撤回可能体现为消息更新；general.revokemessage 尚未单独接入。
- 指纹覆盖整行，包括未输出字段，因此可能出现正文不变的状态更新。
- 身份按账号、分片、表/local_id（申请为 rowid）划分。server_id 从 0 分配成真实值会生成 update。跨分片迁移或数据库重建可能生成 delete/insert；跨分片业务去重应另按会话/server_id 处理。
- insert 表示新观察到的记录，补同步和新增分片可能含历史消息；不能仅凭 insert 判定“刚刚收到”。`observed_at` 是探测时间，消息自带 create_time。

## 可靠性边界

首次运行只建基线，恢复运行比较已有源。watch 先于基线建立，基线期间的写入继续排队。快照读失败有 4 次有界尝试，失败后明确退出并保留源状态。队列溢出发 gap 并完整重查已知源；目录失效、源库消失、schema/会话映射缺失、微信进程退出均明确报错，需重启后重新绑定。账号变化在下一次源处理时检查，不支持无感多账号切换。

inotify 不保证报告 mmap 修改，快照差异不保证捕获所有中间状态。因此这是落库状态探测器，不是完整业务事件日志。其真实覆盖需要群聊、私聊、静音/未打开会话、新朋友申请样本验证。工具没有把文件通知次数当成消息数量，也不声称“不可检测”或零开销。

## Hook 研究与选择

现有受控 Hook 曾在 `0x76aeb68` 命中一次，进一步追到 `0x76b00f4 → 0x76b0200` 内部 xsignal 分发器。它向槽转发 command ID 与字节串，尚未找到能进程外订阅的统一广播，也未证明覆盖所有业务消息。直接注册槽需要修改进程对象和生命周期。

本版本选择文件事件作为唤醒来源，避免长期修改微信函数入口。现有 Hook 保留为研究工具，未来仅在证据表明文件路径遗漏必需事件时增加可选提示源。不能把网络 push 命中当作已提交消息。

研究索引：`/home/orangepi/Development/we-Agent/docs/wechat-dispatch-continuation.md` 与 `wechat-rea-hook-research.md`。
