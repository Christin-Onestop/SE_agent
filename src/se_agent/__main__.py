"""``python -m se_agent.app`` 入口。

等价于 ``streamlit run src/se_agent/app.py``。"""

import sys

from streamlit.web import cli as stcli


def main() -> None:
    import se_agent.app as app_mod

    sys.argv = ["streamlit", "run", app_mod.__file__, "--server.headless", "false"]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()
