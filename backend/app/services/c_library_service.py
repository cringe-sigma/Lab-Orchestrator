"""C/C++ 基准程序库管理与板端目录自动扫描导入服务"""
from __future__ import annotations

import shlex
from typing import Any
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board
from app.models.c_program import CustomCProgram
from app.services.board_manager import board_manager

# 内置 10 款跨领域嵌入式 C11 基准程序库（免外部数据依赖，自动在 /dev/shm 内存缓冲区运行）
BUILTIN_C_LIBRARY: list[dict[str, Any]] = [
    {
        "key": "builtin:disparity_sad",
        "name": "disparity_sad (双目视差 2D 滑动窗口规约)",
        "category": "视觉与图像处理",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 4,
        "recommended_train": True,
        "sensitivity_tags": "LLC 容量复用 · 脏行回写",
        "description": "模拟立体视觉 SAD 滑动窗口聚合与局部写回，对共享末级缓存容量驱逐高度敏感。",
        "c_body": """
        size_t half = vlen / 2;
        uint8_t *left = vbuf, *right = vbuf + half;
        size_t width = 256, rows = half / width;
        if (rows < 8) rows = 8;
        for (size_t r = 1; r + 2 < rows; ++r) {
            for (size_t c = 1; c + 16 < width; c += 2) {
                uint32_t win = 0;
                for (int dy = -1; dy <= 1; ++dy) {
                    size_t b = (r + dy) * width + c;
                    for (int dx = 0; dx < 8; ++dx) {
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
        "category": "视觉与图像处理",
        "source_type": "builtin",
        "working_set_kb": 1536,
        "default_iters": 6,
        "recommended_train": False,
        "sensitivity_tags": "空间局部性 · 缓存集冲突",
        "description": "跨行 3×3 邻域卷积滤波写回，探测多路缓存行同时流式载入时的组相联冲突。",
        "c_body": """
        size_t half = vlen / 2;
        uint8_t *src = vbuf, *dst = vbuf + half;
        size_t w = 512, h = half / w;
        if (h < 6) h = 6;
        for (size_t y = 1; y + 1 < h; ++y) {
            for (size_t x = 1; x + 1 < w; ++x) {
                uint32_t acc = (uint32_t)src[(y - 1) * w + x] + src[(y + 1) * w + x]
                             + src[y * w + x - 1] + src[y * w + x + 1] + 4u * src[y * w + x];
                dst[y * w + x] = (uint8_t)(acc >> 3);
                checksum += dst[y * w + x];
            }
        }
        """,
    },
    {
        "key": "builtin:kalman_gemm",
        "name": "kalman_gemm (状态估计分块矩阵乘)",
        "category": "控制与信号处理",
        "source_type": "builtin",
        "working_set_kb": 768,
        "default_iters": 3,
        "recommended_train": True,
        "sensitivity_tags": "L1/LLC 分块时间局部性",
        "description": "机器人状态估计密集矩阵乘法，工作集刚好驻留 LLC 内部，易受后台核缓存污染影响。",
        "c_body": """
        size_t max_elems = (vlen / sizeof(uint32_t)) / 3;
        size_t n = 96;
        while (n * n > max_elems && n > 16) n -= 16;
        uint32_t *A = (uint32_t *)vbuf;
        uint32_t *B = A + n * n;
        uint32_t *C = B + n * n;
        for (size_t i = 0; i < n; ++i) {
            for (size_t k = 0; k < n; ++k) {
                uint32_t aik = A[i * n + k] + (uint32_t)rep;
                for (size_t j = 0; j < n; ++j) {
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
        "category": "控制与信号处理",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 8,
        "recommended_train": False,
        "sensitivity_tags": "2 的幂次跨步寻址 · 组冲突",
        "description": "按 2^k 步长成对读写信号数组，对缓存组映射冲突和总线突发延迟极为敏感。",
        "c_body": """
        size_t n = 1;
        size_t limit = vlen / sizeof(int32_t);
        while ((n << 1) <= limit) n <<= 1;
        int32_t *x = (int32_t *)vbuf;
        for (size_t step = 2; step <= n; step <<= 1) {
            size_t half_s = step >> 1;
            for (size_t base = 0; base < n; base += step) {
                for (size_t k = 0; k < half_s; k += 4) {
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
        "category": "图计算与指针寻址",
        "source_type": "builtin",
        "working_set_kb": 2048,
        "default_iters": 8,
        "recommended_train": True,
        "sensitivity_tags": "DRAM 行缓冲冲突 · 访存延迟",
        "description": "非连续顶点邻居间接跳转，缓存命中率低，高度受 DRAM 同 Bank 跨行冲突拖累。",
        "c_body": """
        size_t nodes = vlen / 64;
        if (nodes < 32) nodes = 32;
        uint32_t *adj = (uint32_t *)vbuf;
        for (size_t i = 0; i < nodes; i += 4) {
            adj[i * 16] = (uint32_t)((i * 7919u + 104729u) % nodes);
        }
        uint32_t cur = (uint32_t)(rep % nodes);
        for (size_t step = 0; step < nodes; ++step) {
            cur = adj[cur * 16];
            adj[cur * 16 + 1] += 1u;
            checksum += cur;
        }
        """,
    },
    {
        "key": "builtin:btree_cursor_scan",
        "name": "btree_cursor_scan (B-Tree 索引节点游标检索)",
        "category": "图计算与指针寻址",
        "source_type": "builtin",
        "working_set_kb": 2048,
        "default_iters": 12,
        "recommended_train": False,
        "sensitivity_tags": "多级索引查找 · LLC 缺失延迟",
        "description": "模拟嵌入式键值引擎在 256B 内部索引块间的二分树层级下探查找。",
        "c_body": """
        size_t blocks = vlen / 256;
        if (blocks < 16) blocks = 16;
        uint32_t *blk = (uint32_t *)vbuf;
        uint32_t key = 0x13579BDFu + (uint32_t)rep * 97u;
        for (size_t q = 0; q < blocks; ++q) {
            size_t node = 0;
            for (int depth = 0; depth < 7; ++depth) {
                uint32_t pivot = blk[(node % blocks) * 64 + (depth & 15)];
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
        "category": "数据库与页式存储",
        "source_type": "builtin",
        "working_set_kb": 4096,
        "default_iters": 24,
        "recommended_train": True,
        "sensitivity_tags": "dTLB 页表驱逐 · MMU 页遍历",
        "description": "跨越 1024 个 4KiB 物理页高频跳跃探测，专门暴露后台 TLB 驱逐引发的页表遍历阻塞。",
        "c_body": """
        size_t pages = vlen / 4096;
        if (pages < 8) pages = 8;
        size_t p = (size_t)rep % pages;
        for (size_t step = 0; step < pages * 2; ++step) {
            p = (p * 2654435761ULL + 17ULL) % pages;
            size_t off = p * 4096 + ((step * 64) & 511);
            vbuf[off] = (uint8_t)(vbuf[off] + 3u);
            checksum += vbuf[off];
        }
        """,
    },
    {
        "key": "builtin:wal_page_commit",
        "name": "wal_page_commit (嵌入式数据库 WAL 页帧拷贝校验)",
        "category": "数据库与页式存储",
        "source_type": "builtin",
        "working_set_kb": 3072,
        "default_iters": 8,
        "recommended_train": False,
        "sensitivity_tags": "跨页批量拷贝 · 写回队列压力",
        "description": "模拟 SQLite/LMDB 4KiB 脏页帧写入预写日志与 CRC 累加校验。",
        "c_body": """
        size_t half_pages = (vlen / 4096) / 2;
        if (half_pages < 4) half_pages = 4;
        for (size_t pg = 0; pg < half_pages; ++pg) {
            size_t src_p = ((pg * 37 + rep) % half_pages) * 4096;
            size_t dst_p = (half_pages + pg) * 4096;
            memcpy(vbuf + dst_p, vbuf + src_p, 4096);
            checksum += vbuf[dst_p + 128] + vbuf[dst_p + 2048];
        }
        """,
    },
    {
        "key": "builtin:lz_ring_compress",
        "name": "lz_ring_compress (LZ 滑动字典环形缓冲匹配)",
        "category": "流式压缩与通信",
        "source_type": "builtin",
        "working_set_kb": 1024,
        "default_iters": 5,
        "recommended_train": False,
        "sensitivity_tags": "历史窗口回溯读 + 连续写",
        "description": "模拟实时遥测日志压缩器的 32KiB 滑动字典回溯匹配与输出流写入。",
        "c_body": """
        size_t half = vlen / 2;
        uint8_t *in_s = vbuf, *out_s = vbuf + half;
        size_t pos = 4096;
        size_t out_idx = 0;
        while (pos + 16 < half) {
            size_t match_off = pos - 256 - ((in_s[pos] * 13u) & 2047u);
            uint32_t mlen = 0;
            while (mlen < 12 && in_s[pos + mlen] == in_s[match_off + mlen]) mlen++;
            out_s[out_idx++ & (half - 1)] = (uint8_t)(mlen ^ in_s[pos]);
            pos += 4 + mlen;
        }
        checksum += out_idx + out_s[out_idx & 255];
        """,
    },
    {
        "key": "builtin:packet_dma_stream",
        "name": "packet_dma_stream (大吞吐传感器连续流三元组)",
        "category": "流式压缩与通信",
        "source_type": "builtin",
        "working_set_kb": 4096,
        "default_iters": 8,
        "recommended_train": False,
        "sensitivity_tags": "主存控制器带宽 · 总线饱和度",
        "description": "大于 2×C_LLC 的顺序流式矢量合成，用于测量片上总线与 DRAM 带宽竞争上限。",
        "c_body": """
        size_t n = (vlen / sizeof(uint64_t)) / 3;
        if (n < 64) n = 64;
        uint64_t *a = (uint64_t *)vbuf;
        uint64_t *b = a + n;
        uint64_t *c = b + n;
        for (size_t i = 0; i < n; ++i) {
            a[i] = b[i] + 5ULL * c[i] + (uint64_t)rep;
        }
        checksum += a[n / 2];
        """,
    },
]


async def list_all_c_programs(db: AsyncSession) -> list[dict[str, Any]]:
    """合并内置 10 款基准程序库与团队自定义/扫描导入的 C 程序库"""
    items: list[dict[str, Any]] = []
    for b in BUILTIN_C_LIBRARY:
        items.append(
            {
                "key": b["key"],
                "id": None,
                "name": b["name"],
                "category": b["category"],
                "source_type": "builtin",
                "working_set_kb": b["working_set_kb"],
                "default_iters": b["default_iters"],
                "recommended_train": b["recommended_train"],
                "sensitivity_tags": b["sensitivity_tags"],
                "description": b["description"],
                "board_path": "",
                "run_args": "",
                "c_code": b["c_body"].strip(),
                "is_builtin": True,
            }
        )

    res = await db.execute(
        select(CustomCProgram)
        .where(CustomCProgram.is_active == True)
        .order_by(CustomCProgram.id.desc())
    )
    for row in res.scalars().all():
        items.append(
            {
                "key": f"custom:{row.id}",
                "id": row.id,
                "name": row.name,
                "category": row.category or "自定义基准",
                "source_type": row.source_type,
                "working_set_kb": row.working_set_kb or 1024,
                "default_iters": row.default_iters or 4,
                "recommended_train": False,
                "sensitivity_tags": row.sensitivity_tags or "自定义程序",
                "description": row.description or (row.board_path or "用户自定义录入 C 程序"),
                "board_path": row.board_path or "",
                "compile_flags": row.compile_flags or "-O2",
                "run_args": row.run_args or "",
                "c_code": row.c_code or "",
                "is_builtin": False,
            }
        )
    return items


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
