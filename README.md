# NOKOV Rigid Capture

独立的 NOKOV 刚体数据采集项目。通过厂家 Python SDK 接收 XINGYING 实时/回放数据，
将一个或多个刚体的位置、四元数、标记点和接收时间保存为 CSV。

采集代码只使用 Python 标准库，不需要 ROS、PICO SDK、CUDA 或原来的手部验证项目。
提供 Linux 启动脚本和跨平台 Python 命令；包含无需设备的模拟采集、自动测试和 GitHub Actions。

## 1. 使用前准备

- **真实采集**：NOKOV 系统、已完成现场标定的 XINGYING、已定义并启用的刚体，以及匹配版本的厂家 `nokovpy` wheel。
- **Python**：64 位 Python 3.10 或更新版本；本机已验证 Python 3.10 + Linux x86-64。
- **网络**：采集电脑能访问 XINGYING 主机，广播网卡与采集电脑处于可通信网段。
- **SDK**：源码仓库已包含必需的 `vendor/nokov_python_sdk/nokovpy-3.0.1-py3-none-any.whl`，
  普通 Git 克隆即可获得，不需要另找下载地址或安装 Git LFS。
  如果现场 XINGYING 要求其他 SDK 版本，可向厂家获取匹配的 wheel 并指定其路径。
  XINGYING 安装程序、现场标定和真实采集数据仍由现场准备。

没有设备或 SDK，也能直接运行第 4 节的演示，验证代码与输出格式。

## 2. Linux：从克隆到采集

```bash
git clone https://github.com/zdh1213112/nokov-rigid-capture.git
cd nokov-rigid-capture

# 默认直接使用仓库附带的 SDK，无需额外文件
./tools/setup_nokov_linux.sh
source .venv/bin/activate
```

安装脚本创建本项目的最小 `.venv`，验证并复制本地 SDK wheel，运行时直接从 wheel 加载。
不需要 pip、ensurepip、额外业务库或网络下载。如果系统连 `venv` 模块也未提供，可采用下面的 Conda 方式。

也可以使用 Conda：

```bash
conda env create -f environment.yml
conda activate nokov-rigid-capture
python -m pip install vendor/nokov_python_sdk/nokovpy-3.0.1-py3-none-any.whl
```

在已经安装 SDK 的 Python/Conda 环境里，可以直接运行后续命令。
Linux 脚本依次使用 `NOKOV_PYTHON` 指定的解释器、当前激活环境、本项目 `.venv`、系统 `python3`。

### 配置 XINGYING

1. 打开现场工程，确认标定有效，并创建/启用需要采集的刚体。
2. 打开 Data Broadcast / 数据广播，选择与采集电脑通信的网卡地址。
3. 启用 Use SDK / SDK Enabled。
4. 实时模式启动 Live/Play；回放模式播放已有数据。
5. `--server` 填 **XINGYING 数据广播选中的主机 IP**，按自己的现场地址修改。

网络设置可参考 [NOKOV 官方通信文档](https://docs.nokov.com/robot-comm/robot-comm-en-docs/san-ros-tong-xin/er-mocapnokov/)。
该页面的 ROS 安装步骤不适用于本项目，本项目直接使用 Python SDK。

先自检、列出刚体名称：

```bash
./tools/check_nokov_linux_environment.sh --skip-live
./tools/check_nokov_linux_environment.sh --server 10.1.1.198
./tools/list_nokov_assets_linux.sh --server 10.1.1.198
```

必须使用 `list` 输出中的精确刚体名称，注意大小写；名称有空格时加引号。

### 同时采集三个刚体

```bash
./tools/capture_nokov_linux.sh \
  --session session_pico_cal_20260908_001 \
  --mode multi-rigid \
  --server 10.1.1.198 \
  --rigid-body pico_hmd \
  --rigid-body pico_tracker_left \
  --rigid-body pico_tracker_right \
  --duration 0
```

这条命令兼容原项目的多刚体使用方式。`--duration 0` 持续记录，按 **Ctrl+C** 停止并落盘。
输出目录：`sessions/session_pico_cal_20260908_001/nokov/`。
每次使用新的 session 名称；程序拒绝覆盖已有采集目录。

单刚体、固定时长：

```bash
./tools/capture_nokov_linux.sh \
  --session single_body_001 \
  --server 10.1.1.198 \
  --rigid-body pico_hmd \
  --duration 30
```

省略所有 `--rigid-body`，采集连接时描述列表中的全部刚体。
现场新增、删除或重命名刚体后应停止并开启新 session，重新读取资产描述。

## 3. 通用 Python 命令 / Windows

所有功能都可通过 `capture.py` 调用：

```bash
python capture.py list --server 10.1.1.198
python capture.py doctor --server 10.1.1.198
python capture.py capture --session test_001 --server 10.1.1.198 --rigid-body pico_hmd --duration 30
python capture.py capture --help
```

Windows PowerShell：

```powershell
git clone https://github.com/zdh1213112/nokov-rigid-capture.git
cd nokov-rigid-capture
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\vendor\nokov_python_sdk\nokovpy-3.0.1-py3-none-any.whl
.\.venv\Scripts\python.exe capture.py doctor --skip-live
.\.venv\Scripts\python.exe capture.py list --server 10.1.1.198
.\.venv\Scripts\python.exe capture.py capture --session test_001 --server 10.1.1.198 --rigid-body pico_hmd --duration 30
```

Windows 使用厂家提供的兼容 SDK；若原生 DLL 报运行库缺失，可安装
[Microsoft Visual C++ x64 Runtime](https://aka.ms/vc14/vc_redist.x64.exe)。
Windows 真实设备采集需在对应设备现场验证；CI 验证跨平台模拟采集和 CSV 管线。

可选：在带 pip 的 Python/Conda 环境中执行 `python -m pip install .` 安装本项目后，
可在其他目录使用 `nokov-capture capture ...` 或 `python -m nokov_capture ...`。
打包安装时请另行安装厂家 SDK 或指定 `--sdk-wheel`，本项目的发行包不包含 SDK。
Linux 一键脚本创建的最小 `.venv` 不安装 pip；从源码目录运行不要求安装本项目。

## 4. 无设备演示

```bash
# 直接使用 Python，无需 SDK、pip 安装或联网
python3 capture.py list --simulate
python3 capture.py capture --simulate --session demo_001 --duration 2
python3 examples/read_capture.py sessions/demo_001/nokov
```

默认模拟三个刚体，100 Hz。可用 `--rate 200` 更改模拟频率，
或用多个 `--rigid-body` 自定义模拟名称。
模拟数据会在控制台和元数据中明确标记 `simulated: true`。
再次运行时更换 session 名称，避免覆盖第一次的数据。

## 5. 输出文件与数据含义

```text
sessions/<session>/nokov/
├── nokov_frames.csv               # 每个接收且成功排队的唯一帧一行
├── nokov_rigid_bodies.csv         # 每帧每个选中且由 SDK 提供的刚体一行
├── nokov_rigid_body_markers.csv   # SDK 提供的选中刚体标记点
├── asset_descriptions.json       # 连接时的 ID、名称与帧率
└── capture_metadata.json         # 状态、计数、配置与错误信息
```

| 刚体 CSV 字段 | 含义 |
| --- | --- |
| `frame_no` | SDK 原始帧号 |
| `device_timestamp_raw` | SDK 原始整数时间戳，未经单位换算 |
| `receive_perf_ns` | 本机单调高分辨率计时器，纳秒；用于同机时间间隔 |
| `receive_unix_ns` | 本机 Unix 接收时间，纳秒；可能受系统校时影响 |
| `sdk_latency_s` | 保留原采集程序字段名，写入 SDK 的 `fLatency` 原值 |
| `rigid_body_id`, `rigid_body_name` | 资产 ID、名称 |
| `x_mm`, `y_mm`, `z_mm` | 现场 SDK 输出的位置，按原采集流程以毫米记录 |
| `qx`, `qy`, `qz`, `qw` | SDK 原始四元数，顺序 **xyzw** |
| `valid_numeric` | 数值有限、位置不为丢失哨兵值、四元数模长合理时为 1 |
| `mean_error`, `params` | SDK 原始误差值和状态位，不进行推断 |

位置和姿态沿用 XINGYING 的配置，程序不重排坐标轴、不转换四元数、不修改原始异常值。
采集前核对现场 SDK 的坐标单位与坐标系；本项目沿用原程序的毫米列名。
`9999999`、NaN、无穷值和无效四元数会被标为 `valid_numeric=0`，同时保留原值。
`valid_numeric=1` 只代表数值检查通过，不等同于 SDK 已确认跟踪有效；`params` 原样保留供下游解释。
刚体被遮挡时，若 SDK 没有提供对应行，程序不会补造姿态。

设备时间戳的单位不在这里假定为秒/毫秒/纳秒；它与本机接收时间也不代表硬件同步。
详细字段、计数和状态见 [docs/data_format.md](docs/data_format.md)。

## 6. 常用参数

| 参数 | 默认值 / 用途 |
| --- | --- |
| `--session NAME` | 默认自动生成时间戳名称 |
| `--output-root PATH` | `sessions`，相对于当前目录；Linux 包装脚本固定从项目根目录运行 |
| `--output PATH` | 直接指定空输出目录，与 `--session` 互斥 |
| `--rigid-body NAME` | 可重复；省略则采集全部描述中的刚体 |
| `--duration SECONDS` | 0，直到 Ctrl+C |
| `--start-delay SECONDS` | 0，可设置启动前等待 |
| `--queue-size N` | 1024，接收与写盘之间的有界队列 |
| `--flush-interval SECONDS` | 1，定期刷新 CSV 缓冲区；正常停止会全部刷新并关闭 |
| `--stream-timeout SECONDS` | 10，无帧/断流超时后退出并记录失败；0 关闭超时 |
| `--no-markers` | 仅记录刚体姿态，标记点 CSV 只保留表头 |
| `--sdk-wheel PATH` | 直接加载指定厂家 wheel，无需安装 |
| `--multicast-address GROUP` | 按现场需要覆盖 SDK 组播组，通常不用设置 |
| `--mode rigid\|multi-rigid` | 兼容原命令，两者都只采集刚体 |

## 7. 排错与验证

- 先运行 `doctor --skip-live`：失败通常是 SDK 缺失、Python 位数或原生运行库不匹配。
- `list` 有资产但采集无帧：检查 Data Broadcast 网卡、SDK 开关、Live/Play，以及网络的 UDP/组播配置。
  Linux 同机采集可尝试关闭 SDK、改成 Unicast、重新开启 SDK 并播放。
- 刚体名称错误：用 `list` 复制精确名称；程序会在创建记录文件前拒绝不存在的名称。
- 队列丢帧：检查本机磁盘负载、增加 `--queue-size`，或通过 `--no-markers` 减少写盘量。
- 已有输出：换一个 session；程序保留旧数据，不提供隐式覆盖。
- `capture_metadata.json` 保持 `status: recording`：可能发生强制终止/掉电，文件尚未完成收尾。
  `kill -9`、进程崩溃或断电无法保证缓冲区落盘，建议使用 Ctrl+C 或 SIGTERM。

运行自动测试（只用标准库，不需要 SDK）：

```bash
python -m unittest discover -s tests -v
```

覆盖原生缓冲区拷贝、刚体筛选、异常数值、帧号缺口、队列溢出、写盘失败、
无帧超时、输出保护、完整模拟采集和 POSIX 停止收尾。

SDK CSV 与 XINGYING 的 CAP 录制独立；需要 CAP 时应在 XINGYING 中另行录制。

## 8. 发布到 GitHub

发布步骤见 [docs/publishing.md](docs/publishing.md)。默认忽略真实采集数据、本地环境和其他二进制；
真实采集必需的指定 SDK wheel 已明确加入 Git 跟踪。

项目代码使用 [MIT License](LICENSE)。NOKOV SDK 和 XINGYING 遵循各自条款。
