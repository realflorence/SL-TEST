"""
Step 3: 约束简化

使用Z3进行约束简化，包括：
1. 基础简化: Z3 simplify() 代数化简
2. 高级简化: 模式识别和逻辑合并
   - 冗余比较消除
   - 集合表示
   - 范围检测
"""

import logging
from typing import Dict, Any, List
import sys
from pathlib import Path

# Import existing simplifiers
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from refiner.analyzers.constraint_simplifier import ConstraintSimplifier as BaseSimplifier
from refiner.analyzers.advanced_simplifier import AdvancedConstraintSimplifier
from refiner.utils.constraint_deserializer import dict_to_kquery, dict_to_constraint
from extractor.models.constraint import KQuery, Query

logger = logging.getLogger(__name__)


class ConstraintSimplifier:
    """Step 3: 约束简化处理器"""

    def __init__(self, timeout_ms: int = 5000):
        self.basic_simplifier = BaseSimplifier()
        self.advanced_simplifier = AdvancedConstraintSimplifier(timeout_ms=timeout_ms)

    def process(self, data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """
        处理constraints_cleaned.json，简化约束

        Args:
            data: constraints_cleaned.json内容

        Returns:
            constraints_simplified.json内容
        """
        logger.info("开始约束简化...")

        test_cases = data.get('test_cases', [])
        processed_test_cases = []

        total_original_complexity = 0
        total_simplified_complexity = 0
        total_patterns_found = 0

        for tc in test_cases:
            test_id = tc.get('test_id', 'unknown')
            cleaned_constraints = tc.get('cleaned_constraints', [])

            if not cleaned_constraints:
                logger.info(f"  [{test_id}] 无约束，跳过")
                processed_test_cases.append({
                    'test_id': test_id,
                    'cleaned_constraints': [],
                    'simplified_constraints': [],
                    'advanced_patterns': [],
                    'stats': {
                        'original_count': 0,
                        'simplified_count': 0,
                        'complexity_before': 0,
                        'complexity_after': 0,
                        'reduction_percent': 0.0,
                        'patterns_found': 0
                    }
                })
                continue

            logger.info(f"  [{test_id}] 简化 {len(cleaned_constraints)} 个约束...")

            try:
                # 从Step 2的输出构造完整的KQuery对象
                # Step 2应该保存了constraints_data（完整的KQuery结构）
                constraints_data = tc.get('constraints_data', {})

                if constraints_data:
                    # 使用constraints_data构造KQuery，但替换为cleaned_constraints
                    arrays = constraints_data.get('arrays', [])
                    named_exprs = constraints_data.get('named_exprs', {})
                    result_expr = constraints_data.get('query', {}).get('result', {"type": "BoolLiteral", "value": True})

                    # 先反序列化named_exprs（它们可能被约束引用）
                    from refiner.utils.constraint_deserializer import dict_to_array_decl
                    arrays_objs = [dict_to_array_decl(a) for a in arrays]
                    named_exprs_objs = {}
                    for name, expr_dict in named_exprs.items():
                        try:
                            named_exprs_objs[name] = dict_to_constraint(expr_dict)
                        except Exception as e:
                            logger.warning(f"  [{test_id}] 命名表达式 {name} 反序列化失败: {e}")

                    # 然后反序列化cleaned_constraints
                    cleaned_constraint_objs = [dict_to_constraint(c) for c in cleaned_constraints]
                    result_obj = dict_to_constraint(result_expr)

                    kquery = KQuery(
                        arrays=arrays_objs,
                        query=Query(constraints=cleaned_constraint_objs, result=result_obj),
                        named_exprs=named_exprs_objs
                    )

                    # 使用Z3简化
                    simplified_result = self.basic_simplifier.simplify_kquery(kquery)

                    # 尝试将Z3简化结果转回KLEE AST格式
                    from refiner.utils.z3_to_klee import Z3ToKLEEConverter
                    converter = Z3ToKLEEConverter()

                    simplified_constraints = []
                    for i, z3_expr in enumerate(simplified_result.simplified_constraints):
                        klee_constraint = converter.convert(z3_expr)
                        if klee_constraint:
                            # 转换成功，使用简化后的约束
                            simplified_constraints.append(klee_constraint)
                        else:
                            # 转换失败，保留原始约束
                            simplified_constraints.append(cleaned_constraints[i])

                    # 获取转换统计
                    conv_stats = converter.get_stats()
                    logger.info(f"  [{test_id}] Z3转换: {conv_stats['successful']}/{conv_stats['total_conversions']} "
                               f"成功 ({conv_stats['success_rate']})")

                    # 使用Z3的复杂度统计
                    complexity_before = simplified_result.original_complexity
                    complexity_after = simplified_result.simplified_complexity
                    reduction_pct = simplified_result.size_reduction_percent

                    stats = {
                        'original_count': len(cleaned_constraints),
                        'simplified_count': len(simplified_constraints),
                        'complexity_before': complexity_before,
                        'complexity_after': complexity_after,
                        'reduction_percent': reduction_pct,
                        'patterns_found': 0,
                        'z3_simplification_time_ms': simplified_result.simplification_time_ms,
                        'z3_conversion_success_rate': conv_stats['success_rate'],
                        'z3_conversion_successful': conv_stats['successful'],
                        'z3_conversion_failed': conv_stats['failed']
                    }
                else:
                    # 退化处理：无constraints_data，直接复制
                    logger.warning(f"  [{test_id}] 缺少constraints_data，跳过简化")
                    simplified_constraints = cleaned_constraints
                    stats = {
                        'original_count': len(cleaned_constraints),
                        'simplified_count': len(simplified_constraints),
                        'complexity_before': sum(len(str(c)) for c in cleaned_constraints),
                        'complexity_after': sum(len(str(c)) for c in simplified_constraints),
                        'reduction_percent': 0.0,
                        'patterns_found': 0
                    }

                total_original_complexity += stats['complexity_before']
                total_simplified_complexity += stats['complexity_after']
                total_patterns_found += stats['patterns_found']

                logger.info(f"  [{test_id}] 完成: 复杂度 {stats['complexity_before']} → {stats['complexity_after']} "
                           f"({stats['reduction_percent']:.1f}% 减少), 发现 {stats['patterns_found']} 个模式")

                processed_test_cases.append({
                    'test_id': test_id,
                    'cleaned_constraints': cleaned_constraints,
                    'simplified_constraints': simplified_constraints,
                    'advanced_patterns': [],
                    'stats': stats
                })

            except Exception as e:
                logger.warning(f"  [{test_id}] 简化失败: {e}")
                # 保留cleaned约束
                processed_test_cases.append({
                    'test_id': test_id,
                    'cleaned_constraints': cleaned_constraints,
                    'simplified_constraints': cleaned_constraints,
                    'advanced_patterns': [],
                    'stats': {
                        'original_count': len(cleaned_constraints),
                        'simplified_count': len(cleaned_constraints),
                        'complexity_before': 0,
                        'complexity_after': 0,
                        'reduction_percent': 0.0,
                        'patterns_found': 0,
                        'error': str(e)
                    }
                })

        # 全局统计
        reduction_pct = (1 - total_simplified_complexity / total_original_complexity) * 100 if total_original_complexity > 0 else 0

        logger.info(f"📊 约束简化统计:")
        logger.info(f"   总复杂度: {total_original_complexity} → {total_simplified_complexity}")
        logger.info(f"   复杂度减少: {reduction_pct:.1f}%")
        logger.info(f"   发现模式总数: {total_patterns_found}")

        # 构造输出
        result = {
            'simplification_summary': {
                'total_complexity_before': total_original_complexity,
                'total_complexity_after': total_simplified_complexity,
                'complexity_reduction_percent': reduction_pct,
                'total_patterns_found': total_patterns_found
            },
            'test_cases': processed_test_cases,
            'metadata': data.get('metadata', {}),
            'control_flow_path': data.get('control_flow_path', {}),
            'filtering_summary': data.get('filtering_summary', {}),
            'redundancy_summary': data.get('redundancy_summary', {})
        }

        logger.info("✅ Step 3完成：约束简化")
        return result


if __name__ == '__main__':
    # 测试代码
    import json

    if len(sys.argv) < 2:
        print("用法: python3 step3_simplify.py <constraints_cleaned.json>")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    processor = ConstraintSimplifier()
    result = processor.process(data)

    print(json.dumps(result, indent=2, ensure_ascii=False))
