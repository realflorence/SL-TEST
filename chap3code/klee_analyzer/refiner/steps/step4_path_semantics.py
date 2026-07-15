"""
Step 4: 路径语义提炼

将控制流路径转换为语义化描述，包括：
1. 控制流节点序列语义化
2. 关键分支条件语义化
3. 路径融合和优先级排序
"""

import logging
from typing import Dict, Any, List, Optional, Tuple
import re

logger = logging.getLogger(__name__)


class PathSemanticsRefiner:
    """Step 4: 路径语义提炼处理器"""

    # 节点类型语义映射
    NODE_TYPE_SEMANTICS = {
        'Entry': '进入',
        'Exit': '退出',
        'Basic_Block': '执行代码块',
        'Function_Call': '调用函数',
        'Condition_Check': '条件检查',
        'Loop_Body': '循环迭代',
        'Error_Location': '触发错误',
    }

    # 分支标签语义映射
    BRANCH_SEMANTICS = {
        'IF_BRANCH_TRUE': '条件为真时',
        'IF_BRANCH_FALSE': '条件为假时',
        'LOOP_ITERATION': '循环执行',
        'FUNCTION_CALL': '函数调用',
        'ERROR_PATH': '错误路径',
    }

    def __init__(self):
        pass

    def _semanticize_node(self, node: Dict[str, Any]) -> str:
        """将控制流节点转换为语义描述"""
        node_type = node.get('type', '')
        function = node.get('function', '')
        line_range = node.get('line_range', '')
        source_file = node.get('source_file', '')
        tags = node.get('tags', [])

        # 基础语义
        semantic_type = self.NODE_TYPE_SEMANTICS.get(node_type, node_type)

        # 构造描述
        parts = [semantic_type]

        # 添加函数信息
        if function:
            parts.append(f"函数{function}")

        # 添加位置信息
        if line_range:
            # 提取文件名
            if source_file:
                filename = source_file.split('/')[-1] if '/' in source_file else source_file
                parts.append(f"({filename}:{line_range})")
            else:
                parts.append(f"(行{line_range})")

        # 添加标签语义
        for tag in tags:
            if tag in self.BRANCH_SEMANTICS:
                parts.append(f"[{self.BRANCH_SEMANTICS[tag]}]")

        return " ".join(parts)

    def _extract_key_branches(self, nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """提取关键分支条件"""
        branches = []

        for node in nodes:
            node_type = node.get('type', '')
            has_fork = node.get('has_fork', False)

            if node_type == 'Condition_Check' and has_fork:
                # 这是一个分支点
                branches.append({
                    'node': node,
                    'condition': f"在{node.get('function', '未知函数')}的第{node.get('line_range', '?')}行进行条件判断",
                    'semantic': self._semanticize_condition(node),
                    'taken': True  # 默认为真（实际路径）
                })

        return branches

    def _semanticize_condition(self, node: Dict[str, Any]) -> str:
        """将条件节点转换为自然语言描述"""
        function = node.get('function', '')
        line_range = node.get('line_range', '')
        tags = node.get('tags', [])

        # 根据标签推断条件方向
        if 'IF_BRANCH_TRUE' in tags:
            direction = "条件为真"
        elif 'IF_BRANCH_FALSE' in tags:
            direction = "条件为假"
        else:
            direction = "条件检查"

        return f"在{function}函数第{line_range}行，{direction}"

    def _calculate_risk_score(self, node_sequence: List[Dict[str, Any]]) -> float:
        """计算路径风险分数（0-10）"""
        score = 0.0

        # 基础分数：有错误位置 = 高风险
        has_error = any(node.get('type') == 'Error_Location' for node in node_sequence)
        if has_error:
            score += 8.0

        # 循环复杂度：循环迭代次数高 = 风险
        loop_nodes = [node for node in node_sequence if node.get('type') == 'Loop_Body']
        if loop_nodes:
            avg_exec_count = sum(node.get('exec_count', 0) for node in loop_nodes) / len(loop_nodes)
            if avg_exec_count > 100:
                score += 1.0
            elif avg_exec_count > 50:
                score += 0.5

        # 分支复杂度：多个分支点 = 复杂
        branch_nodes = [node for node in node_sequence if node.get('has_fork', False)]
        if len(branch_nodes) > 5:
            score += 1.0
        elif len(branch_nodes) > 3:
            score += 0.5

        return min(score, 10.0)

    def _calculate_coverage_score(self, node_sequence: List[Dict[str, Any]]) -> float:
        """计算路径覆盖度分数（0-1）"""
        if not node_sequence:
            return 0.0

        # 简单启发式：节点数越多，覆盖度越高
        # 这里需要根据实际情况调整
        unique_functions = set(node.get('function', '') for node in node_sequence if node.get('function'))

        # 覆盖的唯一函数数量
        coverage = len(unique_functions) / max(len(node_sequence), 1)

        return min(coverage, 1.0)

    def process(self, data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """
        处理constraints_simplified.json，提炼路径语义

        Args:
            data: constraints_simplified.json内容

        Returns:
            path_semantics.json内容
        """
        logger.info("开始路径语义提炼...")

        control_flow = data.get('control_flow_path', {})
        test_cases = data.get('test_cases', [])

        # 处理控制流
        if control_flow and 'nodes' in control_flow:
            nodes = control_flow['nodes']
            logger.info(f"  处理 {len(nodes)} 个控制流节点...")

            # 生成语义化节点序列
            semantic_nodes = []
            for node in nodes:
                semantic = self._semanticize_node(node)
                semantic_nodes.append({
                    **node,
                    'semantic_description': semantic,
                    'importance': 'high' if node.get('type') == 'Error_Location' else 'medium'
                })

            # 提取关键分支
            key_branches = self._extract_key_branches(nodes)

            # 计算风险和覆盖度
            risk_score = self._calculate_risk_score(nodes)
            coverage_score = self._calculate_coverage_score(nodes)

            execution_path = {
                'node_sequence': semantic_nodes,
                'key_branches': key_branches,
                'risk_score': risk_score,
                'coverage_score': coverage_score,
                'num_nodes': len(semantic_nodes),
                'num_branches': len(key_branches)
            }

            logger.info(f"  ✓ 语义化 {len(semantic_nodes)} 个节点")
            logger.info(f"  ✓ 识别 {len(key_branches)} 个关键分支")
            logger.info(f"  ✓ 风险分数: {risk_score:.1f}/10")
            logger.info(f"  ✓ 覆盖分数: {coverage_score:.2f}")
        else:
            execution_path = None
            logger.warning("  未找到控制流信息")

        # 处理测试用例（为每个test case添加路径信息）
        processed_test_cases = []
        for tc in test_cases:
            test_id = tc.get('test_id', 'unknown')

            # 复制测试用例数据
            processed_tc = {**tc}

            # 如果有execution_path，添加到test case
            if execution_path:
                processed_tc['execution_path'] = execution_path

            processed_test_cases.append(processed_tc)

        # 路径排序（基于风险分数）
        path_ranking = []
        for tc in processed_test_cases:
            if 'execution_path' in tc:
                path_ranking.append({
                    'test_id': tc['test_id'],
                    'risk_score': tc['execution_path'].get('risk_score', 0.0),
                    'coverage_score': tc['execution_path'].get('coverage_score', 0.0)
                })

        # 按风险分数降序排序
        path_ranking.sort(key=lambda x: (-x['risk_score'], -x['coverage_score']))

        logger.info(f"📊 路径语义提炼统计:")
        logger.info(f"   测试用例数: {len(processed_test_cases)}")
        logger.info(f"   路径排序: {[pr['test_id'] for pr in path_ranking]}")

        # 构造输出
        result = {
            'path_semantics_summary': {
                'total_test_cases': len(processed_test_cases),
                'execution_path_available': execution_path is not None,
                'top_risk_test': path_ranking[0]['test_id'] if path_ranking else None,
                'top_risk_score': path_ranking[0]['risk_score'] if path_ranking else 0.0
            },
            'test_cases': processed_test_cases,
            'path_ranking': path_ranking,
            'metadata': data.get('metadata', {}),
            'control_flow_path': control_flow,
            'filtering_summary': data.get('filtering_summary', {}),
            'redundancy_summary': data.get('redundancy_summary', {}),
            'simplification_summary': data.get('simplification_summary', {})
        }

        logger.info("✅ Step 4完成：路径语义提炼")
        return result


if __name__ == '__main__':
    # 测试代码
    import json
    import sys

    if len(sys.argv) < 2:
        print("用法: python3 step4_path_semantics.py <constraints_simplified.json>")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    processor = PathSemanticsRefiner()
    result = processor.process(data)

    print(json.dumps(result, indent=2, ensure_ascii=False))
