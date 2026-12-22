# BWPDIY 项目级约定

百闻牌 DIY 卡牌工具：Pillow 渲染核心、项目制卡库、FastAPI WebGUI、浏览器本地在线版。设计与术语见 `docs/superpowers/specs/2026-09-14-bwpdiy-design.md`、`docs/terminology.md`；BWPro 契约见 `docs/integration.md`。远期社区不得擅自引入账号或作品上传。

## 架构与安全

- 分层：`render`（仅 Pillow）← `store` ← `web`；render 不得导入 store/web。PyYAML/FastAPI/Uvicorn 仅为 web 可选依赖。
- 前端无构建：`editor.html` 结构、`editor.css` 与 `editor-*.js` 经典脚本按 HTML 固定顺序加载，禁止擅自改 ES Module 或引入框架。Node 测试拼接真实脚本。
- `legacy/` 只读；`library/` 是用户数据，不提交。美术命名以 `docs/asset-mapping-v1.0.md` 和术语表为准；`assets/legacy/`、`assets/psd_export/` 不进 exe。
- `prototype/pyodide/` 是在线本地版：Pyodide + Pillow 在 Worker 渲染，作品、卡图、布局只存 IndexedDB，程序资源只存 Cache Storage；不得上传作品或落服务器。服务器从当前 `bwpdiy/` 与 `assets/` 动态生成运行时 ZIP，部署新源码即更新核心。
- 在线服务仅提供白名单静态文件与运行时分包；不得增加渲染/写盘 API、暴露仓库其他文件或保留旧路径兼容。限流、异常冷却、超时、来源 IP 与日志运维安全以 `docs/online-security.md` 为准；异常访问不得消耗正常资源配额。
- 在线缓存：`RESOURCE_CACHE` 管界面/Worker/SW，`RUNTIME_CACHE` 管运行时 ZIP，`PYODIDE_CACHE` 管固定 CDN；修改对应内容必须递增，缓存 miss 用 `cache:"reload"`。字体子集构建与验收见 `scripts/build_online_fonts.py`，不得宣称支持原字体全集。
- 移动端三栏/双栏/单栏自适应，触屏单指移动、双指缩放旋转；草稿串行自动保存，IME 期间暂停渲染与写盘。低负载模式不得降低松手及导出质量。

## 启动、日志与更新

- 正式版端口 8630、开发版 8631，`--port` 可覆盖。回环端口占用仅在交互 TTY 空回车确认后结束对应进程；非 TTY 不得杀进程。
- 日志写 `<运行目录>/logs/bwpdiy-<日期时间>-<PID>.log`，保留最近 10 次并删除超过 7 天者。文件 DEBUG+、控制台 INFO+，屏蔽 PIL 字节流 DEBUG，正文只记长度。exe 日志用本机时间，在线服务器用北京时间。日志提取码仅显示于受限终端或令牌文件，不得自动复制到剪贴板；`BWPDIY_TEST_MODE=1` 或 pytest 下禁止直接写交互终端。
- 正式版首行打印版本及包内 UTC 打包时间换算的北京时间（`+08:00`）；开发版只打印版本。
- 连续 2h 无 HTTP 操作自动退出，更新轮询不计活动。退出按钮先检查未保存状态，`POST /api/shutdown` 记录手动关闭；正常退出清理未引用卡图。
- 自动更新只取 GitHub latest release，显示进度、限时 600s、强制 SHA256，失败删除半截文件；更新任务互斥。

## 数据与存储

- 结构：`library/<项目>/project.yaml + shikigami/*.yaml + cards/*.yaml + images/`；机制统一在 `library/mechanisms/`，项目名保留字 `mechanisms`。非全局机制含项目及可选式神归属。
- 卡牌按 `id+name`、机制按名字归组版本；同组共享 `layout/artwork/portrait/entity_art`。文件名与卡名脱钩，日期和重命名规则由 store 统一处理。
- ID：项目从 051 起；主式神为 `1<项目三位ID><01–99>`；普通卡 01–20、协战 21–50；衍生牌/衍生物共用 51–99，分别递增/递减；中立非协战牌从 19999999 递减。保留合法手动 ID，跳过全库占用。
- 主要式神按日期校验至少 4R/3SR/1SSR；协战与衍生物式神除外。衍生牌创建时确定，默认无稀有度；卡牌类型创建后固定。派系展示顺序统一为红莲、紫岩、青岚、苍叶，无相置后。
- schema 字段只增不改，机制未实现不进数据。stat 最多 10 位，尺寸/布局/卡图参数必须有限并受限。固定默认配置在保存时不写 kv（含空变换段与项目空值）；内容字段及动态布局覆盖不据此删除。`burst/status` 仅临时渲染字段；`entity_shikigami` 只影响编辑器小卡默认身材。
- 备份：当前作品 schema 1，整库 `format=bwpdiy-library, schema=3`，旧 schema 1/2 可读；卡图以 base64 原始字节内嵌，无损恢复。导入只新增并自动处理同名/冲突 ID，失败回滚；布局覆盖须确认。schema 1/2 仅归一化通用 UI 数值、日期和跨卡型空控件，ID 不转换；第三方私有格式不兼容。
- 写操作串行，YAML 快照回滚，图片原子写入；路径 resolve 后校验，任何 YAML 不可读或 images 为外链时跳过清理。

## 布局与渲染

- 布局统一读写 `$HOME/.bwpdiy/layout.json`，写盘递归省略包内固定默认值、读取补齐。六卡型按“类型 × 框品”解耦，单卡 `layout` 仅覆盖实际框品。
- 大卡默认 512 工作画布，按全部可见元素 alpha bbox 紧致返回；绝对 x 以牌框左缘为原点。`render_card/entity/portrait/field_portrait` 的 width/height 必须原生重绘，边长 ≤8192、总像素 ≤6400 万。
- 小卡等级 0–3，0 仅底框和卡图；卡图沿用大卡偏移与框内视窗中心，默认上移视窗高度 2%。卡牌 `entity_art={offset_x,offset_y,scale,rotate}` 持久化独立变换并随版本共享，state 的 `art_*` 键可临时覆盖；边框 norm/blue/black/red。能量与倒计时在渲染库可共存，倒计时后绘制；气绝保留能量、隐藏普通倒计时，气绝组件最后绘制。0 级和 infinity 等规则见术语表。
- 幻境小图使用独立布局与卡图参数，固定白色耐久；`portrait.icon/number/glow` 仅作当前预览与导出控制（缺省 true/true/true），不置脏、不写入作品或备份。头像高光与幻境银框分别使用 `portraits/portrait_highlight.png`、`field_highlight.png`；关闭泛光时通过 alpha 去除紫色像素。机制框支持 `chars_per_line/font_scale`。字体、牌框几何与卡图缓存须保持逐像素一致，测量路径不得污染缓存图。
- 描述支持 `[[关键字]]`、`#xx` 图标；`text_layout=smart/off`，旧 wrap 是 smart 别名，off 可用 `text_font_size`。文本四边至少 4px padding，逐行严格居中。
- smart：关键字首行/显式换行强制分段；DP 搜索最少行数，同质量候选从首行起逐行优先不拆领域词、完整子句边界和较大实际行宽，再比较后续行；完全相同则沿用最大填充贪心。全局字号从大到小逐号尝试，20/16/12 及以下至少 4/5/6 行。
- 语义分词使用 `render/semantic.py` 最长匹配，内置通用领域词及官方/衍生物式神名，多位数与中文/阿拉伯数词+量词（如 20、三次、2名、一回合）作为完整词元；管线动态加入卡名、相关式神名及 `semantic_terms` 临时词；编辑器按全局、当前项目和当前式神（协战含双方）筛选机制名，在线版同源。拆词仅为同字号、同行数软罚项，无解时回退同字号无语义候选；官方式神新增须同步词典。
- 标点、高亮、图标、语义拆词之后比较上下留白。角标避让最终按文字与角标实际非透明像素相交判断，不用行/组件矩形；极端无解不得输出重叠强排文本。
- 相邻行实际可见宽度比低于 0.5 时，从后向前局部双向移动内容：可缩短左行扩充右行，也可把右行开头移回左行。达标候选先比较断行质量，再优先子句标点边界和最少移动；字号、行数、强制分段及居中不变，不改布局。
- 文本、数字、轮廓裁剪及安全校验不属于可精简的冗余。

## WebGUI

- 主 tab 为制作、高级布局；等级、稀有度、子类型、派系常驻，ID/版本/扩展外观折叠。对局小卡与头像/幻境小图显示在制作页大卡下方。
- 卡图预览每通道每帧最多一次，每通道最多一个在途请求和一个最新待办；切卡/清空使旧响应失效，禁止回放拖拽轨迹。普通输入 300ms 防抖。
- 写盘或内联输入未完成时锁定交互，未保存切换须提示。备份可按钮选择或拖放 JSON 导入；未保存状态不得读取/导入文件，格式、内容、版本及其他导入异常必须弹窗。再次点击已选条目取消选择，删除后保留上一级上下文；非全局机制仅随所属项目/式神显示并加粗。
- 教程使用内存沙盒，禁止覆盖真实作品。除 `entity_art` 小卡卡图外的临时对局状态不写盘、不置脏；扩展控件隐藏时不得清空已保存值。
- 大派系缺省样式 2、内嵌派系缺省 1；扩展功能中的“默认样式”只写入 localStorage 并影响新建作品，不改已有作品或渲染 API 缺省值。
- 保留 Host 校验、跨站写保护、卡图路径限制及图片像素上限；本地编辑器不得暴露公网。

## 工程纪律

- 测试：`PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`；优先跑受影响测试，发布前全量。保留独立行为、安全、兼容、原子写与竞态覆盖，不恢复重复渲染矩阵。
- 依赖用 uv；中小改动直接做，大改动先计划，批量功能可委托子代理，但收尾验证由主上下文亲跑。前端验收遵循 `.kimi-code/skills/bwpdiy-frontend/SKILL.md`。
- 中文 conventional commit；每次 commit 后 push。rebase/reset/分支操作先询问。修改机制、缓存、布局或数据结构时同步相关 docs 与本文件。
- 发布：`scripts/build_exe.py` 生成 exe 与 SHA256，写入 UTC 秒级打包时间；GitHub Release 上传两项资产。「最近更新」按提交向对应版本追加，同版本重发保留全部既有条目，不得替换或删减。三级更新替换同二级旧 Release；本地 releases 只留最近 5 个二级版本及各自最新 exe，上传后删除本地 SHA256。
