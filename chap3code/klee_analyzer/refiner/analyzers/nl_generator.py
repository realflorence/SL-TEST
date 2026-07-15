"""
Constraint Natural Language Generator

Converts symbolic constraints to natural language descriptions.

Examples:
- (buf_size > input_len) → "缓冲区大小大于输入长度"
- (ptr != NULL && count < MAX_SIZE) → "指针非空且计数小于最大值"
- (x >= 0 && x < 100) → "x的值在0到100之间"
"""

import sys
from pathlib import Path
from typing import List, Dict, Optional
from dataclasses import dataclass
from z3 import *

# Handle imports
try:
    from ..utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from ...extractor.models.constraint import ConstraintExpr, KQuery
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from refiner.utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from extractor.models.constraint import ConstraintExpr, KQuery


@dataclass
class NLConstraint:
    """Natural language representation of a constraint"""
    original_expr: str
    nl_description: str
    variables: List[str]
    constraint_type: str  # "comparison", "range", "equality", "logic"


class ConstraintNLGenerator:
    """
    Generates natural language descriptions for symbolic constraints

    Supports both Chinese and English output
    """

    # Operator translation maps
    OPERATORS_CN = {
        '>': '大于',
        '>=': '大于等于',
        '<': '小于',
        '<=': '小于等于',
        '==': '等于',
        '!=': '不等于',
        '&&': '且',
        '||': '或',
        '!': '非'
    }

    OPERATORS_EN = {
        '>': 'greater than',
        '>=': 'greater than or equal to',
        '<': 'less than',
        '<=': 'less than or equal to',
        '==': 'equal to',
        '!=': 'not equal to',
        '&&': 'and',
        '||': 'or',
        '!': 'not'
    }

    def __init__(self, language: str = 'cn'):
        """
        Initialize NL generator

        Args:
            language: 'cn' for Chinese, 'en' for English
        """
        self.language = language
        self.operators = self.OPERATORS_CN if language == 'cn' else self.OPERATORS_EN

    def generate_nl(self, z3_constraint) -> NLConstraint:
        """
        Generate natural language description for a Z3 constraint

        Args:
            z3_constraint: Z3 expression

        Returns:
            NLConstraint object with natural language description
        """
        original = str(z3_constraint)
        variables = self._extract_variables(z3_constraint)

        # Determine constraint type and generate description
        constraint_type, nl_desc = self._analyze_and_describe(z3_constraint)

        return NLConstraint(
            original_expr=original,
            nl_description=nl_desc,
            variables=list(variables),
            constraint_type=constraint_type
        )

    def _analyze_and_describe(self, constraint) -> tuple:
        """Analyze constraint and generate description"""

        # Comparison operators
        if is_lt(constraint):
            return self._describe_comparison(constraint, '<')
        elif is_le(constraint):
            return self._describe_comparison(constraint, '<=')
        elif is_gt(constraint):
            return self._describe_comparison(constraint, '>')
        elif is_ge(constraint):
            return self._describe_comparison(constraint, '>=')
        elif is_eq(constraint):
            return self._describe_comparison(constraint, '==')
        elif is_distinct(constraint):
            return self._describe_comparison(constraint, '!=')

        # Logical operators
        elif is_and(constraint):
            return self._describe_and(constraint)
        elif is_or(constraint):
            return self._describe_or(constraint)
        elif is_not(constraint):
            return self._describe_not(constraint)

        # Default
        else:
            return "complex", self._simple_describe(constraint)

    def _describe_comparison(self, constraint, op: str) -> tuple:
        """Describe comparison constraint"""
        children = constraint.children()

        if len(children) == 2:
            left = self._term_to_string(children[0])
            right = self._term_to_string(children[1])

            op_text = self.operators.get(op, op)

            if self.language == 'cn':
                # Check for special patterns
                if 'NULL' in right or right == '0':
                    if op == '!=':
                        return "comparison", f"{left}非空"
                    elif op == '==':
                        return "comparison", f"{left}为空"

                desc = f"{left}{op_text}{right}"
            else:
                desc = f"{left} is {op_text} {right}"

            return "comparison", desc

        return "comparison", self._simple_describe(constraint)

    def _describe_and(self, constraint) -> tuple:
        """Describe AND constraint"""
        children = constraint.children()

        # Check for range pattern: (x >= a) && (x < b)
        if len(children) == 2:
            c1, c2 = children

            # Try to detect range
            var1, op1, val1 = self._extract_simple_comparison(c1)
            var2, op2, val2 = self._extract_simple_comparison(c2)

            if var1 and var2 and var1 == var2:
                # Same variable, might be range
                if op1 in ['>=', '>'] and op2 in ['<', '<=']:
                    if self.language == 'cn':
                        return "range", f"{var1}的值在{val1}到{val2}之间"
                    else:
                        return "range", f"{var1} is between {val1} and {val2}"

        # General AND
        sub_descs = []
        for child in children:
            _, desc = self._analyze_and_describe(child)
            sub_descs.append(desc)

        connector = '且' if self.language == 'cn' else ' and '
        return "logic", connector.join(sub_descs)

    def _describe_or(self, constraint) -> tuple:
        """Describe OR constraint"""
        children = constraint.children()

        # Check for set pattern: (x == 10) || (x == 20) || ...
        var_name, values = self._extract_or_equalities(constraint)

        if var_name and len(values) >= 2:
            values_str = ', '.join(map(str, sorted(values)))
            if self.language == 'cn':
                return "set", f"{var_name}的值为{values_str}之一"
            else:
                return "set", f"{var_name} is one of {values_str}"

        # General OR
        sub_descs = []
        for child in children:
            _, desc = self._analyze_and_describe(child)
            sub_descs.append(desc)

        connector = '或' if self.language == 'cn' else ' or '
        return "logic", connector.join(sub_descs)

    def _describe_not(self, constraint) -> tuple:
        """Describe NOT constraint"""
        child = constraint.children()[0]
        _, child_desc = self._analyze_and_describe(child)

        prefix = '非' if self.language == 'cn' else 'not '
        return "logic", f"{prefix}({child_desc})"

    def _extract_simple_comparison(self, constraint) -> tuple:
        """Extract (var, op, value) from simple comparison"""
        try:
            if is_lt(constraint):
                left, right = constraint.children()
                return self._term_to_string(left), '<', self._term_to_string(right)
            elif is_le(constraint):
                left, right = constraint.children()
                return self._term_to_string(left), '<=', self._term_to_string(right)
            elif is_gt(constraint):
                left, right = constraint.children()
                return self._term_to_string(left), '>', self._term_to_string(right)
            elif is_ge(constraint):
                left, right = constraint.children()
                return self._term_to_string(left), '>=', self._term_to_string(right)
            elif is_eq(constraint):
                left, right = constraint.children()
                return self._term_to_string(left), '==', self._term_to_string(right)
        except:
            pass

        return None, None, None

    def _extract_or_equalities(self, or_constraint) -> tuple:
        """Extract variable and values from Or(Eq(var, v1), Eq(var, v2), ...)"""
        if not is_or(or_constraint):
            return None, []

        var_name = None
        values = []

        for arg in or_constraint.children():
            if is_eq(arg):
                left, right = arg.children()

                if is_const(left) and is_bv_value(right):
                    if var_name is None:
                        var_name = str(left)
                    elif str(left) != var_name:
                        return None, []

                    values.append(right.as_long())
                elif is_const(right) and is_bv_value(left):
                    if var_name is None:
                        var_name = str(right)
                    elif str(right) != var_name:
                        return None, []

                    values.append(left.as_long())

        return var_name, values

    def _extract_variables(self, constraint) -> set:
        """Extract variable names from constraint"""
        vars_set = set()

        def visit(expr):
            if is_const(expr) and expr.decl().kind() == Z3_OP_UNINTERPRETED:
                vars_set.add(str(expr))
            for child in expr.children():
                visit(child)

        visit(constraint)
        return vars_set

    def _term_to_string(self, term) -> str:
        """Convert Z3 term to readable string"""
        if is_bv_value(term):
            return str(term.as_long())
        elif is_const(term):
            name = str(term)
            # Clean up common patterns
            name = name.replace('pacifically_indorsees', 'input_buf')
            return name
        else:
            return str(simplify(term))

    def _simple_describe(self, constraint) -> str:
        """Simple fallback description"""
        return str(simplify(constraint))

    def generate_nl_for_kquery(self, kquery: KQuery) -> List[NLConstraint]:
        """
        Generate NL descriptions for all constraints in KQuery

        Args:
            kquery: Parsed KQuery object

        Returns:
            List of NLConstraint objects
        """
        if not kquery.query or not kquery.query.constraints:
            return []

        # Convert to Z3
        converter, z3_constraints, _ = convert_kquery_to_z3(kquery)

        nl_constraints = []
        for constraint in z3_constraints:
            nl_constraint = self.generate_nl(constraint)
            nl_constraints.append(nl_constraint)

        return nl_constraints


if __name__ == "__main__":
    # Test NL generator
    import json

    if len(sys.argv) > 1:
        from extractor.parsers.kquery_parser import parse_kquery

        kquery_path = sys.argv[1]
        language = sys.argv[2] if len(sys.argv) > 2 else 'cn'

        kquery = parse_kquery(kquery_path)

        generator = ConstraintNLGenerator(language=language)
        nl_constraints = generator.generate_nl_for_kquery(kquery)

        print(f"\n=== Natural Language Constraints ({language.upper()}) ===")
        for i, nl_c in enumerate(nl_constraints):
            print(f"\n{i+1}. {nl_c.constraint_type.upper()}")
            print(f"   Original: {nl_c.original_expr[:80]}...")
            print(f"   NL: {nl_c.nl_description}")
            print(f"   Variables: {', '.join(nl_c.variables)}")

        # JSON output
        print(f"\n=== JSON Output ===")
        output = [
            {
                'index': i,
                'type': nl_c.constraint_type,
                'original': nl_c.original_expr,
                'natural_language': nl_c.nl_description,
                'variables': nl_c.variables
            }
            for i, nl_c in enumerate(nl_constraints)
        ]
        print(json.dumps(output, indent=2, ensure_ascii=False)[:500] + "...")

    else:
        print("Usage: python3 nl_generator.py <kquery_file> [cn|en]")
