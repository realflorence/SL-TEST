"""
Step 5: 约束自然语言化

将符号约束转换为自然语言描述，支持中英文双语。
"""

import logging
from typing import Dict, Any
import sys
from pathlib import Path

# Import existing NL generator
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from refiner.analyzers.nl_generator import ConstraintNLGenerator
from refiner.utils.constraint_to_nl import ConstraintToNaturalLanguage

logger = logging.getLogger(__name__)


class NaturalLanguageGenerator:
    """Step 5: 约束自然语言化处理器"""

    def __init__(self, language: str = 'cn'):
        self.generator = ConstraintNLGenerator(language=language)
        self.language = language

    def process(self, data: Dict[str, Any], language: str = 'cn', **kwargs) -> Dict[str, Any]:
        """
        处理path_semantics.json，生成约束自然语言描述

        Args:
            data: path_semantics.json内容
            language: 输出语言 ('cn' or 'en')

        Returns:
            constraints_nl.json内容
        """
        logger.info(f"开始约束自然语言化 (语言: {language})...")

        # 更新语言设置
        if language != self.language:
            self.generator = ConstraintNLGenerator(language=language)
            self.language = language

        test_cases = data.get('test_cases', [])
        processed_test_cases = []

        total_constraints = 0

        for tc in test_cases:
            test_id = tc.get('test_id', 'unknown')
            simplified_constraints = tc.get('simplified_constraints', [])

            if not simplified_constraints:
                logger.info(f"  [{test_id}] 无约束，跳过")
                processed_test_cases.append({
                    **tc,
                    'constraints_nl': []
                })
                continue

            logger.info(f"  [{test_id}] 处理 {len(simplified_constraints)} 个约束...")

            # 使用AST转换器生成真正的自然语言
            converter = ConstraintToNaturalLanguage(language=language)
            constraints_nl = []

            for i, constraint in enumerate(simplified_constraints):
                # 约束是dict格式的AST
                try:
                    nl_desc = converter.convert(constraint)
                    variables = converter.extract_variables(constraint)

                    constraints_nl.append({
                        'index': i,
                        'type': 'symbolic',
                        'original': str(constraint),  # 保留原始dict的字符串表示用于参考
                        'natural_language': nl_desc,  # 真正的自然语言
                        'variables': variables
                    })
                except Exception as e:
                    logger.warning(f"  [{test_id}] 约束 {i} 转换失败: {e}")
                    # 退化到简单字符串化
                    constraints_nl.append({
                        'index': i,
                        'type': 'symbolic',
                        'original': str(constraint),
                        'natural_language': str(constraint),  # 退化方案
                        'variables': []
                    })

            total_constraints += len(constraints_nl)

            logger.info(f"  [{test_id}] 完成: {len(constraints_nl)} 个约束已转换为自然语言")

            processed_test_cases.append({
                **tc,
                'constraints_nl': constraints_nl
            })

        # 变量映射表（从所有约束中提取）
        all_variables = set()
        for tc in processed_test_cases:
            for cnl in tc.get('constraints_nl', []):
                all_variables.update(cnl.get('variables', []))

        variable_mapping = {var: var for var in all_variables}  # 简单映射

        logger.info(f"📊 自然语言化统计:")
        logger.info(f"   总约束数: {total_constraints}")
        logger.info(f"   识别变量数: {len(variable_mapping)}")

        # 构造输出
        result = {
            'nl_summary': {
                'language': language,
                'total_constraints': total_constraints,
                'total_variables': len(variable_mapping)
            },
            'variable_mapping': variable_mapping,
            'test_cases': processed_test_cases,
            'metadata': data.get('metadata', {}),
            'control_flow_path': data.get('control_flow_path', {}),
            'filtering_summary': data.get('filtering_summary', {}),
            'redundancy_summary': data.get('redundancy_summary', {}),
            'simplification_summary': data.get('simplification_summary', {}),
            'path_semantics_summary': data.get('path_semantics_summary', {}),
            'path_ranking': data.get('path_ranking', [])
        }

        logger.info("✅ Step 5完成：约束自然语言化")
        return result

    def _simple_nl_conversion(self, constraint_str: str, language: str) -> str:
        """简单的启发式自然语言转换"""
        if language == 'cn':
            # 简单的替换规则
            nl = constraint_str
            nl = nl.replace('>', '大于')
            nl = nl.replace('<', '小于')
            nl = nl.replace('==', '等于')
            nl = nl.replace('!=', '不等于')
            nl = nl.replace('>=', '大于等于')
            nl = nl.replace('<=', '小于等于')
            nl = nl.replace('&&', '且')
            nl = nl.replace('||', '或')
            nl = nl.replace('!', '非')
            return nl
        else:
            # 英文版本
            return constraint_str  # 保持原样

    def _extract_variables_from_string(self, constraint_str: str) -> list:
        """从约束字符串中提取变量名"""
        import re
        # 简单的正则匹配标识符
        variables = re.findall(r'[a-zA-Z_][a-zA-Z0-9_]*', constraint_str)
        # 过滤掉常见的关键字
        keywords = {'true', 'false', 'and', 'or', 'not', 'if', 'else', 'while', 'for'}
        return list(set(v for v in variables if v.lower() not in keywords))


if __name__ == '__main__':
    # 测试代码
    import json

    if len(sys.argv) < 2:
        print("用法: python3 step5_nl.py <path_semantics.json> [language]")
        sys.exit(1)

    with open(sys.argv[1], 'r') as f:
        data = json.load(f)

    lang = sys.argv[2] if len(sys.argv) > 2 else 'cn'

    processor = NaturalLanguageGenerator(language=lang)
    result = processor.process(data, language=lang)

    print(json.dumps(result, indent=2, ensure_ascii=False))
