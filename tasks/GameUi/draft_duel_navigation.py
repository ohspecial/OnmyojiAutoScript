"""协斗返回路线必须明确点离队，不能反复点击弹窗后面的返回按钮。"""
from tasks.DraftDuel.assets import DraftDuelAssets
from tasks.GameUi.assets import GameUiAssets
from tasks.GlobalGame.assets import GlobalGameAssets


def handle_draft_duel_exit(task):
    if task.appear(GameUiAssets.I_CHECK_TOWN):
        return True
    if task.appear(DraftDuelAssets.I_EXIT):
        return task.appear_then_click(DraftDuelAssets.I_EXIT, interval=2)
    if (task.appear(DraftDuelAssets.I_EXIT_MOMENT) or
            task.appear(DraftDuelAssets.I_EXIT_CANCEL)):
        # 弹窗已打开，离队按钮单帧未识别时等待下一帧，不点暂离或背后的返回。
        return False
    if any(task.appear(rule) for rule in (
            DraftDuelAssets.I_WIN_1, DraftDuelAssets.I_WIN_2, DraftDuelAssets.I_LOSS_2,
            DraftDuelAssets.I_SETTLEMENT_0_4, DraftDuelAssets.I_SGARED_ENDING_01,
            DraftDuelAssets.I_REWARD, DraftDuelAssets.I_DRAFT_SHARE,
            DraftDuelAssets.I_FIGHT_STATISTIC, DraftDuelAssets.I_FIGHT_RESULT)):
        task.click(DraftDuelAssets.C_CONTINUE, interval=1)
        return False
    task.appear_then_click(GlobalGameAssets.I_UI_BACK_YELLOW, interval=3)
    return False
