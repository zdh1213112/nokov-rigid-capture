# NOKOV 厂家 SDK

真实采集需要与 XINGYING 匹配的 NOKOV Python SDK。本目录已随源码仓库包含：

```text
nokovpy-3.0.1-py3-none-any.whl
```

这是完整的厂家 wheel 文件（403145 字节），通过普通 Git 跟踪，克隆或更新仓库即可获取。
Linux 用户在项目根目录运行 `./tools/setup_nokov_linux.sh` 即可配置，无需再找 SDK。
带 pip 的 Python/Conda 环境也可以执行：

```bash
python -m pip install vendor/nokov_python_sdk/nokovpy-3.0.1-py3-none-any.whl
```

如果现场需要其他版本，可在采集命令里指定 `--sdk-wheel /path/to/file.whl`。
程序可直接临时解包并加载 wheel，无需 pip 安装；临时文件不写进项目。
优先级：命令行 `--sdk-wheel` > 环境变量 `NOKOV_SDK_WHEEL` > 已安装的 SDK > 本目录默认 wheel。

原项目使用的厂家交付文件信息（仅用于核对，不强制所有版本一致）：

- 文件名：`nokovpy-3.0.1-py3-none-any.whl`
- 大小：403145 字节
- SHA-256：`214f321e2149346e5def41d4804f9b97ee0bce458d14858ef065a62a4dc779cc`
- 本机验证平台：Linux x86-64，64 位 Python 3.10。

只有上面的指定 wheel 被 `.gitignore` 明确允许提交，其他 SDK/安装包仍默认忽略。
SDK 的许可与使用条件以 NOKOV 厂家交付条款为准，项目 MIT 许可证只覆盖本项目代码。
`--simulate` 模式不需要 SDK。
