"""多核共享存储干扰测量记录模型"""
from __future__ import annotations

from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Text
from app.db.database import Base


class ContentionRun(Base):
    __tablename__ = "contention_runs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    board_id = Column(Integer, index=True, nullable=False)

    name = Column(String(200), nullable=False)
    status = Column(String(20), default="pending")  # pending | running | completed | failed

    # 逐核干扰与被测任务配置 JSON
    config_json = Column(Text, default="{}")
    # 生成或用户自定义的完整 C11 测量源码
    generated_code = Column(Text, default="")
    # 实测轮次明细与去极值统计摘要 JSON
    metrics_json = Column(Text, default="{}")
    # 编译与执行日志（编译报错或 SSH 失败原因直接保存在此）
    log = Column(Text, default="")
    error_reason = Column(Text, default="")

    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
