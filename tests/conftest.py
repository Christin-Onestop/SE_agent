"""让测试无需安装即可从 src/ 导入 se_agent。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for directory in (ROOT / "src", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
