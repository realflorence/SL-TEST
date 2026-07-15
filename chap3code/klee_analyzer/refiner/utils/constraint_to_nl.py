"""
约束AST到自然语言转换工具

遍历约束AST并生成可读的中文/英文描述
"""

from typing import Dict, Any, Optional


class ConstraintToNaturalLanguage:
    """约束AST到自然语言转换器"""

    def __init__(self, language: str = 'cn'):
        """
        Args:
            language: 输出语言 ('cn' or 'en')
        """
        self.language = language

    def convert(self, constraint_dict: Dict[str, Any]) -> str:
        """
        将约束dict转换为自然语言

        Args:
            constraint_dict: 约束的dict表示

        Returns:
            自然语言描述
        """
        return self._convert_expr(constraint_dict)

    def _convert_expr(self, expr: Dict[str, Any]) -> str:
        """递归转换表达式"""
        if not isinstance(expr, dict) or 'type' not in expr:
            return str(expr)

        etype = expr['type']

        # Literals
        if etype == 'Literal':
            return str(expr['value'])

        elif etype == 'BoolLiteral':
            if self.language == 'cn':
                return '真' if expr['value'] else '假'
            else:
                return 'true' if expr['value'] else 'false'

        # References
        elif etype == 'ArrayRef':
            return expr['name']

        elif etype == 'ExprRef':
            return expr['ref_name']

        elif etype == 'NamedExpr':
            return self._convert_expr(expr['expr'])

        # Binary operations
        elif etype == 'BinaryOp':
            return self._convert_binop(expr)

        # Unary operations
        elif etype == 'UnaryOp':
            return self._convert_unaryop(expr)

        # Read operations
        elif etype in ['Read', 'ReadLSB']:
            array = expr['array'] if isinstance(expr['array'], str) else self._convert_expr(expr['array'])
            offset = self._convert_expr(expr['offset'])
            if self.language == 'cn':
                return f"{array}[{offset}]"
            else:
                return f"{array}[{offset}]"

        # Bit operations
        elif etype == 'ZExt' or etype == 'SExt':
            return self._convert_expr(expr['expr'])

        elif etype == 'Extract':
            inner = self._convert_expr(expr['expr'])
            return f"Extract({inner}, {expr['offset']}, {expr['width']})"

        else:
            return f"<{etype}>"

    def _convert_binop(self, expr: Dict[str, Any]) -> str:
        """转换二元操作"""
        op = expr['op']
        left = self._convert_expr(expr['left'])
        right = self._convert_expr(expr['right'])

        if self.language == 'cn':
            op_map = {
                'Eq': f"{left} 等于 {right}",
                'Ne': f"{left} 不等于 {right}",
                'Slt': f"{left} 小于 {right} (有符号)",
                'Sle': f"{left} 小于等于 {right} (有符号)",
                'Sgt': f"{left} 大于 {right} (有符号)",
                'Sge': f"{left} 大于等于 {right} (有符号)",
                'Ult': f"{left} 小于 {right} (无符号)",
                'Ule': f"{left} 小于等于 {right} (无符号)",
                'Ugt': f"{left} 大于 {right} (无符号)",
                'Uge': f"{left} 大于等于 {right} (无符号)",
                'And': f"({left}) 且 ({right})",
                'Or': f"({left}) 或 ({right})",
                'Xor': f"({left}) 异或 ({right})",
                'Add': f"({left} + {right})",
                'Sub': f"({left} - {right})",
                'Mul': f"({left} × {right})",
                'UDiv': f"({left} ÷ {right})",
                'URem': f"({left} % {right})",
                'Shl': f"({left} << {right})",
                'LShr': f"({left} >> {right})",
            }
        else:
            op_map = {
                'Eq': f"{left} equals {right}",
                'Ne': f"{left} not equals {right}",
                'Slt': f"{left} < {right} (signed)",
                'Sle': f"{left} <= {right} (signed)",
                'Sgt': f"{left} > {right} (signed)",
                'Sge': f"{left} >= {right} (signed)",
                'Ult': f"{left} < {right} (unsigned)",
                'Ule': f"{left} <= {right} (unsigned)",
                'Ugt': f"{left} > {right} (unsigned)",
                'Uge': f"{left} >= {right} (unsigned)",
                'And': f"({left}) and ({right})",
                'Or': f"({left}) or ({right})",
                'Xor': f"({left}) xor ({right})",
                'Add': f"({left} + {right})",
                'Sub': f"({left} - {right})",
                'Mul': f"({left} × {right})",
                'UDiv': f"({left} ÷ {right})",
                'URem': f"({left} % {right})",
                'Shl': f"({left} << {right})",
                'LShr': f"({left} >> {right})",
            }

        return op_map.get(op, f"({left} {op} {right})")

    def _convert_unaryop(self, expr: Dict[str, Any]) -> str:
        """转换一元操作"""
        op = expr['op']
        operand = self._convert_expr(expr['operand'])

        if self.language == 'cn':
            if op == 'Not':
                return f"非 ({operand})"
            else:
                return f"{op} ({operand})"
        else:
            if op == 'Not':
                return f"not ({operand})"
            else:
                return f"{op} ({operand})"

    def extract_variables(self, constraint_dict: Dict[str, Any]) -> list:
        """提取约束中的所有变量名"""
        variables = set()
        self._extract_vars_recursive(constraint_dict, variables)
        return sorted(list(variables))

    def _extract_vars_recursive(self, expr: Any, variables: set):
        """递归提取变量"""
        if not isinstance(expr, dict):
            return

        etype = expr.get('type')

        if etype == 'ArrayRef':
            variables.add(expr['name'])
        elif etype == 'ExprRef':
            variables.add(expr['ref_name'])
        elif etype in ['BinaryOp', 'UnaryOp', 'Read', 'ReadLSB', 'ZExt', 'SExt', 'Extract', 'NamedExpr']:
            # 递归处理子表达式
            for key, value in expr.items():
                if key != 'type' and isinstance(value, (dict, list)):
                    if isinstance(value, dict):
                        self._extract_vars_recursive(value, variables)
                    elif isinstance(value, list):
                        for item in value:
                            self._extract_vars_recursive(item, variables)


if __name__ == '__main__':
    # 测试
    converter_cn = ConstraintToNaturalLanguage('cn')
    converter_en = ConstraintToNaturalLanguage('en')

    test_constraint = {
        "type": "BinaryOp",
        "op": "Eq",
        "left": {
            "type": "BinaryOp",
            "op": "Add",
            "left": {"type": "ArrayRef", "name": "buf_size"},
            "right": {"type": "Literal", "value": 10}
        },
        "right": {"type": "Literal", "value": 100}
    }

    print("中文:", converter_cn.convert(test_constraint))
    print("English:", converter_en.convert(test_constraint))
    print("Variables:", converter_cn.extract_variables(test_constraint))
