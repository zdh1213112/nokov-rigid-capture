# NOKOV Rigid Capture

独立的 NOKOV 刚体数据采集项目。通过厂家 Python SDK 接收 XINGYING 实时/回放数据，
将一个或多个刚体的位置、四元数、标记点和接收时间保存为 CSV。
也支持 Hand(24) 手模型，将 MarkerSet 的物理标记点和 Skeleton 的骨骼段分别保存。

采集代码只使用 Python 标准库，不需要 ROS、PICO SDK、CUDA 或原来的手部验证项目。
提供 Linux 启动脚本和跨平台 Python 命令；包含无需设备的模拟采集、自动测试和 GitHub Actions。
提供通用离线质量分析：自动检查手部点、骨骼、独立刚体及刚体标记点，
生成 HTML 报告、JSON 指标和异常 CSV；只使用标准库，操作见第 9 节。

## 1. 使用前准备

- **真实采集**：NOKOV 系统、已完成现场标定的 XINGYING、已定义并启用的刚体或手模型，以及匹配版本的厂家 `nokovpy` wheel。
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

### Hand(24) 手模型采集（包括 Ubuntu 24.04）

`left_hand` 这类手模型通过 MarkerSet 和 Skeleton 广播。它可以包含 24 个标记点、
26 个骨骼段，同时独立刚体数为 0。`list` 和 `doctor` 会显示三种资产类型；
收到手模型时会提示使用手模型模式。

```bash
./tools/check_nokov_linux_environment.sh --server 10.1.1.198
./tools/list_nokov_assets_linux.sh --server 10.1.1.198
./tools/capture_nokov_linux.sh \
  --session left_hand_001 \
  --server 10.1.1.198 \
  --mode hand \
  --hand-markerset left_hand \
  --duration 30
python examples/read_capture.py sessions/left_hand_001/nokov
```

手模型模式采集选定 MarkerSet，默认同时采集同名 Skeleton。名称不同可用
`--skeleton NAME` 显式指定；`--hand-markerset` 和 `--skeleton` 都可重复。
省略 `--hand-markerset` 时，`--mode hand` 选择全部 MarkerSet。
默认检查每个 MarkerSet 描述有 24 个点；其他布局可显式设置 `--expected-hand-markers N`。
骨骼段保留 SDK 的父子关系、原始位置和四元数，坐标取决于 XINGYING 的全局/局部设置。
该设置不能从本次 SDK 资产描述可靠推断，采集前应在软件中核对。
只需物理点时，场景没有同名 Skeleton 也可采集；程序会显示 `MarkerSet data only`。

使用新的 session 名称。`--duration 0` 持续采集，按 Ctrl+C 正常落盘。
`--no-markers` 只控制独立刚体的附属 marker，不关闭手模型的物理点输出。
默认采集方式仍为独立刚体；手模型使用上面的显式模式。

### 同时录制手模型和独立刚体

在 XINGYING 同一个工程中同时启用手模型和独立刚体，然后使用 `mixed` 模式：

```bash
./tools/capture_nokov_linux.sh \
  --server 10.1.1.198 \
  --mode mixed \
  --hand-markerset left_hand_4mm \
  --hand-markerset right_hand_4mm \
  --rigid-body orbbec_ego4 \
  --duration 0
```

此命令创建新的 session，同时录制 `left_hand_4mm` 和 `right_hand_4mm` 的物理点、
场景中存在的同名骨骼，以及头环刚体 `orbbec_ego4`。按 Ctrl+C 停止并落盘。
重复 `--rigid-body NAME` 可选择多个独立刚体。省略该参数时，录制场景中的全部独立刚体。
省略 `--hand-markerset` 则选择除独立刚体同名 MarkerSet 以外的全部 MarkerSet，
并检查预期手模型点数；也可显式指定手模型名称。
所有通道从同一个 SDK 帧复制，使用相同帧号、设备时间戳和接收时间，保存在同一个 session。
输出仍按物理点、骨骼段、独立刚体和刚体附属点分为不同 CSV。
`mixed` 模式要求场景中两类资产都存在；缺少任何一类都会在开始记录前报错。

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
├── nokov_markers.csv              # 手模型 MarkerSet 的物理点（hand、mixed 模式）
├── nokov_skeleton_segments.csv    # 手模型骨骼段姿态和父子 ID（hand、mixed 模式）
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
| `--no-markers` | 关闭独立刚体的附属标记点输出，手模型物理点照常记录 |
| `--sdk-wheel PATH` | 直接加载指定厂家 wheel，无需安装 |
| `--multicast-address GROUP` | 按现场需要覆盖 SDK 组播组，通常不用设置 |
| `--mode MODE` | `rigid` 和 `multi-rigid` 采集独立刚体，`hand` 采集手模型，`mixed` 在同一帧采集手模型和独立刚体 |
| `--hand-markerset NAME`     | 选择手模型 MarkerSet，可重复；同时录刚体时配合 `--mode mixed` |
| `--skeleton NAME`           | 手模型模式显式选择骨骼，可重复；默认选择同名骨骼                    |
| `--expected-hand-markers N` | 手模型 MarkerSet 描述中的点数，默认 24                  |

## 7. 排错与验证

- 先运行 `doctor --skip-live`：失败通常是 SDK 缺失、Python 位数或原生运行库不匹配。
- 显示 `rigid_bodies: {}` 但存在 `left_hand` MarkerSet/Skeleton：这是手模型场景，
  使用 `--mode hand --hand-markerset left_hand`。骨骼段不会自动作为独立刚体采集。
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

## 9. 通用采集质量分析（手部 / 骨骼 / 刚体）

入口是 [examples/analyze_quality.py](examples/analyze_quality.py)，
实现位于 [nokov_capture/quality.py](nokov_capture/quality.py)。
支持 `hand`、`rigid`、`multi-rigid`、`mixed` 采集；自动识别 CSV 中的对象组、
标记点和骨骼 ID，不要求头环刚体，不固定 24 点或 26 段，也支持多个手模型。
离线运行不连接设备、不加载 SDK，不需要安装 NumPy、SciPy 或绘图库。

采集结束后在项目根目录运行：

```bash
# Linux：使用与采集脚本相同的 Python 解释器选择规则
./tools/analyze_nokov_linux.sh sessions/session_20261105_120028_208062 \
  --output sessions/session_20261105_120028_208062/quality_analysis_v2

# 跨平台；也接受 session 下的 nokov/ 目录
python examples/analyze_quality.py sessions/my_session/nokov

# 也可从项目根目录通过模块运行
python -m nokov_capture.quality sessions/my_session --output outputs/my_session_quality
```

默认输出到该 session 的 `quality_analysis/`。
若输入是通过采集器 `--output` 直接创建的 CSV 目录，则默认写入该目录内的 `quality_analysis/`。
**输出目录必须尚不存在**；已有分析结果时用 `--output` 指定新目录。
程序只读取采集文件，不修改原始 CSV，
不补点、不插值、不剔除异常帧。浏览器直接打开输出的 `report.html`；报告包含内嵌诊断图，
无需网络，展示每帧接收间隔和各通道不可用点 / 段 / 刚体数量。


| 输出文件                    | 内容                                                        |
| ----------------------- | --------------------------------------------------------- |
| `report.html`           | 中文报告，通道/分组完整率、较差对象、最长缺失事件、位移/角差事件与诊断图；长表最多展示 40 项         |
| `summary.json`          | 完整指标；含逐对象统计、四元数符号翻转、静止不变计数、辅助字段异常、`params` 原值分布、骨长诊断与检查限制 |
| `entities.csv`          | 每个标记点、骨骼段或刚体的有效率、缺行/重复数、最长不可用段、位移/角差/速度分位数等               |
| `frames.csv`            | 每个已记录帧在各通道的行数、预期槽位数、缺失槽位和不可用槽位                            |
| `unusable_events.csv`   | 每个对象连续不可用的起止帧号、时间、缺行/数值无效/重复帧数和名义时长                       |
| `continuity_events.csv` | 超过位移或角差阈值的复核事件，包含对象、相邻帧号、位移和角差                            |
| `bone_lengths.csv`      | 同帧原始骨骼父子位置距离的均值、标准差、范围和变异系数；坐标配置未知，不据此推断测量精度              |


**如何理解有效率和完整率：**

- **数值有效率** = 数值检查通过的记录数 / CSV 实际记录数。直接复用采集程序的判定：
位置每轴有限且绝对值 `< 1_000_000`；原点有效，`9999999`、NaN、无穷值无效。
刚体和骨骼姿态还要求四元数各分量有限且模长满足 `0.5 < norm < 1.5`。
分析会重新计算并核对 CSV 的 `valid` / `valid_numeric`，不一致会单独报告。
- **整帧完整率** = 所有预期点 / 段 / 刚体都恰有一条且数值有效的帧数 / 已记录帧数。
例如一帧中 3 个点无效，会产生 3 条无效记录，但只产生 1 个不完整帧。
缺少整行或同一 ID 重复出现也使该槽位不可用，因此实际行的数值有效率为 100% 时，整帧仍可能不完整。
- **预期对象范围**优先使用 `capture_metadata.json` 的选中名称和 `asset_descriptions.json` 的描述，
再合并实际出现的 ID；不会把未选中的描述对象算作缺失。
无描述时按实际出现过的 ID 并集推断并提示，无法发现全程未出现且没有描述的未知对象。
刚体标记点也采用观测索引并集，SDK 不保证这些索引始终对应同一个物理点，连续性结果需据现场语义解释。
- **连续不可用事件**包含数值无效、缺行和重复；不同点同一时段分别计事件。
名义时长按不可用帧数 / 帧率计算，起止秒是第一和最后一个不可用采样的时间。
所有分母基于已记录帧；源端帧号缺口、重置、重复，以及采集端队列丢帧另行统计。

**可调参数：**


| 参数                     | 默认值 / 用途                                             |
| ---------------------- | ---------------------------------------------------- |
| `--output PATH`        | 新的输出目录；默认 `session/quality_analysis`，不覆盖已有目录         |
| `--frame-rate HZ`      | 默认读取元数据或资产描述；可覆盖用于名义速度、缺失时长和接收间隔检查的帧率                |
| `--position-step-mm N` | 默认 50；相邻有效帧的单点 / 单刚体位移复核阈值，单位按 CSV 的 mm 约定           |
| `--angle-step-deg N`   | 默认 20；相邻刚体 / 骨骼姿态角差复核阈值，角差消除 `q` 与 `-q` 的符号等价        |
| `--device-time-unit UNIT` | 确认设备时间戳单位后可选 `s`、`ms`、`us` 或 `ns`。省略时保留原值 |
| `--mean-error-limit N` | 默认 `1e6`；只对 `mean_error` 原值绝对值做诊断，不假定其单位或直接用于姿态有效性判定 |


```bash
# 对较慢动作采用更低的复核阈值；需结合动作解释，超阈值不等同于测量错误
./tools/analyze_nokov_linux.sh sessions/my_session \
  --output outputs/my_session_quality_strict \
  --position-step-mm 30 --angle-step-deg 15
```

位移与角差只比较连续帧号、正接收间隔、相邻且数值有效的同一个对象，不跨遮挡、缺行或重置计算。
速度分为接收时间速度、名义帧率速度，以及显式指定设备时间单位后的设备时间速度；
接收时间差分会受调度抖动影响，设备与接收时钟之差也不等于单向网络延迟。
`sdk_latency_s`、`mean_error` 和 `params` 均保留原始语义限制，不按列名或未经核实的位定义解释。
**数值有效不代表跟踪准确；固定骨长也可能来自模型约束。绝对精度、静态噪声和跨设备同步精度仍需参考数据。**
分析成功（即便有质量提示）退出码为 0；输入错误、无数据帧、阈值无效或输出目录冲突退出码为 2。

项目代码使用 [MIT License](LICENSE)。NOKOV SDK 和 XINGYING 遵循各自条款。
