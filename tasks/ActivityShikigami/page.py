"""式神活动统一页面定义。"""

import time

from module.atom.image import RuleImage
from module.base.timer import Timer
from module.exception import GamePageUnknownError
from module.logger import logger
from tasks.ActivityShikigami.assets import ActivityShikigamiAssets
from tasks.ActivityShikigami.overlays import handle_activity_overlays
from tasks.Component.RightActivity.assets import RightActivityAssets
from tasks.GameUi.page import (
    Page,
    all_of,
    any_of,
    page_battle,
    page_battle_prepare,
    page_battle_result,
    page_main,
    page_reward,
    page_shikigami_records,
)
from tasks.GlobalGame.assets import GlobalGameAssets


ACTIVITY_COLUMN_SWITCH_MAX_TRIES = 8
ACTIVITY_AUXILIARY_SETTLE_SECONDS = 1.0
ACTIVITY_HOME_TIMEOUT_SECONDS = 15.0
# 覆盖悬浮图标的轻微缩放，也保留原始截图尺寸。
ActivityShikigamiAssets.I_MAIN_ACTIVITY_COURTYARD.scale_range = (0.8, 1.2)


def _settle_activity_auxiliary(task):
    """附属界面出现后等待一秒，再用新截图确认并处理。"""
    time.sleep(ACTIVITY_AUXILIARY_SETTLE_SECONDS)
    task.screenshot()


def find_activity_entry(task) -> RuleImage | None:
    """优先识别右侧版本活动入口，再查庭院悬浮图标，最后切换栏目。"""
    entry_rules = (
        ActivityShikigamiAssets.I_MAIN_GOTO_ACTIVITY,
        ActivityShikigamiAssets.I_MAIN_ACTIVITY_COURTYARD,
    )
    switched = 0
    for attempt in range(ACTIVITY_COLUMN_SWITCH_MAX_TRIES + 1):
        task.screenshot()
        if not task.appear(task.I_CHECK_MAIN):
            return None
        for entry in entry_rules:
            if task.appear(entry):
                return entry
        if attempt == ACTIVITY_COLUMN_SWITCH_MAX_TRIES:
            break
        if task.appear_then_click(RightActivityAssets.I_TOGGLE_BUTTON, interval=0.5):
            switched += 1
            _settle_activity_auxiliary(task)
        else:
            time.sleep(0.5)

    logger.warning(
        f'ActivityShikigami entry not found after switching columns {switched} times '
        f'({ACTIVITY_COLUMN_SWITCH_MAX_TRIES + 1} checks)'
    )
    raise GamePageUnknownError('Cannot find ActivityShikigami entry')


def enter_activity(task) -> bool:
    entry = find_activity_entry(task)
    if entry is None or not task.appear_then_click(entry, interval=0):
        return False

    # 活动开场动画可能比通用页面确认时间更长。动画结束前不交给未知页恢复。
    if not handle_activity_overlay(task, confirm_stable=False):
        raise GamePageUnknownError('ActivityShikigami main page did not appear after entering')
    return True


def handle_activity_overlay(task, *, confirm_stable: bool = True) -> bool:
    """清理活动奖励、签到等附属页面，并等待活动主页稳定。"""
    timer = Timer(ACTIVITY_HOME_TIMEOUT_SECONDS).start()
    while not timer.reached():
        task.screenshot()

        if task.appear(GlobalGameAssets.I_UI_REWARD):
            if task.ui_reward_appear_click():
                task.device.click_record_clear()
            time.sleep(0.2)
            continue

        if handle_activity_overlays(task):
            continue

        if task.appear(ActivityShikigamiAssets.I_PAGE_CHECK_ACTIVITY):
            if not confirm_stable:
                return True
            # 主界面标志可能先于延迟弹窗出现，等待一秒后再确认稳定。
            _settle_activity_auxiliary(task)
            if task.appear(GlobalGameAssets.I_UI_REWARD) or handle_activity_overlays(task):
                continue
            if task.appear(ActivityShikigamiAssets.I_PAGE_CHECK_ACTIVITY):
                logger.info('ActivityShikigami main page ready')
                return True

        time.sleep(0.2)

    logger.warning(f'ActivityShikigami home did not become ready within {ACTIVITY_HOME_TIMEOUT_SECONDS:g}s')
    return False


# 活动页面、入口及附属弹窗恢复统一由 GameUi 管理。
page_act = Page(ActivityShikigamiAssets.I_PAGE_CHECK_ACTIVITY, priority=70, key='page_act', name='page_act', category='activity_shikigami')
page_act.add_enter_success_hooks(handle_activity_overlay)
page_act.connect(page_main, GlobalGameAssets.I_UI_BACK_YELLOW, key='activity->main')
page_main.connect(page_act, enter_activity, key='main->activity',
                  on_enter_failure=(handle_activity_overlays,))

# 旧活动「磐长故地」的探索及门票爬塔入口。
PAGE_ACT_GENERAL_1 = Page(ActivityShikigamiAssets.I_PAGE_CHECK_ACT_GENERAL_1, key='PAGE_ACT_GENERAL_1', name='PAGE_ACT_GENERAL_1', category='activity_shikigami')
# 兼容旧页面引用；同一个页面对象，不重复注册。
page_activity_exploration = PAGE_ACT_GENERAL_1
page_act.connect(PAGE_ACT_GENERAL_1, ActivityShikigamiAssets.I_TO_GENERAL_1,
                 key='activity->general_1')
PAGE_ACT_GENERAL_1.connect(page_act, ActivityShikigamiAssets.I_UI_BACK_GENERAL_1,
                                  key='exploration->activity')

PAGE_ACT_GENERAL_2 = Page(ActivityShikigamiAssets.I_PAGE_CHECK_ACT_GENERAL_2, key='PAGE_ACT_GENERAL_2', name='PAGE_ACT_GENERAL_2', category='activity_shikigami')
page_climb_main = PAGE_ACT_GENERAL_2
page_climb_main.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='climb_main->activity')

# 当期爬塔四种战斗页面。
page_climb_ap = Page(all_of(ActivityShikigamiAssets.I_PAGE_CHECK_BATTLE_AP, ActivityShikigamiAssets.I_CLIMB_MODE_AP), key='page_climb_ap', name='page_climb_ap', category='activity_shikigami')
page_climb_ap.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='climb_ap->activity')

page_climb_pass = Page(all_of(ActivityShikigamiAssets.I_PAGE_CHECK_BATTLE_PASS, ActivityShikigamiAssets.I_CLIMB_MODE_PASS), key='page_climb_pass', name='page_climb_pass', category='activity_shikigami')
page_climb_pass.connect(PAGE_ACT_GENERAL_1, GlobalGameAssets.I_UI_BACK_YELLOW, key='climb_pass->general_1')

page_climb_ap100 = Page(ActivityShikigamiAssets.I_CLIMB_MODE_AP100, key='page_climb_ap100', name='page_climb_ap100', category='activity_shikigami')
page_climb_ap100.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='climb_ap100->activity')

page_climb_boss = Page(all_of(ActivityShikigamiAssets.I_PAGE_CHECK_BATTLE_BOSS, ActivityShikigamiAssets.I_AS_BOSS_FIRE), key='page_climb_boss', name='page_climb_boss', category='activity_shikigami')
page_climb_boss.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='climb_boss->activity')

# 罪狱试炼从活动主页直接进入。其他路线只在相应活动入口开放时使用。
page_act.connect(page_climb_ap, ActivityShikigamiAssets.I_TO_BATTLE_AP,
                 key='activity->climb_ap')
page_act.connect(page_climb_ap100, ActivityShikigamiAssets.I_TO_BATTLE_AP100,
                 key='activity->climb_ap100')
page_act.connect(page_climb_boss, ActivityShikigamiAssets.I_TO_BATTLE_BOSS,
                 key='activity->climb_boss')
PAGE_ACT_GENERAL_1.connect(page_climb_pass, ActivityShikigamiAssets.I_GENERAL_1_TO_CLIMB,
                          key='general_1->climb_pass')


# 走格子主页面（牌中幻境）。
page_gridwalk = Page(ActivityShikigamiAssets.I_PAGE_CHECK_GRIDWALK, key='page_gridwalk', name='page_gridwalk', category='activity_shikigami')
page_act.connect(page_gridwalk, ActivityShikigamiAssets.I_ACT_TO_GRIDWALK_MAIN, key='activity->gridwalk')
page_gridwalk.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='gridwalk->activity')

# 大富翁棋盘。
page_rich_man = Page(ActivityShikigamiAssets.I_PAGE_CHECK_RICHMAN, key='page_rich_man', name='page_rich_man', category='activity_shikigami')
page_rich_man.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='rich_man->activity')

# 伪神降临沿用旧素材作为占位；下次复刻时整体替换 fakegod 子目录。
page_fakegod_action = Page(ActivityShikigamiAssets.I_FG_CLIMB_MODE_PASS, key='page_fakegod_action', name='page_fakegod_action', category='activity_shikigami')
page_fakegod_action.connect(page_act, GlobalGameAssets.I_UI_BACK_YELLOW, key='fakegod_action->activity')


# 每次到达活动子页面先清理同类红叉；失败恢复也复用同一资源。
for _activity_page in (page_activity_exploration, page_climb_main, page_climb_ap,
                       page_climb_pass, page_climb_ap100, page_climb_boss,
                       page_rich_man, page_fakegod_action):
    _activity_page.add_enter_success_hooks(handle_activity_overlays)
    _activity_page.add_enter_failure_hooks(handle_activity_overlays)
