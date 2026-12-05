from collections import Counter
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache

import cv2
import numpy as np

from module.atom.ocr import RuleOcr
from module.base.utils import load_image
from tasks.AutoSecret.assets import RESOURCES


@dataclass(frozen=True, eq=False)
class DungeonCard:
    left: int
    top: int
    title_image: np.ndarray
    conquered: bool

    def matches(self, other: 'DungeonCard') -> bool:
        # 标题区域避开进度和制霸印章，通关更新后仍能识别为同一个副本。
        return cv2.matchTemplate(self.title_image, other.title_image, cv2.TM_CCOEFF_NORMED).item() >= 0.85


class LayerState(Enum):
    CLEARED = '已获得'
    FIRST_CLEAR = '首次'
    LOCKED = '未解锁'
    UNKNOWN = '未确认'


@dataclass(frozen=True)
class Layer:
    number: int
    top: int
    state: LayerState
    selected: bool


NUMERALS = {
    char: number
    for number, chars in enumerate(('壹一', '贰貳二', '叁參参三', '肆四', '伍五', '陆陸六', '柒七', '捌八', '玖九', '拾十'), 1)
    for char in chars
}


@lru_cache(maxsize=None)
def _template(name: str) -> np.ndarray:
    return load_image(RESOURCES / f'{name}.png')


def _match_positions(image: np.ndarray, name: str, threshold: float) -> list[tuple[int, int]]:
    scores = cv2.matchTemplate(image, _template(name), cv2.TM_CCOEFF_NORMED)
    positions = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < threshold:
            return positions
        positions.append((x, y))
        scores[max(0, y - 14):y + 15] = -1


def _match_score(image: np.ndarray, name: str) -> float:
    return cv2.minMaxLoc(cv2.matchTemplate(image, _template(name), cv2.TM_CCOEFF_NORMED))[1]


def _read_title(image: np.ndarray, roi: tuple[int, int, int, int], name: str) -> str:
    rule = RuleOcr(name=name, mode='single', method='default', roi=roi, area=(), keyword='')
    return rule.ocr_single_line(image).strip()


def dungeon_name(image: np.ndarray, card: DungeonCard) -> str:
    text = _read_title(image, (card.left + 142, card.top + 13, 169, 33), '秘闻副本名')
    return ''.join(char for char in text if char.isalnum()) or '未识别名称的副本'


def read_cards(image: np.ndarray) -> list[DungeonCard]:
    cards = []
    # 两列卡片共用右上角模板，纵向位置随列表滚动。
    for corner in (433, 784):
        matches = _match_positions(image[139:567, corner - 6:corner + 37], 'card_corner', 0.90)
        for dx, dy in matches:
            left, top = corner - 6 + dx - 301, 139 + dy
            title = image[top + 13:top + 46, left + 142:left + 314]
            title = cv2.resize(cv2.cvtColor(title, cv2.COLOR_RGB2GRAY), (86, 17), interpolation=cv2.INTER_AREA)
            mark = cv2.cvtColor(image[top + 40:top + 105, left + 176:left + 287], cv2.COLOR_RGB2HSV)
            red = cv2.inRange(mark, (0, 113, 100), (13, 255, 255)) | cv2.inRange(mark, (167, 113, 100), (179, 255, 255))
            cards.append(DungeonCard(left, top, title, _match_score(red, 'conquered') >= 0.68))

    if cards:
        first_top = min(card.top for card in cards)
        cards.sort(key=lambda card: (round((card.top - first_top) / 124), card.left))
    return cards


def _read_layer_state(image: np.ndarray, top: int) -> tuple[LayerState, bool]:
    background = cv2.cvtColor(image[top + 29:top + 40, 580:596], cv2.COLOR_RGB2HSV)
    _, saturation, brightness = np.median(background, axis=(0, 1))
    selected = saturation >= 70 and brightness >= 190

    # 灰色锁定行仍有首次奖励，因此优先确认未解锁。
    if brightness < 135:
        strip = cv2.cvtColor(image[top + 55:top + 99, 192:296], cv2.COLOR_RGB2HSV)
        text = cv2.inRange(strip, (0, 0, 100), (179, 120, 255))
        state = LayerState.LOCKED if _match_score(text, 'locked') >= 0.65 else LayerState.UNKNOWN
        return state, False

    reward = cv2.cvtColor(image[top + 36:top + 106, 320:414], cv2.COLOR_RGB2HSV)
    gold = cv2.inRange(reward, (13, 125, 141), (38, 255, 255))
    claimed = _match_score(gold, 'claimed')
    first = max(_match_score(gold, 'first'), _match_score(gold, 'first_alt'))
    if claimed >= 0.55 and claimed > first:
        return LayerState.CLEARED, selected
    if first >= 0.53 and first > claimed:
        return LayerState.FIRST_CLEAR, selected
    return LayerState.UNKNOWN, selected


def read_layers(image: np.ndarray) -> list[Layer]:
    # 每层顶部紧接分隔边框。先找完整可读的行，再用标题楼层数字定位。
    matches = _match_positions(image[112:542, 586:630], 'layer_separator', 0.87)
    tops = sorted(112 + dy + 13 for _, dy in matches if 127 <= 112 + dy + 13 <= 530)
    if not tops:
        return []

    offsets = Counter()
    slots = [round((top - tops[0]) / 142) for top in tops]
    if len(set(slots)) != len(slots) or any(abs(top - tops[0] - 142 * slot) > 5 for top, slot in zip(tops, slots)):
        return []
    for top, slot in zip(tops, slots):
        title = _read_title(image, (193, top + 1, 174, 32), '秘闻层数')
        number = NUMERALS.get(title[:1])
        if number is not None and 1 <= number - slot <= 10 - slots[-1]:
            offsets[number - slot] += 1

    # 标题偶尔被装饰挡住。用相邻行校正缺字，识别冲突时重试。
    ranked = offsets.most_common(2)
    if not ranked or (len(ranked) == 2 and ranked[0][1] == ranked[1][1]):
        return []
    start = ranked[0][0]
    return [Layer(start + slot, top, *_read_layer_state(image, top)) for top, slot in zip(tops, slots)]
