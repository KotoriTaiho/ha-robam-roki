"""显式注册机型。型号来自设备信息，不允许外部字符串指定模块名。"""

from .w76a_g2 import W76G2

MODELS = {("RXWJ", W76G2.MODEL): W76G2}


def resolve(info):
    """类别 dc 和型号 dt 必须同时命中，禁止前缀或相似机型回退。"""
    return MODELS.get((info.get("dc"), info.get("dt")))
