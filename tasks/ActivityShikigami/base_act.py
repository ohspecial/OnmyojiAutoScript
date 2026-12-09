"""式神活动共用运行逻辑。"""

from datetime import datetime
from time import monotonic, sleep

from cached_property import cached_property

from module.atom.image import RuleImage
from module.base.protect import random_sleep
from module.exception import GameStuckError, TaskEnd
from module.logger import logger
from tasks.ActivityShikigami.assets import ActivityShikigamiAssets
from tasks.ActivityShikigami.config import ActivityShikigami, BATTLE_TYPES
from tasks.Component.BaseActivity.base_activity import BaseActivity
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import BattleAction, BattleContext, GeneralBattle
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul, switch_parser
from tasks.GameUi.game_ui import GameUi
import tasks.ActivityShikigami.page as pages


class ActivityResourceNotEnough(Exception):
    """当前子玩法资源不足，可以切换到下一项。"""


class BaseAct(GameUi, GeneralBattle, SwitchSoul, BaseActivity, ActivityShikigamiAssets):
    """统一保存计数、软时间边界、随机休息、御魂和战斗配置。"""

    def __init__(self, config, device):
        super().__init__(config, device)
        self.action_count = {name: 0 for name in BATTLE_TYPES}
        climb_consumables = (
            'pass', 'ap_pass', 'boss', 'ap100', 'penta_pass'
        )
        self.climb_consumable_count = {
            name: -1 for name in climb_consumables
        }
        self.climb_pending_consumption = {
            name: 0 for name in climb_consumables
        }
        self.climb_ocr_correction_rounds = {
            name: 0 for name in climb_consumables
        }
        self.penta_pass_active = False
        self.pass_action_count = {'easy': 0, 'hard': 0}
        self.current_pass_mode = None
        self.switched_soul = {name: False for name in BATTLE_TYPES}
        self.current_action_type = ''
        self.activity_time_reached = False

    @cached_property
    def conf(self) -> ActivityShikigami:
        return self.config.model.activity_shikigami

    @property
    def scheduled_task_name(self) -> str:
        return 'ActivityShikigami'

    def before_run(self):
        courtyard = self.navigator.resolve_page(pages.page_main)
        activity = self.navigator.resolve_page(pages.page_act)
        courtyard.connect(activity, pages.enter_activity, key='main->activity',
                          on_enter_failure=(pages.handle_activity_overlays,))
        result = self.navigator.resolve_page(pages.page_battle_result)
        result.recognizer = pages.any_of(
            pages.all_of(
                lambda task: task.current_action_type == 'boss',
                self.I_ACTIVITY_GENERAL_CLOSE_RED,
            ),
            pages.page_battle_result.recognizer,
        )
        result.on_enter_success[:] = [self._dismiss_activity_settlement]
        reward = self.navigator.resolve_page(pages.page_reward)
        reward.on_enter_success[:] = [self._dismiss_activity_settlement]

    def _exit_matcher(self):
        if self.current_action_type == 'fakegod':
            return self.I_FG_ACT_FIRE
        if self.current_action_type in ('ap', 'pass', 'ap100', 'boss'):
            return self._climb_fire_rule(self.current_action_type)
        return None

    def _handle_result(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if self.current_action_type == 'boss' and self.appear(self.I_ACTIVITY_GENERAL_CLOSE_RED):
            # 战报覆盖结算时只点关闭按钮，等待真实战斗结果。
            self.appear_then_click(self.I_ACTIVITY_GENERAL_CLOSE_RED, interval=0.8)
            context.reward_no_battle_ts = None
            return BattleAction.CONTINUE
        return super()._handle_result(context, config)

    def _handle_reward(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if self.appear(self.I_UI_REWARD):
            self.ui_reward_appear_click()
            context.reward_no_battle_ts = None
            context.is_win = True
            return BattleAction.CONTINUE
        return super()._handle_reward(context, config)

    def _dismiss_activity_settlement(self):
        if self.appear(self.I_ACTIVITY_GENERAL_CLOSE_RED):
            return self.appear_then_click(self.I_ACTIVITY_GENERAL_CLOSE_RED, interval=0.8)
        if self.ui_reward_appear_click():
            return True
        return self.click(self._battle_settlement_click(), interval=0.8)

    def battle_config(self, action_type: str) -> GeneralBattleConfig:
        if action_type == 'pass' and getattr(self, 'current_pass_mode', None) == 'hard':
            action_type = 'pass_hard'
        return getattr(self.conf, f'{action_type}_battle_conf')

    def _sync_activity_team_lock(self, action_type: str, unlock_rule: RuleImage, page_check: RuleImage):
        self.ui_click_until_appear(
            unlock_rule,
            page_check=page_check,
            expected_present=not self.battle_config(action_type).lock_team_enable,
            interval=1.5,
        )

    def _battle_settlement_click(self):
        return self.C_SAFE_RANDOM_CLICK_AREA_ACT

    def ui_click_until_appear(
        self, target: RuleImage, page_check: RuleImage, *,
        expected_present: bool = True, interval: float = 1,
    ) -> bool:
        """仅在对应挑战页面内切换开关，连续两帧确认状态。"""
        deadline = monotonic() + 10
        clicks = stable = 0
        last_click = float('-inf')
        while monotonic() < deadline:
            self.screenshot()
            if not self.appear(page_check):
                stable = 0
            elif self.appear(target) == expected_present:
                stable += 1
                if stable == 2:
                    return clicks > 0
            else:
                stable = 0
                now = monotonic()
                if now - last_click >= interval:
                    if clicks >= 3:
                        break
                    if self.click(target, interval=0):
                        clicks += 1
                        last_click = now
            sleep(0.2)
        raise GameStuckError(f'Activity toggle {target.name} could not be confirmed')

    def action_limit(self, action_type: str) -> int:
        return self.conf.general_config.limit_for(action_type)

    def time_limit_reached(self) -> bool:
        reached = datetime.now() - self.start_time >= self.conf.general_config.limit_time_v
        if reached and not self.activity_time_reached:
            logger.info('ActivityShikigami task time limit reached; stop before next action')
        self.activity_time_reached = self.activity_time_reached or reached
        return self.activity_time_reached

    def prepare_next_action(self, action_type: str) -> bool:
        """下一次骰子/战斗/行动的唯一软停止与随机休眠节点。"""
        limit = self.action_limit(action_type)
        if limit <= 0 or self.action_count[action_type] >= limit:
            logger.info(
                f'Activity action {action_type} count limit reached: '
                f'{self.action_count[action_type]}/{limit}'
            )
            return False
        if self.time_limit_reached():
            return False

        if self.conf.general_config.random_sleep:
            random_sleep(probability=0.2)
            if self.time_limit_reached():
                return False

        self.current_action_type = action_type
        return True

    def record_action(self, action_type: str):
        self.action_count[action_type] += 1
        logger.info(
            f'Activity action {action_type} count: '
            f'{self.action_count[action_type]}/{self.action_limit(action_type)}'
        )

    def switch_soul_for(
        self,
        action_type: str,
        enter_button: RuleImage,
        *,
        return_page=None,
        exit_records: bool = False,
    ):
        """按六种战斗字段切换一次御魂。"""
        if self.switched_soul[action_type]:
            return
        conf = self.conf.switch_soul_config
        self.switched_soul[action_type] = True
        if not getattr(conf, f'enable_switch_{action_type}'):
            return

        conf.validate_switch_soul()
        logger.hr(f'Start switch soul: {action_type}', 2)
        self.ui_click(enter_button, stop=self.I_CHECK_RECORDS, interval=1)
        self._switch_activity_soul_preset(getattr(conf, f'{action_type}_group_team'))

        if exit_records:
            self.exit_shikigami_records()
        if return_page is not None:
            self.goto_page(return_page)

    def switch_soul_for_from_courtyard(self, action_type: str):
        """导航进入式神录，按原配置切换指定玩法的御魂预设。"""
        if self.switched_soul[action_type]:
            return
        conf = self.conf.switch_soul_config
        self.switched_soul[action_type] = True
        if not getattr(conf, f'enable_switch_{action_type}'):
            return

        conf.validate_switch_soul()
        logger.hr(f'Start switch soul via navigator: {action_type}', 2)
        self.goto_page(pages.page_shikigami_records)
        self._switch_activity_soul_preset(getattr(conf, f'{action_type}_group_team'))

        self.exit_shikigami_records()

    def _switch_activity_soul_preset(self, target: str):
        try:
            numbers = switch_parser(target)
        except ValueError:
            names = [name.strip() for name in target.split(',')]
            if len(names) != 2 or not all(names):
                raise ValueError(f'Invalid activity soul preset: {target!r}')
            self.run_switch_soul_by_name(*names)
        else:
            self.run_switch_soul(numbers)

    def finish_activity_task(self):
        self.goto_page(pages.page_main)
        if self.conf.general_config.active_souls_clean:
            self.set_next_run(task='SoulsTidy', success=False, finish=False, target=datetime.now())
        self.set_next_run(task=self.scheduled_task_name, success=True)
        raise TaskEnd
