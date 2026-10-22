# NOKOV 厂家 SDK

真实采集需要与 XINGYING 匹配的 NOKOV Python SDK。向厂家获取 wheel 后：

```bash
python -m pip install /path/to/nokovpy-3.0.1-py3-none-any.whl
```

也可以把 wheel 放进本目录，或在采集命令里指定 `--sdk-wheel /path/to/file.whl`。
程序可直接临时解包并加载 wheel，无需 pip 安装；临时文件不写进项目。
优先级：命令行 `--sdk-wheel` > 环境变量 `NOKOV_SDK_WHEEL` > 已安装的 SDK > 本目录默认 wheel。

原项目使用的厂家交付文件信息（仅用于核对，不强制所有版本一致）：

- 文件名：`nokovpy-3.0.1-py3-none-any.whl`
- 大小：403145 字节
- SHA-256：`214f321e2149346e5def41d4804f9b97ee0bce458d14858ef065a62a4dc779cc`
- 本机验证平台：Linux x86-64，64 位 Python 3.10。

SDK 二进制按厂家的条款单独提供，默认由 `.gitignore` 排除。项目 MIT 许可证只覆盖本项目代码。
`--simulate` 模式不需要 SDK。
