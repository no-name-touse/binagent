# BinAgent Windows 本地联调与排位压测
2026-12-16，JDK 21，Spring Boot 3.3.5，PostgreSQL 16.4，Redis 5.0.14.1，RabbitMQ 4.1.4，Erlang 27。单机回环，未使用 Docker。
## 真实联调
本地文件验证码登录、设置密码、创建会话并发送 multipart 消息。MQ 启动前积压的 Outbox 事件在恢复后转 SENT，消费前队列有 1 条消息。8 路并发重复提交同一 ID 100 次，201 一次、200 共 99 次，库中 1 个任务。随后提交 12 个不同 ID，2 次 201，10 次 429，活跃任务共 3 个。Redis 计数为 112。另一个账号预置 999/1000 的计数，8 个并发请求中 1 个成功，7 个被限流。真实 Python MQ 桥接消费并由测试函数写入失败终态，Java SSE 收到相同 ID 的 failed 事件。未验证 GPU、真实生图、MinIO、浏览器和外部模型调用。
## 本地 HTTP 排位接口
共 100000 条记录，其中合成 99996 条，排队共 302 条。8 个线程复用各自的连接，携带同一用户会话 GET /api/generation/jobs/{id}，固定查询第 300 位任务。每组预热 80 次，计时 600 次，全部校验 HTTP 成功及队列位置。按无索引、有索引顺序重复两轮。唯一控制变量为同时移除或恢复 queued 和 processing 两个部分索引。压测结束已确认索引恢复。
|轮次|部分索引|P95 毫秒|请求/秒|
|---|---|---:|---:|
|1|无|56.95|151.05|
|1|有|12.71|820.89|
|2|无|61.09|142.58|
|2|有|12.19|928.01|

两组各合并 1200 条，原始毫秒数排序取第 1140 条。P95 由 60.07 ms 降至 12.55 ms，降幅约 79.1%。样本见 bench-results.json。只衡量固定热点排位查询，受预热、测试顺序及本机负载影响，不代表生图耗时或线上容量。
## 复测
仅使用全新、隔离且可丢弃的本机测试实例。脚本会写入合成任务、修改测试队列状态和临时删除两个部分索引。不要连接业务数据。Windows 工作目录应与 Java 启动目录一致，使用默认文件发信模式。PostgreSQL 25432，库 postgres，用户 binagent，JDBC stringtype=unspecified。Redis 26379，RabbitMQ 25673，guest 本机账户，Java 28080，binagent.rate-limit.max-requests=1000，单用户配额 3。先由 Flyway 初始化，在空测试库执行 CREATE TABLE binagent_disposable_test_only (id int) 作为显式测试标记。不要运行真实 GPU Worker。
Python 3.12 安装 psycopg[binary] 3.3.10、pika 1.5.2、redis 8.2.1、requests 2.34.2。依次运行 scripts/local_qa.py、scripts/local_bench.py 和 scripts/redischeck.py。原实测在启动 MQ 前另提交了一个任务，恢复后再运行脚本。复测应使用全新库，完成后检查索引。复测如中途退出，按 V2 迁移核对两项索引。
