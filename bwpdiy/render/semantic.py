"""轻量中文领域分词：正向最长匹配与数词量词识别，仅用于自动换行的软评分。"""

_DOMAIN_TERMS = frozenset("""
敌方 己方 双方 我方 式神 派系 牌手 卡牌 手牌 牌库 战斗区 准备区 战斗 伤害 护甲 破甲
力量 生命 耐久 能量 鬼火 回合 开始 结束 受到 造成 获得 失去 恢复 治疗 选择 目标
其他 随机 一个 一名 一张 所有 每个 具有 拥有 使用 打出 出击 攻击 反击 免疫 消灭
气绝 复活 眩晕 移动 投射 贯通 连击 吸血 暴击 不屈 远程 直击 先攻 追猎 必杀 屏障
帷幕 迅捷 昂扬 瞬发 唯一 弹回 疾速 替身 坚毅 突袭 坚守 鼓舞 爆能 运势 觉醒 增强
响应 条件 形态 法术 幻境 灵咒 结附 进场 离场 本局 游戏 永久 临时 基础 能力 自动
触发 额外 再次 重复 等量 点数 剩余 最大 最小 直到 然后 同时 之后 之前 此牌 本牌
""".split())

_SHIKIGAMI_TERMS = frozenset("""
一目连 三目 不知火 久次良 九命猫 书翁 人面树 以津真天 兵俑 净琉璃御前 凤凰火 判官
吸血姬 大天狗 大岳丸 天井下 妖刀姬 妖狐 妖琴师 姑获鸟 孟婆 小鹿男 山兔 山童 山风
巫蛊师 座敷童子 彼岸花 御馔津 日和坊 桃花妖 樱花妖 樱雪姬 武士之灵 河童 泷夜叉姬
海坊主 清姬 源九郎狐 火取魔 烟烟罗 犬神 独眼小僧 白狼 百目鬼 缘结神 般若 茨木童子
荒 萤草 薰 觉 跳跳哥哥 跳跳妹妹 跳跳弟弟 辉夜姬 追月神 酒吞童子 铁鼠 铃鹿御前
镰鼬 阿修罗 雪女 雪童子 青坊主 青蛙瓷器 青行灯 面灵气 食梦貘 饿鬼 鬼使黑 鬼切
鬼童丸 鸦天狗 鸩 冰墙 妖怪屋 小纸人 幽魂形态 棺材 烟烟罗的分身 烬染不夜 番茄
石钵 纸人 鬼使白
""".split())

BUILTIN_TERMS = _DOMAIN_TERMS | _SHIKIGAMI_TERMS

_NUMERALS = frozenset("0123456789零〇一二三四五六七八九十百千万亿两")
_CLASSIFIERS = tuple(sorted((
    "回合", "点", "次", "名", "张", "个", "位", "层", "枚", "种", "段", "只", "条",
    "件", "项", "步", "轮", "刀", "击", "份", "队", "组", "副", "颗", "滴", "片", "根", "座",
    "本", "册", "套", "阵", "场", "局",
), key=len, reverse=True))


def _is_numeral(char):
    return char is not None and char in _NUMERALS


def _numeric_match_length(chars, start):
    if start >= len(chars) or not _is_numeral(chars[start]):
        return 0
    end = start + 1
    while end < len(chars) and _is_numeral(chars[end]):
        end += 1
    for classifier in _CLASSIFIERS:
        size = len(classifier)
        part = chars[end:end + size]
        if len(part) == size and all(part) and "".join(part) == classifier:
            return end - start + size
    return end - start if end - start > 1 else 0


def _numeric_split(left, right):
    start = len(left)
    while start and _is_numeral(left[start - 1]):
        start -= 1
    if start < len(left):
        return bool(right and (_is_numeral(right[0]) or any(
            right.startswith(classifier) for classifier in _CLASSIFIERS)))
    for classifier in _CLASSIFIERS:
        for cut in range(1, len(classifier)):
            if (left.endswith(classifier[:cut]) and right.startswith(classifier[cut:])
                    and _is_numeral(left[-cut - 1:-cut])):
                return True
    return False


class SemanticLexicon:
    def __init__(self, extra_terms=()):
        self.terms = BUILTIN_TERMS | {
            term for term in extra_terms if isinstance(term, str) and len(term) > 1
        }
        self.max_length = max(map(len, self.terms))
        self.split_pairs = frozenset(
            (term[:cut], term[cut:])
            for term in self.terms for cut in range(1, len(term))
        )

    def _match_length(self, chars, start):
        numeric = _numeric_match_length(chars, start)
        if numeric:
            return numeric
        for length in range(min(self.max_length, len(chars) - start), 1, -1):
            part = chars[start:start + length]
            if all(part) and "".join(part) in self.terms:
                return length
        return 1

    def tokenize(self, text):
        chars = list(text)
        tokens = []
        start = 0
        while start < len(chars):
            length = self._match_length(chars, start)
            tokens.append(text[start:start + length])
            start += length
        return tokens

    def split_points(self, items):
        chars = [value if kind == "char" and value != "\n" else None
                 for kind, value, _ in items]
        points = set()
        start = 0
        while start < len(chars):
            length = self._match_length(chars, start)
            points.update(range(start + 1, start + length))
            start += length
        return frozenset(points)

    def count_line_splits(self, lines):
        count = 0
        for left, right in zip(lines, lines[1:]):
            if left[-1][0] != "char" or right[0][0] != "char":
                continue
            left_text = "".join(value for kind, value, _ in left if kind == "char")
            right_text = "".join(value for kind, value, _ in right if kind == "char")
            count += (_numeric_split(left_text, right_text)
                      or any(left_text.endswith(prefix) and right_text.startswith(suffix)
                             for prefix, suffix in self.split_pairs))
        return count


DEFAULT_LEXICON = SemanticLexicon()


def tokenize_text(text):
    return DEFAULT_LEXICON.tokenize(text)
