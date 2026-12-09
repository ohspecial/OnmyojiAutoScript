"""式神活动统一配置。"""

from datetime import time, timedelta
from enum import Enum
from copy import deepcopy
import re
from typing import ClassVar

from pydantic import BaseModel, Field, field_validator, model_validator

from module.logger import logger
from module.config.multi_select import normalize_multi_select
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.config_base import ConfigBase, Time, dynamic_hide
from tasks.Component.config_scheduler import Scheduler
from tasks.Component.config_settings_layout import SettingsLayoutConfig, settings_section


def migrate_action_soul_settings(data, actions):
    if not isinstance(data, dict):
        return data
    data = dict(data)
    for action in actions:
        by_name_key = f'enable_switch_{action}_by_name'
        name_key = f'{action}_group_team_name'
        if data.pop(by_name_key, False):
            name_val = str(data.get(name_key, '') or '').strip()
            if name_val:
                data[f'enable_switch_{action}'] = True
                data[f'{action}_group_team'] = name_val
        data.pop(name_key, None)
    return data


def validate_action_soul_settings(config, actions):
    for action in actions:
        if not getattr(config, f'enable_switch_{action}', False):
            continue
        target = str(getattr(config, f'{action}_group_team', '') or '').strip()
        if not target or target == '-1,-1' or ',' not in target:
            raise ValueError(f'SwitchSoul [{action.upper()}] invalid group_team: {target!r}')


class ActivityTask(str, Enum):
    EXPLORATION = '探索'
    RICH_MAN = '大富翁'
    FAKE_GOD = '伪神'
    GRID_WALK = '走格子'
    CLIMB = '爬塔'
    BOSS = '首领'


class ClimbTask(str, Enum):
    AP = '体力'
    EASY = '简单'
    HARD = '困难'
    AP100 = '百体'


class ExplorationTask(str, Enum):
    MAIN = '主线'
    ENCOUNTER = '遭遇战'
    BRANCH = '支线'


ACTIVITY_EXECUTION_ORDER = ('探索', '大富翁', '伪神', '走格子', '爬塔', '首领')
ACTIVITY_NAME_TO_FIELD = {
    '大富翁': 'rich_man',
    '伪神': 'fakegod',
    '走格子': 'gridwalk',
    '爬塔': 'climb',
    '探索': 'exploration',
    '首领': 'boss',
}
ACTIVITY_NAME_ALIASES = {
    '探索': '探索',
    'exploration': '探索',
    'exp': '探索',
    'richman': '大富翁',
    'rich_man': '大富翁',
    '大富翁': '大富翁',
    'climb': '爬塔',
    'normal': '爬塔',
    '爬塔': '爬塔',
    'fakegod': '伪神',
    'fake_god': '伪神',
    '伪神': '伪神',
    '伪神降临': '伪神',
    '走格子': '走格子',
    'gridwalk': '走格子',
    '首领boss': '首领',
    '首领': '首领',
    'boss': '首领',
}
CLIMB_TYPES = ('pass', 'ap', 'ap100')
BATTLE_TYPES = ('rich_man', *CLIMB_TYPES, 'pass_hard', 'boss', 'fakegod', 'gridwalk')


class GeneralConfig(ConfigBase):
    enable_gridwalk: bool = Field(default=True, title='启用牌中幻境（走格子）')
    enable_climb: bool = Field(default=True, title='启用爬塔')
    enable_boss: bool = Field(default=False, title='启用首领副本')
    enable_exploration: bool = Field(default=False, title='启用活动探索')
    enable_rich_man: bool = Field(default=False, title='启用大富翁')
    enable_fake_god: bool = Field(default=False, title='启用伪神降临', description='预留玩法，等待复刻后适配入口。')
    enable_climb_ap: bool = Field(default=True, title='体力爬塔')
    enable_climb_easy: bool = Field(default=False, title='旧门票爬塔（简单）')
    enable_climb_hard: bool = Field(default=False, title='旧门票爬塔（困难）')
    enable_climb_ap100: bool = Field(default=False, title='百体爬塔')
    enable_exp_main: bool = Field(default=True, title='探索主线')
    enable_exp_encounter: bool = Field(default=True, title='探索遭遇战')
    enable_exp_branch: bool = Field(default=True, title='探索支线')
    throw_limit: int = Field(default=0, title='大富翁投掷次数', ge=0)
    ap_limit: int = Field(default=0, title='体力爬塔战斗次数', ge=0)
    pass_limit: str = Field(
        default='0',
        title='旧门票爬塔战斗次数',
        description='填写“简单场数,困难场数”，单个数字表示简单场数。本期识别到牌中幻境时，'
                    '可沿用已启用的旧门票场数。牌中幻境已单独启用并设置场数时，优先使用它的上限。',
    )
    boss_limit: int = Field(default=0, title='首领挑战次数', ge=0)
    ap100_limit: int = Field(default=0, title='百体战斗次数', ge=0)
    fakegod_limit: int = Field(default=0, title='伪神行动次数', ge=0)
    gridwalk_limit: int = Field(
        default=0,
        title='牌中幻境战斗次数',
        description='完成一场战斗计一次。设置大于 0 的数值可指定本期牌中幻境的战斗上限。',
        ge=0,
    )
    limit_time: Time = Field(
        default=Time(hour=1, minute=30),
        title='活动总运行时间',
        description='达到设定时间后，在下一次行动前停止。',
    )
    active_souls_clean: bool = Field(
        default=False,
        title='结束后安排御魂清理',
        description='版本活动结束后安排下一次御魂清理。此功能需要已启用御魂清理任务。',
    )
    random_sleep: bool = Field(
        default=False,
        title='战斗前随机休息',
        description='在部分战斗前随机等待。',
    )
    use_penta_pass: bool = Field(
        default=False,
        title='使用五倍券',
        description='普通体力爬塔有五倍券时开启五倍挑战。',
    )
    climb_drink_break: bool = Field(
        default=False,
        title='爬塔定时休息',
        description='到达下方设定的间隔后，在下一场爬塔战斗前休息。休息时长不计入活动总运行时间。',
    )
    climb_drink_interval: str = Field(
        default='60,120',
        title='爬塔休息间隔',
        description='以分钟为单位填写“最小分钟,最大分钟”。',
    )

    hide_fields = dynamic_hide(
        'enable_exploration', 'enable_exp_main', 'enable_exp_encounter', 'enable_exp_branch',
        'enable_rich_man', 'throw_limit',
        'enable_fake_god', 'fakegod_limit',
        'enable_climb_easy', 'enable_climb_hard', 'pass_limit',
        'enable_climb_ap100', 'ap100_limit',
    )

    @model_validator(mode='before')
    @classmethod
    def migrate_multi_enum_to_booleans(cls, data):
        if not isinstance(data, dict):
            return data
        data = dict(data)
        legacy_tasks = data.pop('task_sequence', None)
        if legacy_tasks is not None and not any(
            k in data for k in ('enable_gridwalk', 'enable_climb', 'enable_boss', 'enable_exploration', 'enable_rich_man', 'enable_fake_god')
        ):
            seq = normalize_multi_select(legacy_tasks)
            names = {
                ACTIVITY_NAME_ALIASES.get(part.strip().lower(), part.strip())
                for item in seq
                for part in re.split(r'[,，;；\n\r]+', str(item.value if isinstance(item, ActivityTask) else item))
                if part.strip()
            }
            data['enable_gridwalk'] = '走格子' in names
            data['enable_climb'] = '爬塔' in names
            data['enable_boss'] = '首领' in names
            data['enable_exploration'] = '探索' in names
            data['enable_rich_man'] = '大富翁' in names
            data['enable_fake_god'] = '伪神' in names

        legacy_climb = data.pop('climb_task_sequence', None)
        if legacy_climb is not None and not any(
            k in data for k in ('enable_climb_ap', 'enable_climb_easy', 'enable_climb_hard', 'enable_climb_ap100')
        ):
            seq = {str(item.value if isinstance(item, ClimbTask) else item).strip() for item in normalize_multi_select(legacy_climb)}
            data['enable_climb_ap'] = '体力' in seq
            data['enable_climb_easy'] = '简单' in seq
            data['enable_climb_hard'] = '困难' in seq
            data['enable_climb_ap100'] = '百体' in seq

        legacy_exp = data.pop('exploration_task_sequence', None)
        if legacy_exp is not None and not any(
            k in data for k in ('enable_exp_main', 'enable_exp_encounter', 'enable_exp_branch')
        ):
            seq = {str(item.value if isinstance(item, ExplorationTask) else item).strip() for item in normalize_multi_select(legacy_exp)}
            data['enable_exp_main'] = '主线' in seq
            data['enable_exp_encounter'] = '遭遇战' in seq
            data['enable_exp_branch'] = '支线' in seq
        return data

    @property
    def limit_time_v(self) -> timedelta:
        if isinstance(self.limit_time, time):
            return timedelta(
                hours=self.limit_time.hour,
                minutes=self.limit_time.minute,
                seconds=self.limit_time.second,
            )
        return self.limit_time

    @property
    def task_sequence_v(self) -> list[str]:
        flag_map = {
            '探索': self.enable_exploration,
            '大富翁': self.enable_rich_man,
            '伪神': self.enable_fake_god,
            '走格子': self.enable_gridwalk,
            '爬塔': self.enable_climb,
            '首领': self.enable_boss,
        }
        return [
            name for name in ACTIVITY_EXECUTION_ORDER if flag_map.get(name, False) and self.activity_enabled(name)
        ]

    @property
    def climb_sequence_v(self) -> list[str]:
        """困难、简单、体力、百体固定优先级，跳过次数为零的项。"""
        checks = (
            (self.enable_climb_hard, 'pass_hard'),
            (self.enable_climb_easy, 'pass_easy'),
            (self.enable_climb_ap, 'ap'),
            (self.enable_climb_ap100, 'ap100'),
        )
        result = []
        for enabled, name in checks:
            if not enabled:
                continue
            limit = (self.pass_limit_for(name[5:]) if name.startswith('pass_')
                     else self.limit_for(name))
            if limit > 0 and name not in result:
                result.append(name)
        return result

    @property
    def exploration_task_sequence(self) -> list[ExplorationTask]:
        result = []
        if self.enable_exp_main:
            result.append(ExplorationTask.MAIN)
        if self.enable_exp_encounter:
            result.append(ExplorationTask.ENCOUNTER)
        if self.enable_exp_branch:
            result.append(ExplorationTask.BRANCH)
        return result

    @property
    def pass_limits_v(self) -> tuple[int, int]:
        """返回门票简单、困难模式的次数限制。"""
        parts = [int(part) for part in self.pass_limit.split(',')]
        if len(parts) == 1:
            return parts[0], 0
        return parts[0], parts[1]

    def pass_limit_for(self, mode: str) -> int:
        easy_limit, hard_limit = self.pass_limits_v
        if mode == 'easy':
            return easy_limit
        if mode == 'hard':
            return hard_limit
        raise ValueError(f'Unsupported pass mode: {mode}')

    def activity_enabled(self, activity_name: str) -> bool:
        field = ACTIVITY_NAME_TO_FIELD[activity_name]
        if field == 'exploration':
            return True
        if field == 'rich_man':
            return self.throw_limit > 0
        if field == 'climb':
            return bool(self.climb_sequence_v)
        if field == 'boss':
            return self.boss_limit > 0
        if field == 'gridwalk':
            return self.gridwalk_limit > 0
        return self.fakegod_limit > 0

    def limit_for(self, action_type: str) -> int:
        if action_type == 'pass':
            return sum(self.pass_limits_v)
        field = 'throw_limit' if action_type == 'rich_man' else f'{action_type}_limit'
        return getattr(self, field, 0)

    @field_validator('pass_limit', mode='before')
    @classmethod
    def parse_pass_limit(cls, value):
        """兼容“简单次数”及“简单次数,困难次数”两种写法。"""
        raw_value = '0' if value is None else str(value).strip()
        parts = [part.strip() for part in raw_value.split(',')]
        if len(parts) not in (1, 2) or any(not part for part in parts):
            raise ValueError('门票战斗次数必须填写数字或“简单次数,困难次数”')
        if any(not part.isdigit() for part in parts):
            raise ValueError('门票战斗次数只能填写非负整数')
        return ','.join(str(int(part)) for part in parts)

    @field_validator('limit_time', mode='before')
    @classmethod
    def parse_limit_time(cls, value):
        if isinstance(value, str):
            if value.isdigit():
                delta = timedelta(seconds=int(value))
                return time(
                    hour=delta.seconds // 3600,
                    minute=delta.seconds // 60 % 60,
                    second=delta.seconds % 60,
                )
            try:
                return time.fromisoformat(value)
            except ValueError:
                logger.warning('Invalid activity limit_time value. Expected format: HH:MM:SS')
                return time(hour=1, minute=30)
        return value

    @field_validator('climb_drink_interval', mode='before')
    @classmethod
    def parse_climb_drink_interval(cls, value):
        matched = re.fullmatch(r'\s*(\d+)\s*[,，]\s*(\d+)\s*', str(value))
        if matched is None:
            raise ValueError('爬塔喝水间隔必须填写“最小分钟,最大分钟”')
        lower, upper = (int(item) for item in matched.groups())
        if lower <= 0 or upper <= 0 or lower > upper:
            raise ValueError('爬塔喝水间隔必须为有效的正整数范围')
        return f'{lower},{upper}'


SOUL_ACTIONS = ('exp_encounter', *BATTLE_TYPES)
VISIBLE_ACTIVITY_MODES = {
    'gridwalk': '牌中幻境（走格子）',
    'ap': '体力爬塔',
    'boss': '首领副本',
}
HIDDEN_ACTIVITY_ACTIONS = tuple(action for action in SOUL_ACTIONS if action not in VISIBLE_ACTIVITY_MODES)
ACTIVITY_SOUL_PRESET_HELP = '用英文逗号分隔预设组和队伍。填“1,2”按编号选择，也可填“预设组名,队伍名”按名称识别。'


class SwitchSoulConfig(BaseModel):
    enable_switch_exp_encounter: bool = Field(default=False, title='遭遇战切换御魂')
    exp_encounter_group_team: str = Field(
        default='-1,-1', title='遭遇战御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_rich_man: bool = Field(default=False, title='大富翁切换御魂')
    rich_man_group_team: str = Field(
        default='-1,-1', title='大富翁御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_ap: bool = Field(default=False, title='体力爬塔切换御魂')
    ap_group_team: str = Field(
        default='-1,-1', title='体力爬塔御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_pass: bool = Field(default=False, title='旧门票简单切换御魂')
    pass_group_team: str = Field(
        default='-1,-1', title='旧门票简单御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_pass_hard: bool = Field(default=False, title='旧门票困难切换御魂')
    pass_hard_group_team: str = Field(
        default='-1,-1', title='旧门票困难御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_boss: bool = Field(default=False, title='首领副本切换御魂')
    boss_group_team: str = Field(
        default='-1,-1', title='首领副本御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_ap100: bool = Field(default=False, title='百体爬塔切换御魂')
    ap100_group_team: str = Field(
        default='-1,-1', title='百体爬塔御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_fakegod: bool = Field(default=False, title='伪神降临切换御魂')
    fakegod_group_team: str = Field(
        default='-1,-1', title='伪神降临御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    enable_switch_gridwalk: bool = Field(default=False, title='牌中幻境切换御魂')
    gridwalk_group_team: str = Field(
        default='-1,-1', title='牌中幻境御魂预设', description=ACTIVITY_SOUL_PRESET_HELP,
    )

    hide_fields = dynamic_hide(*(
        field for action in HIDDEN_ACTIVITY_ACTIONS
        for field in (f'enable_switch_{action}', f'{action}_group_team')
    ))

    @model_validator(mode='before')
    @classmethod
    def migrate_named_souls(cls, data):
        return migrate_action_soul_settings(data, SOUL_ACTIONS)

    def validate_switch_soul(self):
        validate_action_soul_settings(self, SOUL_ACTIONS)
        return self



class ActivityShikigami(ConfigBase):
    settings_layout_config: SettingsLayoutConfig = Field(default_factory=SettingsLayoutConfig)
    settings_layout: ClassVar[list[dict]] = [
        settings_section('scheduler', '任务调度', groups=[{'name': 'scheduler'}]),
        settings_section('general_config', '通用设置', groups=[{'name': 'general_config'}]),
        settings_section('switch_soul_config', '切换御魂', variants=[
            {'id': key, 'label': label, 'groups': [{'name': 'switch_soul_config',
                'fields': [f'enable_switch_{key}', f'{key}_group_team'],
                'labels': {f'enable_switch_{key}': '启用切换御魂', f'{key}_group_team': '御魂预设'}}]}
            for key, label in VISIBLE_ACTIVITY_MODES.items()]),
        settings_section('battle_config', '战斗配置', variants=[
            {'id': key, 'label': label, 'groups': [{'name': f'{key}_battle_conf'}]}
            for key, label in VISIBLE_ACTIVITY_MODES.items()]),
    ]

    # OASX 按字段顺序排版：任务调度、通用设置、切换御魂、各模式战斗配置。
    scheduler: Scheduler = Field(default_factory=Scheduler)
    general_config: GeneralConfig = Field(default_factory=GeneralConfig)
    switch_soul_config: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)

    rich_man_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    ap_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    pass_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    pass_hard_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    boss_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    ap100_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    fakegod_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    gridwalk_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
    exp_encounter_battle_conf: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)

    hide_fields = dynamic_hide(*(f'{action}_battle_conf' for action in HIDDEN_ACTIVITY_ACTIONS))

    @model_validator(mode='before')
    @classmethod
    def migrate_legacy_configs(cls, data):
        """合并旧爬塔、大富翁和伪神降临配置。"""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        old_encounter = data.pop('exp_encounter_soul_config', None)
        if isinstance(old_encounter, dict):
            soul = dict(data.get('switch_soul_config') or {})
            for old_key, new_key in (
                ('enable', 'enable_switch_exp_encounter'),
                ('switch_group_team', 'exp_encounter_group_team'),
                ('enable_switch_by_name', 'enable_switch_exp_encounter_by_name'),
            ):
                if old_key in old_encounter:
                    soul.setdefault(new_key, old_encounter[old_key])
            soul.setdefault('exp_encounter_group_team_name',
                            f"{old_encounter.get('group_name', '')},{old_encounter.get('team_name', '')}")
            data['switch_soul_config'] = soul
        old_climb = data.get('general_climb')
        old_rich_man = data.pop('_legacy_rich_man', None)
        old_fakegod = data.pop('_legacy_fakegod', None)

        if 'general_config' not in data:
            general = {}
            if isinstance(old_climb, dict):
                for key in (
                    'limit_time', 'ap_limit', 'pass_limit', 'boss_limit', 'ap100_limit',
                    'active_souls_clean', 'random_sleep',
                ):
                    if key in old_climb:
                        general[key] = old_climb[key]
                modes = {
                    item.strip() for item in
                    str(old_climb.get('run_sequence', 'pass,ap,ap100,boss')).split(',')
                }
                general.update(
                    enable_climb=bool(modes.intersection(CLIMB_TYPES)),
                    enable_climb_easy='pass' in modes,
                    enable_climb_ap='ap' in modes,
                    enable_climb_ap100='ap100' in modes,
                    enable_boss='boss' in modes,
                    # 新玩法的次数单独设置，避免沿用旧门票次数。
                    enable_gridwalk=False,
                )

            if isinstance(old_rich_man, dict):
                run = old_rich_man.get('run_config', old_rich_man.get('general_climb', {}))
                if isinstance(run, dict):
                    general['throw_limit'] = run.get('throw_limit', run.get('pass_limit', 0))
                    general.setdefault('limit_time', run.get('limit_time', '01:30:00'))
                    general['active_souls_clean'] = bool(
                        general.get('active_souls_clean', False) or run.get('active_souls_clean', False)
                    )
                    general['random_sleep'] = bool(
                        general.get('random_sleep', False) or run.get('random_sleep', False)
                    )

            if isinstance(old_fakegod, dict):
                run = old_fakegod.get('general_climb', {})
                if isinstance(run, dict):
                    general['fakegod_limit'] = run.get('pass_limit', 0)
                    general.setdefault('limit_time', run.get('limit_time', '01:30:00'))

            if isinstance(old_rich_man, dict):
                general['enable_rich_man'] = bool(old_rich_man.get('scheduler', {}).get('enable'))
            if isinstance(old_fakegod, dict):
                general['enable_fake_god'] = bool(old_fakegod.get('scheduler', {}).get('enable'))
            data['general_config'] = general

        soul = dict(data.get('switch_soul_config') or {})
        if isinstance(old_rich_man, dict):
            old_soul = old_rich_man.get('switch_soul', old_rich_man.get('common_switch_soul', {}))
            if isinstance(old_soul, dict):
                soul.setdefault('enable_switch_rich_man', old_soul.get('enable', False))
                soul.setdefault('rich_man_group_team', old_soul.get('switch_group_team', '-1,-1'))
                soul.setdefault(
                    'enable_switch_rich_man_by_name', old_soul.get('enable_switch_by_name', False),
                )
                combined = ','.join(filter(None, [old_soul.get('group_name', ''), old_soul.get('team_name', '')]))
                soul.setdefault('rich_man_group_team_name', combined)
        if isinstance(old_fakegod, dict):
            old_soul = old_fakegod.get('switch_soul_config', {})
            if isinstance(old_soul, dict):
                soul.setdefault('enable_switch_fakegod', old_soul.get('enable_switch_pass', False))
                soul.setdefault(
                    'enable_switch_fakegod_by_name', old_soul.get('enable_switch_pass_by_name', False),
                )
                soul.setdefault('fakegod_group_team', old_soul.get('pass_group_team', '-1,-1'))
                soul.setdefault('fakegod_group_team_name', old_soul.get('pass_group_team_name', ''))
        # 本地旧版的百体预设独立，困难模式和走格子初始沿用门票预设。
        for action in ('pass_hard', 'gridwalk'):
            for pattern in ('enable_switch_{}', '{}_group_team',
                            'enable_switch_{}_by_name', '{}_group_team_name'):
                old_key = pattern.format('pass')
                if old_key in soul:
                    soul.setdefault(pattern.format(action), soul[old_key])
        data.setdefault('pass_hard_battle_conf', deepcopy(data.get('pass_battle_conf', {})))
        data.setdefault('gridwalk_battle_conf', deepcopy(data.get('pass_battle_conf', {})))
        data['switch_soul_config'] = soul

        if isinstance(old_rich_man, dict):
            data.setdefault('rich_man_battle_conf', old_rich_man.get('general_battle', {}))
        if isinstance(old_fakegod, dict):
            data.setdefault('fakegod_battle_conf', old_fakegod.get('pass_battle_conf', {}))
        return data
