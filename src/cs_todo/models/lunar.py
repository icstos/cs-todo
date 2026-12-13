"""农历：把公历日期换算成农历月日，并给出格子里那一行小字。

日历如果只说"12月13日"，用户还得自己心算离过年还有多久；补一行"冬月初五"，
节气和年味就都在了。

## 为什么自带一份数据表

农历不是公式能直接算出来的：朔望月的长度、闰月插在哪个月，都由天文观测定，
历史上还改过历。可靠的做法是查表 —— 1900–2100 每年一个整数，编码了十二个月的
大小月、闰哪个月、闰月大小。这份表是通行的农历数据集，本模块只做读表与换算，
**不预测 2100 年之后**：超出范围时返回 ``None``，调用方安静地不显示。

## 格子里的那一行字

一行只有三四个字的空间，所以按信息量排序取一个：

1. **节日** 优先（春节、元宵、端午、中秋……）—— 这几天的农历日人人皆知，写了
   节日反而比"正月初一"更亲切；
2. **初一** 显示月名（正月 / 冬月 / 腊月）—— 一个月的开头值得点明；
3. 其余显示日名（初二 … 廿九 / 三十）。

闰月的日子带"闰"字（`闰六月初一`），节日只落在非闰月：闰月不算过节。

全是纯函数：没有 IO、没有时区换算（农历按本地日历日算，调用方给 ``date`` 即可），
脱离界面就能断言。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

__all__ = [
    "LunarDate",
    "lunar_label",
    "lunar_of",
    "lunar_text",
]

#: 1900–2100 每年一个整数：低 4 位 = 闰月月份（0 = 无闰），0x10000 位 = 闰月是否 30 天，
#: 其余 12 位从高到低对应正月…十二月，1 = 30 天、0 = 29 天。
_LUNAR_INFO: tuple[int, ...] = (
    0x04BD8, 0x04AE0, 0x0A570, 0x054D5, 0x0D260, 0x0D950, 0x16554, 0x056A0, 0x09AD0, 0x055D2,
    0x04AE0, 0x0A5B6, 0x0A4D0, 0x0D250, 0x1D255, 0x0B540, 0x0D6A0, 0x0ADA2, 0x095B0, 0x14977,
    0x04970, 0x0A4B0, 0x0B4B5, 0x06A50, 0x06D40, 0x1AB54, 0x02B60, 0x09570, 0x052F2, 0x04970,
    0x06566, 0x0D4A0, 0x0EA50, 0x06E95, 0x05AD0, 0x02B60, 0x186E3, 0x092E0, 0x1C8D7, 0x0C950,
    0x0D4A0, 0x1D8A6, 0x0B550, 0x056A0, 0x1A5B4, 0x025D0, 0x092D0, 0x0D2B2, 0x0A950, 0x0B557,
    0x06CA0, 0x0B550, 0x15355, 0x04DA0, 0x0A5B0, 0x14573, 0x052B0, 0x0A9A8, 0x0E950, 0x06AA0,
    0x0AEA6, 0x0AB50, 0x04B60, 0x0AAE4, 0x0A570, 0x05260, 0x0F263, 0x0D950, 0x05B57, 0x056A0,
    0x096D0, 0x04DD5, 0x04AD0, 0x0A4D0, 0x0D4D4, 0x0D250, 0x0D558, 0x0B540, 0x0B5A0, 0x195A6,
    0x095B0, 0x049B0, 0x0A974, 0x0A4B0, 0x0B27A, 0x06A50, 0x06D40, 0x0AF46, 0x0AB60, 0x09570,
    0x04AF5, 0x04970, 0x064B0, 0x074A3, 0x0EA50, 0x06B58, 0x05AC0, 0x0AB60, 0x096D5, 0x092E0,
    0x0C960, 0x0D954, 0x0D4A0, 0x0DA50, 0x07552, 0x056A0, 0x0ABB7, 0x025D0, 0x092D0, 0x0CAB5,
    0x0A950, 0x0B4A0, 0x0BAA4, 0x0AD50, 0x055D9, 0x04BA0, 0x0A5B0, 0x15176, 0x052B0, 0x0A930,
    0x07954, 0x06AA0, 0x0AD50, 0x05B52, 0x04B60, 0x0A6E6, 0x0A4E0, 0x0D260, 0x0EA65, 0x0D530,
    0x05AA0, 0x076A3, 0x096D0, 0x04AFB, 0x04AD0, 0x0A4D0, 0x1D0B6, 0x0D250, 0x0D520, 0x0DD45,
    0x0B5A0, 0x056D0, 0x055B2, 0x049B0, 0x0A577, 0x0A4B0, 0x0AA50, 0x1B255, 0x06D20, 0x0ADA0,
    0x14B63, 0x09370, 0x049F8, 0x04970, 0x064B0, 0x168A6, 0x0EA50, 0x06B20, 0x1A6C4, 0x0AAE0,
    0x0A2E0, 0x0D2E3, 0x0C960, 0x0D557, 0x0D4A0, 0x0DA50, 0x05D55, 0x056A0, 0x0A6D0, 0x055D4,
    0x052D0, 0x0A9B8, 0x0A950, 0x0B4A0, 0x0B6A6, 0x0AD50, 0x055A0, 0x0ABA4, 0x0A5B0, 0x052B0,
    0x0B273, 0x06930, 0x07337, 0x06AA0, 0x0AD50, 0x14B55, 0x04B60, 0x0A570, 0x054E4, 0x0D160,
    0x0E968, 0x0D520, 0x0DAA0, 0x16AA6, 0x056D0, 0x04AE0, 0x0A9D4, 0x0A2D0, 0x0D150, 0x0F252,
    0x0D520,
)

#: 农历 1900 年正月初一 = 公历 1900-01-31。所有年份从这里往后逐月累加。
_EPOCH = date(1900, 1, 31)

#: 月名：正月在最前，最后两个月习惯叫冬月与腊月。
_MONTH_NAMES: tuple[str, ...] = (
    "正月",
    "二月",
    "三月",
    "四月",
    "五月",
    "六月",
    "七月",
    "八月",
    "九月",
    "十月",
    "冬月",
    "腊月",
)

#: 日子：初一到三十。
_DAY_NAMES: tuple[str, ...] = (
    "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
    "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
    "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
)

#: 传统节日：(农历月, 农历日) → 名字。只落在非闰月 —— 闰月不算过节。
_FESTIVALS: dict[tuple[int, int], str] = {
    (1, 1): "春节",
    (1, 15): "元宵",
    (2, 2): "龙抬头",
    (5, 5): "端午",
    (7, 7): "七夕",
    (7, 15): "中元",
    (8, 15): "中秋",
    (9, 9): "重阳",
    (12, 8): "腊八",
}


@dataclass(frozen=True, slots=True)
class LunarDate:
    """一个公历日期对应的农历日期。

    Attributes:
        year: 农历年份（干支纪年的数字部分省略，只留数字）。
        month: 1–12。
        day: 1–30。
        is_leap: 是否闰月。
        month_days: 该农历月有几天 —— 用来判断"今天是不是这个月的最后一天"。
        festival: 节日名；平常日子为 ``None``。
    """

    year: int
    month: int
    day: int
    is_leap: bool
    month_days: int
    festival: str | None = None

    @property
    def month_label(self) -> str:
        """月名：``正月`` / ``冬月`` / ``闰六月``。"""
        name = _MONTH_NAMES[self.month - 1]
        return f"闰{name}" if self.is_leap else name

    @property
    def day_label(self) -> str:
        """日名：``初一`` … ``三十``。"""
        return _DAY_NAMES[self.day - 1]

    @property
    def text(self) -> str:
        """完整写法：``农历冬月初五``；节日则写成 ``农历八月十五（中秋）``。"""
        full = f"{self.month_label}{self.day_label}"
        return f"农历{full}" + (f"（{self.festival}）" if self.festival else "")

    @property
    def short(self) -> str:
        """格子里那一行小字：节日 > 初一的月名 > 日名。"""
        if self.festival:
            return self.festival
        if self.day == 1:
            return self.month_label
        return self.day_label


def _leap_month(year: int) -> int:
    """该农历年闰几月；0 表示不闰。"""
    return _LUNAR_INFO[year - 1900] & 0xF


def _leap_days(year: int) -> int:
    """闰月的天数；没有闰月时为 0。"""
    if _leap_month(year) == 0:
        return 0
    return 30 if _LUNAR_INFO[year - 1900] & 0x10000 else 29


def _month_days(year: int, month: int) -> int:
    """农历某个月的天数（不含闰月），``month`` 从 1 开始。"""
    return 30 if _LUNAR_INFO[year - 1900] & (0x10000 >> month) else 29


def _year_days(year: int) -> int:
    """农历一年共几天：十二个月 + 可能的闰月。"""
    total = sum(_month_days(year, month) for month in range(1, 13))
    return total + _leap_days(year)


#: 一行月历要问 42 个日期、每个日期还会被问两三次（颜色 / 节日 / tooltip）。
#: 换算本身要扫两百年的表，缓存一层之后翻月也只有新出现的日期需要真算；
#: 返回值是 frozen 的，共享缓存不会有人改坏它。
@lru_cache(maxsize=2048)
def lunar_of(day: date) -> LunarDate | None:
    """公历日期 → 农历日期；超出 1900–2100 时返回 ``None``。

    Args:
        day: 公历日期（按本地日历日理解，不做任何时区换算）。

    Returns:
        对应的农历日期；范围外为 ``None``。

    Examples:
        >>> lunar_of(date(2026, 2, 17)).short
        '春节'
    """
    if not 1900 <= day.year <= 2100:
        return None

    # 以 1900 年正月初一为原点数天数，再一年一年、一月一月地减回去。
    offset = (day - _EPOCH).days
    if offset < 0:
        return None

    year = 1900
    while year <= 2100:
        days = _year_days(year)
        if offset < days:
            break
        offset -= days
        year += 1
    else:  # pragma: no cover - 2100 年之后已被年份判断挡掉
        return None

    leap = _leap_month(year)
    month = 1
    while month <= 12:
        days = _month_days(year, month)
        if offset < days:
            return _build(year, month, offset + 1, days, False)
        offset -= days
        # 闰月排在同名月之后：过完"六月"才是"闰六月"。
        if month == leap:
            days = _leap_days(year)
            if offset < days:
                return _build(year, month, offset + 1, days, True)
            offset -= days
        month += 1

    return None  # pragma: no cover - 数据表完整时走不到这里


def _build(
    year: int, month: int, day: int, month_days: int, is_leap: bool
) -> LunarDate:
    """装一个 :class:`LunarDate`，顺便把节日与除夕定下来。"""
    festival: str | None = None
    if not is_leap:
        festival = _FESTIVALS.get((month, day))
        # 除夕 = 腊月最后一天（可能是廿九，也可能是三十）。
        if month == 12 and day == month_days:
            festival = "除夕"
    return LunarDate(
        year=year,
        month=month,
        day=day,
        is_leap=is_leap,
        month_days=month_days,
        festival=festival,
    )


def lunar_label(day: date) -> str:
    """格子里那一行小字；超出农历数据范围时返回空串（视图据此不显示）。"""
    info = lunar_of(day)
    return info.short if info else ""


def lunar_text(day: date) -> str:
    """完整写法 ``农历冬月初五``，给 tooltip 与详情用；范围外返回空串。"""
    info = lunar_of(day)
    return info.text if info else ""