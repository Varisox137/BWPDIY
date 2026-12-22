# BWPDIY 术语表

本表只记录现行口径；历史更新见 GitHub Releases 与工具内「最近更新」。新增或变更术语须同步本表。

## 渲染层级

大卡自底向上：卡图 → 牌框 → 框内静态（卡名、稀有度双标、脚注）→ 框上叠加（等级、派系、stat/burst/status 图标、协战双式神框）→ 描述文本 → stat/burst 数值。`render_element` 的 `stat_part` 为 `icon` / `number` / 缺省两者；status 只有图标，无等级卡也绘制。

对局小卡：底框与卡图（气绝时灰化）→ 等级与数值 → 右上能量/倒计时 → 气绝组件。

| 术语 | 代码标识 | 现行口径 |
|---|---|---|
| 卡图 | artwork | 用户插画，经 `offset_x/offset_y/scale/rotate` 变换后叠于牌框下；offset 为图像相对画布的位置，正值向右/向下，不钳制；scale 为有限正数；rotate 绕图片中心顺时针旋转并扩展画布 |
| 原画 / 异画 | default art / alt art | `artwork.images[0]` / `artwork.images[1:]`；当前渲染只消费首图，调用方先选择异画；每张图变换独立 |
| 牌框 | frame | `frames/{form,combat,spell,field,reinforce}_{框品}.png`；式神复用 form。卡图区透明，不再使用 mask |
| 框品 | frame_variant | 常规 norm / 琉璃 blue / 墨染 black / 百炼 red；缺省 norm，全类型可用；影响牌框、稀有度回退和文字颜色 |
| 等级标 | level_badge | 底座 base → 觉醒星 evolve（仅觉醒）→ 纯色圆 evolve_circle（仅觉醒）→ 勾玉 `level_{1,2,3}_<color>`；八色为 yellow/cyan/purple/red/blue/brown/greyblue/orange，缺省 yellow。布局为 `pos/star_offset/num_offset`，圆盘跟随星标 |
| 稀有度标 | rarity_mark | N/R/SR/SSR；R/SR/SSR 按框品读专图，缺失回退常规版，N 始终读 `rarity/N.png`。N 与无稀有度仅扩展功能开放选择，隐藏控件不改数据 |
| 派系标 | faction_mark | 红莲 red / 紫岩 purple / 青岚 blue / 苍叶 green / 无相；大标 `factions/<color>_{1,2,3}.png`，缺省样式 2；内嵌小标 `icons/faction_<color>_{1,2,3}.png`，逐条目 `inline_faction_style` 缺省 1 |
| 数值标 | stat | 力量 power / 生命 health / 护甲 shield / 破甲 fragile / 幻境耐久 intensity；图标读 `stats/`。负护甲自动用破甲，变体 1/2 可选、缺省 2 |
| 位图数字 | numbers | `numbers/<color>_<0–9/plus/minus>.png`，另有 `white_inf.png`；颜色 white/red/green/purple/orange，运行时 yellow 映射 orange。`font_size` 是单字目标高度，多位数按逐行墨迹最小水平间距 `font_size/20` 拼接，竖直中点对齐；原生缩放直接使用缩放后的字号，不重复放大间距；不使用程序渐变或描边，遗留 `stroke_width` 不绘制 |
| 卡名 / 脚注 | name_text / footer | 卡名用田氏颜体大字库 2.0；脚注缺省为「所属式神-类型[/子类型]」，协战为「式神1×式神2-协战」，中立牌省略所属式神，式神回退卡名。两者按给定点居中 |
| 描述文本 | desc_text | 方正北魏楷书；自动换行、逐行居中、文本块竖直居中、字号递减，行间空白随实际字号取字高的 1/3。换行与水平居中按整行文字掩膜的最紧边界测宽，保留段内 advance/字距，仅排除整行最外侧字框空白。正文与高亮色按框品，资源映射见 `render/text.py` |
| 关键字高亮 | `[[...]]` | 双英文方括号，括号不绘制，内容按框品异色；从左往右配最近闭合，未匹配或空标记按字面文本；高亮内不嵌套双括号，# 图标仍解析但不变色 |
| 内嵌图标 | `#xx` | 两位拼音首字母映射见 `render/text.py ICON_CODES`；未知代码报错。普通图标按 alpha≥128 裁最紧方形 box，派系图标按 alpha>0 非透明矩形裁剪并居中透明补方；高为字号 × `icon_scale`，与相邻文字加八分之一宽空格，行首/行尾不加该侧空格；宽度参与换行与居中 |
| 描述排版 | text_layout / text_font_size | `smart`（缺省）/`off`，旧 `wrap` 作为 smart 兼容别名。smart 首行白名单：贯通、连击、吸血、暴击、不屈、远程、直击、先攻、追猎、必杀、屏障、帷幕、迅捷、昂扬、瞬发、唯一、弹回、疾速、替身、坚毅、不消耗鬼火、气绝时可用、仅气绝时可用；开头完整纯关键字短句独立首行并去末尾句号，排除突袭/坚守/鼓舞/爆能/运势等带后续效果能力。关键字首行与显式换行构成强制分段，段内以动态规划搜索换行；同质量候选从首行起逐行优先不拆领域词、完整子句边界和较大实际行宽，再比较后续行，完全相同则沿用每行尽量填满的贪心路径；条件/增强/响应/觉醒前为优选断点，单行的标签前缀至少占可用宽 35% 才给予自动断行优先，已自然排成多行的前缀不受此限。全局优先最大字号，字号逐号递减、不使用二分，20/16/12 及以下分别要求至少 4/5/6 行，无满足解时回退最大字号可行结果，仍受高度/障碍约束。同字号跨竖直避让位置与临时缩宽结果先选最少行数，同行数再比较语义断行、闭标点/句读行首、比较/运算符/前引号/开括号行尾、高亮跨行（前引号移至下一行导致的分割除外）、图标行首、首末行实际墨迹到文本区内边界的上下 padding 差；领域词典最长匹配仅作同字号同行数软罚项，内置通用领域词与官方式神名，管线动态加入卡名及相关式神名。相邻行实际可见宽度比低于 0.5 时，从后向前局部双向移动内容；达标候选先比较断行质量，再优先子句标点边界和最少移动，其余行、字号、行数及强制分段不变，不改保存布局；所有行必须居中，最终按文字与角标各自实际非透明像素检测遮挡，不使用行矩形或组件矩形判定。默认竖直位置不可行时，上移可行解优先于缩宽；常规候选均不可行时才额外搜索缩宽方案，避免异常强排。off 仅显式换行、不避让角标，`text_font_size` 为 1–128 整数，缺省文本区最大字号；原始输入不改写 |
| 行首标点避让 | — | 超宽时把前一个可见文字或图标连同连续闭合标点移至下一行，重算行宽、居中与障碍避让；显式 `\n` 后用户主动写的行首标点不变 |
| 文本区 | text_regions.desc | `center/width/height`，可选 `center_offset/obstacle_gap/icon_scale/padding`。四边内边距最低 4px，原生放大时等比缩放。当前字号排不下或文字实际像素与角标相交时，先逐 1px 上移居中锚点（至多半行高），上移无解才考虑缩宽或减小字号；所有行保持居中。stat 碰撞轮廓取 alpha≥128，候选换行行带仅外扩 1px，最终以文字与角标实际非透明像素是否相交为准 |
| 成品导出 | tightest bbox | 大卡默认按全部可见元素透明边界裁齐，原尺寸返回；`crop=False` 返回工作画布。大卡、小卡、头像支持 `width/height` 原生重绘，规则见集成文档 |
| 轮廓裁剪 | silhouette clip | 牌框先按 alpha≥128 取得实心轮廓并向内腐蚀 2px，再裁掉框外卡图，最后叠框与元素；探出框缘的元素不受影响 |
| 双式神框 | duo_frame | 协战可选布尔字段，缺省不绘制。每槽位为底图/头像 → 内外斜框 → 派系标；资源 `portraits/{back,frame_1,frame_2,portrait_highlight}.png`，槽位 2 高光旋转派生，派系复用 `factions/`。头像由 web 按所属式神注入内部 `_duo`，不进 schema |
| 头像/幻境小图 | portrait / render_field_portrait | 主要式神与幻境可选 `{offset_x,offset_y,scale,rotate,frame}`，与大卡变换独立并随版本共享；`frame=false` 省略斜框。幻境 `scale` 缺省为 2.0（式神仍为 1.0），使用独立 `幻境小图` 布局，不画派系；式神头像使用 `portrait_highlight`，幻境使用 `field_highlight`。幻境预览另有 `icon/number/glow` 布尔开关（均缺省 true），分别控制耐久图标、固定白色数值与原始素材紫光；仅影响当前预览和导出，不置脏、不写入作品或备份；衍生物式神不使用 |
| 爆能 | burst | 大卡临时带符号整数，绝对值最多 10 位；0/缺省不绘制。仅战斗/法术/形态/幻境支持，式神/协战忽略；WebGUI 输入仅非正整数。以独立 pos 定位于卡牌右上角，旧等级相对 offset 加载时迁移并保留微调；白字能量大图标，不持久化 |
| 特殊状态 | status | 大卡临时字段：None/bless/eclipse/bond/curse/radiance/nightmare/eternal/endless/unused/multi_status/shown，对应 badges 中文资源；以等级锚点 + offset 定位，icon_size 控制大小。可越出基础画布并纳入紧致边界，不持久化 |
| 对局式神 | entity / render_entity | 96×144 小卡，来源限式神/形态/觉醒；等级 0–3，0 仅底框与卡图。边框支持 norm/blue/black/red 四色，state 可临时覆盖，缺省继承大卡框品、未设置则为 norm。power/health 非负，combat_power/shield 可负；四色字段缺省白，可 red/green/purple。负战力/负护甲分别用 `sign_size_minus` 调减号尺寸，缺省为字号一半。卡牌 `entity_art={offset_x,offset_y,scale,rotate}` 保存独立小卡变换并随版本共享；对应 state 的 `art_offset_x/art_offset_y/art_scale/art_rotate` 可临时覆盖。偏移沿用大卡并将大卡框内透明视窗中心对齐小卡中心，默认上移视窗高度 2%，小卡旋转在大卡角度上追加；原生放大等比适配。觉醒牌可用可选 `entity_shikigami` 选择同所属衍生式神的默认基础身材，缺省跟随 `shikigami` |
| 右上组件 | energy / countdown | 均为非负整数、含 0；energy 黄字，countdown 白字。前端互斥，渲染库允许共存且 countdown 后绘制；气绝保留 energy、隐藏 countdown |
| 气绝组件 | defeated_countdown | 非负整数（含 0，供复活过渡帧）或精确字符串 `infinity`；白字，永久气绝经 `numbers/white_inf.png` 绘制 ∞；最后绘制 |

## 资源与类型代码

- 卡牌类型：combat 战斗、spell 法术、form 形态（式神共用）、field 幻境、reinforce 协战。
- 内嵌映射：`ll→power`、`sm→health`、`hj→shield`、`pj→fragile`、`nl→energy`、`nj→intensity`、`zl→combat_power`、`fl→weak`、`sj→bounty`；派系为 hl/cy/ql/zy。
- `stats/` 是大卡与小卡角标资源；小卡战力/乏力也用 `stats/combat_power.png`、`stats/weak.png`。`icons/` 仅用于文本内嵌小图。
- 机制框：`mech/frame_invocation_{3,4,5}.png`、`mech/frame_skill_{3,4,5}.png`、`mech/frame_seal.png`。
- 大卡状态与机制角标：`badges/<中文状态名>.png`，由 `AssetLibrary.BADGE_FILES` 映射英文代码；`shown` 仅大卡，机制 badge 仅 bless/eclipse。
- 归档：`assets/legacy/` 为退役位图，`assets/psd_export/` 为 PSD 图层镜像；二者不作运行时资源、不进 exe。
- 待补：赏金大角标；`icons/bounty.png` 与 `#sj` 已可用。

## 数据与组织

| 术语 | 现行口径 |
|---|---|
| 式神项目 | `library/<项目>/project.yaml + shikigami/ + cards/ + images/`；主要式神上限 49，其他卡牌/衍生物上限 299，按版本组计 |
| 项目 ID / 发布日期 | `project.yaml` 可选三位全库唯一 `id` 与 `release_date`；项目 ID 留空时首次从 051 递增，发布日期只作为新建主要式神空白版本日期的优先值 |
| 自动编号 | store 在保存/上传时为空白 ID 补号；完整规则见 `AGENTS.md` 与 `docs/integration.md`。衍生牌与衍生物式神共用 51–99，从两端取号；中立非协战牌从 19999999 递减 |
| 卡名与文件名脱钩 | YAML 文件名任意，name 是显示与引用口径；主要式神改名联动更新同项目引用。历史无 ID 且按卡名命名的文件在改名时同步重命名，响应带新 stem |
| 名称合法性 | 拒绝空名、首尾空白、路径分隔符、Windows 非法字符/保留设备名、控制字符、`.`/`..` 与点结尾；项目名 `mechanisms` 保留 |
| 版本日期 | 卡牌/机制 `version_date=YYYYMMDD`；卡牌按 id+name、机制按 name 归组，卡牌同组共享 layout/artwork/portrait/entity_art；新版本文件名 `基础stem@日期` |
| 引擎段 | 与 BWPro 对齐的卡牌字段；level/rarity 可缺省表示无等级/无稀有度，协战所属为 shikigami1/2，衍生物式神用 shikigami；衍生牌在新建时用 token 选定并默认无稀有度 |
| 渲染段 | `artwork.images[]={path,offset_x,offset_y,scale,rotate}`，均可缺省；path 缺省为 `<id 或卡名>.png`。主要式神与幻境另有 portrait；小卡有 entity_art；单卡另有稀疏 layout |
| 布局配置 | 统一读写 `$HOME/.bwpdiy/layout.json`；保存递归省略包内固定默认值，读取补齐。六类型按类型 × 框品解耦，框品保存相对当前常规框的增量，单卡再稀疏覆盖。对局式神、幻境小图与机制为独立段，不参与六类型传播；布局页两类小卡均 2 倍显示 |
| 扩展选项 | 「手动调整布局」控制布局页与单卡布局入口；「扩展功能」控制制作页对局临时状态、N/无稀有度、无等级、派系/内嵌派系样式及主要式神头像/幻境小图控件。关闭只隐藏控件，不清值；派系“默认样式”偏好仅存浏览器并用于新建作品 |

## 机制

机制统一保存在 `library/mechanisms/*.yaml`，字段为 `name/frame/text/version_date`，可选 `badge/inline_faction_style/chars_per_line/global/project/shikigami`。缺省 `global=true`；非全局机制必须有所属项目，可进一步归属主要式神，同组版本共享归属，项目/式神改名同步引用。新建时空白版本日期优先取所属式神最早版本日期，项目级机制取项目发布日期，均无则取当天；显式日期不覆盖。

- 列表逐级显示全局机制、当前项目机制与当前式神机制；新建或取消全局时按最近选择确定归属（式神优先），无项目上下文则拒绝。选中全局机制会清空项目/式神/卡牌选择。

- frame：invocation 灵咒框 / skill 关键字框 / seal 加护蚀印框。原版游戏无「技能」概念，界面与文档统一使用「关键字」；归档素材文件名除外。
- 名称金色、左对齐、字号略大于正文且不加粗；名称与描述之间空一行，描述逐行左对齐，正文色按框体。seal 的 bless/eclipse 角标使名称自动右移。
- 内容行数 = 名称 + 空行 + 描述行，下限 2；行高由正文字号决定。原生 3–5 行直接用对应素材，其余从素材中部裁拼，框高随内容变化。
- `chars_per_line` 为正整数，条目与调用缺省 12，决定文本宽和框宽；`font_scale` 同步缩放文字、文本区、框宽/横向偏移和行高，保持每行字数，不缩放角标。
- 布局「机制」段三类共用 `name_size/text_size/icon_scale`；`frames.<frame>` 各有 `text_x/text_dy/width`，seal 另有 `badge_size/badge_pos`。名称与描述同左缘，不单独偏移；文本区无固定高度。
- 描述支持高亮、内嵌图标和行首标点避让，不支持卡牌 `text_layout`。
