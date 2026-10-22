# 数据格式与状态

## 时间与坐标

CSV 使用 UTF-8 BOM，兼容 Python `utf-8-sig`、Excel 等工具。
所有位置和四元数都从 SDK 复制；本项目没有单位换算、重采样、坐标轴转换、平滑或插值。
位置列名沿用原采集程序的毫米约定，现场更换 SDK/输出单位时必须核对。
四元数保持 `qx,qy,qz,qw` 顺序。SDK 的父子/全局坐标配置以现场 XINGYING 设置为准。

`device_timestamp_raw` 为 SDK `iTimeStamp` 的原始整数。
`receive_perf_ns`、`receive_unix_ns` 在 Python 回调内采样，同一帧的所有行使用相同接收时间。
`receive_perf_ns` 只适合本机时钟域内比较；`receive_unix_ns` 是到达采集程序时的时间，含传输与调度延迟。
项目不宣称与其他设备硬件同步，元数据固定标记 `hardware_synchronized: false`。
`sdk_latency_s` 沿用旧 CSV 列名，保存 `fLatency` 原值；精确含义和单位应以现场 SDK 文档为准。

## CSV

### nokov_frames.csv

每个成功入队的唯一帧一行。包含时间字段、timecode、timecode_subframe 和场景计数。
`rigid_body_count` 是 SDK 场景中的刚体数量，`recorded_rigid_body_count` 是该帧选中且实际写入的刚体数量。
`marker_set_count`、`skeleton_count`、`unidentified_marker_count` 仅为场景统计，项目不采集对应对象内容。

### nokov_rigid_bodies.csv

每帧每个选中且由 SDK 返回的刚体一行，完整字段见根 README。
丢失位置哨兵、非有限值和不合理四元数会被标记，不会被改成 0 或丢弃。
位置原点 `(0,0,0)` 可有效。四元数模长通过范围为 `(0.5,1.5)`，仅用于发现明显异常。
`params` 保留 SDK 的原始整数，不跨版本假设某一位就是跟踪有效标志。

### nokov_rigid_body_markers.csv

每帧每个选中刚体的每个可读取标记点一行。
含 `rigid_body_id/name`、`marker_index`、`marker_id`、`valid`、`x_mm/y_mm/z_mm`、`size_mm` 和帧时间。
SDK 不提供 ID/尺寸缓冲区时，对应列为空；不提供位置缓冲区时，不产生标记点行。
`--no-markers` 时文件仍有表头，数据行数为 0。

## 元数据

`capture_metadata.json` 的 schema 为 `nokov_rigid_capture_metadata_v1`。
启动写入 `status: recording`，正常收尾原子替换为最终状态：

| 状态 | 含义 | 退出码 |
| --- | --- | --- |
| `complete` | 写入了帧和所有选中刚体，且没有统计到下列数据异常 | 0 |
| `completed_with_warnings` | 有帧号缺口、队列丢帧、帧号重置或异常数值行 | 0 |
| `failed` | 无帧、某个选中刚体完全无姿态行、断流超时、回调解码或写盘异常等 | 2 |

SDK 导入/连接、名称校验、输出目录检查等启动错误退出 2；尚未进入记录阶段时不创建采集元数据。
记录前按 Ctrl+C 退出 130；记录过程中 Ctrl+C/SIGTERM 触发正常收尾，成功落盘后退出 0。

主要统计：

| 字段 | 含义 |
| --- | --- |
| `rows` | 实际写入的各 CSV 行数（不含表头） |
| `rigid_body_rows` | 各刚体实际写入的姿态行数 |
| `invalid_numeric_rows` | 各刚体 `valid_numeric=0` 的行数 |
| `received_frames` | 开始记录后成功读到帧号的非连续重复帧数量 |
| `enqueued_frames` | 成功放进写盘队列的帧数 |
| `queue_dropped_frames` | 队列满时放弃的帧数，整帧丢弃 |
| `source_frame_gaps` | 帧号向前跳跃时跳过的帧号数量，不能据此单独归因为网络丢包 |
| `frame_number_resets` | 帧号变小的次数，可能来自回放重启/循环等 |
| `duplicate_frames` | 与上一帧帧号相同、被跳过的回调数量 |
| `callback_errors` | 原生帧数据转 Python 数据时的异常数，异常会触发停止 |
| `stop_reason` | `duration_elapsed`、`SIGINT`、`SIGTERM`、`stream_timeout` 或 `error` |
| `error` | 失败原因，成功时为 null |
| `simulated` | 演示数据为 true，真实 SDK 数据为 false |

正常写盘结束时，`rows.frames == enqueued_frames`。
写盘中途出错时，多个 CSV 可能只有部分行，不承诺跨文件事务；需结合失败状态判断。
`duration_s` 表示记录阶段持续时间，不包含等待 SDK 连接、启动延时或停止后的排队写盘时间。

程序每隔 `--flush-interval` 秒刷新文件缓冲区，正常停止会排空队列并关闭文件。
flush 不等于硬件断电保护；强制终止时最近的缓冲数据可能未保存。
`.capture.lock` 用于防止两个进程同时写入同一目录；强制退出可能留下它，直接使用新 session 即可。
