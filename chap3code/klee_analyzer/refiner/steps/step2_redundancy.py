"""
Step 2: 冗余约束剔除

使用Z3检测并移除冗余约束：
- 恒真约束 (tautologies)
- 恒假约束 (contradictions)
- 隐含约束 (implied)
"""

import logging
from typing import Dict, Any, List
import sys
from pathlib import Path

# Import existing redundancy eliminator
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from refiner.analyzers.redundancy_eliminator import RedundancyEliminator as BaseEliminator, RedundancyAnalysisResult
from extractor.models.constraint import KQuery
from refiner.utils.constraint_deserializer import dict_to_kquery

logger = logging.getLogger(__name__)


class RedundancyEliminator:
    """Step 2: 冗余约束剔除处理器"""

    def __init__(self, timeout_ms: int = 10000):
        self.eliminator = BaseEliminator(timeout_ms=timeout_ms)

    def process(self, data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """
        处理filtered_data.json，剔除冗余约束

        Args:
            data: filtered_data.json内容

        Returns:
            constraints_cleaned.json内容
        """
        logger.info("开始冗余约束剔除...")

        test_cases = data.get('test_cases', [])
        processed_test_cases = []

        total_original = 0
        total_cleaned = 0
        total_tautologies = 0
        total_contradictions = 0
        total_implied = 0

        for tc in test_cases:
            test_id = tc.get('test_id', 'unknown')
            constraints_data = tc.get('constraints', {})

            # 检查是否有有效约束
            query = constraints_data.get('query', {})
            original_constraints = query.get('constraints', [])

            if not original_constraints:
                logger.info(f"  [{test_id}] 无约束，跳过")
                processed_test_cases.append({
                    'test_id': test_id,
                    'original_constraints': [],
                    'cleaned_constraints': [],
                    'removed_constraints': [],
                    'stats': {
                        'original_count': 0,
                        'cleaned_count': 0,
                        'removed_tautology': 0,
                        'removed_contradiction': 0,
                        'removed_implied': 0
                    }
                })
                continue

            logger.info(f"  [{test_id}] 分析 {len(original_constraints)} 个约束...")

            # 构造KQuery对象（从dict反序列化）
            try:
                kquery = dict_to_kquery(constraints_data)
            except Exception as e:
                logger.warning(f"  [{test_id}] KQuery反序列化失败: {e}")
                # 保留原始约束
                processed_test_cases.append({
                    'test_id': test_id,
                    'original_constraints': original_constraints,
                    'cleaned_constraints': original_constraints,
                    'removed_constraints': [],
                    'stats': {
                        'original_count': len(original_constraints),
                        'cleaned_count': len(original_constraints),
                        'removed_tautology': 0,
                        'removed_contradiction': 0,
                        'removed_implied': 0,
                        'error': f"Deserialization failed: {e}"
                    }
                })
                continue

            # 分析冗余
            try:
                analysis = self.eliminator.analyze_kquery(kquery)

                # 构造cleaned constraints
                cleaned_constraints = [original_constraints[i] for i in analysis.simplified_indices]

                # 构造removed constraints列表
                removed = []
                for idx in analysis.tautologies:
                    removed.append({
                        'constraint': original_constraints[idx],
                        'reason': 'tautology'
                    })
                for idx in analysis.contradictions:
                    removed.append({
                        'constraint': original_constraints[idx],
                        'reason': 'contradiction'
                    })
                for idx in analysis.implied:
                    removed.append({
                        'constraint': original_constraints[idx],
                        'reason': 'implied'
                    })

                # 统计信息
                stats = {
                    'original_count': len(original_constraints),
                    'cleaned_count': len(cleaned_constraints),
                    'removed_tautology': len(analysis.tautologies),
                    'removed_contradiction': len(analysis.contradictions),
                    'removed_implied': len(analysis.implied),
                    'analysis_time_ms': analysis.analysis_time_ms
                }

                total_original += stats['original_count']
                total_cleaned += stats['cleaned_count']
                total_tautologies += stats['removed_tautology']
                total_contradictions += stats['removed_contradiction']
                total_implied += stats['removed_implied']

                logger.info(f"  [{test_id}] 完成: {stats['original_count']} → {stats['cleaned_count']} "
                           f"(移除 {stats['removed_tautology']}恒真 + {stats['removed_contradiction']}恒假 + "
                           f"{stats['removed_implied']}隐含)")

                processed_test_cases.append({
                    'test_id': test_id,
                    'constraints_data': constraints_data,  # 保留完整的KQuery结构
                    'original_constraints': original_constraints,
                    'cleaned_constraints': cleaned_constraints,
                    'removed_constraints': removed,
                    'stats': stats
                })

            except Exception as e:
                logger.warning(f"  [{test_id}] 分析失败: {e}")
                # 保留原始约束
                processed_test_cases.append({
                    'test_id': test_id,
                    'original_constraints': original_constraints,
                    'cleaned_constraints': original_constraints,
                    'removed_constraints': [],
                    'stats': {
                        'original_count': len(original_constraints),
                        'cleaned_count': len(original_constraints),
                        'removed_tautology': 0,
                        'removed_contradiction': 0,
                        'removed_implied': 0,
                        'error': str(e)
                    }
                })

        # 全局统计
        reduction_pct = (1 - total_cleaned / total_original) * 100 if total_original > 0 else 0

        logger.info(f"📊 冗余约束剔除统计:")
        logger.info(f"   总约束数: {total_original}")
        logger.info(f"   保留约束数: {total_cleaned}")
        logger.info(f"   移除恒真: {total_tautologies}")
        logger.info(f"   移除恒假: {total_contradictions}")
        logger.info(f"   移除隐含: {total_implied}")
        logger.info(f"   约束减少: {reduction_pct:.1f}%")

        # 构造输出
        result = {
            'redundancy_summary': {
                'total_original_constraints': total_original,
                'total_cleaned_constraints': total_cleaned,
                'total_removed_tautologies': total_tautologies,
                'total_removed_contradictions': total_contradictions,
                'total_removed_implied': total_implied,
                'reduction_percent': reduction_pct
            },
            'test_cases': processed_test_cases,
            'metadata': data.get('metadata', {}),
            'control_flow_path': data.get('control_flow_path', {}),
            'filtering_summary': data.get('filtering_summary', {})
        }

        logger.info("✅ Step 2完成：冗余约束剔除")
        return result


if __name__ == '__main__':
    # 测试代码
    import json

    if len(sys.argv) < 2:
        print("用法: python3 step2_redundancy.py <filtered_data.json>")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    processor = RedundancyEliminator()
    result = processor.process(data)

    print(json.dumps(result, indent=2, ensure_ascii=False))
