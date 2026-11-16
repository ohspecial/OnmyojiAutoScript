# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import re
from cached_property import cached_property

from tasks.GameUi.default_pages import page_exploration, random_click

from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import BattleAction, BattleContext, ExitMatcher, GeneralBattle
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_realm_raid
from tasks.RealmRaid.assets import RealmRaidAssets
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.RealmRaid.config import RealmRaid
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.RealmRaid.page import page_shikigami_records


from module.logger import logger
from module.exception import TaskEnd
from module.base.timer import Timer
from module.atom.image_grid import ImageGrid
from module.atom.image import RuleImage
from module.atom.click import RuleClick


class ScriptTask(GeneralBattle, GameUi, SwitchSoul, RealmRaidAssets):
    round_retreat_done: bool = False
    first_attack_pending_after_retreat: bool = False
    round_has_formal_failure: bool = False

    def _handle_result(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if config.quick_exit:
            context.reward_no_battle_ts = None
            context.is_win = not self.appear(self.I_FALSE)
            return BattleAction.EXIT_WIN if context.is_win else BattleAction.EXIT_LOSE
        return super()._handle_result(context, config)

    def _exit_matcher(self) -> ExitMatcher:
        return self.I_BACK_RED

    def run(self):
        con = self.config.realm_raid
        # 直接进入个人突破页面
        self.goto_page(page_realm_raid)

        # 先检查突破券，避免没有可挑战次数时仍然切换御魂。
        if not self.check_ticket(con.raid_config.number_base):
            self.goto_page(page_exploration)
            self.set_next_run(task='RealmRaid', success=False, finish=True)
            raise TaskEnd

        # 票数足够，现在开始进行御魂切换
        if con.switch_soul_config.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(con.switch_soul_config.switch_group_team)
                
        if con.switch_soul_config.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(con.switch_soul_config.group_name, con.switch_soul_config.team_name)
            
        # 切换完成后，必须返回突破页面
        self.goto_page(page_realm_raid)

        # 有呱太活动的时候第一次进入还会 出现一个弹窗
        self.screenshot()
        if self.appear(self.I_FROG_RAID):
            logger.info(f'Click {self.I_FROG_RAID.name}')
            while 1:
                self.screenshot()
                if not self.appear(self.I_FROG_RAID):
                    break
                if self.appear_then_click(self.I_FROG_RAID, interval=1):
                    continue
        # 判断是不是锁定阵容
        self.ensure_lock(con.general_battle_config.lock_team_enable)
        # 判断是否是呱太活动
        frog = self.is_frog(True)
        if frog:
            logger.info(f'Frog raid')

        # 真实挑战次数不包含退四；通用战斗的 current_count 会统计快速退出，不能用于本任务的挑战上限。
        success = True
        real_attack_count = 0
        self.restore_round_state()

        while 1:
            self.screenshot()
            # 刷新确认弹窗可能因页面响应延迟残留，先关闭后再识别盘面。
            if self.appear(GlobalGameAssets.I_UI_CONFIRM):
                logger.info('Pending refresh confirmation detected, complete refresh with timeout')
                if not self.check_refresh(screenshot=False):
                    success = False
                    break
                self.round_retreat_done = False
                self.first_attack_pending_after_retreat = False
                self.round_has_formal_failure = False
                continue

            if not self.check_ticket(con.raid_config.number_base):
                break

            if real_attack_count >= con.raid_config.number_attack:
                logger.info(f'Real attack count {real_attack_count}, max count {con.raid_config.number_attack}')
                break

            self.sync_round_state()
            failed_positions = self.get_failed_positions(False)
            formal_failures = [position for position in failed_positions
                               if position != 1 or not self.first_attack_pending_after_retreat]
            if formal_failures:
                self.round_has_formal_failure = True

            force_first_attack = False

            # 阶段只以游戏盘面的三胜标记为准；任务从中途盘面启动时也能正确处理已三胜的一轮。
            three_wins = self.has_three_wins(False)
            if three_wins:
                logger.info('Three wins detected, resolve current round after retreat four')
                three_win_action = self.process_three_win_stage(con)
                if three_win_action == 'refreshed':
                    continue
                if three_win_action == 'stop':
                    success = False
                    break
                force_first_attack = three_win_action == 'attack_first'

            if failed_positions:
                logger.info(f'Skip failed positions while selecting the next target: {failed_positions}')

            if force_first_attack:
                medal, index = None, 1
            else:
                medal, index = self.find_one(False, exclude_positions=set(failed_positions))
            if not medal and not index:
                if three_wins or failed_positions:
                    # 未满三胜且其余可选目标都失败时，也允许退四后刷新，不再重试失败目标。
                    logger.info('No remaining target can be attacked, ensure retreat four and refresh')
                    if self.refresh_round(con):
                        continue
                    success = False
                    break
                else:
                    logger.warning('No target detected before three wins, keep current round and stop')
                    success = False
                    break

            lock_before = con.general_battle_config.lock_team_enable

            if index == 1 and not self.ensure_retreat_four(con):
                success = False
                break

            if index != 1 and self.check_medal_is_frog(frog, medal, index):
                # 呱太需要临时取消阵容锁定，战斗结束后恢复用户原配置。
                con.general_battle_config.lock_team_enable = False

            if not self.fire(index):
                # 没有成功进入战斗则重新检查票数和盘面。
                continue

            last_battle = self.run_general_battle(con.general_battle_config)
            real_attack_count += 1
            if index == 1:
                self.first_attack_pending_after_retreat = False

            if lock_before:
                con.general_battle_config.lock_team_enable = lock_before

            if not last_battle:
                self.round_has_formal_failure = True

            if self.reward_detect_click(False):
                logger.info('Rewards of three wins')

            # 先领取三胜奖励，再处理本轮失败；即使本次胜利刚好达到挑战上限，也先完成刷新。
            if self.round_has_formal_failure and self.has_three_wins():
                # 刷新统一由当前左上角标记确认退四状态。
                failed_position = index if not last_battle else None
                logger.info('Three wins reached after a formal failure, ensure retreat four and refresh')
                if self.refresh_round(con, failed_position=failed_position):
                    continue
                success = False
                break
            if not last_battle:
                logger.info(f'Formal challenge at position {index} lost before three wins, continue attacking')

        self.goto_page(page_exploration)
        self.set_next_run(task='RealmRaid', success=success, finish=True)
        raise TaskEnd

    # ----------------------------------------------------------------------------------------------------------------------
    # 2023.7.21 改版个人突破
    def ensure_lock(self, lock_team_enable: bool):
        """
        确保锁定阵容
        :param lock_team_enable:
        :return:
        """
        if lock_team_enable:
            while 1:
                self.screenshot()
                if self.appear_then_click(self.I_UNLOCK, interval=1):
                    continue
                if self.appear_then_click(self.I_UNLOCK_2, interval=1):
                    continue
                if self.appear(self.I_LOCK_2, threshold=0.9):
                    break
                if self.appear(self.I_LOCK, threshold=0.9):
                    break
            logger.info(f'Click {self.I_UNLOCK.name}')
        else:
            while 1:
                self.screenshot()
                if self.appear_then_click(self.I_LOCK, interval=1):
                    continue
                if self.appear_then_click(self.I_LOCK_2, interval=1):
                    continue
                if self.appear(self.I_UNLOCK_2, threshold=0.9):
                    break
                if self.appear(self.I_UNLOCK, threshold=0.9):
                    break
            logger.info(f'Click {self.I_LOCK.name}')

    def is_frog(self, screenshot: bool=True) -> bool:
        """
        判断是不是呱太活动
        :return:
        """
        if screenshot:
            self.screenshot()
        if self.appear(self.I_FROG_MEDAL):
            return True
        return False

    def check_ticket(self, base: int=0) -> bool:
        """
        检查是不是有票， 检查这个票是否大于等于基准
        :param base:
        :return:
        """
        if base < 0 or base > 30:
            logger.warning(f'It is not a valid base {base}')
            base = 0
        self.wait_until_appear(self.I_BACK_RED)
        self.screenshot()
        cu, res, total = self.O_NUMBER.ocr(self.device.image)

        if total == 0:
            self.reward_detect_click(True)
            # 增加出现聊天框遮挡，处理奖励之后，重新识别票数
            cu, res, total = self.O_NUMBER.ocr(self.device.image)
        if cu == 0 and cu + res == total:
            logger.warning(f'Execute raid failed, no ticket')
            return False
        elif cu + res == total and cu < base:
            logger.warning(f'Execute raid failed, ticket is not enough')
            return False
        return True

    @cached_property
    def order_medal(self) -> ImageGrid:
        order_attack = self.config.realm_raid.raid_config.order_attack
        support_number = [0, 1, 2, 3, 4, 5]
        match = {
            0: self.I_MEDAL_0,
            1: self.I_MEDAL_1,
            2: self.I_MEDAL_2,
            3: self.I_MEDAL_3,
            4: self.I_MEDAL_4,
            5: self.I_MEDAL_5,
        }
        order = order_attack.replace(' ', '').replace('\n', '')
        order = re.split(r'>', order)
        order = [int(i) for i in order]
        order = [i for i in order if i in support_number]

        images = []
        for i in order:
            images.append(match[i])
        return ImageGrid(images)

    @cached_property
    def partition(self) -> list[RuleClick]:
        return [self.C_PARTITION_1, self.C_PARTITION_2, self.C_PARTITION_3, self.C_PARTITION_4, self.C_PARTITION_5,
                self.C_PARTITION_6, self.C_PARTITION_7, self.C_PARTITION_8, self.C_PARTITION_9]

    def find_one(self, screenshot: bool=True, exclude_positions: set[int] | None=None) -> tuple:
        """
        找到一个可以打的，并且检查一下是不是这一个的是第几个的
        我们约定次序是：从左到右 上到下
        1 2 3
        4 5 6
        7 8 9
        :return: 返回的第一个参数是一个RuleImage, 第二个参数是位置信息
        如果没有找到，返回None, None
        """
        if screenshot:
            self.screenshot()
        image = self.device.image
        if exclude_positions:
            image = image.copy()
            for position in exclude_positions:
                if position < 1 or position > len(self.partition):
                    continue
                x, y, width, height = self.partition[position - 1].roi_back
                image[y:y + height, x:x + width, ...] = 0

        target = self.order_medal.find_anyone(image)
        if target:
            center = target.front_center()
            for i, click in enumerate(self.partition):
                x1, x2, y1, y2 = click.roi_front[0], click.roi_front[0] + click.roi_front[2], \
                                 click.roi_front[1], click.roi_front[1] + click.roi_front[3]
                if x1 < center[0] < x2 and y1 < center[1] < y2:
                    logger.info(f'Find one medal [{target}], order is {i + 1}')
                    return target, i + 1

        return None, None

    def check_medal_is_frog(self, is_activity: False, target: RuleImage, order: int) -> bool:
        """
        检查这个是不是呱太，为此之前你还需要判断是不是 处于呱太活动的
        :param target:
        :param is_activity: 如果不是呱太活动，那么就不需要检查了
        :param order:
        :return:
        """
        if not is_activity:
            return False
        # 好像呱太的位置是只有 789这三个
        if order < 7:
            return False
        # 有时候四星可能和五星的混一起
        if target != self.I_MEDAL_5 and target != self.I_MEDAL_4:
            return False
        match_ocr = {
            1: self.O_FROG_1,
            2: self.O_FROG_2,
            3: self.O_FROG_3,
            4: self.O_FROG_4,
            5: self.O_FROG_5,
            6: self.O_FROG_6,
            7: self.O_FROG_7,
            8: self.O_FROG_8,
            9: self.O_FROG_9,
        }
        target_ocr = match_ocr[order]
        self.screenshot()
        if target_ocr.ocr(self.device.image) == 20:
            logger.info(f'Find frog medal [{target}]')
            return True
        return False

    def get_failed_positions(self, screenshot: bool=True) -> list[int]:
        """
        识别当前九宫格中带失败标记的位置。
        :return: 位置编号列表，范围为1到9
        """
        if screenshot:
            self.screenshot()

        positions = []
        for index, roi in enumerate(self.false_roi, start=1):
            self.false_image.roi_back = roi
            if self.appear(self.false_image):
                positions.append(index)
        return positions

    def has_three_wins(self, screenshot: bool=True) -> bool:
        """
        通过游戏界面的三胜标记判断本轮是否已获得三胜奖励。

        不能使用本次任务的战斗计数，因为脚本可能从已经有胜场的盘面开始执行。
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_RR_THREE, threshold=0.8)

    def is_first_position_finished(self, screenshot: bool=True) -> bool:
        """
        判断左上角第一个目标是否已经成功或失败。

        左上角失败或成功都是本轮已退四的持久标记，同时用于识别九胜自动换轮。
        """
        if screenshot:
            self.screenshot()
        if self.appear(self.I_RAID_SUCCESS):
            return True

        self.false_image.roi_back = self.false_roi[0]
        return self.appear(self.false_image)

    def restore_round_state(self) -> None:
        """重进时，第1格失败或成功都恢复为已退四；失败格仍可等待正式挑战。"""
        failed_positions = self.get_failed_positions()
        self.round_retreat_done = self.is_first_position_finished(False)
        self.first_attack_pending_after_retreat = 1 in failed_positions
        self.round_has_formal_failure = any(
            position != 1 or not self.first_attack_pending_after_retreat for position in failed_positions
        )
        if self.round_retreat_done:
            logger.info('Position 1 success or failure mark detected on entry, restore completed retreat four')

    def sync_round_state(self) -> None:
        """第1格有成功或失败标记即已退四；标记连续两帧消失时清除上一轮状态。"""
        if not self.appear(self.I_RR_PERSON):
            return
        if self.is_first_position_finished(False):
            self.round_retreat_done = True
            return
        if not self.round_retreat_done:
            return
        self.screenshot()
        if not self.appear(self.I_RR_PERSON) or self.is_first_position_finished(False):
            return
        logger.info('New realm raid board detected, reset retreat four state')
        self.round_retreat_done = False
        self.first_attack_pending_after_retreat = False
        self.round_has_formal_failure = False

    def retreat_four_at_first(self, config: RealmRaid, position: int=1) -> bool:
        """
        在指定位置主动退出四次，任务默认使用左上角。
        是否需要执行由 ensure_retreat_four 根据左上角成功或失败标记判断。
        主动退出不计入真实挑战次数。
        """
        logger.info(f'Execute retreat four at position {position}')
        quick_exit_config = self.build_quick_exit_config(config.general_battle_config)

        for count in range(1, 5):
            if not self.fire(position):
                logger.warning(f'Retreat four failed to enter battle, count={count}')
                return False

            self.run_general_battle(config=quick_exit_config)

            # 快速退出后关闭结果界面，确认重新回到个人突破页面再执行下一次。
            if not self.ui_click_until_appear_or_timeout(
                    random_click(), self.I_RR_PERSON, interval=0.8, timeout=10):
                logger.warning(f'Retreat four failed to return to realm raid page, count={count}')
                return False

        logger.info('Retreat four completed')
        return True

    def ensure_retreat_four(self, config: RealmRaid, position: int=1) -> bool:
        """
        开启退四时，确保当前这一轮在刷新或正式挑战位置1前已经完成退四。
        """
        if not config.raid_config.exit_four or self.round_retreat_done:
            return True

        # 左上角成功或失败都代表本轮已退四，不再依赖本次任务的内存状态。
        if self.is_first_position_finished():
            self.round_retreat_done = True
            return True

        # 主动退出不消耗突破券，但进入战斗仍要求账号当前至少持有一张券。
        if not self.check_ticket():
            logger.warning('Retreat four cannot start without a realm raid pass')
            return False
        completed = (self.retreat_four_at_first(config) if position == 1
                     else self.retreat_four_at_first(config, position=position))
        if not completed:
            return False

        self.round_retreat_done = True
        # 退四会在位置1留下失败标记；该标记不能代表位置1已经完成正式挑战。
        self.first_attack_pending_after_retreat = position == 1
        return True

    def refresh_round(self, config: RealmRaid, failed_position: int | None=None) -> bool:
        """
        三胜后或未三胜但其余可选目标均失败时，先确保完成退四再刷新。
        """
        if failed_position is not None:
            logger.info(f'Resolve round after formal failure at position {failed_position}')
        # 退四统一检查左上角标记；已成功时同样无需到其他格补退四。
        if not self.ensure_retreat_four(config):
            logger.warning('Retreat four could not be ensured, end realm raid as failed')
            return False
        if not self.check_refresh():
            logger.warning('Refresh failed, end current realm raid task as failed')
            return False

        self.round_retreat_done = False
        self.first_attack_pending_after_retreat = False
        self.round_has_formal_failure = False
        return True

    def process_three_win_stage(self, config: RealmRaid) -> str:
        """
        处理三胜后的盘面。

        本轮有过正式失败，补齐退四后刷新；仅退四留下的失败标记等待正式挑战。

        :return: attack_first、continue、refreshed 或 stop
        """
        failed_positions = self.get_failed_positions()
        first_finished = self.is_first_position_finished(False)
        if first_finished:
            self.round_retreat_done = True
        formal_failures = [
            position for position in failed_positions if position != 1
            or not self.first_attack_pending_after_retreat
        ]
        if formal_failures or self.round_has_formal_failure:
            self.round_has_formal_failure = True
            logger.info(
                f'Formal challenge failures {formal_failures}, ensure retreat four and refresh'
            )
            failed_position = formal_failures[0] if formal_failures else None
            return 'refreshed' if self.refresh_round(config, failed_position=failed_position) else 'stop'

        if self.first_attack_pending_after_retreat:
            logger.info(
                'Position 1 is pending formal attack after retreat four, '
                'attack position 1 and continue clearing'
            )
            return 'attack_first'

        if first_finished:
            logger.info('Position 1 was won, continue clearing current round')
            return 'continue'

        if not self.ensure_retreat_four(config):
            return 'stop'
        logger.info('Attack position 1 after ensuring retreat four, continue clearing current round')
        return 'attack_first'

    def reward_detect_click(self, screenshot: bool=True) -> bool:
        """
        检测是否出现 每三次就有奖励的界面, 有就领取
        :return:
        """
        if screenshot:
            self.screenshot()
        # 由于更改识别顺序，退出战斗之后，需要先等待回到个人突破界面，即识别到红色退出按钮，再进行奖励判断
        self.wait_until_appear(self.I_BACK_RED)
        self.ui_click_until_disappear(self.I_SOUL_RAID, interval=1.2)
        text = self.O_TEXT.ocr(self.device.image)
        # 识别突破卷区域，如果识别到了且其中含有文字，即有聊天框遮挡则进入循环，等待三胜奖励出现并点击，循环退出条件为识别到票（即*/*的形式）
        if text != "" and re.search(r'[\u4e00-\u9fff]', text):
            while 1:
                self.screenshot()
                result = self.O_TEXT.ocr(self.device.image)
                if not re.search(r'[\u4e00-\u9fff]', result) and re.search(r'(\d+)/(\d+)', result):
                    return True
                if self.appear_then_click(self.I_SOUL_RAID, interval=1.5):
                    continue
        return False

    def check_refresh(self, screenshot: bool=True) -> bool:
        """
        检查是否出现了刷新的按钮
        如果可以刷新就刷新，返回True
        如果在CD中，就返回False
        :return:
        """
        if screenshot:
            self.screenshot()

        # 已打开确认弹窗时优先处理，背景刷新按钮可能被遮挡。
        if not self.appear(GlobalGameAssets.I_UI_CONFIRM):
            if not self.appear(self.I_FRESH):
                logger.info('No find refresh button and it is in CD')
                return False
            if not self.appear_then_click(self.I_FRESH, interval=1):
                logger.warning('Refresh button click failed, stop realm raid')
                return False

            if not self.wait_until_appear(GlobalGameAssets.I_UI_CONFIRM, wait_time=5):
                logger.warning('Refresh confirmation did not appear, stop realm raid')
                return False

        timeout_timer = Timer(5).start()
        ready_frames = 0
        confirm_attempts = 0
        while not timeout_timer.reached():
            self.screenshot()
            if self.appear(GlobalGameAssets.I_UI_CONFIRM):
                ready_frames = 0
                # 首次点击和重试都受间隔限制；暂时漏识别不直接结束任务。
                if self.appear_then_click(GlobalGameAssets.I_UI_CONFIRM, interval=1):
                    confirm_attempts += 1
                    logger.info(f'Confirm realm raid refresh, attempt {confirm_attempts}')
                continue
            if self.appear(GlobalGameAssets.I_UI_CANCEL) or not self.appear(self.I_RR_PERSON):
                ready_frames = 0
                continue
            # 单帧漏识别或过场动画不代表刷新完成，需稳定回到个人突破页。
            ready_frames += 1
            if ready_frames >= 2:
                logger.info('Realm raid refresh completed')
                return True

        logger.warning('Refresh confirmation did not complete after retries, stop realm raid')
        return False

    def fire(self, order: int) -> bool:
        """
        挑战
        :param order:  第几个
        :return: 是否点击进攻成功
        """
        click = self.partition[order - 1]
        self.wait_until_appear(self.I_RR_PERSON)
        self.device.click_record_clear()
        while True:
            self.screenshot()
            if not self.appear(self.I_RR_PERSON):
                logger.info(f'Click fire {order} success')
                return True
            if self.appear_then_click(self.I_FIRE, interval=1):
                continue
            if self.click(click, interval=2):
                continue

    @cached_property
    def false_roi(self) -> list:
        width = 86
        height = 64
        x1 = 386
        x2 = 714
        x3 = 1047
        y1 = 143
        y2 = 277
        y3 = 414
        return [
            [x1, y1, width, height],  # 左上角
            [x2, y1, width, height],
            [x3, y1, width, height],
            [x1, y2, width, height],  # 左中
            [x2, y2, width, height],
            [x3, y2, width, height],
            [x1, y3, width, height],  # 左下
            [x2, y3, width, height],
            [x3, y3, width, height],
        ]

    @cached_property
    def false_image(self):
        return RuleImage(roi_front=(0, 0, 63, 32),
                         roi_back=(0, 0, 100, 100),
                         threshold=0.8,
                         method="Template matching",
                         file="./tasks/RyouToppa/dev/loser_sign_1.png")


if __name__ == "__main__":
    from module.config.config import Config
    from module.device.device import Device
    config = Config('zhu-1-mine')
    device = Device(config)
    t = ScriptTask(config, device)

    t.run()
