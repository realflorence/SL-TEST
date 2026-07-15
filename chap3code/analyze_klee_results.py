#!/usr/bin/env python3


import os
import re
import json
from pathlib import Path
from collections import defaultdict
import csv

def parse_info_file(info_path):
    """解析KLEE info文件，提取关键统计信息"""
    stats = {
        'explored_paths': 0,
        'completed_paths': 0,
        'total_queries': 0,
        'total_instructions': 0,
        'generated_tests': 0,
        'elapsed_time': 0,
        'valid_queries': 0,
        'invalid_queries': 0
    }

    if not os.path.exists(info_path):
        return stats

    with open(info_path, 'r') as f:
        content = f.read()

        # 提取各项指标
        patterns = {
            'explored_paths': r'explored paths = (\d+)',
            'completed_paths': r'completed paths = (\d+)',
            'total_queries': r'total queries = (\d+)',
            'total_instructions': r'total instructions = (\d+)',
            'generated_tests': r'generated tests = (\d+)',
            'valid_queries': r'valid queries = (\d+)',
            'invalid_queries': r'invalid queries = (\d+)'
        }

        for key, pattern in patterns.items():
            match = re.search(pattern, content)
            if match:
                stats[key] = int(match.group(1))

        # 提取执行时间
        time_match = re.search(r'Elapsed: (\d+):(\d+):(\d+)', content)
        if time_match:
            h, m, s = map(int, time_match.groups())
            stats['elapsed_time'] = h * 3600 + m * 60 + s

    return stats

def count_errors(klee_out_dir):
    """统计错误文件数量和类型"""
    error_types = defaultdict(int)
    total_errors = 0

    if not os.path.exists(klee_out_dir):
        return total_errors, error_types

    for file in os.listdir(klee_out_dir):
        if file.endswith('.err'):
            total_errors += 1
            # 读取错误文件内容，识别错误类型
            err_path = os.path.join(klee_out_dir, file)
            try:
                with open(err_path, 'r') as f:
                    content = f.read()
                    if 'memory error' in content.lower():
                        error_types['memory_error'] += 1
                    elif 'division by zero' in content.lower():
                        error_types['div_by_zero'] += 1
                    elif 'assertion' in content.lower():
                        error_types['assertion'] += 1
                    elif 'overflow' in content.lower():
                        error_types['overflow'] += 1
                    else:
                        error_types['other'] += 1
            except:
                error_types['unknown'] += 1

    return total_errors, dict(error_types)

def get_stub_requirements(sample_dir):
    """获取样本的stub需求信息"""
    # 查找stub_requirements.json
    stub_req_path = os.path.join(sample_dir, '149263-v1.0.0', 'stub_requirements.json')

    # 尝试多个可能的路径
    possible_paths = [
        stub_req_path,
        os.path.join(sample_dir, 'stub_requirements.json'),
    ]

    for path in possible_paths:
        if os.path.exists(path):
            try:
                with open(path, 'r') as f:
                    data = json.load(f)
                    stats = data.get('statistics', {})
                    return {
                        'total_undefined': stats.get('total_undefined', 0),
                        'libc': stats.get('libc', 0),
                        'third_party': stats.get('third_party', 0),
                        'project_internal': stats.get('project_internal', 0),
                        'has_external_deps': stats.get('total_undefined', 0) > 0
                    }
            except:
                pass

    return {
        'total_undefined': 0,
        'libc': 0,
        'third_party': 0,
        'project_internal': 0,
        'has_external_deps': False
    }

def analyze_experiment(exp_dir, exp_name):
    """分析单个实验目录"""
    results = []

    if not os.path.exists(exp_dir):
        print(f"警告: 目录不存在 {exp_dir}")
        return results

    # 遍历所有样本
    for sample_name in os.listdir(exp_dir):
        sample_path = os.path.join(exp_dir, sample_name)
        if not os.path.isdir(sample_path):
            continue

        klee_out = os.path.join(sample_path, 'klee-out')
        info_file = os.path.join(klee_out, 'info')

        # 解析样本名称
        parts = sample_name.split('_', 1)
        if len(parts) == 2:
            sample_id, func_name = parts
        else:
            sample_id = sample_name
            func_name = 'unknown'

        # 提取统计信息
        stats = parse_info_file(info_file)
        error_count, error_types = count_errors(klee_out)
        stub_info = get_stub_requirements(sample_path)

        result = {
            'experiment': exp_name,
            'sample_id': sample_id,
            'function': func_name,
            'sample_name': sample_name,
            **stats,
            'error_count': error_count,
            'error_types': error_types,
            **stub_info
        }

        results.append(result)

    return results

def compare_experiments(base_results, sum_results, instrumented_results):
    """对比三组实验结果"""
    # 创建字典以便快速查找
    base_dict = {r['sample_name']: r for r in base_results}
    sum_dict = {r['sample_name']: r for r in sum_results}
    inst_dict = {r['sample_name']: r for r in instrumented_results}

    # 找到所有样本的并集
    all_samples = set(base_dict.keys()) | set(sum_dict.keys()) | set(inst_dict.keys())

    comparisons = []
    for sample_name in sorted(all_samples):
        base = base_dict.get(sample_name, {})
        summ = sum_dict.get(sample_name, {})
        inst = inst_dict.get(sample_name, {})

        # 计算改进指标
        comparison = {
            'sample_name': sample_name,
            'sample_id': base.get('sample_id') or summ.get('sample_id') or inst.get('sample_id'),
            'function': base.get('function') or summ.get('function') or inst.get('function'),

            # Base stub + base harness
            'base_paths': base.get('explored_paths', 0),
            'base_instructions': base.get('total_instructions', 0),
            'base_errors': base.get('error_count', 0),
            'base_tests': base.get('generated_tests', 0),

            # Sum stub + base harness
            'sum_paths': summ.get('explored_paths', 0),
            'sum_instructions': summ.get('total_instructions', 0),
            'sum_errors': summ.get('error_count', 0),
            'sum_tests': summ.get('generated_tests', 0),

            # Sum stub + instrumented
            'inst_paths': inst.get('explored_paths', 0),
            'inst_instructions': inst.get('total_instructions', 0),
            'inst_errors': inst.get('error_count', 0),
            'inst_tests': inst.get('generated_tests', 0),

            # Stub依赖信息
            'has_external_deps': summ.get('has_external_deps', False),
            'total_undefined': summ.get('total_undefined', 0),

            # 计算改进率
            'sum_vs_base_paths_improvement': 0,
            'sum_vs_base_instr_improvement': 0,
            'inst_vs_sum_errors_improvement': 0,
        }

        # 计算改进率（避免除零）
        if base.get('explored_paths', 0) > 0:
            comparison['sum_vs_base_paths_improvement'] = \
                (summ.get('explored_paths', 0) - base.get('explored_paths', 0)) / base.get('explored_paths', 1) * 100

        if base.get('total_instructions', 0) > 0:
            comparison['sum_vs_base_instr_improvement'] = \
                (summ.get('total_instructions', 0) - base.get('total_instructions', 0)) / base.get('total_instructions', 1) * 100

        if summ.get('error_count', 0) > 0:
            comparison['inst_vs_sum_errors_improvement'] = \
                (inst.get('error_count', 0) - summ.get('error_count', 0)) / summ.get('error_count', 1) * 100

        comparisons.append(comparison)

    return comparisons

def main():
    # 实验目录
    base_dir = '/home/exp2zsm/harness_generator_v2/test_results/klee_runs_base_stub_base_klee_vul'
    sum_dir = '/home/exp2zsm/harness_generator_v2/test_results/klee_runs_summ_stub_base_klee_vul_146failed'
    inst_dir = '/home/exp2zsm/harness_generator_v2/test_results/klee_runs_instrumented'

    print("开始分析KLEE实验结果...")
    print("=" * 80)

    # 分析三组实验
    print("\n1. 分析 Base Stub + Base Harness...")
    base_results = analyze_experiment(base_dir, 'base_stub_base_harness')
    print(f"   找到 {len(base_results)} 个样本")

    print("\n2. 分析 Sum Stub + Base Harness...")
    sum_results = analyze_experiment(sum_dir, 'sum_stub_base_harness')
    print(f"   找到 {len(sum_results)} 个样本")

    print("\n3. 分析 Sum Stub + Instrumented...")
    inst_results = analyze_experiment(inst_dir, 'sum_stub_instrumented')
    print(f"   找到 {len(inst_results)} 个样本")

    # 对比分析
    print("\n4. 对比分析...")
    comparisons = compare_experiments(base_results, sum_results, inst_results)

    # 保存结果
    output_file = '/home/exp2zsm/klee_experiment_comparison.csv'
    with open(output_file, 'w', newline='') as f:
        if comparisons:
            writer = csv.DictWriter(f, fieldnames=comparisons[0].keys())
            writer.writeheader()
            writer.writerows(comparisons)

    print(f"\n结果已保存到: {output_file}")
    print(f"总共对比了 {len(comparisons)} 个样本")

    # 生成汇总统计
    print("\n" + "=" * 80)
    print("汇总统计:")
    print("=" * 80)

    # 整体统计
    total_samples = len(comparisons)
    with_deps = sum(1 for c in comparisons if c['has_external_deps'])
    without_deps = total_samples - with_deps

    print(f"\n总样本数: {total_samples}")
    print(f"  - 有外部依赖: {with_deps} ({with_deps/total_samples*100:.1f}%)")
    print(f"  - 无外部依赖: {without_deps} ({without_deps/total_samples*100:.1f}%)")

    # Sum stub vs Base stub (所有样本)
    print("\n【Sum Stub vs Base Stub - 所有样本】")
    sum_better_paths = sum(1 for c in comparisons if c['sum_paths'] > c['base_paths'])
    sum_better_instr = sum(1 for c in comparisons if c['sum_instructions'] > c['base_instructions'])
    sum_better_errors = sum(1 for c in comparisons if c['sum_errors'] > c['base_errors'])

    print(f"  路径数提升: {sum_better_paths}/{total_samples} ({sum_better_paths/total_samples*100:.1f}%)")
    print(f"  指令数提升: {sum_better_instr}/{total_samples} ({sum_better_instr/total_samples*100:.1f}%)")
    print(f"  错误检测提升: {sum_better_errors}/{total_samples} ({sum_better_errors/total_samples*100:.1f}%)")

    # Sum stub vs Base stub (仅有外部依赖的样本)
    if with_deps > 0:
        print("\n【Sum Stub vs Base Stub - 仅有外部依赖的样本】")
        deps_comparisons = [c for c in comparisons if c['has_external_deps']]
        deps_better_paths = sum(1 for c in deps_comparisons if c['sum_paths'] > c['base_paths'])
        deps_better_instr = sum(1 for c in deps_comparisons if c['sum_instructions'] > c['base_instructions'])
        deps_better_errors = sum(1 for c in deps_comparisons if c['sum_errors'] > c['base_errors'])

        print(f"  路径数提升: {deps_better_paths}/{with_deps} ({deps_better_paths/with_deps*100:.1f}%)")
        print(f"  指令数提升: {deps_better_instr}/{with_deps} ({deps_better_instr/with_deps*100:.1f}%)")
        print(f"  错误检测提升: {deps_better_errors}/{with_deps} ({deps_better_errors/with_deps*100:.1f}%)")

    # Instrumented vs Sum (assert有效性)
    print("\n【Instrumented vs Sum Stub - Assert有效性】")
    inst_better_errors = sum(1 for c in comparisons if c['inst_errors'] > c['sum_errors'])
    print(f"  错误检测提升: {inst_better_errors}/{total_samples} ({inst_better_errors/total_samples*100:.1f}%)")

    # 找出最显著的案例
    print("\n" + "=" * 80)
    print("最显著的改进案例:")
    print("=" * 80)

    # Sum stub最显著改进
    print("\n【Sum Stub最显著改进 - Top 5】")
    sum_improvements = sorted(comparisons,
                             key=lambda x: x['sum_vs_base_paths_improvement'],
                             reverse=True)[:5]
    for i, case in enumerate(sum_improvements, 1):
        print(f"\n{i}. {case['sample_name']}")
        print(f"   路径数: {case['base_paths']} → {case['sum_paths']} "
              f"(+{case['sum_vs_base_paths_improvement']:.1f}%)")
        print(f"   指令数: {case['base_instructions']} → {case['sum_instructions']} "
              f"(+{case['sum_vs_base_instr_improvement']:.1f}%)")
        print(f"   错误数: {case['base_errors']} → {case['sum_errors']}")
        print(f"   外部依赖: {case['total_undefined']} 个")

    # Instrumented最显著改进
    print("\n【Instrumented最显著改进 - Top 5】")
    inst_improvements = sorted(comparisons,
                              key=lambda x: x['inst_errors'] - x['sum_errors'],
                              reverse=True)[:5]
    for i, case in enumerate(inst_improvements, 1):
        print(f"\n{i}. {case['sample_name']}")
        print(f"   错误数: {case['sum_errors']} → {case['inst_errors']}")
        print(f"   路径数: {case['sum_paths']} → {case['inst_paths']}")

if __name__ == '__main__':
    main()
