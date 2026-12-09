# This Python file uses the following encoding: utf-8
"""式神活动统一任务入口。"""

from module.logger import logger
from tasks.ActivityShikigami.activities.fake_god import FakeGodAct
from tasks.ActivityShikigami.activities.gridwalk import GridWalkAct
from tasks.ActivityShikigami.activities.normal import NormalClimbAct
from tasks.ActivityShikigami.activities.rich_man import RichManAct
from tasks.ActivityShikigami.base_act import BaseAct
from tasks.ActivityShikigami.activities.exploration import ExplorationAct
import tasks.ActivityShikigami.page as pages


ACTIVITY_METHOD_FIELDS = {
    '大富翁': 'run_rich_man',
    '伪神': 'run_fakegod',
    '走格子': 'run_gridwalk',
    '爬塔': 'run_climb',
    '探索': 'run_exploration',
    '首领': 'run_boss',
}


class ScriptTask(ExplorationAct, RichManAct, NormalClimbAct, FakeGodAct, GridWalkAct, BaseAct):

    def run(self):
        self.before_run()
        self._route_pass_to_gridwalk()
        sequence = self.conf.general_config.task_sequence_v
        logger.info(f'ActivityShikigami enabled sequence: {sequence}')
        for activity_name in sequence:
            if self.time_limit_reached():
                break
            method_name = ACTIVITY_METHOD_FIELDS[activity_name]
            getattr(self, method_name)()
        self.finish_activity_task()

    def _route_pass_to_gridwalk(self):
        """识别本期门票入口，再把旧门票设置用于牌中幻境。"""
        general = self.conf.general_config
        if not general.enable_climb:
            return
        pass_limit = sum(
            general.pass_limit_for(mode.removeprefix('pass_'))
            for mode in general.climb_sequence_v if mode in ('pass_easy', 'pass_hard')
        )
        if not pass_limit:
            return

        self.screenshot()
        if self.match_page_once(pages.page_climb_pass) or self.match_page_once(pages.PAGE_ACT_GENERAL_1):
            return
        if not self.match_page_once(pages.page_gridwalk):
            self.goto_page(pages.page_act)
            if not self.appear(self.I_ACT_TO_GRIDWALK_MAIN) or self.appear(self.I_TO_GENERAL_1):
                return

        limit = general.gridwalk_limit if general.enable_gridwalk and general.gridwalk_limit > 0 else pass_limit
        current_settings = general.model_copy(update={
            'enable_gridwalk': True,
            'gridwalk_limit': limit,
            'enable_climb_easy': False,
            'enable_climb_hard': False,
        })
        # 只在本轮使用识别结果，其他活动仍可使用保存的门票配置。
        self.conf = self.conf.model_copy(update={'general_config': current_settings})
        logger.info(f'已识别本期门票副本「牌中幻境」，本轮战斗上限 {limit} 场')
