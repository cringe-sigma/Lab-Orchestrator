"""C/C++ 基准程序库管理与板端目录自动扫描导入服务"""
from __future__ import annotations

import shlex
from typing import Any
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board
from app.models.user import User
from app.models.c_program import CustomCProgram, UserFavoriteCProgram
from app.services.board_compat_service import (
    analyze_single_program_compat,
    build_board_env_summary,
    sync_historical_runs_for_board,
)
from app.services.board_manager import board_manager
from app.services.code_param_tags import parse_code_param_tags

# 规范化的 5 类多核共享硬件资源标签
CANONICAL_SHARED_RESOURCES: list[str] = [
    "Shared LLC",
    "DRAM 行缓冲",
    "dTLB 页表",
    "主存带宽",
    "总线一致性",
]


def infer_shared_resources(raw_resources: str, sensitivity_tags: str = "", working_set_kb: int = 1024) -> list[str]:
    """解析或从敏感特征自动推断受测程序影响/敏感的共享硬件资源列表"""
    if raw_resources and raw_resources.strip():
        parts = [p.strip() for p in raw_resources.replace("·", ",").replace(";", ",").split(",") if p.strip()]
        if parts:
            return parts

    text = f"{sensitivity_tags}".lower()
    matched: list[str] = []
    if any(k in text for k in ("llc", "缓存", "cache", "局部性", "脏行", "组冲突")):
        matched.append("Shared LLC")
    if any(k in text for k in ("行缓冲", "row", "bank", "dram", "跳")):
        matched.append("DRAM 行缓冲")
    if any(k in text for k in ("tlb", "页表", "mmu", "跨页", "页帧", "page")):
        matched.append("dTLB 页表")
    if any(k in text for k in ("带宽", "流", "stream", "dma", "写回队列", "拷贝")) or working_set_kb >= 3072:
        matched.append("主存带宽")
    if any(k in text for k in ("总线", "一致性", "snoop", "原子", "锁")):
        matched.append("总线一致性")
    if not matched:
        matched.append("Shared LLC")
    return matched


def split_tag_string(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    return [t.strip() for t in raw.replace("，", ",").replace(";", ",").split(",") if t.strip()]


# 内置 10 款跨领域嵌入式 C11 基准程序库（免外部数据依赖，原生携带 @param 动态参数宏标签，支持免改框架灵活复用）
BUILTIN_C_LIBRARY: list[dict[str, Any]] = [
    {
        "key": "builtin:disparity_sad",
        "name": "disparity_sad (双目视差 2D 滑动窗口规约)",
        "author": "SD-VBS 基准组",
        "prog_type": "2D 滑窗计算型",
        "category": "视觉与图像处理",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 4,
        "recommended_train": True,
        "shared_resources": ["Shared LLC", "总线一致性"],
        "extra_tags": ["机器视觉", "脏行回写"],
        "sensitivity_tags": "LLC 容量复用 · 脏行回写",
        "description": "模拟立体视觉 SAD 滑动窗口聚合与局部写回，可通过 @param 动态调整图像行宽、窗口宽度与列采样步进。",
        "c_body": """
        #define IMG_WIDTH 256 // @param [128..512] step=64 unit="px" label="图像行宽" desc="2D 图像帧水平像素跨度"
        #define WIN_RX 8 // @param [4..16] step=2 unit="px" label="SAD窗口宽度" desc="内层水平绝对差累加窗口大小"
        #define COL_STEP 2 // @param enum(1,2,4,8) default=2 unit="px" label="列采样步进" desc="水平滑动步幅，调节空间局部性复用密度"
        size_t half = vlen / 2;
        uint8_t *left = vbuf, *right = vbuf + half;
        size_t width = IMG_WIDTH, rows = half / width;
        if (rows < 8) rows = 8;
        for (size_t r = 1; r + 2 < rows; ++r) {
            for (size_t c = 1; c + WIN_RX + 8 < width; c += COL_STEP) {
                uint32_t win = 0;
                for (int dy = -1; dy <= 1; ++dy) {
                    size_t b = (r + dy) * width + c;
                    for (int dx = 0; dx < WIN_RX; ++dx) {
                        int d = (int)left[b + dx] - (int)right[b + dx + (rep & 7)];
                        win += (uint32_t)(d < 0 ? -d : d);
                    }
                }
                left[r * width + c] = (uint8_t)((win & 0xFF) ^ left[r * width + c]);
                checksum += win;
            }
        }
        """,
    },
    {
        "key": "builtin:stencil_conv2d",
        "name": "stencil_conv2d (2D 3×3 图像模板卷积)",
        "author": "PolyBench 基准组",
        "prog_type": "模板卷积访存型",
        "category": "视觉与图像处理",
        "source_type": "builtin",
        "working_set_kb": 1536,
        "default_iters": 6,
        "recommended_train": False,
        "shared_resources": ["Shared LLC", "主存带宽"],
        "extra_tags": ["组相联冲突", "空间局部性"],
        "sensitivity_tags": "空间局部性 · 缓存集冲突",
        "description": "跨行 3×3 邻域卷积滤波写回，支持通过 @param 调整网格行宽与中心权重系数。",
        "c_body": """
        #define GRID_W 512 // @param enum(256,512,1024) default=512 unit="px" label="卷积网格行宽" desc="跨行访问间距，2^k 宽度易诱发组相联冲突"
        #define CENTER_GAIN 4 // @param [1..16] step=1 label="中心核权重" desc="五点模板中心像素增益系数"
        size_t half = vlen / 2;
        uint8_t *src = vbuf, *dst = vbuf + half;
        size_t w = GRID_W, h = half / w;
        if (h < 6) h = 6;
        for (size_t y = 1; y + 1 < h; ++y) {
            for (size_t x = 1; x + 1 < w; ++x) {
                uint32_t acc = (uint32_t)src[(y - 1) * w + x] + src[(y + 1) * w + x]
                             + src[y * w + x - 1] + src[y * w + x + 1] + (uint32_t)CENTER_GAIN * src[y * w + x];
                dst[y * w + x] = (uint8_t)(acc >> 3);
                checksum += dst[y * w + x];
            }
        }
        """,
    },
    {
        "key": "builtin:kalman_gemm",
        "name": "kalman_gemm (状态估计分块矩阵乘)",
        "author": "PolyBench 基准组",
        "prog_type": "密集矩阵计算型",
        "category": "控制与信号处理",
        "source_type": "builtin",
        "working_set_kb": 768,
        "default_iters": 3,
        "recommended_train": True,
        "shared_resources": ["Shared LLC"],
        "extra_tags": ["机器人控制", "时间局部性"],
        "sensitivity_tags": "L1/LLC 分块时间局部性",
        "description": "机器人状态估计密集矩阵乘法，支持通过 @param 调节矩阵阶数 MAT_DIM 与内层步进。",
        "c_body": """
        #define MAT_DIM 96 // @param [32..160] step=16 unit="elems" label="状态矩阵阶数" desc="N×N 矩阵维度，决定驻留 L1 还是溢出至 Shared LLC"
        #define COL_UNROLL 1 // @param enum(1,2,4) default=1 label="列步进粒度" desc="内层 j 循环访存步进"
        size_t max_elems = (vlen / sizeof(uint32_t)) / 3;
        size_t n = MAT_DIM;
        while (n * n > max_elems && n > 16) n -= 16;
        uint32_t *A = (uint32_t *)vbuf;
        uint32_t *B = A + n * n;
        uint32_t *C = B + n * n;
        for (size_t i = 0; i < n; ++i) {
            for (size_t k = 0; k < n; ++k) {
                uint32_t aik = A[i * n + k] + (uint32_t)rep;
                for (size_t j = 0; j < n; j += COL_UNROLL) {
                    C[i * n + j] += aik * B[k * n + j];
                }
            }
        }
        checksum += C[(n / 2) * n + (n / 2)];
        """,
    },
    {
        "key": "builtin:fft_butterfly",
        "name": "fft_butterfly (基-2 频谱蝶形跨步变换)",
        "author": "MiBench 基准组",
        "prog_type": "跨步频谱变换型",
        "category": "控制与信号处理",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 8,
        "recommended_train": False,
        "shared_resources": ["Shared LLC", "DRAM 行缓冲"],
        "extra_tags": ["DSP信号处理", "2^k跨步"],
        "sensitivity_tags": "2 的幂次跨步寻址 · 组冲突",
        "description": "按 2^k 步长成对读写信号数组，可通过 @param 调节蝶形采样步幅与起始阶数。",
        "c_body": """
        #define FFT_MIN_STEP 2 // @param enum(2,4,8,16) default=2 label="起始蝶形跨度" desc="首级蝶形配对跨度"
        #define K_STRIDE 4 // @param enum(1,2,4,8) default=4 label="子块内采样步幅" desc="越小则单级缓存行访问越密集"
        size_t n = 1;
        size_t limit = vlen / sizeof(int32_t);
        while ((n << 1) <= limit) n <<= 1;
        int32_t *x = (int32_t *)vbuf;
        for (size_t step = FFT_MIN_STEP; step <= n; step <<= 1) {
            size_t half_s = step >> 1;
            for (size_t base = 0; base < n; base += step) {
                for (size_t k = 0; k < half_s; k += K_STRIDE) {
                    int32_t u = x[base + k];
                    int32_t t = (x[base + k + half_s] >> 1) + rep;
                    x[base + k] = u + t;
                    x[base + k + half_s] = u - t;
                }
            }
        }
        checksum += (uint64_t)x[n / 3];
        """,
    },
    {
        "key": "builtin:bfs_csr_traverse",
        "name": "bfs_csr_traverse (稀疏图间接指针遍历)",
        "author": "GAPBS 基准组",
        "prog_type": "随机指针追踪型",
        "category": "图计算与指针寻址",
        "source_type": "builtin",
        "working_set_kb": 2048,
        "default_iters": 8,
        "recommended_train": True,
        "shared_resources": ["DRAM 行缓冲", "Shared LLC"],
        "extra_tags": ["指针跳转", "MLP敏感"],
        "sensitivity_tags": "DRAM 行缓冲冲突 · 访存延迟",
        "description": "非连续顶点邻居间接跳转，可通过 @param 调节图边重连密度与遍历跳数比例。",
        "c_body": """
        #define REWIRE_STEP 4 // @param [1..16] step=1 label="图边重连步幅" desc="初始化期更新邻接指针的顶点间隔"
        #define HOP_RATIO 1 // @param [1..4] step=1 unit="x" label="遍历跳数倍率" desc="相对总顶点数的指针追逐跳数倍数"
        size_t nodes = vlen / 64;
        if (nodes < 32) nodes = 32;
        uint32_t *adj = (uint32_t *)vbuf;
        for (size_t i = 0; i < nodes; ++i) {
            adj[i * 16] = (uint32_t)((i + 1u) % nodes);
        }
        for (size_t i = 0; i < nodes; i += REWIRE_STEP) {
            adj[i * 16] = (uint32_t)((i * 7919u + 104729u) % nodes);
        }
        uint32_t cur = (uint32_t)(rep % nodes);
        for (size_t step = 0; step < nodes * (size_t)HOP_RATIO; ++step) {
            cur = adj[(cur % nodes) * 16] % (uint32_t)nodes;
            adj[cur * 16 + 1] += 1u;
            checksum += cur;
        }
        """,
    },
    {
        "key": "builtin:btree_cursor_scan",
        "name": "btree_cursor_scan (B-Tree 索引节点游标检索)",
        "author": "LMDB/SQLite 基准组",
        "prog_type": "树索引随机查找型",
        "category": "图计算与指针寻址",
        "source_type": "builtin",
        "working_set_kb": 2048,
        "default_iters": 12,
        "recommended_train": False,
        "shared_resources": ["Shared LLC", "DRAM 行缓冲", "dTLB 页表"],
        "extra_tags": ["键值检索", "多级索引"],
        "sensitivity_tags": "多级索引查找 · LLC 缺失延迟",
        "description": "模拟嵌入式键值引擎在索引块间的多级树下探，支持通过 @param 配置树高 TREE_DEPTH 与节点字节粒度。",
        "c_body": """
        #define TREE_DEPTH 7 // @param [3..14] step=1 unit="层" label="B-Tree下探深度" desc="每次键值查询跨越的索引树层级数"
        #define NODE_BYTES 256 // @param enum(128,256,512,1024) default=256 unit="B" label="索引块大小" desc="单个 B-Tree 内部节点的字节尺寸"
        size_t blocks = vlen / NODE_BYTES;
        if (blocks < 16) blocks = 16;
        size_t stride_u32 = NODE_BYTES / sizeof(uint32_t);
        uint32_t *blk = (uint32_t *)vbuf;
        uint32_t key = 0x13579BDFu + (uint32_t)rep * 97u;
        for (size_t q = 0; q < blocks; ++q) {
            size_t node = 0;
            for (int depth = 0; depth < TREE_DEPTH; ++depth) {
                uint32_t pivot = blk[(node % blocks) * stride_u32 + (depth & 15)];
                node = (key ^ pivot) % blocks;
                key = key * 1664525u + 1013904223u;
            }
            checksum += node;
        }
        """,
    },
    {
        "key": "builtin:hash_page_probe",
        "name": "hash_page_probe (跨千页稀疏哈希表探测)",
        "author": "LMDB/SQLite 基准组",
        "prog_type": "跨页随机探测型",
        "category": "数据库与页式存储",
        "source_type": "builtin",
        "working_set_kb": 4096,
        "default_iters": 24,
        "recommended_train": True,
        "shared_resources": ["dTLB 页表", "DRAM 行缓冲"],
        "extra_tags": ["页表遍历", "4KiB跨页"],
        "sensitivity_tags": "dTLB 页表驱逐 · MMU 页遍历",
        "description": "跨越上千个 4KiB 物理页高频跳跃探测，可通过 @param 调节探测密度与页内偏移步长。",
        "c_body": """
        #define PROBE_MULT 2 // @param [1..8] step=1 unit="x" label="跨页探测倍率" desc="每轮扫描访问的虚拟页次数倍数"
        #define INPAGE_STRIDE 64 // @param enum(64,128,256) default=64 unit="B" label="页内槽位步进" desc="4KiB 物理页内的缓存行偏移步进"
        size_t pages = vlen / 4096;
        if (pages < 8) pages = 8;
        size_t p = (size_t)rep % pages;
        for (size_t step = 0; step < pages * (size_t)PROBE_MULT; ++step) {
            p = (p * 2654435761ULL + 17ULL) % pages;
            size_t off = p * 4096 + ((step * (size_t)INPAGE_STRIDE) & 511);
            vbuf[off] = (uint8_t)(vbuf[off] + 3u);
            checksum += vbuf[off];
        }
        """,
    },
    {
        "key": "builtin:wal_page_commit",
        "name": "wal_page_commit (嵌入式数据库 WAL 页帧拷贝校验)",
        "author": "LMDB/SQLite 基准组",
        "prog_type": "跨页批量拷贝型",
        "category": "数据库与页式存储",
        "source_type": "builtin",
        "working_set_kb": 3072,
        "default_iters": 8,
        "recommended_train": False,
        "shared_resources": ["主存带宽", "dTLB 页表", "总线一致性"],
        "extra_tags": ["WAL事务", "写回队列"],
        "sensitivity_tags": "跨页批量拷贝 · 写回队列压力",
        "description": "模拟 SQLite/LMDB 脏页帧写入预写日志与校验，可通过 @param 配置页帧尺寸与跳跃素数步长。",
        "c_body": """
        #define WAL_FRAME_B 4096 // @param enum(1024,2048,4096) default=4096 unit="B" label="WAL页帧大小" desc="单次提交拷贝的页帧字节数"
        #define PAGE_PRIME 37 // @param [7..97] step=6 label="脏页散布步幅" desc="源数据页的伪随机采样间隔"
        size_t half_pages = (vlen / WAL_FRAME_B) / 2;
        if (half_pages < 4) half_pages = 4;
        for (size_t pg = 0; pg < half_pages; ++pg) {
            size_t src_p = ((pg * (size_t)PAGE_PRIME + rep) % half_pages) * WAL_FRAME_B;
            size_t dst_p = (half_pages + pg) * WAL_FRAME_B;
            memcpy(vbuf + dst_p, vbuf + src_p, WAL_FRAME_B);
            checksum += vbuf[dst_p + 128] + vbuf[dst_p + (WAL_FRAME_B / 2)];
        }
        """,
    },
    {
        "key": "builtin:lz_ring_compress",
        "name": "lz_ring_compress (LZ 滑动字典环形缓冲匹配)",
        "author": "MiBench 基准组",
        "prog_type": "环形字典流处理型",
        "category": "流式压缩与通信",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 5,
        "recommended_train": False,
        "shared_resources": ["Shared LLC", "主存带宽"],
        "extra_tags": ["遥测压缩", "滑动字典"],
        "sensitivity_tags": "历史窗口回溯读 + 连续写",
        "description": "模拟实时遥测压缩器的滑动字典回溯匹配与输出流写入，支持 @param 调节最大匹配长度与回溯掩码。",
        "c_body": """
        #define MAX_MATCH_LEN 12 // @param [4..32] step=4 unit="B" label="最大匹配串长" desc="内层字节比对循环上界"
        #define DICT_MASK 2047 // @param enum(511,1023,2047,4095) default=2047 unit="B" label="滑动字典窗口掩码" desc="历史回溯距离范围"
        size_t half = vlen / 2;
        uint8_t *in_s = vbuf, *out_s = vbuf + half;
        size_t pos = 4096;
        size_t out_idx = 0;
        while (pos + 32 < half) {
            size_t match_off = pos - 256 - ((in_s[pos] * 13u) & (size_t)DICT_MASK);
            uint32_t mlen = 0;
            while (mlen < MAX_MATCH_LEN && in_s[pos + mlen] == in_s[match_off + mlen]) mlen++;
            out_s[out_idx++ & (half - 1)] = (uint8_t)(mlen ^ in_s[pos]);
            pos += 4 + mlen;
        }
        checksum += out_idx + out_s[out_idx & 255];
        """,
    },
    {
        "key": "builtin:packet_dma_stream",
        "name": "packet_dma_stream (大吞吐传感器连续流三元组)",
        "author": "STREAM 基准组",
        "prog_type": "顺序带宽流密集型",
        "category": "流式压缩与通信",
        "source_type": "builtin",
        "working_set_kb": 4096,
        "default_iters": 8,
        "recommended_train": False,
        "shared_resources": ["主存带宽", "Shared LLC"],
        "extra_tags": ["传感器流", "总线带宽"],
        "sensitivity_tags": "主存控制器带宽 · 总线饱和度",
        "description": "大于 2×C_LLC 的顺序流式矢量合成，支持通过 @param 配置流步进与缩放标量。",
        "c_body": """
        #define STREAM_SCALE 5 // @param [1..15] step=1 label="矢量乘加标量" desc="Triad 内核 A[i] = B[i] + K*C[i] 的标量系数 K"
        #define ELEM_STEP 1 // @param enum(1,2,4,8) default=1 label="元素访存步进" desc="1=连续突发满带宽，8=每缓存行单元素跳跃"
        size_t n = (vlen / sizeof(uint64_t)) / 3;
        if (n < 64) n = 64;
        uint64_t *a = (uint64_t *)vbuf;
        uint64_t *b = a + n;
        uint64_t *c = b + n;
        for (size_t i = 0; i < n; i += ELEM_STEP) {
            a[i] = b[i] + (uint64_t)STREAM_SCALE * c[i] + (uint64_t)rep;
        }
        checksum += a[n / 2];
        """,
    },
]


def _default_prog_type_for_source(source_type: str) -> str:
    if source_type == "board_binary":
        return "板端可执行二进制"
    if source_type == "full_c_file":
        return "板端完整 .c 源码"
    return "自定义 C 核心片段"


async def list_all_c_programs(
    db: AsyncSession,
    current_user_id: int | None = None,
    board_id: int | None = None,
) -> list[dict[str, Any]]:
    """合并内置 10 款基准程序库与团队自定义/扫描导入的 C 程序库，附带多维标签、个人收藏与目标板卡/OS 适配画像"""
    payload = await get_c_library_with_board_compat(db, current_user_id=current_user_id, board_id=board_id)
    return payload["programs"]


async def get_c_library_with_board_compat(
    db: AsyncSession,
    current_user_id: int | None = None,
    board_id: int | None = None,
) -> dict[str, Any]:
    """加载程序库并结合指定（或默认首个活跃）开发板与 OS 环境给出实测留痕、适配风险与选型分层"""
    fav_keys: set[str] = set()
    if current_user_id is not None:
        fav_res = await db.execute(
            select(UserFavoriteCProgram.prog_key).where(UserFavoriteCProgram.user_id == current_user_id)
        )
        fav_keys = {r[0] for r in fav_res.fetchall()}

    items: list[dict[str, Any]] = []
    for b in BUILTIN_C_LIBRARY:
        c_src = "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in b["c_body"].strip("\n").splitlines())
        ptags = parse_code_param_tags(c_src)
        key = b["key"]
        items.append(
            {
                "key": key,
                "id": None,
                "name": b["name"],
                "author": b.get("author") or "实验室内置基准",
                "prog_type": b.get("prog_type") or b["category"],
                "category": b["category"],
                "source_type": "builtin",
                "working_set_kb": b["working_set_kb"],
                "default_iters": b["default_iters"],
                "recommended_train": b["recommended_train"],
                "shared_resources": list(b.get("shared_resources") or infer_shared_resources("", b["sensitivity_tags"], b["working_set_kb"])),
                "extra_tags": list(b.get("extra_tags") or []),
                "sensitivity_tags": b["sensitivity_tags"],
                "description": b["description"],
                "board_path": "",
                "compile_flags": b.get("compile_flags") or "-O2",
                "run_args": "",
                "c_code": c_src,
                "param_tags": ptags,
                "param_count": len(ptags),
                "is_favorite": key in fav_keys,
                "is_builtin": True,
            }
        )

    res = await db.execute(
        select(CustomCProgram)
        .where(CustomCProgram.is_active == True)
        .order_by(CustomCProgram.id.desc())
    )
    custom_rows = res.scalars().all()
    user_map: dict[int, str] = {}
    if custom_rows:
        uids = {r.user_id for r in custom_rows if r.user_id}
        if uids:
            u_res = await db.execute(select(User).where(User.id.in_(uids)))
            for u in u_res.scalars().all():
                user_map[u.id] = u.display_name or u.username

    for row in custom_rows:
        c_src = row.c_code or ""
        ptags = parse_code_param_tags(c_src)
        key = f"custom:{row.id}"
        ws_kb = row.working_set_kb or 1024
        sens = row.sensitivity_tags or "自定义程序"
        author_name = (row.author or "").strip() or user_map.get(row.user_id, f"成员#{row.user_id}")
        prog_type_val = (row.prog_type or "").strip() or _default_prog_type_for_source(row.source_type)
        shared_res_list = infer_shared_resources(row.shared_resources or "", sens, ws_kb)
        items.append(
            {
                "key": key,
                "id": row.id,
                "name": row.name,
                "author": author_name,
                "prog_type": prog_type_val,
                "category": row.category or "自定义基准",
                "source_type": row.source_type,
                "working_set_kb": ws_kb,
                "default_iters": row.default_iters or 4,
                "recommended_train": False,
                "shared_resources": shared_res_list,
                "extra_tags": split_tag_string(row.extra_tags or ""),
                "sensitivity_tags": sens,
                "description": row.description or (row.board_path or "用户自定义录入 C 程序"),
                "board_path": row.board_path or "",
                "compile_flags": row.compile_flags or "-O2",
                "run_args": row.run_args or "",
                "c_code": c_src,
                "param_tags": ptags,
                "param_count": len(ptags),
                "is_favorite": key in fav_keys,
                "is_builtin": False,
            }
        )

    target_board: Board | None = None
    if board_id:
        target_board = await db.get(Board, board_id)
    if not target_board:
        b_res = await db.execute(
            select(Board).where(Board.is_active == True).order_by(Board.id.asc())
        )
        all_b = b_res.scalars().all()
        target_board = next((x for x in all_b if x.status == "online"), all_b[0] if all_b else None)

    env = build_board_env_summary(target_board)
    verif_map = {}
    if target_board:
        known_keys = {p["key"] for p in items}
        prefix_map = {
            p["name"].split(" ")[0].strip().lower(): p["key"]
            for p in items
            if p.get("name")
        }
        verif_map = await sync_historical_runs_for_board(db, target_board, known_keys, prefix_map)

    verified_cnt = 0
    recommended_cnt = 0
    caution_cnt = 0
    blocker_cnt = 0
    for p in items:
        comp = analyze_single_program_compat(p, env, verif_map.get(p["key"]))
        p["compat"] = comp
        if comp["run_status"] == "verified":
            verified_cnt += 1
        if comp["tier"] == "recommended":
            recommended_cnt += 1
        if comp["risk_level"] == "caution":
            caution_cnt += 1
        elif comp["risk_level"] == "blocker":
            blocker_cnt += 1

    return {
        "programs": items,
        "board_env": env,
        "compat_summary": {
            "total": len(items),
            "verified_count": verified_cnt,
            "recommended_count": recommended_cnt,
            "caution_count": caution_cnt,
            "blocker_count": blocker_cnt,
        },
    }


async def toggle_favorite_c_program(
    db: AsyncSession,
    user_id: int,
    prog_key: str,
    favorite: bool | None = None,
) -> dict[str, Any]:
    """切换或设定当前用户对指定受测程序的收藏状态，持久化至 SQLite"""
    clean_key = (prog_key or "").strip()
    if not clean_key:
        raise HTTPException(status_code=400, detail="prog_key 不能为空")

    res = await db.execute(
        select(UserFavoriteCProgram).where(
            UserFavoriteCProgram.user_id == user_id,
            UserFavoriteCProgram.prog_key == clean_key,
        )
    )
    existing = res.scalars().first()

    target_state = (not bool(existing)) if favorite is None else bool(favorite)
    if target_state and not existing:
        db.add(UserFavoriteCProgram(user_id=user_id, prog_key=clean_key))
        await db.commit()
    elif (not target_state) and existing:
        await db.delete(existing)
        await db.commit()

    all_res = await db.execute(
        select(UserFavoriteCProgram.prog_key).where(UserFavoriteCProgram.user_id == user_id)
    )
    fav_list = [r[0] for r in all_res.fetchall()]
    return {
        "prog_key": clean_key,
        "is_favorite": target_state,
        "favorite_keys": fav_list,
    }


async def scan_board_c_directory(board: Board, directory: str) -> list[dict[str, str]]:
    """通过 SSH 快速扫描开发板指定目录下的 .c 源码文件与可执行基准程序（零重试快速失败）"""
    target_dir = directory.strip() or "~"
    # 若以 ~ 开头不套单引号在波浪号上，其余路径安全转义
    if target_dir == "~":
        safe_expr = "$HOME"
    elif target_dir.startswith("~/"):
        safe_expr = "$HOME/" + shlex.quote(target_dir[2:])
    else:
        safe_expr = shlex.quote(target_dir)

    scan_cmd = (
        f"DIR={safe_expr}; "
        "if [ ! -d \"$DIR\" ]; then echo '__ERR_NOT_DIR__'; exit 0; fi; "
        "find \"$DIR\" -maxdepth 3 \\( -name '.*' -prune \\) -o "
        "\\( -type f \\( -name '*.c' -o -executable \\) -not -name '*.sh' -not -name '*.py' -not -name '*.so*' -print \\) "
        "2>/dev/null | head -n 40 | while IFS= read -r f; do "
        "  case \"$f\" in *.c) echo \"C_FILE|$f\" ;; *) echo \"BIN|$f\" ;; esac; "
        "done"
    )
    out = await board_manager.exec_on_board(board, scan_cmd, timeout=10, connect_timeout=5.0)
    if out.startswith("错误:"):
        raise HTTPException(status_code=502, detail=out)
    if "__ERR_NOT_DIR__" in out:
        raise HTTPException(status_code=400, detail=f"开发板上不存在目录: {target_dir}")

    discovered: list[dict[str, str]] = []
    for line in out.splitlines():
        if "|" not in line:
            continue
        kind_tag, fpath = line.split("|", 1)
        fpath = fpath.strip()
        if not fpath:
            continue
        base_name = fpath.rsplit("/", 1)[-1]
        discovered.append(
            {
                "name": base_name,
                "path": fpath,
                "source_type": "full_c_file" if kind_tag == "C_FILE" else "board_binary",
                "label": "C 源码 (.c，将自动 gcc -O2 编译测量)" if kind_tag == "C_FILE" else "板端已编译可执行程序",
            }
        )
    return discovered
