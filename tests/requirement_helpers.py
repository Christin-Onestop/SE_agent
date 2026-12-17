"""需求层纯规则测试的共享夹具（不依赖模型服务与数据库）。"""

from se_agent.core.mock import mock_reply
from se_agent.core.schemas import ROLES, Blackboard, Deliberation, Divergence, Frame
from se_agent.requirements import deliberation

IDEA = "查找校园开放空间"
FRAME = Frame(audience="学生", goal="减少查找时间", constraints="四周完成原型")


def candidates() -> Blackboard:
    board = Blackboard(idea=IDEA, frame=FRAME, deliberation=Deliberation())
    replies = {
        role: Divergence.model_validate(mock_reply("diverge", role, {})) for role in ROLES
    }
    deliberation.cluster(replies, board)
    return board
