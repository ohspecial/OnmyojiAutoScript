"""走格子地图及其事件。"""

import re
from time import monotonic, sleep

from module.atom.image import RuleImage
from module.exception import GameStuckError
from module.logger import logger
from tasks.ActivityShikigami.overlays import dismiss_reward_window
from tasks.Component.GeneralBattle.general_battle import BattleAction
import tasks.ActivityShikigami.page as pages


GRIDWALK_CONFIRM_TIMEOUT_SECONDS = 20.0
GRIDWALK_CONFIRM_REWARD_WAIT_SECONDS = 6.0
GRIDWALK_BOARD_WAIT_SECONDS = 15.0
GRIDWALK_EVENT_TRANSITION_SECONDS = 2.0


class GridWalkAct:
    def run_gridwalk(self):
        self.goto_page(pages.page_gridwalk)
        self.current_action_type = 'gridwalk'
        battle_config = self.battle_config('gridwalk')
        battle_exit = pages.any_of(
            self.I_PAGE_CHECK_GRIDWALK,
            self._gridwalk_challenge_button,
            self.I_GW_CONFIRM,
            self.I_UI_CONFIRM,
            self.I_UI_CONFIRM_SAMLL,
        )
        main_lock_synced = False
        board_ready_at = monotonic()
        board_deadline = board_ready_at + GRIDWALK_BOARD_WAIT_SECONDS
        zero_confirmed_once = False
        while True:
            self.screenshot()
            if self._gridwalk_confirm_appear():
                self._handle_gridwalk_confirm()
                board_deadline = monotonic() + GRIDWALK_BOARD_WAIT_SECONDS
                zero_confirmed_once = False
                continue
            if self.appear(self.I_UI_REWARD):
                self._dismiss_gridwalk_reward()
                board_deadline = monotonic() + GRIDWALK_BOARD_WAIT_SECONDS
                zero_confirmed_once = False
                continue
            if self.time_limit_reached() or self.action_count['gridwalk'] >= self.action_limit('gridwalk'):
                return

            challenge_button = self._gridwalk_challenge_button()
            if challenge_button is not None:
                # 探索已打开挑战事件，弹窗可能遮住棋盘的门票栏。
                self.switch_soul_for(
                    'gridwalk', self.I_GW_BATTLE_TO_RECORDS, exit_records=True,
                )
                self._enter_gridwalk_battle(challenge_button)
                self._gridwalk_battle_settled = False
                self.run_general_battle(
                    battle_config, battle_key='activity_gridwalk', exit_matcher=battle_exit,
                )
                if self._gridwalk_battle_settled:
                    self.record_action('gridwalk')
                board_deadline = monotonic() + GRIDWALK_BOARD_WAIT_SECONDS
                zero_confirmed_once = False
                continue

            # 点击探索后，棋盘标志可能比门票栏多留几帧。
            if monotonic() < board_ready_at:
                sleep(0.2)
                continue

            tickets = self._read_gridwalk_tickets()
            if tickets is None:
                zero_confirmed_once = False
                if monotonic() >= board_deadline:
                    raise GameStuckError('牌中幻境：未识别到棋盘门票数或挑战事件')
            elif tickets == 0:
                if zero_confirmed_once:
                    logger.info('牌中幻境：连续两帧确认门票耗尽')
                    return
                zero_confirmed_once = True
            else:
                zero_confirmed_once = False
                board_deadline = monotonic() + GRIDWALK_BOARD_WAIT_SECONDS
                if not main_lock_synced:
                    self._sync_activity_team_lock('gridwalk', self.I_GW_UNLOCK, self.I_PAGE_CHECK_GRIDWALK)
                    main_lock_synced = True
                if (not self._gridwalk_confirm_appear()
                        and not self.appear(self.I_UI_REWARD)
                        and not self.appear(self.I_ACTIVITY_GENERAL_CLOSE_RED)
                        and self._gridwalk_challenge_button() is None):
                    if self.click(self.C_CLICK_EXPLORATION_GRID, interval=1):
                        board_ready_at = monotonic() + GRIDWALK_EVENT_TRANSITION_SECONDS
            sleep(0.2)

    def _gridwalk_confirm_appear(self) -> bool:
        return (
            self.appear(self.I_GW_CONFIRM)
            or self.appear(self.I_UI_CONFIRM)
            or self.appear(self.I_UI_CONFIRM_SAMLL)
        )

    def _click_gridwalk_confirm(self) -> bool:
        return (
            self.appear_then_click(self.I_GW_CONFIRM, interval=1)
            or self.appear_then_click(self.I_UI_CONFIRM, interval=1)
            or self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1)
        )

    def _dismiss_gridwalk_reward(self):
        if not dismiss_reward_window(self):
            raise GameStuckError('走格子：奖励弹窗未关闭')

    def _handle_gridwalk_confirm(self):
        """处理走格子确认弹窗，并在确认后衔接处理可能出现的附属奖励页面。"""
        deadline = monotonic() + GRIDWALK_CONFIRM_TIMEOUT_SECONDS
        reward_deadline = None
        confirmed = False
        first_frame = True
        while monotonic() < deadline:
            if not first_frame:
                self.screenshot()
            first_frame = False

            if self.appear(self.I_UI_REWARD):
                self._dismiss_gridwalk_reward()
                self.device.click_record_clear()
                return
            if self._gridwalk_confirm_appear():
                if self._click_gridwalk_confirm():
                    confirmed = True
                    reward_deadline = None
                sleep(0.2)
                continue
            if not confirmed:
                return
            if self._gridwalk_challenge_button() is not None or self.is_in_battle(False):
                self.device.click_record_clear()
                return
            if reward_deadline is None:
                reward_deadline = monotonic() + GRIDWALK_CONFIRM_REWARD_WAIT_SECONDS
            elif monotonic() >= reward_deadline:
                logger.info('走格子：确认弹窗已处理，未检测到附属奖励页，继续循环')
                self.device.click_record_clear()
                return
            sleep(0.2)
        raise GameStuckError('走格子：确认弹窗未关闭')

    def _resolve_action(self, action, context):
        if (self.current_action_type == 'gridwalk'
                and action in (BattleAction.EXIT_WIN, BattleAction.EXIT_LOSE)
                and context.last_page in (pages.page_battle_result, pages.page_reward)):
            self._gridwalk_battle_settled = True
        return super()._resolve_action(action, context)

    def _gridwalk_challenge_button(self) -> RuleImage | None:
        if self.appear(self.I_GW_BATTLE_FIRE):
            return self.I_GW_BATTLE_FIRE
        # 另一种事件布局的挑战按钮靠下，结合弹窗红叉识别。
        if self.appear(self.I_ACTIVITY_GENERAL_CLOSE_RED) and self.appear(self.I_AS_BOSS_FIRE):
            return self.I_AS_BOSS_FIRE
        return None

    def _read_gridwalk_tickets(self) -> int | None:
        """在棋盘上读取门票。没有可读数字时，保留未知状态。"""
        if not self.appear(self.I_PAGE_CHECK_GRIDWALK) or self.appear(self.I_ACTIVITY_GENERAL_CLOSE_RED):
            return None

        label = self.O_GRIDWALK_REMAINING_CHALLENGES.ocr_single_line(self.device.image)
        remaining = re.fullmatch(r'剩余挑战次数\s*[：:]\s*(\d+)\s*次', label.strip())
        if remaining:
            return int(remaining[1])
        counter = self.O_PASS_TICKET.ocr_single_line(self.device.image).strip()
        return int(counter) if counter.isdecimal() else None

    def _enter_gridwalk_battle(self, challenge_button: RuleImage):
        self._sync_activity_team_lock('gridwalk', self.I_UNLOCK_BATTLE, challenge_button)
        deadline = monotonic() + 20
        while monotonic() < deadline:
            self.screenshot()
            if self.is_in_battle(False):
                return
            # 战斗事件浮窗自身带红叉，不能用通用红叉判断门票不足。
            if self._click_gridwalk_confirm():
                continue
            button = self._gridwalk_challenge_button()
            if button is not None:
                self.appear_then_click(button, interval=1)
            sleep(0.2)
        raise GameStuckError('走格子：未能确认进入战斗')
