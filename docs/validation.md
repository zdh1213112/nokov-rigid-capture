# 本次本机验证记录

以下是本项目初始版本的实际验证范围，便于接收方区分软件验证和设备现场验证。

- Linux x86-64，系统 Python 3.10.12，既有 Conda 环境 Python 3.10.20。
- 厂家 wheel：`nokovpy-3.0.1-py3-none-any.whl`，SHA-256 与 vendor README 一致。
- 系统 Python 直接加载 wheel、Conda 中已安装 SDK 均成功，原生 SDK 版本为 `4.0.56.34`。
- Linux 安装脚本通过：创建无需 pip/ensurepip 的最小环境，并加载本地 SDK。
- 17 项标准库自动测试通过，包括正常结束、SIGTERM、写盘失败、无帧超时和原生缓冲区拷贝等。
- 三刚体 Linux 包装脚本演示通过：0.3 秒、100 Hz，31 帧、93 条刚体姿态记录。
  逐个刚体各 31 行，读取示例与元数据计数一致。
- Python 项目 wheel 构建成功；运行时无第三方 Python 业务依赖。
- Windows 真机和其他 CPU 架构未在本机验证，CI 配置提供 Windows/Linux 模拟测试。

对 `10.1.1.198` 做了只读连接检查：SDK 导入成功，但现场连接未成功，
沙箱外重试返回 SDK 连接错误码 15。因此，本次没有生成真实设备采集数据。
接收方应在 XINGYING 正在广播的现场先运行 `doctor`、`list` 和一次短采集，
检查帧、刚体名称、坐标单位及姿态方向。
