# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from pydantic import BaseModel, ConfigDict, Field

from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.config_base import ConfigBase, Time
from tasks.Component.config_scheduler import Scheduler


class AutoSecretConfig(BaseModel):
    model_config = ConfigDict(validate_assignment=True)
    limit_time: Time = Field(
        title='运行时间限制', default=Time(minute=30),
        description='从任务开始计时，到达设定时间后结束本次任务。',
    )
    target_layer: int = Field(
        title='目标层数', default=1, ge=1, le=10,
        description='每个普通秘闻副本需要通关的目标层。达到目标后自动切换到下一个副本。',
    )


class AutoSecret(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    auto_secret_config: AutoSecretConfig = Field(default_factory=AutoSecretConfig)
    general_battle_config: GeneralBattleConfig = Field(default_factory=GeneralBattleConfig)
