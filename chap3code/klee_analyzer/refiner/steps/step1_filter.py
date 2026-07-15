"""
Step 1: 目标函数过滤器

从extracted_data.json中过滤出目标函数相关的控制流节点，
移除KLEE/uClibc运行时开销。
"""

import logging
from typing import Dict, Any, List, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class TargetFunctionFilter:
    """目标函数过滤器"""

    # 运行时函数黑名单（KLEE/libc基础设施）
    RUNTIME_PATTERNS = [
        '__uClibc_', '__klee_', 'klee_init', '__concretize',
        '__get_sym_', '__get_file', '__fd_', '__user_main',
        '__h_errno', '_locale_', 'init_cur_collate', '_stdio_init',
        'memcpy', 'mempcpy', 'strlen', 'isatty', 'stat64', 'ioctl',
        'mkdir', 'tcgetattr', '__streq', '__add_arg',
        'klee.ctor_stub', '__locale_mbrtowc', '__init_stonesoup',
    ]

    def __init__(self):
        pass

    def _is_runtime_function(self, func_name: str) -> bool:
        """判断是否为运行时函数"""
        if not func_name:
            return True
        return any(pattern in func_name for pattern in self.RUNTIME_PATTERNS)

    def _extract_target_function_from_error(self, data: Dict[str, Any]) -> Optional[str]:
        """从错误堆栈中提取目标函数"""
        test_cases = data.get('test_cases', [])
        for tc in test_cases:
            error_info = tc.get('error_info')
            if not error_info:
                continue

            stack = error_info.get('stack', [])
            if not stack:
                continue

            # 取调用栈顶部（最接近错误的函数）
            top_frame = stack[0]
            func = top_frame.get('function', '')

            # 跳过运行时函数
            if not self._is_runtime_function(func):
                logger.info(f"从错误堆栈提取目标函数: {func}")
                return func

            # 如果栈顶是运行时函数，尝试栈中第二个
            if len(stack) > 1:
                second_frame = stack[1]
                func = second_frame.get('function', '')
                if not self._is_runtime_function(func):
                    logger.info(f"从错误堆栈提取目标函数: {func}")
                    return func

        return None

    def _filter_control_flow_nodes(self,
                                   nodes: List[Dict[str, Any]],
                                   target_function: Optional[str]) -> List[Dict[str, Any]]:
        """过滤控制流节点"""
        filtered_nodes = []

        for node in nodes:
            func = node.get('function', '')
            node_type = node.get('type', '')
            source_file = node.get('source_file', '')

            # 保留策略1: 目标函数节点
            if target_function and target_function in func:
                filtered_nodes.append(node)
                continue

            # 保留策略2: 错误位置节点
            if node_type == 'Error_Location':
                filtered_nodes.append(node)
                continue

            # 保留策略3: 测试harness中的关键节点（非循环体）
            if 'harness.c' in source_file and node_type != 'Loop_Body':
                filtered_nodes.append(node)
                continue

            # 保留策略4: 非运行时函数的关键节点
            if not self._is_runtime_function(func):
                # 排除过于通用的节点类型
                if node_type not in ['Loop_Body'] or 'datasets/' in source_file:
                    filtered_nodes.append(node)
                    continue

        return filtered_nodes

    def process(self, data: Dict[str, Any], target_function: Optional[str] = None, **kwargs) -> Dict[str, Any]:
        """
        处理extracted_data.json，过滤出目标函数相关信息

        Args:
            data: extracted_data.json内容
            target_function: 目标函数名（可选，将尝试自动推断）

        Returns:
            filtered_data.json内容
        """
        logger.info("开始过滤目标函数相关信息...")

        # 如果未指定目标函数，尝试从错误堆栈提取
        if not target_function:
            target_function = self._extract_target_function_from_error(data)

        if not target_function:
            logger.warning("⚠️  无法确定目标函数，将使用默认过滤策略（保留所有非运行时函数）")
        else:
            logger.info(f"🎯 目标函数: {target_function}")

        # 过滤控制流
        cf_path = data.get('control_flow_path', {})
        if cf_path and 'nodes' in cf_path:
            original_nodes = cf_path['nodes']
            filtered_nodes = self._filter_control_flow_nodes(original_nodes, target_function)

            # 计算统计信息
            original_count = len(original_nodes)
            filtered_count = len(filtered_nodes)
            overhead_removed = (1 - filtered_count / original_count) * 100 if original_count > 0 else 0

            logger.info(f"📊 控制流节点统计:")
            logger.info(f"   原始节点数: {original_count}")
            logger.info(f"   过滤后节点数: {filtered_count}")
            logger.info(f"   运行时开销移除: {overhead_removed:.1f}%")

            # 更新控制流信息
            cf_path['nodes'] = filtered_nodes
            cf_path['num_nodes'] = filtered_count
            cf_path['num_nodes_original'] = original_count
            cf_path['path_summary'] = f"Filtered to show {target_function or 'non-runtime'} execution path"

        # 构造输出
        result = {
            'filtering_summary': {
                'target_function': target_function or 'auto-detected',
                'original_nodes': cf_path.get('num_nodes_original', 0) if cf_path else 0,
                'filtered_nodes': cf_path.get('num_nodes', 0) if cf_path else 0,
                'runtime_overhead_removed': overhead_removed if cf_path else 0.0
            },
            'metadata': data.get('metadata', {}),
            'test_cases': data.get('test_cases', []),
            'control_flow_path': cf_path
        }

        logger.info("✅ Step 1完成：目标函数过滤")
        return result


if __name__ == '__main__':
    # 测试代码
    import json
    import sys

    if len(sys.argv) < 2:
        print("用法: python3 step1_filter.py <extracted_data.json> [target_function]")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    target_func = sys.argv[2] if len(sys.argv) > 2 else None

    filter_obj = TargetFunctionFilter()
    result = filter_obj.process(data, target_function=target_func)

    print(json.dumps(result, indent=2, ensure_ascii=False))
