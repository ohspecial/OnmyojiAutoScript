import time

from module.atom.click import RuleClick
from module.base.timer import Timer
from module.exception import TaskEnd
from module.logger import logger
from tasks.AutoSecret.assets import AutoSecretAssets
from tasks.AutoSecret.vision import DungeonCard, Layer, LayerState, dungeon_name, read_cards, read_layers
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import any_of, page_battle, page_battle_prepare, page_battle_result, page_secret_zones
from tasks.Secret.assets import SecretAssets


class AutoSecretError(Exception):
    """普通秘闻界面无法确认，结束本次任务。"""


class _RunTimeReached(Exception):
    """本次自动秘闻达到运行时间限制。"""


class ScriptTask(GameUi, GeneralBattle, SecretAssets, AutoSecretAssets):
    MAX_LIST_SWIPES = 80
    MAX_DIALOGUE_CLICKS = 30
    _run_deadline: float | None = None

    def run(self) -> None:
        config = self.config.model.auto_secret
        settings = config.auto_secret_config
        battle_config = config.general_battle_config.model_copy(update={
            'lock_team_enable': False,
            'continuous_battle': False,
            'quick_exit': False,
        })
        # 沿用每周秘闻的胜利页识别，修改仅作用于当前任务的导航会话。
        battle_result = self.navigator.resolve_page(page_battle_result)
        battle_result.recognizer = any_of(self.I_SE_BATTLE_WIN, battle_result.recognizer)

        success = False
        limit = settings.limit_time
        self._run_deadline = time.monotonic() + limit.hour * 3600 + limit.minute * 60 + limit.second
        try:
            self.screenshot()
            if self.appear(self.I_SECRET_DETAIL_CLOSE):
                self._back_to_list()
            self.goto_page(page_secret_zones)
            success = self._run_list(settings.target_layer, battle_config)
        except _RunTimeReached:
            logger.info(f'自动秘闻达到运行时间限制（{limit}），结束本次任务')
            success = True
        except AutoSecretError as exc:
            logger.error(f'自动秘闻异常结束：{exc}')
        finally:
            self._run_deadline = None
        self.set_next_run('AutoSecret', finish=True, success=success)
        raise TaskEnd('AutoSecret')

    def _check_runtime(self) -> None:
        if self._run_deadline is not None and time.monotonic() >= self._run_deadline:
            raise _RunTimeReached

    def screenshot(self):
        # 导航、剧情等待和通用战斗都经过截图入口，共用同一个任务计时。
        self._check_runtime()
        image = super().screenshot()
        self._check_runtime()
        return image

    def click(self, click=None, interval: float | None = None) -> bool:
        self._check_runtime()
        return super().click(click, interval=interval)

    def _wait_for(self, read, timeout: float):
        timer = Timer(timeout).start()
        while True:
            self.screenshot()
            result = read()
            if result or timer.reached():
                return result

    @staticmethod
    def _same_view(before: list[DungeonCard], after: list[DungeonCard]) -> bool:
        return len(before) == len(after) and all(
            first.left == second.left and abs(first.top - second.top) <= 2 and first.matches(second)
            for first, second in zip(before, after)
        )

    @staticmethod
    def _views_overlap(before: list[DungeonCard], after: list[DungeonCard]) -> bool:
        return any(first.matches(second) for first in before for second in after)

    def _stable_cards(self) -> list[DungeonCard]:
        previous = []

        def read_stable_cards():
            nonlocal previous
            cards = read_cards(self.device.image) if self.appear(self.I_CHECK_SECRET_ZONES) else []
            stable = cards and self._same_view(previous, cards)
            previous = cards
            return cards if stable else []

        cards = self._wait_for(read_stable_cards, 5)
        if not cards:
            raise AutoSecretError('未能识别秘闻副本列表')
        return cards

    def _swipe_list(self, *, forward: bool, layers: bool = False) -> None:
        self._check_runtime()
        start, end = ((462, 495), (458, 302)) if layers else ((375, 520), (370, 303))
        if not forward:
            start, end = end, start
        name = '秘闻楼层翻页' if layers else '秘闻副本翻页'
        self.device.swipe(p1=start, p2=end, duration=(0.35, 0.45), control_name=name)
        time.sleep(0.45)

    def _move_list(self, cards: list[DungeonCard], *, forward: bool) -> list[DungeonCard] | None:
        # 连续两次滑动后视野仍相同，才认定已到边界。
        for _ in range(2):
            self._swipe_list(forward=forward)
            moved = self._stable_cards()
            if self._same_view(cards, moved):
                continue
            if not self._views_overlap(cards, moved):
                raise AutoSecretError('相邻视野没有重叠，无法确认副本列表是否有遗漏')
            self.device.click_record_clear()
            return moved
        return None

    def _rewind_list(self, cards: list[DungeonCard]) -> list[DungeonCard]:
        for _ in range(self.MAX_LIST_SWIPES):
            moved = self._move_list(cards, forward=False)
            if moved is None:
                return cards
            cards = moved
        raise AutoSecretError('未能找到秘闻副本列表顶部')

    def _run_list(self, target: int, battle_config: GeneralBattleConfig) -> bool:
        cards = self._rewind_list(self._stable_cards())
        visited = []
        defeated = []
        reached = conquered = scrolls = 0
        while True:
            card = next((item for item in cards if not any(item.matches(done) for done in visited)), None)
            if card is None:
                moved = self._move_list(cards, forward=True)
                if moved is None:
                    break
                cards = moved
                scrolls += 1
                if scrolls >= self.MAX_LIST_SWIPES:
                    raise AutoSecretError('未能找到秘闻副本列表底部')
                continue

            visited.append(card)
            scrolls = 0
            name = dungeon_name(self.device.image, card)
            if card.conquered:
                conquered += 1
                logger.info(f'「{name}」已制霸，跳过')
                continue

            self._open_dungeon(card, name)
            if self._run_dungeon(name, target, battle_config):
                reached += 1
                logger.info(f'「{name}」已达到目标 {target} 层')
            else:
                defeated.append(name)
            previous = cards
            cards = self._back_to_list()
            # 关闭详情时列表可能复位。对不上上次视野就从头定位，仍按副本去重。
            if not self._views_overlap(previous, cards):
                cards = self._rewind_list(cards)

        logger.info(f'自动秘闻遍历完成，达标 {reached} 个，已制霸 {conquered} 个，挑战失败 {len(defeated)} 个')
        return not defeated

    def _open_dungeon(self, card: DungeonCard, name: str) -> None:
        self.device.click_record_clear()
        # 选中左侧卡片后，右下角「进入」会打开当前选中副本。
        area = (card.left + 43, card.top + 30, 80, 41)
        self.click(RuleClick(area, area, f'选择秘闻 {name}'))
        time.sleep(0.4)
        if not self._wait_for(lambda: self.appear(self.I_SE_ENTER), 3):
            raise AutoSecretError(f'「{name}」未找到进入按钮')
        self.click(self.I_SE_ENTER)
        if not self._wait_for(self._detail_ready, 6):
            raise AutoSecretError(f'「{name}」未能进入副本详情')

    def _detail_ready(self) -> bool:
        return self.appear(self.I_SECRET_DETAIL_CLOSE) and self.appear(self.I_SECRET_CHALLENGE)

    def _back_to_list(self) -> list[DungeonCard]:
        if not self._wait_for(lambda: self.appear(self.I_SECRET_DETAIL_CLOSE) or self.appear(self.I_CHECK_SECRET_ZONES), 5):
            raise AutoSecretError('结算后未找到秘闻详情或副本列表')
        if self.appear(self.I_SECRET_DETAIL_CLOSE):
            self.click(self.I_SECRET_DETAIL_CLOSE)
        return self._stable_cards()

    def _visible_layers(self) -> list[Layer]:
        return read_layers(self.device.image) if self._detail_ready() else []

    def _find_layer(self, number: int, name: str) -> Layer:
        previous = []
        for _ in range(9):
            layers = self._wait_for(self._visible_layers, 4)
            if not layers:
                break
            for layer in layers:
                if layer.number != number:
                    continue
                if layer.state in (LayerState.CLEARED, LayerState.FIRST_CLEAR):
                    return layer
                # 结算刚返回时下一层可能仍在刷新，等到奖励状态刷新后再挑战。
                refreshed = self._wait_for(lambda: next((
                    row for row in self._visible_layers() if row.number == number
                    and row.state in (LayerState.CLEARED, LayerState.FIRST_CLEAR)
                ), None), 3)
                if refreshed:
                    return refreshed
                raise AutoSecretError(f'「{name}」第 {number} 层状态为{layer.state.value}，无法确认可挑战')

            if layers == previous or layers[0].number < number < layers[-1].number:
                break
            previous = layers
            self._swipe_list(forward=number > layers[-1].number, layers=True)
        raise AutoSecretError(f'「{name}」未能定位第 {number} 层')

    def _select_layer(self, layer: Layer, name: str) -> None:
        if layer.selected:
            return
        area = (224, layer.top + 11, 78, 17)
        self.click(RuleClick(area, area, f'选择秘闻第 {layer.number} 层'))
        if not self._wait_for(lambda: any(
            row.number == layer.number and row.selected and row.state == LayerState.FIRST_CLEAR
            for row in self._visible_layers()
        ), 4):
            raise AutoSecretError(f'「{name}」未确认选中第 {layer.number} 层')

    def _run_dungeon(self, name: str, target: int, battle_config: GeneralBattleConfig) -> bool:
        exit_matcher = any_of(self.I_SECRET_CHALLENGE, self.I_CHECK_SECRET_ZONES)
        for number in range(1, target + 1):
            layer = self._find_layer(number, name)
            if layer.state == LayerState.CLEARED:
                continue
            self._select_layer(layer, name)
            logger.info(f'挑战「{name}」第 {number} 层')
            self._challenge(name, number)
            if not self.run_general_battle(battle_config, battle_key='auto_secret', exit_matcher=exit_matcher):
                logger.warning(f'「{name}」第 {number} 层挑战失败，切换下一个副本')
                return False
        return True

    def _battle_started(self) -> bool:
        return self.match_page_once(page_battle_prepare) or self.match_page_once(page_battle)

    def _challenge(self, name: str, number: int) -> None:
        self.click(self.I_SECRET_CHALLENGE)
        if self._wait_for(self._battle_started, 2.5):
            return
        # 只点画面中部的剧情区域，避开关闭、录像、挑战和楼层按钮。
        area = (712, 423, 234, 104)
        # 将剧情点击与前后的界面操作分别计数，避免旧记录触发重复点击检测。
        self.device.click_record_clear()
        try:
            for attempt in range(1, self.MAX_DIALOGUE_CLICKS + 1):
                self.click(RuleClick(area, area, f'秘闻剧情 {attempt}/{self.MAX_DIALOGUE_CLICKS}'))
                if self._wait_for(self._battle_started, 1):
                    return
            raise AutoSecretError(f'「{name}」第 {number} 层随机点击 {self.MAX_DIALOGUE_CLICKS} 次后仍未进入准备界面')
        finally:
            self.device.click_record_clear()
