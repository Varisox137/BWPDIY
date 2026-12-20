# BWPDIY

《阴阳师百闻牌》DIY 卡牌工具：项目制卡牌库、PIL 卡面渲染与 WebGUI 编辑器，可独立使用，也可作为渲染库接入 BWPro。

## 桌面版

下载并运行 `BWPDIY-v<版本>.exe`，或在源码目录启动开发版：

```bash
uv sync
python -m bwpdiy   # http://127.0.0.1:8631
```

常用参数：`--host`、`--port`、`--no-browser`、`--no-idle-stop`。正式版默认端口为 8630，卡库位于 exe 同级 `library/`，全局布局位于 `$HOME/.bwpdiy/layout.json`。

构建与测试：

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/build_exe.py
```

构建产物为 `releases/BWPDIY-v<版本>.exe` 及 SHA256 文件。

## 在线本地版

```bash
python prototype/pyodide/server.py   # http://127.0.0.1:8640/
```

浏览器下载 Pyodide 与精简运行时后在本地合成图片。作品、卡图和布局只保存在 IndexedDB，程序资源只缓存于 Cache Storage；服务器不提供作品上传、渲染或写盘接口。

Termux 可在干净仓库副本运行 `./scripts/termux_server.sh` 拉取更新并启动。日志运维页为 `/log-admin/`，提取码见服务端 `logs/.log-access-token`。

## 当前功能

- 项目、式神、卡牌、衍生物与机制的编辑、多版本管理、自动编号和卡组稀有度校验。
- 大卡、式神小卡、头像、幻境小图与机制框合成，支持四色牌框、临时对局状态和原生尺寸 PNG 导出。
- 描述自动排版、关键字高亮、内嵌图标、角标避让及按类型/框品独立布局。
- 当前作品与完整卡库 JSON 备份（无损内嵌卡图、按钮/拖拽导入、异常弹窗）、桌面和在线互动教程、触屏与移动端适配。

## 文档

- [现行总体设计](docs/superpowers/specs/2026-09-14-bwpdiy-design.md)
- [术语与数据约定](docs/terminology.md)
- [BWPro 渲染集成](docs/integration.md)
- [在线安全与部署边界](docs/online-security.md)
- [项目工作约定](AGENTS.md)

## 素材与安全

游戏牌框、图标、数字和字体等素材仅用于个人学习与非商用 DIY，权利归原厂商及素材作者；如有权利问题请在 GitHub 提 issue。

桌面版无鉴权，默认仅监听 `127.0.0.1`，请勿通过 `--host 0.0.0.0` 暴露到局域网或公网。运行日志保存在运行目录 `logs/`，反馈问题时请附对应日志。
