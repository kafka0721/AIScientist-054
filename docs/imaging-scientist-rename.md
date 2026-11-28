# Imaging Scientist 改名与兼容说明

- 显示名称：`Imaging Scientist`。
- Python 源码包：`imaging_scientist/`。
- 安装元数据：`imaging_scientist.egg-info/`，由 setuptools 自动生成。
- Python 分发名称及主命令：`imaging-scientist`。
- 模块启动：`.venv\Scripts\python.exe -m imaging_scientist`。
- Windows 网页启动：`start-webui.bat`；停止：`stop_webui.bat`。

源码导入、配置类、代理导出、启动脚本、技能目录查找、测试、打包配置及锁文件已同步。
外部脚本如使用旧包名导入，需要改为 `imaging_scientist`；配置类改为
`ImagingScientistConfig`，代理导出改为 `imaging_scientist_agent`。

为继续读取现有配置、记忆、技能及会话，本次保留 `WITAISCIENTIST_*` 环境变量、
`.witaiscientist` 数据目录、浏览器存储键、
已有 API 路由及 `AIScientist` 图标识。这些兼容名称不是新的显示名称。
未改写用户配置、研究数据、历史产物或演示文稿。

运行目录已迁移为 `.imaging-scientist-runtime`，启动、停止、后端及 WebUI
状态检测均使用新路径。已有运行日志保留；`WITAISCIENTIST_RUNTIME_DIR`
环境变量名继续兼容，但启动脚本为它设置新目录路径。

新包尚未发布到公共仓库，因此关闭了原项目的自动升级提示。
后续应从此本地项目更新，执行 `pip install --no-deps --no-build-isolation -e .`；
不要把旧文档里的公共包安装命令当作这个本地版本的升级方式。
原始许可证、作者信息及真实上游链接保留。

原始源码备份位于 `artifacts/imaging-scientist-rename/original-sources.zip`，
旧安装元数据保存在同目录的 `old-egg-info/`，仅供回退参考。
