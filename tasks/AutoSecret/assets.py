from pathlib import Path

from module.atom.image import RuleImage


RESOURCES = Path(__file__).with_name('res')


class AutoSecretAssets:
    I_SECRET_CHALLENGE = RuleImage(
        roi_front=(1068, 572, 74, 38), roi_back=(1056, 560, 98, 62),
        method='Template matching', threshold=0.82, file=str(RESOURCES / 'challenge.png'),
    )
    I_SECRET_DETAIL_CLOSE = RuleImage(
        roi_front=(1159, 101, 40, 37), roi_back=(1150, 92, 58, 55),
        method='Template matching', threshold=0.82, file=str(RESOURCES / 'detail_close.png'),
    )
