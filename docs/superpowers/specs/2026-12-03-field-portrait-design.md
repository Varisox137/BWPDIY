# 幻境斜方框小图设计

## 目标

为所有幻境牌增加与主要式神头像一致的斜方框小图预览、独立卡图变换和导出能力；小图右下角显示耐久大图标与白色耐久数值。渲染核心同时提供给 BWPro 调用的公开入口，可直接指定耐久数值。

版本定为 2.1.0。本轮只构建预览 exe，不创建 GitHub Release。

## 方案

复用现有 `portrait` 数据结构、`duo_frame` 单槽位渲染、预览接口和前端交互，不为幻境另建一套编辑器或布局系统。

### 数据与界面

- `portrait` 从式神专属扩展为「主要式神与幻境牌可用」，字段仍为 `offset_x/offset_y/scale/rotate/frame`，缺省值不变。
- 幻境的 `portrait` 独立于大卡 `artwork`，同组历史版本继续共享该配置。
- 幻境表单在「扩展功能」和斜方框开关开启时显示独立的小图偏移、缩放、旋转输入；支持鼠标拖拽、滚轮缩放和右键滚轮旋转。
- 大卡预览下方以 2 倍尺寸显示小图；幻境不显示派系标。导出按钮命名为「导出小图」，文件名为 `<卡名>_小图.png`，式神原有「导出头像」行为不变。
- 衍生物式神仍不提供该功能，其他卡牌类型不开放 `portrait`。

### 渲染与布局

- 使用独立 `幻境小图.elements.duo_frame/durability` 布局，不再读取协战双框或大卡幻境布局。
- 布局采用 2 倍实际画布坐标：`duo_frame.pos` 控制底图中心，`durability.pos` 控制耐久中心；框尺寸、框线偏移、图标和数字样式均可独立调整。
- 底图与卡图保持菱形裁剪；幻境不绘制派系标和 `highlight_1` 橙色高光，仅保留 `frame_1` 框线。式神头像与协战双框仍保留原高光。
- 耐久使用 `stats/intensity.png` 大图标与现有位图数字渲染，固定白色，不读取大卡 `durability_color`。
- 耐久为无符号非负整数，0 也绘制；画布边界包含框、卡图、耐久图标和多位数数值。
- 原生 `width/height` 调用按 `render_scale/2` 重算全部几何，禁止先渲染默认成品再缩放。
- `with_frame=False` 省略框线，仍保留菱形卡图与耐久角标。

### BWPro 调用入口

在 `bwpdiy.render.duo` 提供 `render_field_portrait`，与编辑器共用实现：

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
) -> Image.Image
```

- `elem` 与 `durability_elem` 分别取 `幻境小图` 布局的 `duo_frame` 和 `durability`。
- `art_ref` 使用独立的小图卡图变换，建议传绝对图片路径；`None` 表示空槽位。
- `durability` 必须是非负整数且最多 10 位，固定使用白色位图数字；入口不提供颜色参数。
- `width/height` 与现有头像入口采用相同校验和原生重绘规则。
- 可选 `info` 回填 `crop_origin`，供布局页覆盖层和鼠标坐标换算。

现有 `render_portrait` 的签名与式神结果保持不变。

### Web 接口

沿用 `/api/projects/{project}/cards/{card}/portrait_preview`：

- 主要式神走原逻辑；幻境走 `render_field_portrait`，从表单或落盘数据读取 `portrait` 和 `durability`，忽略 `durability_color`。
- 其他类型继续返回 400；衍生物式神继续拒绝。
- 卡图路径约束、缺图空槽位、未保存表单覆盖和异常处理沿用现有口径。

新增 `/api/field-portrait-preview`：使用内置样图和独立 `幻境小图` 布局，供全局布局页调参，不读写用户作品。`PUT /api/layout` 校验该段的 `duo_frame/durability` 对象和有限数值。

## 测试与验收

- 渲染：幻境小图包含框线、卡图和白色耐久；不读取橙色高光；独立布局位置和卡图变换生效；原生尺寸不被二次缩放。
- schema：主要式神和幻境接受 `portrait`，其他类型拒绝；既有数值和变换校验保持有效。
- Web：幻境预览及未保存覆盖成功；独立布局段可保存、回读和预览；其他类型和衍生物式神仍拒绝。
- 前端：布局页顺序为六卡型、式神小卡、幻境小图、机制；两类小卡均为 2 倍预览；幻境属性不含第二槽位、派系和高光。
- 运行受影响测试及 Node 前端测试，构建前跑全量测试；实际启动 2.1.0 exe 验证版本、编辑器页面和幻境小图接口。
- 构建 `releases/BWPDIY-v2.1.0.exe` 供试用，不发布 Release。

## 非目标

- 不在线版新增对应编辑界面。
- 不为其他卡牌类型开放斜方框小图。
