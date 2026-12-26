"""受测 C 程序库 × 目标开发板/操作系统 适配性诊断、历史实测留痕同步与一键实板预检服务

解决实验室多板卡/多内核环境下选配受测程序的核心痛点：
1. 哪些程序在当前板卡与 OS 上真实跑过？（自动汇总单测/批跑/调参历史 + 一键 /dev/shm 信号保护实板预检）
2. 存在哪些潜在适配问题？（裸 malloc 懒分配缺页抖动、跨页虚拟地址 VA≠PA 物理帧离散、4KB 页大小硬编码、MMIO 物理地址直映、ISA/对齐异常、工作集与当前板 C_LLC 失配）
3. 辅助用户按目标板卡特征快速选型，而非把全部程序无差别丢给用户。
"""
from __future__ import annotations

import json
import re
import shlex
from typing import Any
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board, BoardStatus
from app.models.contention_run import ContentionRun
from app.models.c_program import (
    AutoTuneJob,
    BatchContentionJob,
    ProgramBoardVerification,
)
from app.services.board_discovery import parse_hw_info_json
from app.services.board_manager import board_manager
from app.services.code_param_tags import inject_tag_params_into_c_body
from app.services.remote_compiler import (
    check_c_syntax_on_host_cross_sync,
    compile_and_deploy_on_board,
    describe_board_effective_compiler,
    probe_board_compiler_and_arch,
)
from app.services.scheduler import format_utc_iso, utc_now_naive

# 单次压测内置 Victim kind 与 C 程序库内置基准的等价映射（用于自动关联单测实板历史）
VICTIM_KIND_TO_BUILTIN_KEY: dict[str, str] = {
    "sliding_window_2d": "builtin:disparity_sad",
    "pointer_chase_lat": "builtin:bfs_csr_traverse",
    "stream_triad": "builtin:packet_dma_stream",
    "page_table_walk": "builtin:hash_page_probe",
}

VERIFY_SOURCE_LABELS: dict[str, str] = {
    "preflight": "实板预检",
    "single_run": "单次压测",
    "batch_job": "批量实验",
    "autotune": "自动调参",
}

RAW_MALLOC_RE = re.compile(r"\b(malloc|calloc|realloc|valloc|aligned_alloc)\s*\(")
FREE_CALL_RE = re.compile(r"\bfree\s*\(")
ALLOCA_OR_VLA_RE = re.compile(
    r"(\balloca\s*\(|\b(?:uint8_t|int8_t|char|short|int|long|float|double|uint16_t|uint32_t|uint64_t|size_t)\s+[A-Za-z_]\w*\s*\[\s*([1-9]\d{4,})\s*\])"
)
DEV_MEM_OR_PHYS_RE = re.compile(
    r"(/dev/mem\b|MAP_FIXED\b|0x(?:3f|fe|7e|ff)[0-9a-fA-F]{6}\b)"
)
RAW_MMAP_RE = re.compile(r"\bmmap\s*\(")
HARDCODED_4K_PAGE_RE = re.compile(r"(\b4096\b|\b0x1000\b)")
X86_INTRIN_RE = re.compile(r"#\s*include\s*<\s*(?:immintrin|emmintrin|xmmintrin|avxintrin|x86intrin)\.h\s*>")
ARM_NEON_OR_ASM_RE = re.compile(r"(#\s*include\s*<\s*arm_neon\.h\s*>|\bdc\s+civac\b|\bldaxr\b|\bstlxr\b)")
PTR_TRUNC_32_RE = re.compile(r"\(\s*(?:unsigned\s+int|uint32_t|int)\s*\)\s*(?:&|[A-Za-z_]\w*(?:buf|ptr|addr))", re.IGNORECASE)
UNALIGNED_WIDE_CAST_RE = re.compile(
    r"\(\s*(?:uint64_t|int64_t|double|uint32_t)\s*\*\s*\)\s*\([^)]*\+\s*(?:1|2|3|5|6|7)\b"
)
POSIX_OS_DEP_RE = re.compile(r"(#\s*include\s*<\s*(?:pthread|sys/mman|unistd|fcntl)\.h\s*>|/dev/shm\b|\bpthread_)")


def build_board_env_summary(board: Board | None) -> dict[str, Any]:
    """提取目标开发板的 OS、MMU 页表、内存分配与缓存环境摘要"""
    if not board:
        return {
            "board_id": None,
            "board_name": "未选定开发板 (按默认 ARM64 Linux 4KB页参考)",
            "board_type": "linux",
            "status": "offline",
            "arch": "aarch64",
            "kernel": "Linux 6.x",
            "os_label": "Linux · aarch64",
            "llc_kb": 1024,
            "cores": 4,
            "page_size_b": 4096,
            "aslr_mode": 2,
            "thp_mode": "madvise",
            "mem_avail_mb": 2048,
            "shm_avail_mb": 512,
            "memlock_kb": "65536",
            "gcc_ver": "gcc (aarch64-linux-gnu)",
            "is_rt_kernel": False,
        }

    hw = parse_hw_info_json(board.hw_info)
    arch = str(hw.get("arch") or ("arm-cortex-m" if board.board_type == "mcu" else "aarch64"))
    kernel = str(hw.get("kernel") or ("Bare-Metal/RTOS" if board.board_type == "mcu" else "Linux"))
    page_b = int(hw.get("page_size_b") or 4096)
    aslr = int(hw.get("aslr_mode") if hw.get("aslr_mode") is not None else 2)
    llc_kb = int(hw.get("llc_kb") or 1024)
    cores = int(hw.get("cpu_cores") or 4)
    os_short = "RTOS/裸机" if board.board_type == "mcu" else f"Linux {kernel.split('-')[0]} · {arch}"

    comp_desc = describe_board_effective_compiler(board)
    return {
        "board_id": board.id,
        "board_name": board.name,
        "board_type": board.board_type or "linux",
        "status": board.status or "offline",
        "arch": arch,
        "kernel": kernel,
        "os_label": os_short,
        "llc_kb": llc_kb,
        "cores": cores,
        "page_size_b": page_b,
        "aslr_mode": aslr,
        "thp_mode": str(hw.get("thp_mode") or "madvise"),
        "mem_avail_mb": int(hw.get("mem_avail_mb") or 2048),
        "shm_avail_mb": int(hw.get("shm_avail_mb") or 512),
        "memlock_kb": str(hw.get("memlock_kb") or "default"),
        "gcc_ver": comp_desc["effective_label"],
        "has_board_gcc": comp_desc["has_board_gcc"],
        "has_host_cross": comp_desc["has_host_cross"],
        "is_rt_kernel": bool(hw.get("is_rt_kernel")),
    }


async def record_program_board_execution(
    db: AsyncSession,
    board: Board,
    prog_key: str,
    status: str = "verified",
    verify_source: str = "preflight",
    solo_ms: float | None = None,
    peak_if: float | None = None,
    detail_note: str = "",
    compiler_summary: str = "",
) -> None:
    """幂等写入或累加某款受测 C 程序在目标板卡上的真实运行留痕"""
    if not prog_key:
        return
    env = build_board_env_summary(board)
    os_sum = f"{env['os_label']} · {env['page_size_b'] // 1024}KB页"

    res = await db.execute(
        select(ProgramBoardVerification).where(
            ProgramBoardVerification.board_id == board.id,
            ProgramBoardVerification.prog_key == prog_key,
        )
    )
    row = res.scalars().first()
    now = utc_now_naive()
    if row:
        row.status = status
        row.run_count = (row.run_count or 0) + 1
        row.os_summary = os_sum
        if compiler_summary:
            row.compiler_summary = compiler_summary
        row.page_size_b = env["page_size_b"]
        row.aslr_mode = env["aslr_mode"]
        if solo_ms is not None and solo_ms > 0:
            row.last_solo_ms = f"{solo_ms:.2f}"
        if peak_if is not None and peak_if > 0:
            row.last_peak_if = f"{peak_if:.2f}"
        row.verify_source = verify_source
        if detail_note:
            row.detail_note = detail_note
        elif status == "verified":
            row.detail_note = ""
        row.verified_at = now
    else:
        db.add(
            ProgramBoardVerification(
                board_id=board.id,
                prog_key=prog_key,
                status=status,
                run_count=1,
                os_summary=os_sum,
                compiler_summary=compiler_summary or f"{env['gcc_ver']} -O2",
                page_size_b=env["page_size_b"],
                aslr_mode=env["aslr_mode"],
                last_solo_ms=f"{solo_ms:.2f}" if (solo_ms is not None and solo_ms > 0) else "",
                last_peak_if=f"{peak_if:.2f}" if (peak_if is not None and peak_if > 0) else "",
                verify_source=verify_source,
                detail_note=detail_note,
                verified_at=now,
            )
        )


async def sync_historical_runs_for_board(
    db: AsyncSession,
    board: Board,
    known_prog_keys: set[str],
    name_prefix_to_key: dict[str, str],
) -> dict[str, ProgramBoardVerification]:
    """从既有完成的单次压测、批量任务与自动调参数据库记录中自动回填该板卡已跑过的受测程序"""
    res = await db.execute(
        select(ProgramBoardVerification).where(ProgramBoardVerification.board_id == board.id)
    )
    existing: dict[str, ProgramBoardVerification] = {r.prog_key: r for r in res.scalars().all()}

    env = build_board_env_summary(board)
    os_sum = f"{env['os_label']} · {env['page_size_b'] // 1024}KB页"
    harvested: dict[str, dict[str, Any]] = {}

    def _accumulate(pkey: str, src: str, solo: float | None, pif: float | None, when) -> None:
        if pkey not in known_prog_keys:
            return
        cur = harvested.get(pkey)
        if not cur:
            harvested[pkey] = {
                "count": 1,
                "source": src,
                "solo": solo,
                "pif": pif,
                "when": when or utc_now_naive(),
            }
        else:
            cur["count"] += 1
            if solo and solo > 0:
                cur["solo"] = solo
            if pif and (not cur["pif"] or pif > cur["pif"]):
                cur["pif"] = pif
            if when and when > cur["when"]:
                cur["when"] = when
                cur["source"] = src

    # 1. 扫描已完成单次争用实测
    c_res = await db.execute(
        select(ContentionRun).where(
            ContentionRun.board_id == board.id,
            ContentionRun.status == "completed",
        )
    )
    for cr in c_res.scalars().all():
        try:
            cfg = json.loads(cr.config_json or "{}")
            met = json.loads(cr.metrics_json or "{}")
        except ValueError:
            continue
        v = cfg.get("victim") or {}
        vkind = str(v.get("kind") or "")
        summ = met.get("summary") or {}
        solo_ms = float(summ.get("solo_mean_ms") or 0) or None
        p_if = float(summ.get("slowdown_ratio") or 0) or None

        mapped_key = VICTIM_KIND_TO_BUILTIN_KEY.get(vkind, "")
        if not mapped_key:
            rname_low = (cr.name or "").lower()
            for prefix, pk in name_prefix_to_key.items():
                if prefix in rname_low:
                    mapped_key = pk
                    break
        if mapped_key:
            _accumulate(mapped_key, "single_run", solo_ms, p_if, cr.completed_at or cr.created_at)

    # 2. 扫描已完成批量实验任务
    b_res = await db.execute(
        select(BatchContentionJob).where(
            BatchContentionJob.board_id == board.id,
            BatchContentionJob.status == "completed",
        )
    )
    for bj in b_res.scalars().all():
        try:
            rjson = json.loads(bj.result_json or "{}")
        except ValueError:
            continue
        for row in rjson.get("flat_rows") or []:
            pk = str(row.get("prog_key") or "")
            s_ms = float(row.get("solo_ms") or 0) or None
            if_val = float(row.get("if_trim") or 0) or None
            _accumulate(pk, "batch_job", s_ms, if_val, bj.completed_at or bj.created_at)

    # 3. 扫描已完成自动调参任务
    a_res = await db.execute(
        select(AutoTuneJob).where(
            AutoTuneJob.board_id == board.id,
            AutoTuneJob.status == "completed",
        )
    )
    for aj in a_res.scalars().all():
        try:
            rjson = json.loads(aj.result_json or "{}")
        except ValueError:
            continue
        for h in (rjson.get("history") or [])[-3:]:
            for pp in h.get("per_program") or []:
                pk = str(pp.get("prog_key") or "")
                s_ms = float(pp.get("solo_ms") or 0) or None
                if_val = float(pp.get("slowdown") or 0) or None
                _accumulate(pk, "autotune", s_ms, if_val, aj.completed_at or aj.created_at)

    dirty = False
    for pk, hinfo in harvested.items():
        if pk in existing:
            row = existing[pk]
            if (row.run_count or 0) < hinfo["count"]:
                row.run_count = hinfo["count"]
                dirty = True
            if not row.last_solo_ms and hinfo["solo"]:
                row.last_solo_ms = f"{hinfo['solo']:.2f}"
                dirty = True
            if not row.last_peak_if and hinfo["pif"]:
                row.last_peak_if = f"{hinfo['pif']:.2f}"
                dirty = True
        else:
            new_row = ProgramBoardVerification(
                board_id=board.id,
                prog_key=pk,
                status="verified",
                run_count=hinfo["count"],
                os_summary=os_sum,
                compiler_summary=f"{env['gcc_ver']} -O2",
                page_size_b=env["page_size_b"],
                aslr_mode=env["aslr_mode"],
                last_solo_ms=f"{hinfo['solo']:.2f}" if hinfo["solo"] else "",
                last_peak_if=f"{hinfo['pif']:.2f}" if hinfo["pif"] else "",
                verify_source=hinfo["source"],
                detail_note="由该开发板历史实测任务自动归档验证",
                verified_at=hinfo["when"],
            )
            db.add(new_row)
            existing[pk] = new_row
            dirty = True

    if dirty:
        await db.commit()

    return existing


def analyze_single_program_compat(
    prog: dict[str, Any],
    env: dict[str, Any],
    verif: ProgramBoardVerification | None = None,
) -> dict[str, Any]:
    """针对单款受测程序与当前开发板/OS 环境，诊断内存分配 (malloc)、虚实地址映射、页长、ISA 与 C_LLC 契合度"""
    c_code = str(prog.get("c_code") or "")
    src_type = str(prog.get("source_type") or "c_snippet")
    ws_kb = int(prog.get("working_set_kb") or 1024)
    shared_res = list(prog.get("shared_resources") or [])

    board_type = env["board_type"]
    arch = env["arch"].lower()
    page_b = env["page_size_b"]
    aslr = env["aslr_mode"]
    llc_kb = max(128, int(env["llc_kb"] or 1024))
    avail_mb = max(32, int(env["mem_avail_mb"] or 2048))

    issues: list[dict[str, str]] = []

    # 1. OS 与运行形态兼容性 (MCU vs Linux / 板端外部二进制路径)
    if board_type == "mcu":
        if src_type in ("board_binary", "full_c_file") or POSIX_OS_DEP_RE.search(c_code):
            issues.append(
                {
                    "code": "mcu_os_dep",
                    "severity": "blocker",
                    "short_tag": "依赖 Linux OS",
                    "category": "OS与板端环境",
                    "why": "当前板卡为裸机/RTOS (MCU)，不支持 Linux ELF 进程、POSIX 线程或 /dev/shm。",
                    "fix": "请切换至 Linux 多核开发板，或改写为纯静态数组无 OS 依赖的 C 内核。",
                }
            )
    if ws_kb > avail_mb * 1024 * 0.7:
        issues.append(
            {
                "code": "ram_overflow",
                "severity": "blocker",
                "short_tag": "超出可用内存",
                "category": "内存分配 (malloc)",
                "why": f"工作集 ({ws_kb // 1024} MiB) 超过当前板卡安全可用内存上限 ({avail_mb} MiB)，易触发 OOM 或 malloc 返回 NULL。",
                "fix": f"建议将工作集下调至 ≤ {max(1, avail_mb // 4)} MiB ({llc_kb * 2} KiB)。",
            }
        )

    # 2. 动态内存分配 (malloc / calloc / alloca / 大缓冲区懒分配缺页抖动)
    if RAW_MALLOC_RE.search(c_code):
        has_free = bool(FREE_CALL_RE.search(c_code))
        has_memset = "memset" in c_code or "calloc" in c_code
        leak_hint = "且未检测到配对 free()，多轮迭代会持续泄漏堆内存；" if not has_free else ""
        fault_hint = (
            "Linux glibc 对 ≥128KB malloc 采用匿名 mmap 懒分配，首次触页会触发内核缺页异常污染 TLB 与 WCET。"
            if not has_memset
            else "每次循环内重复堆分配会引入分配器锁与碎片抖动。"
        )
        issues.append(
            {
                "code": "malloc_lazy_fault",
                "severity": "caution" if has_free else "blocker",
                "short_tag": "裸 malloc 缺页/泄漏" if not has_free else "动态 malloc 抖动",
                "category": "内存分配 (malloc)",
                "why": f"代码直接调用了动态堆分配：{leak_hint}{fault_hint}",
                "fix": "建议直接复用平台已 64B 对齐并预触页 (memset) 的 vbuf 缓冲区，或在初始化期 posix_memalign + mlockall。",
            }
        )
    elif ALLOCA_OR_VLA_RE.search(c_code):
        issues.append(
            {
                "code": "stack_vla",
                "severity": "caution",
                "short_tag": "大数组栈溢出风险",
                "category": "内存分配 (malloc)",
                "why": "在函数栈上声明了大容量局部数组/alloca，嵌入式实时线程栈通常仅 1~8MB，易触发栈越界 SIGSEGV。",
                "fix": "请改用传入的预分配堆/共享内存指针 vbuf 切分工作区。",
            }
        )
    elif ws_kb >= 3072:
        issues.append(
            {
                "code": "large_heap_prefault",
                "severity": "info",
                "short_tag": "大堆区需预触页",
                "category": "内存分配 (malloc)",
                "why": f"工作集达 {ws_kb} KiB (>128KB mmap 阈值)：独立移植若用裸 malloc 会遭遇首次触页缺页风暴。",
                "fix": "在本平台运行器中已自动 posix_memalign(64) + 预触页热身；若独立移植至外部工程请务必加 memset 预触页与 mlockall。",
            }
        )

    # 3. 虚实地址映射、页大小假定与物理地址直映 (VA≠PA / ASLR / 4KB vs 16KB Page / /dev/mem)
    if DEV_MEM_OR_PHYS_RE.search(c_code):
        issues.append(
            {
                "code": "mmio_phys_addr",
                "severity": "blocker",
                "short_tag": "物理地址/MMIO硬编码",
                "category": "虚实地址映射",
                "why": "代码含 /dev/mem、MAP_FIXED 或特定 SoC 外设十六进制基址（如 Pi3 0x3F.. vs Pi4 0xFE..），跨板或受 STRICT_DEVMEM 限制会直接 SIGBUS/EPERM。",
                "fix": "用户态争用测试请使用虚拟缓冲区映射，避免硬编码芯片私有物理基址。",
            }
        )
    elif RAW_MMAP_RE.search(c_code):
        issues.append(
            {
                "code": "custom_mmap",
                "severity": "caution",
                "short_tag": "自定义 mmap 映射",
                "category": "虚实地址映射",
                "why": "调用了自定义 mmap：若未检查 MAP_FAILED 或未传 MAP_POPULATE，在无大页内核上会退化或触发懒缺页。",
                "fix": "请检查返回值 != MAP_FAILED，并校验目标板 /proc/meminfo HugePages 配置。",
            }
        )

    uses_4k_const = bool(HARDCODED_4K_PAGE_RE.search(c_code))
    if uses_4k_const and page_b != 4096:
        issues.append(
            {
                "code": "page_size_4k_hardcode",
                "severity": "caution",
                "short_tag": f"页长失配(4K≠{page_b // 1024}K)",
                "category": "虚实地址映射",
                "why": f"代码按 4096B 页步长寻址，但当前操作系统页大小为 {page_b}B ({page_b // 1024}KB)，会导致部分跨页探测落入同一物理页内。",
                "fix": f"建议将页步长参数调为 {page_b}B 或使用 sysconf(_SC_PAGESIZE)。",
            }
        )
    elif (uses_4k_const or ws_kb >= 2048) and ("DRAM 行缓冲" in shared_res or "dTLB 页表" in shared_res):
        if aslr > 0:
            issues.append(
                {
                    "code": "va_pa_cross_page",
                    "severity": "caution" if "DRAM 行缓冲" in shared_res and uses_4k_const else "info",
                    "short_tag": "跨页 VA≠PA 映射",
                    "category": "虚实地址映射",
                    "why": f"当前 OS 开启分页虚拟内存 ({page_b // 1024}KB 页, ASLR={aslr})，跨 {page_b // 1024}KB 虚拟地址对应的物理页帧 (PFN) 与 DRAM Bank 由内核伙伴系统离散分配。",
                    "fix": "测 dTLB 页表遍历完全准确；若需严格锁定固定物理 DRAM Bank 冲突，可在板端启用 2MB HugePages (THP)。",
                }
            )

    # 4. ISA 指令集架构与指针字长/对齐检查
    is_arm = "aarch64" in arch or "arm" in arch
    is_64bit = "64" in arch
    if X86_INTRIN_RE.search(c_code) and is_arm:
        issues.append(
            {
                "code": "isa_mismatch",
                "severity": "blocker",
                "short_tag": "x86 指令不兼容 ARM",
                "category": "指令集与对齐",
                "why": f"包含了 x86 SSE/AVX 头文件，无法在当前 {arch} 开发板上编译。",
                "fix": "请改用标准 C 循环（由 GCC 自动生成 ARM NEON）或 <arm_neon.h>。",
            }
        )
    if ARM_NEON_OR_ASM_RE.search(c_code) and not is_arm:
        issues.append(
            {
                "code": "isa_mismatch",
                "severity": "blocker",
                "short_tag": "ARM64 专属汇编",
                "category": "指令集与对齐",
                "why": f"包含 ARM NEON / dc civac 内联汇编，与当前 {arch} 架构不兼容。",
                "fix": "仅在 aarch64 板卡上运行，或替换为可移植 __atomic 内建函数。",
            }
        )
    if is_64bit and PTR_TRUNC_32_RE.search(c_code):
        issues.append(
            {
                "code": "ptr_trunc_32",
                "severity": "blocker",
                "short_tag": "64位指针截断风险",
                "category": "指令集与对齐",
                "why": f"当前 OS 为 64 位 ({arch})，将指针强转为 32 位整型会截断高 32 位虚拟地址导致立即 SIGSEGV。",
                "fix": "请统一使用 uintptr_t 或 size_t 参与地址算术。",
            }
        )
    if UNALIGNED_WIDE_CAST_RE.search(c_code):
        issues.append(
            {
                "code": "unaligned_cast",
                "severity": "caution",
                "short_tag": "非对齐宽访存风险",
                "category": "指令集与对齐",
                "why": "存在奇数字节偏移上的 32/64 位指针强转解引用，在严格对齐 ARM 模式或特定 SIMD 加载下可触发 SIGBUS。",
                "fix": "建议使用 memcpy 读取非对齐字段或按 sizeof(T) 对齐偏移。",
            }
        )

    if src_type in ("board_binary", "full_c_file") and not verif:
        bpath = prog.get("board_path") or ""
        issues.append(
            {
                "code": "board_path_unverified",
                "severity": "caution",
                "short_tag": "板端路径待校验",
                "category": "OS与板端环境",
                "why": f"引用了外部板端路径 ({bpath or '未填'})，切换开发板后文件可能不存在或动态库 (glibc) 版本不匹配。",
                "fix": "点击「一键本板预检」校验该路径在当前板上是否可执行。",
            }
        )

    # 5. 计算当前板卡 C_LLC 容量契合度与实验场景推荐桶
    llc_ratio = round(ws_kb / float(llc_kb), 2)
    if llc_ratio <= 0.85:
        llc_fit_tag = f"缓存内 {llc_ratio:g}×LLC"
    elif llc_ratio <= 1.6:
        llc_fit_tag = f"★ 契合 {llc_ratio:g}×LLC"
    else:
        llc_fit_tag = f"穿透 {llc_ratio:g}×LLC"

    has_blocker = any(i["severity"] == "blocker" for i in issues)
    has_caution = any(i["severity"] == "caution" for i in issues)

    # 融合实板验证结果
    run_status = "unverified"
    run_count = 0
    last_solo_ms: float | None = None
    last_peak_if: float | None = None
    verify_source_label = ""
    verified_at_iso: str | None = None
    runtime_note = ""

    if verif:
        run_count = int(verif.run_count or 1)
        verify_source_label = VERIFY_SOURCE_LABELS.get(verif.verify_source or "preflight", "实板实测")
        verified_at_iso = format_utc_iso(verif.verified_at)
        runtime_note = verif.detail_note or ""
        if verif.last_solo_ms:
            try:
                last_solo_ms = float(verif.last_solo_ms)
            except ValueError:
                pass
        if verif.last_peak_if:
            try:
                last_peak_if = float(verif.last_peak_if)
            except ValueError:
                pass

        if verif.status == "failed":
            run_status = "failed"
            has_blocker = True
            issues.insert(
                0,
                {
                    "code": "board_runtime_fail",
                    "severity": "blocker",
                    "short_tag": "本板实测报错",
                    "category": "实板编译/运行",
                    "why": runtime_note or "在当前开发板上编译或试运行返回非零状态。",
                    "fix": "请点击「编辑」修正编译报错或非法访存后再重新预检。",
                },
            )
        else:
            run_status = "verified"

    risk_level = "blocker" if has_blocker else ("caution" if has_caution else "clean")

    # 场景选型目标分类桶 (辅助用户按实验目标一键挑选！)
    goal_buckets: list[str] = []
    if not has_blocker:
        if "Shared LLC" in shared_res and 0.5 <= llc_ratio <= 1.6 and not has_caution:
            goal_buckets.append("llc_focus")
        if ("DRAM 行缓冲" in shared_res or "dTLB 页表" in shared_res) and llc_ratio >= 1.0:
            goal_buckets.append("dram_tlb_focus")
        if "主存带宽" in shared_res and llc_ratio >= 1.5:
            goal_buckets.append("bw_stream_focus")
        if risk_level == "clean" and llc_ratio <= 1.5:
            goal_buckets.append("low_jitter_wcet")

    # 综合推荐分层与评分
    score = 72
    if run_status == "verified":
        score += 18
    elif run_status == "failed":
        score -= 55
    if risk_level == "clean":
        score += 10
    elif risk_level == "caution":
        score -= 10
    elif risk_level == "blocker":
        score -= 45
    if 0.6 <= llc_ratio <= 2.0:
        score += 5
    if prog.get("recommended_train"):
        score += 4
    score = max(0, min(100, score))

    if has_blocker or run_status == "failed":
        tier = "incompatible"
        tier_label = "✗ 存在阻断问题"
    elif risk_level == "clean" and (run_status == "verified" or prog.get("recommended_train")):
        tier = "recommended"
        tier_label = "★ 本板首选推荐"
    elif has_caution:
        tier = "check_notes"
        tier_label = "⚠ 留意适配提示"
    elif run_status == "verified":
        tier = "verified_ready"
        tier_label = "✓ 本板实测可用"
    else:
        tier = "unverified"
        tier_label = "○ 待本板预检"

    if run_status == "verified":
        solo_txt = f" · {last_solo_ms:.1f}ms" if last_solo_ms else ""
        run_badge = f"✓ 本板已跑 ({run_count}次{solo_txt})"
    elif run_status == "failed":
        run_badge = "✗ 本板实测异常"
    else:
        run_badge = "○ 本板未跑过"

    return {
        "board_id": env["board_id"],
        "board_name": env["board_name"],
        "os_label": env["os_label"],
        "run_status": run_status,
        "run_count": run_count,
        "run_badge": run_badge,
        "last_solo_ms": last_solo_ms,
        "last_peak_if": last_peak_if,
        "verify_source_label": verify_source_label,
        "verified_at": verified_at_iso,
        "risk_level": risk_level,
        "tier": tier,
        "tier_label": tier_label,
        "fit_score": score,
        "llc_ratio": llc_ratio,
        "llc_fit_tag": llc_fit_tag,
        "goal_buckets": goal_buckets,
        "issues": issues,
    }


async def run_board_preflight_probe(
    db: AsyncSession,
    board: Board,
    programs: list[dict[str, Any]],
    target_keys: list[str] | None = None,
) -> dict[str, Any]:
    """通过单次复合 SSH 会话，在目标开发板上探测 OS/页大小/ASLR/内存锁限制，并在 /dev/shm 带 SIGSEGV/SIGBUS 信号保护实编译试跑受测程序库"""
    if board.board_type == "mcu":
        raise HTTPException(status_code=400, detail="当前板卡为裸机 MCU，暂不支持 Linux SSH /dev/shm 在线 GCC 预检")

    chosen = [
        p for p in programs if (not target_keys or p["key"] in target_keys)
    ]
    if not chosen:
        raise HTTPException(status_code=400, detail="未选定需要预检的受测程序")

    snippets = [
        p
        for p in chosen
        if p.get("source_type") in ("builtin", "c_snippet") and (p.get("c_code") or "").strip()
    ]
    ext_progs = [p for p in chosen if p.get("source_type") in ("full_c_file", "board_binary")]

    # 生成带 sigsetjmp 硬件异常捕获 (SIGSEGV / SIGBUS / SIGILL / SIGFPE) 的单文件多函数预检 C11 探针
    fn_defs: list[str] = []
    call_entries: list[str] = []
    macro_def_re = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)", re.MULTILINE)
    for idx, sp in enumerate(snippets):
        clean_body = inject_tag_params_into_c_body(sp["c_code"], {})
        defined_macros = macro_def_re.findall(clean_body)
        undef_tail = "\n".join(f"#undef {m}" for m in defined_macros)
        ws_kb = max(32, min(16384, int(sp.get("working_set_kb") or 1024)))
        # 预检仅跑 1~2 轮快速实测，既验证真实分配/地址对齐/指令合法性，又测出基准单核耗时并保持总耗时 < 2s
        iters = max(1, min(4, int(sp.get("default_iters") or 2)))
        fn_defs.append(
            f"""
static __attribute__((noinline)) uint64_t preflight_fn_{idx}(uint8_t *vbuf, size_t vlen, size_t iters) {{
    uint64_t checksum = 0;
    for (size_t rep = 0; rep < iters; ++rep) {{
{clean_body}
    }}
    return checksum;
}}
{undef_tail}"""
        )
        safe_k = sp["key"].replace('"', "")
        default_iters = max(1, int(sp.get("default_iters") or 4))
        scale_factor = float(default_iters) / float(iters)
        call_entries.append(
            f'    run_one_case("{safe_k}", {ws_kb}UL * 1024UL, {iters}UL, {scale_factor:.4f}, preflight_fn_{idx});'
        )

    c_harness = f"""#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <signal.h>
#include <setjmp.h>
#include <unistd.h>

static sigjmp_buf g_jmp;
static volatile sig_atomic_t g_sig = 0;

static void fault_handler(int sig) {{
    g_sig = sig;
    siglongjmp(g_jmp, 1);
}}

static double now_ms(void) {{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}}

typedef uint64_t (*kernel_fn_t)(uint8_t *, size_t, size_t);

{"".join(fn_defs)}

static void run_one_case(const char *key, size_t bytes, size_t probe_iters, double scale_to_full, kernel_fn_t fn) {{
    void *raw = NULL;
    if (posix_memalign(&raw, 64, bytes + 4096) != 0 || !raw) {{
        printf("__PROG__|%s|failed|0.00|posix_memalign(%zu KiB) 分配失败 (ENOMEM)\\n", key, bytes / 1024);
        return;
    }}
    uint8_t *vbuf = (uint8_t *)raw;
    memset(vbuf, 0x5A, bytes + 64);

    g_sig = 0;
    if (sigsetjmp(g_jmp, 1) == 0) {{
        volatile uint64_t warm = fn(vbuf, bytes, 1);
        (void)warm;
        double t0 = now_ms();
        volatile uint64_t chk = fn(vbuf, bytes, probe_iters);
        double dt = (now_ms() - t0) * scale_to_full;
        printf("__PROG__|%s|verified|%.2f|chk=%llu\\n", key, dt, (unsigned long long)chk);
    }} else {{
        const char *sname = (g_sig == SIGBUS) ? "SIGBUS 非对齐或非法物理映射异常" :
                            (g_sig == SIGSEGV) ? "SIGSEGV 非法内存越界/空指针解引用" :
                            (g_sig == SIGILL) ? "SIGILL 非法处理器指令集 (ISA 不兼容)" : "SIGFPE 算术除零异常";
        printf("__PROG__|%s|failed|0.00|%s (signal=%d)\\n", key, sname, (int)g_sig);
    }}
    free(raw);
}}

int main(void) {{
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = fault_handler;
    sigaction(SIGSEGV, &sa, NULL);
    sigaction(SIGBUS, &sa, NULL);
    sigaction(SIGILL, &sa, NULL);
    sigaction(SIGFPE, &sa, NULL);
{chr(10).join(call_entries)}
    return 0;
}}
"""

    board_cc, detected_arch = await probe_board_compiler_and_arch(board)

    ext_checks: list[str] = []
    for ep in ext_progs:
        ekey = ep["key"]
        bpath = (ep.get("board_path") or "").strip()
        qpath = shlex.quote(bpath)
        if ep.get("source_type") == "full_c_file":
            cflags = ep.get("compile_flags") or "-O2"
            if board_cc:
                ext_checks.append(
                    f"if [ ! -f {qpath} ]; then echo '__PROG__|{ekey}|failed|0.00|板端源文件不存在: {bpath}'; "
                    f"elif {board_cc} {cflags} -fsyntax-only {qpath} >/tmp/lo_pf_err 2>&1; then echo '__PROG__|{ekey}|verified|0.00|板端 .c 语法与头文件编译校验通过'; "
                    f"else ERR=$(head -n 2 /tmp/lo_pf_err | tr '\\n' ' '); echo \"__PROG__|{ekey}|failed|0.00|编译器报错: $ERR\"; fi"
                )
            else:
                ext_checks.append(
                    f"if [ ! -f {qpath} ]; then echo '__PROG__|{ekey}|failed|0.00|板端源文件不存在: {bpath}'; "
                    f"else echo '__PROG__|{ekey}|failed|0.00|板端本地 .c 文件需先在板卡上安装原生 gcc'; fi"
                )
        else:
            ext_checks.append(
                f"if [ -x {qpath} ]; then echo '__PROG__|{ekey}|verified|0.00|板端可执行二进制权限与路径有效'; "
                f"else echo '__PROG__|{ekey}|failed|0.00|板端二进制不存在或无执行权限: {bpath}'; fi"
            )

    pf_dir = f"/tmp/lo_preflight_{board.id}"
    batch_gcc_err = ""
    if snippets:
        build_pf = await compile_and_deploy_on_board(
            board=board,
            remote_bin_path=f"{pf_dir}/pf_bin",
            main_c_source=c_harness,
            main_flags="-O2 -std=c11",
            extra_libs=["-lm"],
            timeout=30,
        )
        if not build_pf["ok"]:
            batch_gcc_err = (build_pf.get("error") or "编译失败")[:240]

    script_lines = [
        "export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"",
        "echo \"__ENV_ARCH__=$(uname -m 2>/dev/null)\"",
        "echo \"__ENV_KERNEL__=$(uname -r 2>/dev/null)\"",
        "echo \"__ENV_PAGE__=$(getconf PAGESIZE 2>/dev/null || echo 4096)\"",
        "echo \"__ENV_ASLR__=$(cat /proc/sys/kernel/randomize_va_space 2>/dev/null || echo 2)\"",
        "THP=$(tr ' ' '\\n' </sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null | grep '\\[' | tr -d '[]')",
        "echo \"__ENV_THP__=${THP:-none}\"",
        "echo \"__ENV_MEMLOCK__=$(ulimit -l 2>/dev/null || echo unknown)\"",
        "echo \"__ENV_GCC__=$(gcc -dumpfullversion -dumpversion 2>/dev/null || true)\"",
    ]

    if snippets and not batch_gcc_err:
        script_lines.append(f"taskset -c 0 {shlex.quote(pf_dir + '/pf_bin')} 2>&1 || {shlex.quote(pf_dir + '/pf_bin')} 2>&1")

    script_lines.extend(ext_checks)
    script_lines.append(f"rm -rf {shlex.quote(pf_dir)} /tmp/lo_pf_err 2>/dev/null || true")

    full_cmd = "\n".join(script_lines)
    out = await board_manager.exec_on_board(board, full_cmd, timeout=25, connect_timeout=6.0)
    if out.startswith("错误:"):
        raise HTTPException(status_code=502, detail=f"连接开发板执行适配预检失败：{out}")

    # 解析板端环境与逐程序实测结果
    hw = parse_hw_info_json(board.hw_info)
    gcc_ver = str(hw.get("gcc_ver") or "")
    prog_outcomes: dict[str, tuple[str, float | None, str]] = {}

    for raw_ln in out.splitlines():
        ln = raw_ln.strip()
        if ln.startswith("__ENV_ARCH__="):
            hw["arch"] = ln.split("=", 1)[1].strip() or hw.get("arch", "aarch64")
        elif ln.startswith("__ENV_KERNEL__="):
            hw["kernel"] = ln.split("=", 1)[1].strip() or hw.get("kernel", "Linux")
        elif ln.startswith("__ENV_PAGE__="):
            v = ln.split("=", 1)[1].strip()
            if v.isdigit():
                hw["page_size_b"] = int(v)
        elif ln.startswith("__ENV_ASLR__="):
            v = ln.split("=", 1)[1].strip()
            if v.isdigit():
                hw["aslr_mode"] = int(v)
        elif ln.startswith("__ENV_THP__="):
            hw["thp_mode"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("__ENV_MEMLOCK__="):
            hw["memlock_kb"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("__ENV_GCC__="):
            g_raw = ln.split("=", 1)[1].strip()
            if g_raw:
                gcc_ver = f"gcc {g_raw}"
                hw["gcc_ver"] = gcc_ver
                hw["has_board_gcc"] = True
            else:
                hw.pop("gcc_ver", None)
                hw["has_board_gcc"] = False
        elif ln.startswith("__BATCH_GCC_ERR__="):
            batch_gcc_err = ln.split("=", 1)[1].strip()
        elif ln.startswith("__PROG__|"):
            parts = ln.split("|", 4)
            if len(parts) >= 5:
                _, pkey, st, ms_str, note = parts
                try:
                    ms_val = float(ms_str)
                except ValueError:
                    ms_val = None
                prog_outcomes[pkey] = (st, ms_val if (ms_val and ms_val > 0) else None, note)

    # 若批量合并编译因某款自定义代码语法错误失败，单独逐个 -fsyntax-only 精准定位报错程序，绝不连坐其它健康基准！
    if batch_gcc_err and not prog_outcomes and snippets:
        import asyncio as _aio
        for sp in snippets:
            single_c = (
                "#include <stdint.h>\n#include <stddef.h>\n#include <stdlib.h>\n#include <string.h>\n"
                "uint64_t t(uint8_t *vbuf, size_t vlen, size_t rep){ uint64_t checksum=0;\n"
                + inject_tag_params_into_c_body(sp["c_code"], {})
                + "\nreturn checksum; }\n"
            )
            if board_cc:
                chk_cmd = (
                    "cat << '__EOF_S__' > /tmp/lo_s_$$.c\n"
                    + single_c
                    + "__EOF_S__\n"
                    + f"if {board_cc} -O2 -std=c11 -fsyntax-only /tmp/lo_s_$$.c >/tmp/lo_s_$$.err 2>&1; then echo '__OK__'; "
                    + "else head -n 2 /tmp/lo_s_$$.err; fi; rm -f /tmp/lo_s_$$.c /tmp/lo_s_$$.err"
                )
                s_out = await board_manager.exec_on_board(board, chk_cmd, timeout=8, connect_timeout=4.0)
                if "__OK__" in s_out:
                    prog_outcomes[sp["key"]] = ("verified", None, "GCC 独立编译语法通过")
                else:
                    prog_outcomes[sp["key"]] = ("failed", None, f"GCC 编译错误: {s_out.strip()[:160]}")
            else:
                syn_ok, syn_err = await _aio.to_thread(check_c_syntax_on_host_cross_sync, detected_arch, single_c, "-O2")
                if syn_ok:
                    prog_outcomes[sp["key"]] = ("verified", None, "交叉编译器独立语法校验通过")
                else:
                    prog_outcomes[sp["key"]] = ("failed", None, f"交叉编译语法错误: {syn_err}")

    board.hw_info = json.dumps(hw, ensure_ascii=False)
    board.status = BoardStatus.ONLINE.value
    board.last_heartbeat = utc_now_naive()

    verified_cnt = 0
    failed_cnt = 0
    for p in chosen:
        pk = p["key"]
        if pk in prog_outcomes:
            st, ms_val, note = prog_outcomes[pk]
            if st == "verified":
                verified_cnt += 1
            else:
                failed_cnt += 1
            await record_program_board_execution(
                db=db,
                board=board,
                prog_key=pk,
                status=st,
                verify_source="preflight",
                solo_ms=ms_val,
                detail_note="" if st == "verified" else note,
                compiler_summary=f"{gcc_ver} -O2",
            )

    await db.commit()
    return {
        "board_id": board.id,
        "board_name": board.name,
        "probed_count": len(chosen),
        "verified_count": verified_cnt,
        "failed_count": failed_cnt,
        "env": build_board_env_summary(board),
    }
