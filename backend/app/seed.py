from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.uid import generate_uid
from app.models import Membership, Project, User
from app.services.common import utcnow

logger = logging.getLogger(__name__)

DEMO_REQUIREMENT = """以小组为单位完成一份关于「生成式 AI 对大学生学习方式的影响」的研究报告。

要求：
1. 报告字数 3000-5000 字，包含摘要、引言、研究方法、现状分析、案例讨论、结论与参考文献。
2. 至少访谈或问卷调研 20 名同学，并在报告中呈现数据图表。
3. 结合至少 2 个真实案例进行分析，不能只做文献综述。
4. 最终提交 PDF 报告和 10 分钟汇报 PPT，文件命名「组号_报告.pdf / 组号_汇报.pptx」。
5. 第 14 周周五 23:59 前提交到教学平台，逾期每天扣 5 分。
6. 需附小组分工说明，明确每位成员贡献。"""

DEMO_RUBRIC = """内容完整性 30%：覆盖研究问题、方法、数据、案例与结论，无关键缺项。
结构与逻辑 25%：章节层次清晰，论证连贯，摘要与结论呼应。
数据分析与案例 20%：调研数据真实可核查，案例分析与主题相关且有深度。
格式与引用规范 15%：排版统一，图表编号规范，参考文献格式正确。
团队协作与分工 10%：分工合理，进度可追溯，成员贡献明确。"""

DEMO_USERS = [
    ("张三", "zhangsan@example.com", "#4f46e5"),
    ("李四", "lisi@example.com", "#0ea5e9"),
    ("王五", "wangwu@example.com", "#10b981"),
    ("赵六", "zhaoliu@example.com", "#f59e0b"),
]


async def seed_demo_data() -> None:
    if not settings.seed_demo:
        return
    async with SessionLocal() as session:
        existing = (await session.execute(select(User))).scalars().all()
        if existing:
            # 兼容已存在的演示账号：补齐初始密码，保证 README 中的演示密码可用。
            demo_emails = {email for _, email, _ in DEMO_USERS}
            changed = False
            for user in existing:
                if user.email in demo_emails and not user.password_hash:
                    user.password_hash = hash_password(settings.demo_password)
                    changed = True
            if changed:
                await session.commit()
                logger.info("已为已有演示账号补齐初始密码")
            return

        password_hash = hash_password(settings.demo_password)
        users = [
            User(name=name, uid=generate_uid(), email=email, avatar_color=color, password_hash=password_hash)
            for name, email, color in DEMO_USERS
        ]
        session.add_all(users)
        await session.flush()

        deadline = (utcnow() + timedelta(days=14)).replace(hour=15, minute=59, second=0, microsecond=0)
        demo = Project(
            title="生成式 AI 对大学生学习方式的影响",
            course="新媒体研究",
            description="小组研究报告 + 课堂汇报，重点考察调研数据与案例分析。",
            status="draft",
            deadline=deadline,
            requirement_text=DEMO_REQUIREMENT,
            rubric_text=DEMO_RUBRIC,
            owner_id=users[0].id,
        )
        session.add(demo)
        await session.flush()
        for index, user in enumerate(users):
            session.add(
                Membership(
                    project_id=demo.id,
                    user_id=user.id,
                    role="lead" if index == 0 else "member",
                )
            )
        await session.commit()
        logger.info("已写入演示数据：用户 %d 个，项目 %s", len(users), demo.title)
        logger.info("演示账号 UID：%s", ", ".join(f"{u.name}={u.uid}" for u in users))
