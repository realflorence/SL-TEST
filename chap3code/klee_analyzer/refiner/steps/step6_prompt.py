"""
Step 6: 结构化提示构建

构造最终的LLM提示词，包括：
1. 角色定义与任务说明
2. 代码上下文
3. 符号执行关键信息
4. 输出格式规范
"""

import logging
from typing import Dict, Any, List, Optional
import sys
from pathlib import Path

# Import code preprocessor
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from refiner.utils.code_preprocessor import strip_comments_preserve_lines, format_code_with_line_numbers, extract_code_snippet

logger = logging.getLogger(__name__)


class PromptBuilder:
    """Step 6: 结构化提示构建处理器"""

    def __init__(self):
        pass

    def _find_source_file(self, source_file: str, metadata: Dict[str, Any]) -> Optional[Path]:
        """
        查找源文件的完整路径

        Args:
            source_file: 相对路径（如 datasets/OPENSSL_DATA/149265-v1.0.0/src/crypto/cryptlib.c）
            metadata: KLEE元数据

        Returns:
            源文件的完整路径，如果找不到返回None
        """
        # 尝试从 klee_output_dir 推断数据集根目录
        klee_output_dir = metadata.get('command', '')
        if not klee_output_dir:
            return None

        # 解析命令中的路径
        # 例如: /home/exp2zsm/harness_generator_v2/test_results/klee_runs/149265-v1.0.0_CRYPTO_add_lock/klee-out
        # 推断: /home/exp2zsm/

        # 尝试直接从 source_file 路径推断
        if 'datasets/' in source_file:
            # 提取从 datasets/ 开始的路径
            parts = source_file.split('datasets/', 1)
            if len(parts) == 2:
                # 尝试常见的数据集根目录
                possible_roots = [
                    Path('/home/exp2zsm'),
                    Path('/home/data'),
                    Path.cwd()
                ]

                for root in possible_roots:
                    full_path = root / 'datasets' / parts[1]
                    if full_path.exists():
                        return full_path

        # 尝试直接路径
        direct_path = Path(source_file)
        if direct_path.exists():
            return direct_path

        return None

    def _extract_source_code(self,
                            error_info: Dict[str, Any],
                            metadata: Dict[str, Any],
                            context_lines: int = 10) -> Optional[Dict[str, Any]]:
        """
        提取错误位置的源代码（去注释，保留行号）

        Args:
            error_info: 错误信息
            metadata: KLEE元数据
            context_lines: 上下文行数

        Returns:
            源代码信息字典，或None
        """
        source_file = error_info.get('file')
        error_line = error_info.get('line')

        if not source_file or not error_line:
            return None

        # 查找源文件
        file_path = self._find_source_file(source_file, metadata)
        if not file_path:
            logger.warning(f"  ⚠️  无法找到源文件: {source_file}")
            return None

        try:
            # 读取源文件
            source_text = file_path.read_text(encoding='utf-8', errors='ignore')

            # 提取片段（带上下文）
            formatted_code, line_mapping = extract_code_snippet(
                source_text,
                error_line,
                error_line,
                context_lines=context_lines
            )

            return {
                'source_file': source_file,
                'error_line': error_line,
                'context_lines': context_lines,
                'code_snippet': formatted_code,
                'line_mapping': line_mapping,
                'note': f'显示第{error_line}行附近代码（已去除注释，保留原始行号）'
            }

        except Exception as e:
            logger.warning(f"  ⚠️  读取源文件失败 {source_file}: {e}")
            return None

    def _build_role_definition(self) -> str:
        """构建角色定义"""
        return """你是一位专业的软件安全专家，专注于使用符号执行结果进行漏洞检测和安全分析。

你的专业技能包括：
- 理解符号执行的路径约束和控制流信息
- 识别内存安全漏洞（缓冲区溢出、空指针解引用、越界访问等）
- 分析代码可达性和漏洞触发条件
- 提供具体的修复建议和安全改进方案

你的任务是基于KLEE符号执行工具的输出结果，分析潜在的安全漏洞。"""

    def _build_code_context(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """构建代码上下文"""
        test_cases = data.get('test_cases', [])
        control_flow = data.get('control_flow_path', {})
        metadata = data.get('metadata', {})

        context = {
            'num_test_cases': len(test_cases),
            'has_errors': any(tc.get('error_info') or (tc.get('err_path') and Path(tc.get('err_path', '')).exists())
                             for tc in test_cases),
            'symbolic_variables': []
        }

        # 提取符号变量
        for tc in test_cases:
            for obj in tc.get('symbolic_objects', []):
                context['symbolic_variables'].append({
                    'name': obj.get('name'),
                    'size': obj.get('size'),
                    'type': 'symbolic'
                })

        # 错误信息 + 源代码
        errors = []
        for tc in test_cases:
            error_info = tc.get('error_info')
            if error_info:
                error_entry = {
                    'test_id': tc.get('test_id'),
                    'error_type': error_info.get('error_type'),
                    'location': f"{error_info.get('file', '?')}:{error_info.get('line', '?')}",
                    'stack': error_info.get('stack', [])
                }

                # 提取源代码
                source_code = self._extract_source_code(error_info, metadata, context_lines=10)
                if source_code:
                    error_entry['source_code'] = source_code
                    logger.info(f"  ✓ 提取源代码: {source_code['source_file']} (line {source_code['error_line']})")
                else:
                    error_entry['source_code'] = None

                errors.append(error_entry)

        context['errors'] = errors

        return context

    def _build_execution_paths_summary(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """构建执行路径摘要"""
        test_cases = data.get('test_cases', [])
        path_ranking = data.get('path_ranking', [])

        paths = []

        for tc in test_cases:
            test_id = tc.get('test_id', 'unknown')

            # 基本信息
            path = {
                'test_id': test_id,
                'has_error': tc.get('error_info') is not None,
                'symbolic_inputs': [obj.get('name') for obj in tc.get('symbolic_objects', [])],
            }

            # 约束信息
            constraints_nl = tc.get('constraints_nl', [])
            if constraints_nl:
                path['constraints'] = [c.get('natural_language', c.get('original', '')) for c in constraints_nl]
            else:
                path['constraints'] = []

            # 执行路径信息
            execution_path = tc.get('execution_path', {})
            if execution_path:
                path['risk_score'] = execution_path.get('risk_score', 0.0)
                path['coverage_score'] = execution_path.get('coverage_score', 0.0)
                path['num_nodes'] = execution_path.get('num_nodes', 0)
                path['num_branches'] = execution_path.get('num_branches', 0)

                # 关键分支
                key_branches = execution_path.get('key_branches', [])
                if key_branches:
                    path['key_branches'] = [kb.get('semantic', kb.get('condition', '')) for kb in key_branches]

            # 错误详情
            error_info = tc.get('error_info')
            if error_info:
                path['error_details'] = {
                    'type': error_info.get('error_type'),
                    'location': f"{error_info.get('file', '?')}:{error_info.get('line', '?')}",
                    'call_stack': [
                        f"{frame.get('function', '?')} ({frame.get('file', '?')}:{frame.get('line', '?')})"
                        for frame in error_info.get('stack', [])
                    ]
                }

            paths.append(path)

        # 按风险分数排序
        paths.sort(key=lambda x: -x.get('risk_score', 0.0))

        return paths

    def _build_constraint_summary(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """构建约束摘要"""
        redundancy_summary = data.get('redundancy_summary', {})
        simplification_summary = data.get('simplification_summary', {})
        nl_summary = data.get('nl_summary', {})

        summary = {
            'redundancy_elimination': {
                'original_constraints': redundancy_summary.get('total_original_constraints', 0),
                'after_elimination': redundancy_summary.get('total_cleaned_constraints', 0),
                'removed_tautologies': redundancy_summary.get('total_removed_tautologies', 0),
                'removed_contradictions': redundancy_summary.get('total_removed_contradictions', 0),
                'removed_implied': redundancy_summary.get('total_removed_implied', 0)
            },
            'simplification': {
                'complexity_reduction': simplification_summary.get('complexity_reduction_percent', 0.0),
                'patterns_found': simplification_summary.get('total_patterns_found', 0)
            },
            'natural_language': {
                'language': nl_summary.get('language', 'cn'),
                'total_constraints': nl_summary.get('total_constraints', 0),
                'total_variables': nl_summary.get('total_variables', 0)
            }
        }

        return summary

    def _build_questions(self) -> List[str]:
        """构建分析引导问题"""
        return [
            "1. 执行路径中是否存在可被触发的内存安全漏洞？",
            "2. 符号约束揭示了哪些输入条件会导致错误？",
            "3. 控制流路径中是否存在异常的循环或分支行为？",
            "4. 错误堆栈显示的调用链是否暴露了潜在的攻击面？",
            "5. 符号变量的取值范围是否存在边界问题？",
            "6. 是否存在空指针解引用或越界访问的风险？",
            "7. 约束条件是否暗示了输入验证不足的问题？",
            "8. 如何构造具体的测试输入来触发发现的漏洞？",
            "9. 针对发现的问题，应该如何修复代码？"
        ]

    def process(self, data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """
        处理constraints_nl.json，构建最终LLM提示词

        Args:
            data: constraints_nl.json内容

        Returns:
            llm_prompt.json内容
        """
        logger.info("开始构建LLM提示词...")

        # 1. 角色定义
        role_definition = self._build_role_definition()

        # 2. 代码上下文
        code_context = self._build_code_context(data)

        # 3. 执行路径摘要
        execution_paths = self._build_execution_paths_summary(data)

        # 4. 约束摘要
        constraint_summary = self._build_constraint_summary(data)

        # 5. 分析问题
        questions = self._build_questions()

        logger.info(f"  ✓ 角色定义: {len(role_definition)} 字符")
        logger.info(f"  ✓ 代码上下文: {code_context['num_test_cases']} 个测试用例")
        logger.info(f"  ✓ 执行路径: {len(execution_paths)} 条路径")
        logger.info(f"  ✓ 约束摘要: {constraint_summary['natural_language']['total_constraints']} 个约束")
        logger.info(f"  ✓ 分析问题: {len(questions)} 个")

        # 构造最终提示词
        result = {
            'role_definition': role_definition,
            'code_context': code_context,
            'execution_paths': execution_paths,
            'constraint_summary': constraint_summary,
            'questions_for_analysis': questions,
            'output_format': {
                'type': 'json',
                'schema': {
                    'vulnerability_found': 'boolean',
                    'vulnerability_type': 'string',
                    'severity': 'string (low/medium/high/critical)',
                    'trigger_conditions': 'array of strings',
                    'affected_code_locations': 'array of strings',
                    'exploit_scenario': 'string',
                    'recommended_fix': 'string'
                }
            },
            'metadata': data.get('metadata', {}),
            'filtering_summary': data.get('filtering_summary', {}),
            'redundancy_summary': data.get('redundancy_summary', {}),
            'simplification_summary': data.get('simplification_summary', {}),
            'path_semantics_summary': data.get('path_semantics_summary', {}),
            'nl_summary': data.get('nl_summary', {})
        }

        logger.info("✅ Step 6完成：结构化提示构建")
        return result


if __name__ == '__main__':
    # 测试代码
    import json

    if len(sys.argv) < 2:
        print("用法: python3 step6_prompt.py <constraints_nl.json>")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    processor = PromptBuilder()
    result = processor.process(data)

    print(json.dumps(result, indent=2, ensure_ascii=False))
