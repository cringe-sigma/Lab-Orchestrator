"""C 程序基准库与多核自动调参任务数据库模型"""
from __future__ import annotations

from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Text, Boolean
from app.db.database import Base


class CustomCProgram(Base):
    """用户自定义录入或从开发板目录扫描导入的 C 程序 / 可执行基准"""
    __tablename__ = "custom_c_programs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    name = Column(String(120), nullable=False)
    category = Column(String(60), default="自定义基准")
    # "c_snippet" (内嵌 C 函数体) | "full_c_file" (板端 .c 源文件编译运行) | "board_binary" (板端可执行命令)
    source_type = Column(String(30), default="c_snippet")
    c_code = Column(Text, default="")
    board_path = Column(String(400), default="")
    compile_flags = Column(String(200), default="-O2")
    run_args = Column(String(300), default="")
    working_set_kb = Column(Integer, default=1024)
    default_iters = Column(Integer, default=4)
    sensitivity_tags = Column(String(200), default="访存敏感")
    description = Column(Text, default="")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class AutoTuneJob(Base):
    """基于 C 程序库的多核干扰参数自动调参任务记录"""
    __tablename__ = "autotune_jobs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    board_id = Column(Integer, index=True, nullable=False)
    name = Column(String(200), nullable=False)
    # "mucotest_suite" (分组演化+未饱和对比+TopK套件) | "peak_slowdown" (极限减速遗传寻优)
    mode = Column(String(40), default="mucotest_suite")
    status = Column(String(20), default="running")  # running | completed | failed

    budget = Column(Integer, default=12)
    suite_size_k = Column(Integer, default=6)
    rounds_per_eval = Column(Integer, default=2)

    # 所选 C 程序列表 JSON
    programs_json = Column(Text, default="[]")
    # 调参实时进度、历史候选评估轨迹、Top-K 最优配置与覆盖热力矩阵 JSON
    result_json = Column(Text, default="{}")
    log = Column(Text, default="")
    error_reason = Column(Text, default="")

    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class BatchContentionJob(Base):
    """M 款被测程序 × N 组多核干扰配置/参数扫描的板端无人值守批量批跑任务"""
    __tablename__ = "batch_contention_jobs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    board_id = Column(Integer, index=True, nullable=False)
    name = Column(String(200), nullable=False)
    status = Column(String(20), default="running")  # running | completed | failed | stopped

    rounds_per_pair = Column(Integer, default=6)
    cooldown_ms = Column(Integer, default=200)
    stop_on_error = Column(Boolean, default=False)

    # M 款受测程序元数据 JSON
    programs_json = Column(Text, default="[]")
    # N 组排队干扰配置清单 JSON
    configs_json = Column(Text, default="[]")
    # 实时批跑进度、M×N 二维结果矩阵与扁平化 HWM/P95/ΔT 汇总行 JSON
    result_json = Column(Text, default="{}")
    log = Column(Text, default="")
    error_reason = Column(Text, default="")

    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class ExperimentCuration(Base):
    """实验数据统一整理元数据（星标精选、课题实验分组标签、异常废片归档与研究员批注）"""
    __tablename__ = "experiment_curations"

    id = Column(Integer, primary_key=True, index=True)
    # 归一化数据行唯一键，如 single:12 / batch:5:p0:c2 / autotune:3:e4:p1 / ref:2
    row_uid = Column(String(160), unique=True, index=True, nullable=False)
    starred = Column(Boolean, default=False)
    archived = Column(Boolean, default=False)
    dataset_group = Column(String(120), default="")
    note = Column(Text, default="")
    updated_by = Column(String(80), default="")
    updated_at = Column(DateTime, default=datetime.utcnow)


