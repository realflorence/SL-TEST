#!/usr/bin/env python3

import os
import shutil
import subprocess
import sys
from pathlib import Path
from collections import defaultdict
import concurrent.futures
import queue
import threading
import json
import datetime
import argparse

# ============================================================================
# 数据集配置 (保持与你原脚本一致)
# ============================================================================

BASE_DIR = "/root/chap2Exp/datasets"
COMMON_DEPS_DIR = os.path.join(BASE_DIR, "common_dependencies")
SUCCESS_LOG_PATH = "/root/chap2Exp/logs/compiled_success_openssl.jsonl"

DATASET_CONFIGS = {
    'OPENSSL': {
        'path': os.path.join(BASE_DIR, 'OPENSSL_DATA'),
        'deps_dir': os.path.join(BASE_DIR, 'common_dependencies'),
        'src_subdir': 'src',
        'program_includes': [
            'openssl-OPENSSL_1_0_1e',
            'openssl-OPENSSL_1_0_1e/src',
            'openssl-OPENSSL_1_0_1e/src/crypto',
            'openssl-OPENSSL_1_0_1e/crypto/evp',
            'openssl-OPENSSL_1_0_1e/crypto/modes',
            'openssl-OPENSSL_1_0_1e/include',
            'openssl-OPENSSL_1_0_1e/ssl',
            'openssl-OPENSSL_1_0_1e/apps',
        ],
        'compile_options': [
            '-DSTONESOUP_TRACE=1',
            '-DOPENSSL_NO_ASM',          # 禁止汇编相关代码
            '-DOPENSSL_NO_INLINE_ASM',   # 禁止内联汇编
            '-DOPENSSL_NO_HW',           # 禁止硬件加速模块
            '-DOPENSSL_NO_DYNAMIC_ENGINE',  # 禁止引擎模块
        ],
    },
    'FFMPEG': {
        'path': os.path.join(BASE_DIR, 'FFMPEG_DATA'),
        'deps_dir': os.path.join(BASE_DIR, 'common_dependencies'),
        'src_subdir': 'src',
        'program_includes': [
            'ffmpeg/src',
            'ffmpeg/src/libavformat',
            'ffmpeg/src/libavcodec',
            'ffmpeg/src/libavutil',
            'ffmpeg/src/libavfilter',
            'ffmpeg/src/libavdevice',
            'ffmpeg/src/libavresample',
            'ffmpeg/src/libswresample',
            'ffmpeg/src/libswscale',
            'ffmpeg/src/libpostproc',
            'ffmpeg/src/compat',
        ],
        'compile_options': [
            '-DSTONESOUP_TRACE=1',
            '-D_GNU_SOURCE',         # _GNU_SOURCE已包含所有POSIX和BSD扩展
            '-Dfds_bits=__fds_bits',
            '-std=gnu99',           # 使用GNU C99标准，支持MKBETAG等宏在枚举中使用
            '-Wno-deprecated-declarations',  # 忽略过时声明警告
            '-DHAVE_AV_CONFIG_H=1',          # 避免某些配置相关的宏重定义
            '-U__STRICT_ANSI__',             # 取消严格ANSI模式
            # 告诉FFmpeg系统已提供这些数学函数，避免重复声明
            '-DHAVE_CBRT=1',
            '-DHAVE_CBRTF=1', 
            '-DHAVE_COPYSIGN=1',
            '-DHAVE_COSF=1',
            '-DHAVE_EXPF=1',
            '-DHAVE_EXP2=1',
            '-DHAVE_EXP2F=1',
            '-DHAVE_ISINF=1',
            '-DHAVE_ISNAN=1',
            '-DHAVE_LDEXPF=1',
            '-DHAVE_LLRINT=1',
            '-DHAVE_LLRINTF=1',
            '-DHAVE_LOG2=1',
            '-DHAVE_LOG2F=1',
            '-DHAVE_LOG10F=1',
            '-DHAVE_LRINT=1',
            '-DHAVE_LRINTF=1',
            '-DHAVE_POWF=1',
            '-DHAVE_RINT=1',
            '-DHAVE_ROUND=1',
            '-DHAVE_ROUNDF=1',
            '-DHAVE_SINF=1',
            '-DHAVE_TRUNC=1',
            '-DHAVE_TRUNCF=1',
        ],
        'override_base_options': {
            '-O0': '-O1',           # 使用-O1而不是-O0，允许编译时常量折叠以解决MKBETAG错误
        },
    },
}

# ============================================================================
# 通用编译选项（改为生成 LLVM bitcode）
# ============================================================================
# 关键改动：原来是针对汇编的 BASE_COMPILE_OPTIONS（含 -S）。
# 现在改为生成 LLVM bitcode（.bc）: -emit-llvm -c -g -O0
BASE_COMPILE_OPTIONS = [
    '-emit-llvm',   # 生成 LLVM IR/bitcode
    '-c',           # 仅编译成 .bc（不链接）
    '-g',           # 保留调试信息
    '-O0',          # 关闭优化（便于符号执行）
    '-w',           # 忽略所有警告（与原脚本保持行为）
    '-fno-common'
]

# ============================================================================
# 工具函数（基本沿用原脚本）
# ============================================================================

def get_common_include_paths():
    includes = []
    stonesoup_paths = [
        'stonesoup/dependencies/include',
        'stonesoup/dependencies/include/urcu',
        'stonesoup/usr/include',
        'stonesoup/usr/include/openssl',
        'stonesoup/usr/include/lzma',
    ]
    for d in stonesoup_paths:
        path = os.path.join(COMMON_DEPS_DIR, d)
        if os.path.exists(path):
            includes.append(f'-I{path}')
    
    openssl_base = os.path.join(COMMON_DEPS_DIR, "openssl-OpenSSL_1_0_0")
    if os.path.exists(openssl_base):
        includes.append(f'-I{openssl_base}')
        for sub in ["crypto", "include", "include/openssl", "ssl", "apps"]:
            p = os.path.join(openssl_base, sub)
            if os.path.exists(p):
                includes.append(f'-I{p}')

        # （可选）递归收集所有子目录，确保找得到内部头文件
        for root, dirs, files in os.walk(openssl_base):
            for d in dirs:
                includes.append(f'-I{os.path.join(root, d)}')

    # 去重
    includes = list(sorted(set(includes)))

    return includes

def get_dataset_include_paths(config):
    includes = []
    deps_dir = config['deps_dir']
    if not os.path.exists(deps_dir):
        return includes
    for rel_path in config.get('program_includes', []):
        path = os.path.join(deps_dir, rel_path)
        if os.path.exists(path):
            includes.append(f'-I{path}')
    return includes

def get_test_case_includes(test_case_dir, config):
    includes = []
    src_dir = os.path.join(test_case_dir, config['src_subdir'])
    if not os.path.exists(src_dir):
        return includes

    # 添加顶层
    includes.append(f'-I{src_dir}')

    # 自动递归收集 src 下所有子目录
    for root, dirs, files in os.walk(src_dir):
        for d in dirs:
            path = os.path.join(root, d)
            includes.append(f'-I{path}')

    # 去重
    includes = list(sorted(set(includes)))
    return includes


def find_c_files_without_bc(test_case_dir, config):
    """
    查找缺少 .bc 文件的 .c 源文件
    返回: [(c_file_path, output_dir)]
    """
    missing = []
    src_dir = os.path.join(test_case_dir, config['src_subdir'])
    if not os.path.exists(src_dir):
        return missing
    for root, dirs, files in os.walk(src_dir):
        # 只匹配普通 .c 文件（排除带点号的文件名）
        c_files = [f for f in files if f.endswith('.c') and '.' not in f[:-2]]
        for c_file in c_files:
            c_file_path = os.path.join(root, c_file)
            bc_file_path = os.path.splitext(c_file_path)[0] + '.bc'
            if not os.path.exists(bc_file_path) or os.path.getsize(bc_file_path) == 0:
                missing.append((c_file_path, root))
    return missing

# def compile_to_ir(c_file_path, output_dir, test_case_dir, config, common_includes, dataset_includes):
#     """
#     编译 .c 文件为 LLVM bitcode (.bc)
#     返回: (成功状态, 错误信息, 编译命令)
#     """
#     c_file_name = os.path.basename(c_file_path)
#     bc_file_name = os.path.splitext(c_file_name)[0] + '.bc'
#     bc_file_path = os.path.join(output_dir, bc_file_name)

#     test_includes = get_test_case_includes(test_case_dir, config)

#     # 构建编译命令（clang/gcc 都支持 -emit-llvm，但更推荐使用 clang）
#     clang = shutil.which("clang") or shutil.which("gcc")
#     if not clang:
#         # 仍然尝试用 'clang' 名称
#         clang = 'clang'

#     compile_cmd = (
#         [clang] +
#         BASE_COMPILE_OPTIONS +
#         config.get('compile_options', []) +
#         common_includes +
#         dataset_includes +
#         test_includes +
#         [c_file_path, '-o', bc_file_path]
#     )

#     cmd_str = ' '.join(compile_cmd)

#     try:
#         result = subprocess.run(
#             compile_cmd,
#             capture_output=True,
#             text=True,
#             timeout=120
#         )
#         if result.returncode == 0 and os.path.exists(bc_file_path):
#             return True, None, cmd_str
#         else:
#             error_msg = result.stderr[:1000] if result.stderr else "Unknown error"
#             return False, error_msg, cmd_str
#     except subprocess.TimeoutExpired:
#         return False, "Compilation timeout", cmd_str
#     except Exception as e:
#         return False, str(e), cmd_str

def compile_to_ir(c_file_path, output_dir, test_case_dir, config, common_includes, dataset_includes, log_queue, dataset_name):
    """
    编译 .c 文件为 LLVM bitcode (.bc)
    返回: (成功状态, 错误信息, 编译命令)
    """
    c_file_name = os.path.basename(c_file_path)
    bc_file_name = os.path.splitext(c_file_name)[0] + '.bc'
    bc_file_path = os.path.join(output_dir, bc_file_name)

    test_includes = get_test_case_includes(test_case_dir, config)

    # 优先使用 clang-13 以匹配 KLEE 的 LLVM 版本
    clang = shutil.which("clang-13") or shutil.which("clang") or shutil.which("gcc")
    if not clang:
        # 仍然尝试用 'clang-13' 名称
        clang = 'clang-13'

    # 应用override_base_options（如果有）
    base_options = BASE_COMPILE_OPTIONS.copy()
    if 'override_base_options' in config:
        overrides = config['override_base_options']
        for i, opt in enumerate(base_options):
            if opt in overrides:
                base_options[i] = overrides[opt]

    compile_cmd = (
        [clang] +
        base_options +
        config.get('compile_options', []) +
        test_includes +          # 测试用例特定的include（最高优先级）
        dataset_includes +       # 数据集依赖的include（如ffmpeg源码）
        common_includes +        # 公共依赖（如stonesoup，最低优先级）
        [c_file_path, '-o', bc_file_path]
    )

    cmd_str = ' '.join(compile_cmd)

    try:
        result = subprocess.run(
            compile_cmd,
            capture_output=True,
            text=True,
            timeout=120
        )
        if result.returncode == 0 and os.path.exists(bc_file_path):
            # 编译成功，推送成功日志到队列
            entry = {
                "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
                "dataset": dataset_name,
                "test_case": test_case_dir,
                "c_file": os.path.relpath(c_file_path),
                "bc_file": os.path.relpath(bc_file_path),
                "cmd": cmd_str
            }
            log_queue.put(entry)
            return True, None, cmd_str
        else:
            error_msg = result.stderr[:5000] if result.stderr else "Unknown error"
            return False, error_msg, cmd_str
    except subprocess.TimeoutExpired:
        return False, "Compilation timeout", cmd_str
    except Exception as e:
        return False, str(e), cmd_str


# ============================================================================
# 主处理函数（沿用原逻辑，替换调用为 compile_to_ir）
# ============================================================================

# def process_dataset(dataset_name, config):
#     print("="*70)
#     print(f"处理数据集: {dataset_name}")
#     print("="*70)

#     dataset_path = config['path']
#     if not os.path.exists(dataset_path):
#         print(f"错误: 数据集路径不存在: {dataset_path}")
#         return None

#     if not os.path.exists(config['deps_dir']):
#         print(f"警告: 依赖目录不存在: {config['deps_dir']}")
#         print(f"请先准备依赖目录或使用 stub 方案")
#         # 仍继续扫描源码目录，但编译可能失败
#         # return None

#     common_includes = get_common_include_paths()
#     dataset_includes = get_dataset_include_paths(config)

#     print(f"公共include路径数: {len(common_includes)}")
#     print(f"数据集include路径数: {len(dataset_includes)}")
#     print()

#     stats = {
#         'total_test_cases': 0,
#         'test_cases_with_missing': 0,
#         'total_missing': 0,
#         'compiled_success': 0,
#         'compiled_failed': 0,
#         'failed_files': []
#     }

#     test_case_dirs = sorted([
#         d for d in os.listdir(dataset_path)
#         if os.path.isdir(os.path.join(dataset_path, d))
#     ])

#     print(f"开始处理 {len(test_case_dirs)} 个测试用例...\n")

#     for test_dir in test_case_dirs:
#         stats['total_test_cases'] += 1
#         test_case_path = os.path.join(dataset_path, test_dir)

#         missing_files = find_c_files_without_bc(test_case_path, config)
#         if not missing_files:
#             continue

#         stats['test_cases_with_missing'] += 1
#         stats['total_missing'] += len(missing_files)

#         print(f"[{test_dir}] 发现 {len(missing_files)} 个缺失 .bc 的文件")

#         for c_file_path, output_dir in missing_files:
#             success, error, cmd_str = compile_to_ir(
#                 c_file_path,
#                 output_dir,
#                 test_case_path,
#                 config,
#                 common_includes,
#                 dataset_includes
#             )

#             c_file_name = os.path.basename(c_file_path)
#             if success:
#                 stats['compiled_success'] += 1
#                 print(f"  [成功] {c_file_name}")
#             else:
#                 stats['compiled_failed'] += 1
#                 print(f"  [失败] {c_file_name}")
#                 print(f"  编译命令: {cmd_str}")
#                 print(f"  错误: {error[:300]}")
#                 print()
#                 stats['failed_files'].append({
#                     'test_case': test_dir,
#                     'file': c_file_name,
#                     'error': error,
#                     'cmd': cmd_str
#                 })

#     # 输出统计
#     print("\n" + "="*70)
#     print(f"{dataset_name} 编译统计")
#     print("="*70)
#     print(f"扫描的测试用例总数: {stats['total_test_cases']}")
#     print(f"有缺失.bc文件的测试用例: {stats['test_cases_with_missing']}")
#     print(f"缺失的.bc文件总数: {stats['total_missing']}")
#     print(f"成功生成 .bc: {stats['compiled_success']}")
#     print(f"生成失败: {stats['compiled_failed']}")
#     if stats['compiled_success'] > 0 and stats['total_missing'] > 0:
#         success_rate = stats['compiled_success'] / stats['total_missing'] * 100
#         print(f"成功率: {success_rate:.1f}%")

#     if stats['failed_files']:
#         print("\n" + "="*70)
#         print(f"生成失败详情 (前10个)")
#         print("="*70)
#         for item in stats['failed_files'][:10]:
#             print(f"\n测试用例: {item['test_case']}")
#             print(f"文件: {item['file']}")
#             print(f"错误: {item['error'][:200]}")
#             print(f"编译命令: {item['cmd']}")

#     print()
#     return stats
def process_dataset(dataset_name, config, test_case_filter=None):
    print("="*70)
    print(f"处理数据集: {dataset_name}")
    if test_case_filter:
        print(f"过滤测试用例: {test_case_filter}")
    print("="*70)

    # 确保日志目录存在
    log_dir = os.path.dirname(SUCCESS_LOG_PATH)
    os.makedirs(log_dir, exist_ok=True)

    dataset_path = config['path']
    if not os.path.exists(dataset_path):
        print(f"错误: 数据集路径不存在: {dataset_path}")
        return None

    if not os.path.exists(config['deps_dir']):
        print(f"警告: 依赖目录不存在: {config['deps_dir']}")
        print(f"请先准备依赖目录或使用 stub 方案")
        # 仍继续扫描源码目录，但编译可能失败
        # return None

    common_includes = get_common_include_paths()
    dataset_includes = get_dataset_include_paths(config)

    print(f"公共include路径数: {len(common_includes)}")
    print(f"数据集include路径数: {len(dataset_includes)}")
    print()

    stats = {
        'total_test_cases': 0,
        'test_cases_with_missing': 0,
        'total_missing': 0,
        'compiled_success': 0,
        'compiled_failed': 0,
        'failed_files': []
    }

    test_case_dirs = sorted([
        d for d in os.listdir(dataset_path)
        if os.path.isdir(os.path.join(dataset_path, d))
    ])

    print(f"开始处理 {len(test_case_dirs)} 个测试用例...\n")

    # 使用 Queue 来同步多线程写入日志
    log_queue = queue.Queue()

    # 执行多线程编译任务
    with concurrent.futures.ThreadPoolExecutor() as executor:
        # 使用字典存储 future 和对应的上下文信息
        future_to_context = {}
        for test_dir in test_case_dirs:
            # 如果指定了测试用例过滤器，则跳过不匹配的测试用例
            if test_case_filter and test_dir != test_case_filter:
                continue
            
            stats['total_test_cases'] += 1
            test_case_path = os.path.join(dataset_path, test_dir)

            missing_files = find_c_files_without_bc(test_case_path, config)
            if not missing_files:
                continue

            stats['test_cases_with_missing'] += 1
            stats['total_missing'] += len(missing_files)

            print(f"[{test_dir}] 发现 {len(missing_files)} 个缺失 .bc 的文件")

            # 为每个文件编译创建异步任务
            for c_file_path, output_dir in missing_files:
                future = executor.submit(compile_to_ir, c_file_path, output_dir, test_case_path, config, common_includes, dataset_includes, log_queue, dataset_name)
                # 保存上下文信息
                future_to_context[future] = {
                    'test_case': test_dir,
                    'c_file_path': c_file_path,
                    'file': os.path.basename(c_file_path)
                }

        # 等待所有任务完成并收集结果
        for future in concurrent.futures.as_completed(future_to_context):
            context = future_to_context[future]
            success, error, cmd_str = future.result()  # 获取编译结果
            if success:
                stats['compiled_success'] += 1
            else:
                stats['compiled_failed'] += 1
                # 记录完整的失败信息
                stats['failed_files'].append({
                    'test_case': context['test_case'],
                    'file': context['file'],
                    'c_file_path': context['c_file_path'],
                    'error': error,
                    'cmd': cmd_str
                })

    # 从队列中取出并保存成功记录
    while not log_queue.empty():
        log_entry = log_queue.get()
        # 追加到成功日志文件
        try:
            with open(SUCCESS_LOG_PATH, "a", encoding="utf-8") as sf:
                sf.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"    [WARN] 无法写入成功日志: {e}")

    # 输出统计
    print("\n" + "="*70)
    print(f"{dataset_name} 编译统计")
    print("="*70)
    print(f"扫描的测试用例总数: {stats['total_test_cases']}")
    print(f"有缺失.bc文件的测试用例: {stats['test_cases_with_missing']}")
    print(f"缺失的.bc文件总数: {stats['total_missing']}")
    print(f"成功生成 .bc: {stats['compiled_success']}")
    print(f"生成失败: {stats['compiled_failed']}")
    if stats['compiled_success'] > 0 and stats['total_missing'] > 0:
        success_rate = stats['compiled_success'] / stats['total_missing'] * 100
        print(f"成功率: {success_rate:.1f}%")

    if stats['failed_files']:
        print("\n" + "="*70)
        print(f"生成失败详情 (前20个)")
        print("="*70)
        for idx, item in enumerate(stats['failed_files'][:20], 1):
            print(f"\n[{idx}] 测试用例: {item['test_case']}")
            print(f"    文件: {item['file']}")
            print(f"    完整路径: {item['c_file_path']}")
            print(f"    错误: {item['error'][:2000] if item['error'] else 'Unknown error'}")
            print(f"    编译命令: {item['cmd'][:300]}..." if len(item['cmd']) > 300 else f"    编译命令: {item['cmd']}")

    print()
    return stats

def main():
    # 解析命令行参数
    parser = argparse.ArgumentParser(description='LLVM IR 批量生成脚本（使用 clang-13）')
    parser.add_argument('--dataset', type=str, choices=['OPENSSL', 'FFMPEG'],
                        help='指定要处理的数据集（默认：OPENSSL）')
    parser.add_argument('--test-case', type=str,
                        help='只处理指定的测试用例（例如：149480-v1.0.0）')
    args = parser.parse_args()

    # 确定要处理的数据集
    if args.dataset:
        datasets_to_process = [args.dataset]
    else:
        datasets_to_process = ['OPENSSL']
        # datasets_to_process = ['FFMPEG']

    print("="*70)
    print("统一 LLVM IR 生成脚本 (clang-13)")
    print("="*70)
    print(f"将处理的数据集: {', '.join(datasets_to_process)}")
    if args.test_case:
        print(f"仅处理测试用例: {args.test_case}")
    print()

    if not os.path.exists(COMMON_DEPS_DIR):
        print(f"警告: 公共依赖目录不存在: {COMMON_DEPS_DIR}")
        # 不直接退出，方便部分样本仍能编译
        # sys.exit(1)

    all_stats = {}
    for dataset_name in datasets_to_process:
        config = DATASET_CONFIGS[dataset_name]
        stats = process_dataset(dataset_name, config, test_case_filter=args.test_case)
        all_stats[dataset_name] = stats

    print("="*70)
    print("所有数据集处理完成")
    print("="*70)

    for dataset_name, stats in all_stats.items():
        if stats:
            print(f"\n{dataset_name}:")
            print(f"  缺失: {stats['total_missing']}")
            print(f"  成功: {stats['compiled_success']}")
            print(f"  失败: {stats['compiled_failed']}")

if __name__ == "__main__":
    main()
