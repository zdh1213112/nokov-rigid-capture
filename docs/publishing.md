# 发布与交付

## 首次发布

推荐仓库名称：`nokov-rigid-capture`，README 中对应地址为
`https://github.com/zdh1213112/nokov-rigid-capture`。
如使用其他账户或名称，先修改 README 中的克隆地址。

先在 GitHub 创建一个**空仓库**，不勾选自动生成 README、许可证或 .gitignore。
然后在本项目根目录执行：

```bash
# 如果项目尚未初始化 Git：
git init -b main
git add .
git commit -m "Initial standalone NOKOV rigid-body recorder"

# 如果已有本地初始提交，直接从下面开始。
git remote add origin https://github.com/zdh1213112/nokov-rigid-capture.git
git push -u origin main
```

若 origin 已存在，可用 `git remote -v` 核对；需要修改时：

```bash
git remote set-url origin https://github.com/zdh1213112/nokov-rigid-capture.git
git push -u origin main
```

GitHub HTTPS 推送使用个人访问令牌或系统凭据管理器；使用 SSH 时可将 origin 改为自己的 SSH 地址。

## 发布前检查

```bash
python -m unittest discover -s tests -v
git status --short
git ls-files
```

被跟踪文件应只有源码、脚本、文档、许可证和 CI 配置。
厂家 SDK、本地虚拟环境、现场标定和真实采集数据由 `.gitignore` 排除。
若用自定义 `--output` 指向其他项目内目录，需将该目录加入 `.gitignore` 后再提交。

## 给接收方的交接内容

1. 已发布的 GitHub 仓库地址。
2. 与现场 XINGYING 匹配的 SDK 获取方式/厂家 wheel。
3. XINGYING 主机 IP、现场软件版本，以及 `list` 输出中的刚体名称。
4. 现场的坐标系和长度单位约定。

接收方按根 README 的 Linux 或 Windows 步骤执行。
项目内不需要原来的 `nokov_ego_hand_validation` 目录、手部模型、PICO 服务或实验数据。
