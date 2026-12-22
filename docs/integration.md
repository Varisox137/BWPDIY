# BWPro 集成 BWPDIY 渲染库

本文是与源码同步的集成契约。BWPro 应直接导入 `bwpdiy.render` 获取 PIL 图片，不需要启动 FastAPI/WebGUI，也不应通过 HTTP 调用编辑器进程。

## 1. 安装与依赖

要求 Python ≥ 3.12。BWPro 可选择 Python 包集成或源码树集成；两种方式都必须另行确认 `assets/` 资源路径。

### Python 包集成

在 BWPro 项目根目录执行（路径按实际位置调整）：

```bash
uv add --editable ../BWPDIY
```

editable 安装只解决 Python 导入，**不会自动解决 `assets/` 路径**。标准同级目录可由 BWPro 适配层推导资源根；worktree、非同级目录或便携部署必须显式配置 BWPro 的环境变量：

```bash
BWP_DIY_ROOT='D:/Programming/BWPDIY'
BWP_DIY_LIBRARY='D:/Programming/BWPro/library'
```

`BWP_DIY_ROOT` 指向包含 `bwpdiy/` 与 `assets/` 的仓库根；`BWP_DIY_LIBRARY` 指向 BWPro 使用的卡牌与机制配置库，不是美术资源目录。

基础安装只包含渲染所需的 Pillow；不会安装 PyYAML、FastAPI 或 Uvicorn。只有需要运行 BWPDIY 卡牌库和 WebGUI 时才使用：

```bash
uv add --editable "../BWPDIY[web]"
```

### 源码树集成

不安装包时，BWPro 适配层可将 `BWP_DIY_ROOT` 加入 `sys.path`，并以该根的 `assets/` 作为 `assets_dir`：

```python
import os
import sys
from pathlib import Path

root = Path(os.environ["BWP_DIY_ROOT"])
if str(root) not in sys.path:
    sys.path.insert(0, str(root))
assets = root / "assets"

from bwpdiy.render import render_card, render_entity
```

无论采用哪种方式，渲染层都只加载 `bwpdiy.render`，不导入 store、FastAPI 或 WebGUI。BWPDIY 自身的开发环境直接执行 `uv sync`，开发依赖组已包含 Web、测试与构建依赖。

所有入口返回 `PIL.Image.Image`，调用方负责保存 PNG、转为字节或交给 GUI 使用。资源缺失、卡图缺失、非法字段和非法尺寸会抛出异常；库本身不会静默替换占位卡。

## 2. 资源与卡图路径

- `assets_dir`：BWPDIY 的 `assets/` 目录，含牌框、字体、图标等资源。开发版可用 `bwpdiy.resources.default_assets_dir()`；BWPro 集成时建议显式配置路径。
- 卡牌 `_base_dir`：用户卡图根目录。`artwork.images[0].path` 相对该目录解析，绝对路径也必须位于该目录内，否则抛出 `ValueError`。
- 未提供 `artwork.images[0].path` 时，回退为 `<id 或卡名>.png`。
- 当前渲染只消费 `artwork.images[0]`；多张异画的选择由调用方先完成，再把目标图片放到首项。
- `artwork` 变换：`offset_x/offset_y` 为图像相对画布的偏移，正值向右/向下；`scale > 0`；`rotate` 为绕图片中心的顺时针角度。
- BWPDIY 保存卡牌、机制、项目和全局布局时省略固定默认键值及空变换段，读取时自动补齐；卡牌内容、归属和相对当前布局的单卡覆盖不按界面缺省删除。幻境 `portrait.scale` 缺省为 2，其余变换缩放缺省为 1。显式 `chars_per_line` 始终保留，缺省才是按机制布局计算。

自动编号属于 BWPDIY 的 store/web 层，不是渲染入口的职责。其中立非协战牌从 `19999999` 起全库递减；BWPro 仓库自身的 ID 校验、默认示例与相关测试后续另批同步，本文不表示该配套已经完成。

## 3. 完整大卡 `render_card`

```python
render_card(
    card: dict,
    assets_dir: Path,
    layout: dict | None = None,
    crop: bool = True,
    info: dict | None = None,
    width: int | None = None,
    height: int | None = None,
    semantic_terms=None,
) -> Image.Image
```

最小示例：

```python
from pathlib import Path
from bwpdiy.render import render_card

assets = Path("D:/Programming/BWPDIY/assets")
images = Path("D:/work/bwpdiy-images")
card = {
    "type": "式神",
    "id": "900001",
    "name": "自定义式神",
    "level": 1,
    "rarity": "R",
    "power": 2,
    "health": 3,
    "description": "己方回合开始时，获得1#ll。",
    "_base_dir": str(images),
    "artwork": {"images": [{
        "path": "900001.png",
        "offset_x": 0,
        "offset_y": 0,
        "scale": 1.0,
        "rotate": 0,
    }]},
}

image = render_card(card, assets)
image.save("card.png")

# 按目标宽度原生重绘文字、图标、卡图和布局，不是先出图再 resize。
large = render_card(card, assets, width=image.width * 2)
large.save("card@2x.png")
```

卡牌主要字段：

- 通用：`type`、`name`、`description`、`level`、`rarity`、`frame_variant`、`special_type`、`version_date`、`inline_faction_style`、`text_layout`、`text_font_size`。
- 类型：式神/战斗/法术/形态/幻境/协战；式神/形态使用 `power/health`，幻境使用 `durability`，战斗使用 `power+/shield+`，觉醒法术使用 `power+/health+`。
- 可选：`evolve`、`level_color`、各数值的 `<field>_color`、`footer`、`layout`。勾玉支持 `yellow/cyan/purple/red/blue/brown/greyblue/orange` 八色；`level_4_*` 与 `level_3_4_*` 仅为备用命名，当前等级仍为 1–3。
- `text_layout` 为 `smart/off`，旧 `wrap` 作为 `smart` 兼容别名，缺省 `smart`：智能模式独立开头纯关键字短句并比较条件类标签前的断行；单行的标签前缀至少占可用宽 35% 才自动断行，已自然排成多行的前缀不受此限。全局优先最大字号，20/16/12 及以下分别要求至少 4/5/6 行，无满足解时回退最大字号可行结果；同字号跨竖直避让位置与临时缩宽结果先选最少行数，同行数再避免闭标点/句读位于行首及比较/运算符、前引号或开括号留在行尾，再避免高亮短语跨行、内嵌图标位于行首；DP 随后从首行起逐行优先不拆领域词、完整子句边界和较大实际行宽，再比较后续行，完全相同则沿用最大填充贪心。领域词典内置通用词与官方式神名，并动态使用卡名、所属/协战/衍生式神名；`semantic_terms` 可传入本次渲染的额外领域词（如相关机制/灵咒名），仅影响智能换行且不写入卡牌。桌面编辑器自动筛选全局、当前项目及所属式神机制，协战牌包含双方。最终智能模式在相邻行实际可见宽度比低于 0.5 时，从后向前局部双向移动内容；达标候选先比较断行质量，再优先子句标点边界和最少移动；字号、行数、强制分段及居中不变；所有行严格居中，并按文字与角标实际非透明像素检测遮挡；不修改传入布局。`off` 仅显式换行、不避让角标，`text_font_size` 可用 1–128 整数覆盖文本区最大字号。文本区四边至少保留 4px，原生尺寸调用等比缩放。描述行间空白随实际字号取字高的 1/3。换行与水平居中按整行文字掩膜的最紧边界测宽，段内 advance/字距不变。这些字段属于卡牌描述，不影响机制正文。
- `inline_faction_style` 为整数 1/2/3，缺省 1，控制本条卡牌描述中全部 `#hl/#cy/#ql/#zy` 内嵌派系图标；不再按墨染框自动切换派系文件。
- 稀有度为 N/R/SR/SSR。R/SR/SSR 按框品读取专图，缺失时回退常规版；协战同样回退常规版，不使用独立 `reinforce_*` 花标，N 始终读取 `N.png`。
- 临时渲染字段 `burst`：带符号整数，绝对值最多 10 位；非零时在卡牌右上角的独立 `pos` 布局位置绘制能量图标与 `+N`/`-N`，0 或缺省不绘制。旧等级相对 `offset` 布局在加载时按新旧默认位置差迁移，直接传入的旧布局仍可渲染。仅战斗/法术/形态/幻境支持，式神/协战直接忽略该字段；WebGUI 输入框仅允许非正整数，但渲染库仍接受带符号整数。`burst` 不属于 store 卡牌 schema，WebGUI 不持久化；BWPro 需要时应在调用 `render_card` 的渲染字典中临时传入。
- 临时渲染字段 `status`：`None`（缺省）/`bless`（加护）/`eclipse`（蚀印）/`bond`（缘结）/`curse`（诅咒）/`radiance`（天晖）/`nightmare`（梦魇）/`eternal`（无始无终）/`endless`（无穷无尽）/`unused`（未使用）/`multi_status`（多状态）/`shown`（已展示），无等级卡也绘制；六类型布局均有独立 `status` 元素，以等级锚点加 `offset` 定位并用 `icon_size` 控制尺寸。资源保留中文文件名，由 `AssetLibrary.BADGE_FILES` 映射。状态标越出 512 基础画布时会扩展工作边界，最终紧致导出保留完整图标，原生宽高调用同样适用。它不属于 store schema、不由 WebGUI 持久化；这些状态仅用于大卡，不是机制 badge。
- 数值使用 `numbers/<color>_<name>.png` 位图：白/红/绿/紫/橙分别对应 white/red/green/purple/orange，yellow 运行时映射 orange；数字与带符号多位整数按 `font_size` 指定的目标高度逐字原生缩放，再按墨迹间距拼接，正负号读取同色位图。布局中遗留的 `stroke_width` 可保留校验兼容，但不参与数字绘制。
- 所有卡牌数值与对局状态数值均最多 10 位，即绝对值不超过 `9999999999`；非负字段另有各自下限。
- 协战：`shikigami1/shikigami2`、可选 `duo_frame`。由 WebGUI 注入的双头像内部键 `_duo` 属于高级集成数据，普通 BWPro 卡面调用无需提供。

`layout` 是**该卡类型与框品的单套有效布局**，不是完整布局字典。缺省时自动读取运行环境布局并合并卡内 `layout` 稀疏覆盖。需要手动构造时：

```python
from bwpdiy.render.layout import get_type_layout, load_layouts, merge_card_layout

layouts = load_layouts(assets)
base = get_type_layout(layouts, card["type"], card.get("frame_variant", "norm"))
effective = merge_card_layout(base, card.get("layout"))
image = render_card(card, assets, layout=effective)
```

默认 `crop=True` 返回透明边裁齐的大卡，高度通常为 512，宽度随框体与外扩元素变化；`crop=False` 返回内部工作画布。传入 `info={}` 时回填 `anchor_x` 和 `crop_origin`，主要用于编辑器坐标换算。

## 4. 对局式神小卡 `render_entity`

```python
render_entity(
    card: dict,
    state: dict,
    assets_dir: Path,
    layout: dict | None = None,
    crop: bool = True,
    info: dict | None = None,
    width: int | None = None,
    height: int | None = None,
) -> Image.Image
```

```python
from bwpdiy.render import render_entity

state = {
    "level": 2,
    "level_color": "yellow",
    "frame_variant": "norm",  # norm/blue/black/red；缺省继承 card.frame_variant，未设置则为 norm
    "power": 3,
    "health": 4,
    "combat_power": 1,
    "shield": -2,          # 正值护甲、负值破甲；combat_power 正/负对应战力/乏力
    "energy": 0,           # 非负整数，含 0；可与 countdown 同时存在
    "countdown": None,      # 非负整数，含 0（供触发动画）；气绝时不绘制普通倒计时
    "defeated_countdown": "infinity",  # 非负整数（含 0）或 infinity；永久气绝绘制 ∞
    "art_scale": 1.5,     # 可选临时覆盖；缺省读取 card.entity_art.scale，再缺省为 1
    "art_offset_x": 7,    # 可选临时覆盖；缺省读取 card.entity_art.offset_x
    "art_offset_y": -3,
    "art_rotate": 15,     # 可选临时覆盖；在大卡 artwork.rotate 基础上追加
    "power_color": "green",
    "health_color": "red",
}
entity = render_entity(card, state, assets, width=192)
entity.save("entity.png")
```

- 适用来源：式神、形态或任意 `evolve: true` 的卡牌；其他类型抛出 `ValueError`。
- `frame_variant` 为 `norm/blue/black/red`；state 未提供时继承 `card.frame_variant`，卡牌也未提供则为 `norm`。非法值抛出 `ValueError`。
- `level` 为 0–3；0 只绘制底框和卡图，不绘制等级标、数值角标及状态组件。
- `power/health` 必须非负；`combat_power/shield` 可为负。四个数值颜色均可选 `red/green/purple`，缺省白色，均复用大卡位图数字；负战力/负护甲保留负号并分别使用乏力/破甲图标，正值不带加号，两项布局分别支持 `sign_size_minus`（缺省为字号一半），符号与数字整体居中并计入紧致边界。战力/乏力读取 `stats/combat_power.png` 与 `stats/weak.png` 大图标；仅描述文本内嵌 `#zl`/`#fl` 使用 `icons/` 小图。
- `energy/countdown/defeated_countdown` 为临时状态，不写入卡牌。energy 与 countdown 可同时非空，绘制顺序为能量在下、倒计时在上；气绝保留 energy 并隐藏 countdown，仅灰化底框和卡图，气绝组件最后绘制。永久气绝只接受精确字符串 `"infinity"`，读取 `numbers/white_inf.png`。
- 卡牌可用 `entity_art: {offset_x, offset_y, scale, rotate}` 保存独立的小卡卡图变换，与同组版本共享；缺省不设置时结果不变。对应 state 键为 `art_offset_x/art_offset_y/art_scale/art_rotate`，仅对本次调用临时覆盖卡牌配置；偏移和追加旋转绝对值不超过 4096，原生放大时等比缩放。
- `layout` 使用布局字典的「对局式神」独立段；缺省读取包内默认段。小卡基础框为 96×144，外扩元素会扩大最终紧致边界；卡图沿用大卡偏移并将大卡框内透明视窗中心对齐小卡中心，默认再上移视窗高度的 2%。`energy`、`countdown` 与 `defeated` 是独立的 counter 元素，分别配置图标和数字，复用位图数字渲染、边界准备与原生缩放。2.0 起不再迁移旧 `right_top` 或 64×96 配置。
- `entity_eligible(card)` 可预先判断来源是否支持；`validate_entity_state(state)` 可单独取得规范化状态。

## 5. 式神头像与幻境小图

```python
render_portrait(
    lib: AssetLibrary,
    elem: dict,
    art_ref: dict | None,
    faction: str | None,
    scale: float = 2,
    faction_style: int | None = None,
    with_frame: bool = True,
    width: int | None = None,
    height: int | None = None,
) -> Image.Image
```

头像入口使用协战双式神框的单槽位布局。`art_ref.path` 应是可读取的图片路径，集成时建议传绝对路径；缺图可传 `None`，得到空头像槽位。

```python
from bwpdiy.render.assets import get_library
from bwpdiy.render.portrait import render_portrait
from bwpdiy.render.layout import load_layouts

lib = get_library(assets)
elem = load_layouts(assets)["协战"]["elements"]["duo_frame"]
art = {
    "path": str((images / "900001.png").resolve()),
    "offset_x": 0,
    "offset_y": 0,
    "scale": 1.0,
    "rotate": 0,
}
portrait = render_portrait(lib, elem, art, "红莲", faction_style=2)
portrait.save("portrait.png")

bare = render_portrait(lib, elem, art, "红莲", with_frame=False)
```

`with_frame=False` 只保留菱形裁剪头像，不绘制斜方框和派系标。默认输出为方形，尺寸由 `scale` 与布局共同决定。

### 幻境小图 `render_field_portrait`

```python
render_field_portrait(
    lib: AssetLibrary,
    elem: dict,
    art_ref: dict | None,
    durability: int,
    durability_elem: dict,
    scale: float = 2,
    with_frame: bool = True,
    width: int | None = None,
    height: int | None = None,
    info: dict | None = None,
    with_icon: bool = True,
    with_number: bool = True,
    glow: bool = True,
) -> Image.Image
```

```python
from bwpdiy.render.portrait import render_field_portrait

layouts = load_layouts(assets)
field_layout = layouts["幻境小图"]["elements"]
field = render_field_portrait(
    lib, field_layout["duo_frame"], art, 5, field_layout["durability"])
field.save("field_portrait.png")
```

`art_ref` 使用独立于大卡 `artwork` 的小图变换，未提供 `art_ref.scale` 时缺省为 `2.0`，显式传值不受影响。`elem` 与 `durability_elem` 均取独立 `幻境小图` 布局，采用 2 倍实际画布坐标，分别控制底图中心和耐久中心，不再读取协战或大卡幻境布局。`durability` 为 0–9999999999 的非负整数，0 也绘制；右下角使用 `stats/intensity.png` 大图标和固定白色位图数字，入口不提供颜色参数，也不读取大卡 `durability_color`。`with_icon=False` 只关闭图标，`with_number=False` 只关闭数值，两者可独立组合。小图不画派系标，仅使用专用 `field_highlight` 银框；`glow=True`（缺省）直接呈现原始解包素材的紫色泛光，`glow=False` 通过 alpha 去除紫色像素，两种状态尺寸与位置一致。`icon/number/glow` 均为临时预览参数，编辑器的保存与备份会剔除，不进入作品 YAML。`with_frame=False` 省略银框但保留菱形卡图及已启用的耐久组件。`width/height` 遵循相同的原生重绘规则，已绘制组件均计入输出边界；可选 `info` 回填 `crop_origin`，供布局编辑器换算覆盖层坐标。多位数字统一按逐行实际墨迹的最小水平间距 `font_size/20` 拼接；布局页 2 倍显示时该间距也同步放大，不改变导出数值。

## 6. 机制描述框 `render_mechanism`

```python
render_mechanism(
    mech: dict,
    assets_dir: Path,
    layout: dict | None = None,
    info: dict | None = None,
    chars_per_line: int | None = None,
    font_scale: float = 1.0,
) -> Image.Image
```

```python
from bwpdiy.render.mech import render_mechanism

mech = {
    "name": "自定义机制",
    "frame": "invocation",       # invocation / skill / seal
    "text": "[[唯一]]。\n己方回合开始时，获得1#ll与#hl。",
    "inline_faction_style": 2,   # 可选 1/2/3，缺省 1；控制本条全部派系小标
}
image = render_mechanism(mech, assets, chars_per_line=12)
image.save("mechanism.png")

scaled = render_mechanism(mech, assets, chars_per_line=12, font_scale=2)
```

机制框不使用大卡的 `width/height`：

- `chars_per_line` 为正整数，按每行字数决定文本宽和框宽；`None` 使用「机制」布局中的文本宽。
- `font_scale` 同步缩放名称/正文字号、文本区、框宽、横向偏移和框行高，保持每行字数，不缩放加护/蚀印角标。
- `inline_faction_style` 与卡牌字段同口径，逐条目选择 `icons/faction_<color>_<1/2/3>.png`，不随框体自动切换。
- `badge` 仅 `seal` 框可用，取 `bless` 或 `eclipse`，读取 `badges/` 独立角标；`shown` 仅是大卡临时 status，不能作为机制 badge。
- `layout` 使用「机制」段；`info={}` 回填裁剪后文本块 `{text_x, text_top, text_width, text_height}`。

## 7. 尺寸、文本与异常约定

大卡、小卡和头像的 `width/height` 规则一致：

- 单参数按默认紧致输出比例推算另一维；双参数允许取整造成的 1px 比例误差，不一致抛出 `ValueError`。
- 必须是正整数，单边 ≤ 8192，总像素 ≤ 64,000,000。
- 按目标比例重新计算布局、字体、图标、卡图和间距，最后只裁齐或补透明边，不重采样默认成品；位图数字以缩放后的 `font_size` 为目标高度，遗留 `stroke_width` 不产生描边。

描述文本支持 `[[关键字]]` 高亮和 `#xx` 内嵌图标；未匹配的双括号按普通文本显示，未知图标代码会报错。卡图与中间缩放缓存有像素上限，防止异常输入造成过量内存分配。

常见异常：

- `ValueError`：未知类型、非法字段、非法尺寸、卡图路径越界、机制参数不合法。
- `FileNotFoundError`：美术资源或卡图不存在。
- Pillow 解码异常：图片损坏或格式不受支持。

BWPro 应在自身边界捕获并记录异常，再决定使用占位图或取消操作，不要把异常文本直接当作用户输入拼接到页面 HTML。调用方至少应检查：

- 日志包含渲染类型、卡牌/式神 id、资源根和异常堆栈；相同失败可做有界去重，但不能静默吞掉。
- 占位图只是显示策略，不代表渲染成功；预热、缓存状态和设置页不得把空图或占位图计为成功。
- 失败结果不得进入可跳过后续重试的成功清单，修复资源或配置后应自动参与下一次预热。
- `width/height` 在适配层校验为正整数，非法输入应记录并暴露原因，不能表现为无上下文的“无图”。

## 8. 缓存与资源更新

集成中有三层独立缓存，不能把它们视为同一个失效机制：

1. **BWPDIY 资源缓存**：`get_library(assets_dir)` 按资源根共享字体、牌框和卡图缓存。运行中替换美术资源后应重启 BWPro 进程；仅修改卡牌字典不需要重建 `AssetLibrary`，内部卡图缓存按路径和修改时间识别更新。
2. **BWPro 图片缓存**：大卡、小卡和头像的磁盘或 LRU 缓存由 BWPro 适配层负责。缓存身份应覆盖卡牌负载、有效布局、配置与资源指纹、渲染器版本和目标尺寸；图片推荐使用内容 SHA-256，避免同路径、同大小且保留 mtime 的替换产生旧图。
3. **BWPro 预热清单**：manifest 是“哪些静态结果可跳过”的成功记录，不是条目数量清单。只有实际得到非空图片的条目才能写入；失败条目必须保留下次重试所需的信息。

重启 BWPDIY 编辑器或仅看到图片 mtime 变化，并不保证后两层全部失效。BWPro 应主动计算内容摘要和配置/资源指纹，并确保失败结果可重试；清理其中一层也不代表其他层已清理。

## 9. 最小集成自检

以下示例不启动 WebGUI，使用一张临时卡图依次检查大卡、小卡、头像和机制框。路径按实际部署调整；在 BWPro 环境已能导入 `bwpdiy` 后执行：

```python
import logging
import tempfile
from pathlib import Path

from PIL import Image

from bwpdiy.render import render_card, render_entity
from bwpdiy.render.assets import get_library
from bwpdiy.render.portrait import render_portrait
from bwpdiy.render.layout import load_layouts
from bwpdiy.render.mech import render_mechanism

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bwpro.integration")
assets = Path("D:/Programming/BWPDIY/assets")

with tempfile.TemporaryDirectory() as temp:
    images = Path(temp)
    art_path = images / "900001.png"
    Image.new("RGBA", (64, 64), "#336699").save(art_path)
    art = {
        "path": art_path.name,
        "offset_x": 0,
        "offset_y": 0,
        "scale": 1.0,
        "rotate": 0,
    }
    card_data = {
        "type": "式神",
        "id": "900001",
        "name": "集成自检",
        "level": 1,
        "rarity": "R",
        "power": 2,
        "health": 3,
        "description": "己方回合开始时，获得1#ll。",
        "_base_dir": str(images),
        "artwork": {"images": [art]},
    }
    state = {
        "level": 1,
        "level_color": "yellow",
        "power": 2,
        "health": 3,
        "combat_power": 0,
        "shield": 0,
        "art_scale": 1.0,
    }

    card = render_card(card_data, assets)
    entity = render_entity(card_data, state, assets)
    lib = get_library(assets)
    layouts = load_layouts(assets)
    elem = layouts["协战"]["elements"]["duo_frame"]
    portrait_art = dict(art, path=str(art_path.resolve()))
    portrait = render_portrait(lib, elem, portrait_art, "红莲", faction_style=2)
    mechanism = render_mechanism({
        "name": "集成自检",
        "frame": "invocation",
        "text": "[[唯一]]。\n己方回合开始时，获得1#ll。",
    }, assets, layout=layouts["机制"], chars_per_line=12)

    assert card.width > 0 and card.height > 0
    assert entity.width > 0 and entity.height > 0
    assert portrait.width > 0 and portrait.height > 0
    assert mechanism.width > 0 and mechanism.height > 0

    try:
        render_card(card_data, assets, width=0)
    except ValueError:
        log.exception("预期的非法尺寸异常：id=%s assets=%s", card_data["id"], assets)
    else:
        raise AssertionError("width=0 必须抛出 ValueError")

log.info("四类渲染与非法尺寸自检通过")
```

四项图片均非空且非法尺寸异常能被调用方日志定位，才说明安装、资源与基本调用链路可用。若任一失败，应保留完整堆栈并先检查 `BWP_DIY_ROOT`、`assets/` 和卡图根目录，不要把失败统一转换成空图后再继续预热。
