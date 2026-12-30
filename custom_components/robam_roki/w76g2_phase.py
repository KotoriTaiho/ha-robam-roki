"""旧版导入路径。运行时通过机型配置按需加载提示，缺失时不影响基础状态。"""

from .dishwasher.phases.w76a_g2 import estimate

__all__ = ["estimate"]
