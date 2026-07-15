"""
提示词构建器
负责将源代码和KLEE数据组装成最终的提示词文件
"""

import json
import yaml
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)


class PromptBuilder:
    """提示词构建器"""

    def __init__(self, config: dict):
        self.config = config
        self.logger = logging.getLogger(__name__)

        # 加载模板
        templates_dir = Path(__file__).parent.parent / 'templates'

        with open(templates_dir / 'role_definitions.yaml', 'r', encoding='utf-8') as f:
            self.roles = yaml.safe_load(f)

        with open(templates_dir / 'task_instructions.yaml', 'r', encoding='utf-8') as f:
            self.tasks = yaml.safe_load(f)

        logger.info("提示词构建器初始化完成")

    def build_prompt(self,
                     version: str,
                     source_code: str,
                     klee_data: Dict[str, Any],
                     config: Dict[str, Any],
                     line_mapping: Dict = None) -> str:
        """
        构建提示词

        Args:
            version: 版本（step01, step23, step4, step5）
            source_code: 函数源代码
            klee_data: KLEE分析数据（对应版本的JSON）
            config: 提示词配置（来自config.yaml）
            line_mapping: 清洗行号与原始行号的映射
        """
        # 1. 获取角色定义
        role_key = config.get('role', 'klee_analyst_basic')
        role_definition = self.roles.get(role_key, '')

        # 2. 获取任务说明
        task_key = config.get('task', 'analyze_klee_basic')
        task_instruction = self.tasks.get(task_key, '')

        # 3. 构建原始行号→清洗行号的转换表
        self._o2c = {}
        if line_mapping and line_mapping.get('orig_to_clean'):
            o2c = line_mapping['orig_to_clean']
            self._o2c = {int(k): int(v) for k, v in o2c.items()}

        # 4. 格式化KLEE数据为可读文本
        klee_data_text = self._format_klee_data(klee_data)

        # 5. 给源代码加行号
        numbered = "\n".join(f"{i+1}: {line}" for i, line in enumerate(source_code.splitlines()))

        # 6. 组装提示词
        prompt = f"""# 角色定义

{role_definition}

# 任务说明

{task_instruction}

# 函数源代码（带行号）

```c
{numbered}
```
"""
        # 仅当有KLEE数据时才添加该段
        if klee_data_text.strip():
            prompt += f"""
# KLEE符号执行分析结果

{klee_data_text}
"""

        prompt += "\n# 请开始分析\n"

        return prompt

    def _map_line(self, orig_line) -> str:
        """将原始行号转为清洗代码行号。无法映射时返回原值。"""
        if not self._o2c:
            return str(orig_line)
        try:
            n = int(orig_line)
            if n in self._o2c:
                return str(self._o2c[n])
        except (ValueError, TypeError):
            pass
        return str(orig_line)

    def _map_line_range(self, line_range: str) -> str:
        """将 '459-470' 格式的原始行号范围转为清洗代码行号范围。"""
        if not self._o2c or not line_range or line_range == 'unknown':
            return line_range
        parts = line_range.split('-')
        mapped = []
        for p in parts:
            p = p.strip()
            try:
                n = int(p)
                if n in self._o2c:
                    mapped.append(str(self._o2c[n]))
                else:
                    # 找最近的映射行
                    mapped.append(str(p))
            except ValueError:
                mapped.append(p)
        return '-'.join(mapped)

    def _format_klee_data(self, data: Dict[str, Any]) -> str:
        """格式化KLEE数据为可读文本（精简高密度）"""
        lines = []

        # Metadata — 只保留关键统计
        if 'metadata' in data:
            stats = data['metadata'].get('statistics', {})
            if stats:
                lines.append(f"## 符号执行概要")
                lines.append(f"  探索路径数: {stats.get('explored_paths', 0)}, "
                             f"生成测试: {stats.get('generated_tests', 0)}, "
                             f"总指令: {stats.get('total_instructions', 0)}")

        # Test cases — 符号变量 + 错误信息
        if 'test_cases' in data:
            test_cases = data['test_cases']
            lines.append(f"\n## 测试用例 (共{len(test_cases)}个)")
            for i, tc in enumerate(test_cases):
                parts = [f"### {tc.get('test_id', 'unknown')}"]

                if 'symbolic_objects' in tc:
                    objs = tc['symbolic_objects']
                    obj_strs = [f"{obj.get('name')}({obj.get('size')}B)" for obj in objs]
                    parts.append(f"符号变量: {', '.join(obj_strs)}")

                if tc.get('error_info'):
                    err = tc['error_info']
                    parts.append(f"错误: {err.get('error_type')}")
                    for frame in err.get('stack', []):
                        fl = frame.get('line')
                        if fl and self._o2c.get(int(fl) if str(fl).isdigit() else 0):
                            parts.append(f"触发位置: 第{self._map_line(fl)}行")
                            break

                lines.append('\n'.join(parts))

        # Filtering — 一行摘要
        if 'filtering_summary' in data:
            fs = data['filtering_summary']
            lines.append(f"\n过滤: {fs.get('original_nodes',0)}→{fs.get('filtered_nodes',0)}节点 "
                         f"(去除{fs.get('runtime_overhead_removed',0):.0f}%运行时开销)")

        # Control flow — 紧凑展示
        if 'control_flow_path' in data:
            cf = data['control_flow_path']
            nodes = cf.get('nodes', [])
            lines.append(f"\n## 控制流路径 ({len(nodes)}个节点)")
            for node in nodes:
                lr = self._map_line_range(node.get('line_range', ''))
                tags = ','.join(node.get('tags', []))
                lines.append(f"  {node.get('type')} {node.get('function')} 行{lr} [{tags}]")

        # Simplified constraints — 有NL时跳过AST，只显示统计
        has_nl = 'nl_summary' in data
        if 'simplification_summary' in data:
            ss = data['simplification_summary']
            lines.append(f"\n## 约束简化")
            lines.append(f"  复杂度: {ss.get('total_complexity_before',0)}→{ss.get('total_complexity_after',0)} "
                         f"(降低{ss.get('complexity_reduction_percent',0):.1f}%)")

        # AST约束 — 仅在没有NL约束时展示
        if not has_nl and 'test_cases' in data:
            for tc in data['test_cases']:
                if 'simplified_constraints' in tc:
                    constraints = tc['simplified_constraints']
                    lines.append(f"\n约束条件 (共{len(constraints)}个, 显示前15个):")
                    for i, constraint in enumerate(constraints[:15], 1):
                        lines.append(f"  {i}. {self._format_constraint_compact(constraint)}")
                    if len(constraints) > 15:
                        lines.append(f"  ... (还有{len(constraints)-15}个)")
                    break

        # Execution paths
        if 'path_semantics_summary' in data:
            lines.append(f"\n## 执行路径分析")

            if 'test_cases' in data:
                for tc in data['test_cases']:
                    if 'execution_path' in tc:
                        ep = tc['execution_path']
                        lines.append(f"  覆盖度: {ep.get('coverage_score', 0):.2f}")

                        key_branches = ep.get('key_branches', [])
                        if key_branches:
                            lines.append(f"\n关键分支:")
                            for i, branch in enumerate(key_branches[:5], 1):
                                bn = branch.get('node', {})
                                func = bn.get('function', '?')
                                lr = self._map_line_range(bn.get('line_range', ''))
                                taken = '真' if branch.get('taken') else '假'
                                lines.append(f"  {i}. {func} 第{lr}行 条件={taken}")

                        node_seq = ep.get('node_sequence', [])
                        if node_seq:
                            lines.append(f"\n路径节点:")
                            displayed = 0
                            for node in node_seq:
                                if displayed >= 10:
                                    break
                                ntype = node.get('type', '')
                                func = node.get('function', '')
                                lr = self._map_line_range(node.get('line_range', ''))
                                tags = ','.join(node.get('tags', []))
                                if node.get('importance') in ('high', 'medium') or ntype == 'Error_Location':
                                    lines.append(f"  {'[!]' if node.get('importance')=='high' or ntype=='Error_Location' else '[*]'} "
                                                 f"{ntype} {func} 行{lr} [{tags}]")
                                    displayed += 1
                        break

        # Natural language constraints — 最高信息密度的约束表示
        if 'nl_summary' in data:
            nl_sum = data['nl_summary']
            lines.append(f"\n## 约束条件 (自然语言, 共{nl_sum.get('total_constraints', 0)}个)")

            # 变量映射
            if 'variable_mapping' in data:
                vm = data['variable_mapping']
                if vm:
                    lines.append(f"\n变量映射:")
                    for var_name, var_info in list(vm.items())[:10]:
                        lines.append(f"  {var_name}: {var_info}")

            if 'test_cases' in data:
                for tc in data['test_cases']:
                    if 'constraints_nl' in tc:
                        constraints_nl = tc['constraints_nl']
                        lines.append(f"\n约束 (显示前15个):")
                        for c in constraints_nl[:15]:
                            lines.append(f"  - {c.get('natural_language', '')}")
                        if len(constraints_nl) > 15:
                            lines.append(f"  ... (还有{len(constraints_nl)-15}个)")
                        break

        return '\n'.join(lines)

    def _format_constraint_compact(self, constraint: Dict[str, Any]) -> str:
        """
        将约束AST格式化为紧凑的可读形式

        Args:
            constraint: 约束字典（AST格式）

        Returns:
            紧凑的字符串表示
        """
        if not isinstance(constraint, dict):
            return str(constraint)

        ctype = constraint.get('type', '')

        # Literal值
        if ctype == 'Literal':
            return str(constraint.get('value', '?'))

        # Bool字面量
        if ctype == 'BoolLiteral':
            return 'true' if constraint.get('value') else 'false'

        # 表达式引用 (N0, N1等)
        if ctype == 'ExprRef':
            return constraint.get('ref_name', '?')

        # 数组引用
        if ctype == 'ArrayRef':
            return constraint.get('name', '?')

        # 二元操作
        if ctype == 'BinaryOp':
            op = constraint.get('op', '?')
            left = self._format_constraint_compact(constraint.get('left', {}))
            right = self._format_constraint_compact(constraint.get('right', {}))
            return f"({op} {left} {right})"

        # 一元操作
        if ctype == 'UnaryOp':
            op = constraint.get('op', '?')
            operand = self._format_constraint_compact(constraint.get('operand', {}))
            return f"({op} {operand})"

        # Read操作
        if ctype == 'Read':
            array = constraint.get('array', '?')
            offset = self._format_constraint_compact(constraint.get('offset', {}))
            return f"(Read {array}[{offset}])"

        # ReadLSB操作
        if ctype == 'ReadLSB':
            array = constraint.get('array', '?')
            offset = self._format_constraint_compact(constraint.get('offset', {}))
            width = constraint.get('width', '?')
            return f"(ReadLSB:{width} {array}[{offset}])"

        # Extract操作
        if ctype == 'Extract':
            offset = constraint.get('offset', '?')
            width = constraint.get('width', '?')
            expr = self._format_constraint_compact(constraint.get('expr', {}))
            return f"(Extract[{offset}:{width}] {expr})"

        # ZExt/SExt
        if ctype in ['ZExt', 'SExt']:
            width = constraint.get('width', '?')
            expr = self._format_constraint_compact(constraint.get('expr', {}))
            return f"({ctype}:{width} {expr})"

        # 默认：显示类型
        return f"<{ctype}>"

