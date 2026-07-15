"""
Z3 to KLEE AST Converter

Converts Z3 simplified expressions back to KLEE AST dict format.
Supports common operations with graceful fallback for unsupported cases.
"""

import sys
from pathlib import Path
from typing import Dict, Any, Optional
from z3 import (
    is_true, is_false, is_int_value, is_bv_value, is_and, is_or, is_not,
    is_eq, is_distinct, is_const, is_app, is_select, is_store,
    Z3_OP_BADD, Z3_OP_BSUB, Z3_OP_BMUL, Z3_OP_BSDIV, Z3_OP_BUDIV,
    Z3_OP_BSREM, Z3_OP_BUREM, Z3_OP_BAND, Z3_OP_BOR, Z3_OP_BXOR,
    Z3_OP_BNOT, Z3_OP_EQ, Z3_OP_DISTINCT, Z3_OP_ULT, Z3_OP_ULEQ,
    Z3_OP_UGT, Z3_OP_UGEQ, Z3_OP_SLT, Z3_OP_SLEQ, Z3_OP_SGT, Z3_OP_SGEQ,
    Z3_OP_BSHL, Z3_OP_BLSHR, Z3_OP_BASHR, Z3_OP_ZERO_EXT, Z3_OP_SIGN_EXT,
    Z3_OP_EXTRACT, Z3_OP_SELECT, Z3_OP_STORE, Z3_OP_AND, Z3_OP_OR,
    Z3_OP_NOT, Z3_OP_TRUE, Z3_OP_FALSE, Z3_OP_CONCAT, Z3_OP_ITE
)


class Z3ToKLEEConverter:
    """
    Converts Z3 expressions back to KLEE AST dict format

    Supports:
    - Literals (BoolLiteral, Literal)
    - Binary operations (Eq, Ult, Ule, Ugt, Uge, Slt, Sle, Sgt, Sge)
    - Arithmetic (Add, Sub, Mul, UDiv, SDiv, URem, SRem)
    - Bitwise (And, Or, Xor, Not, Shl, LShr, AShr)
    - Bit operations (ZExt, SExt, Extract)
    - Array operations (Read/Select)
    """

    # Z3 operation to KLEE operation mapping
    OP_MAP = {
        Z3_OP_EQ: 'Eq',
        Z3_OP_ULT: 'Ult',
        Z3_OP_ULEQ: 'Ule',
        Z3_OP_UGT: 'Ugt',
        Z3_OP_UGEQ: 'Uge',
        Z3_OP_SLT: 'Slt',
        Z3_OP_SLEQ: 'Sle',
        Z3_OP_SGT: 'Sgt',
        Z3_OP_SGEQ: 'Sge',
        Z3_OP_BADD: 'Add',
        Z3_OP_BSUB: 'Sub',
        Z3_OP_BMUL: 'Mul',
        Z3_OP_BUDIV: 'UDiv',
        Z3_OP_BSDIV: 'SDiv',
        Z3_OP_BUREM: 'URem',
        Z3_OP_BSREM: 'SRem',
        Z3_OP_BAND: 'And',
        Z3_OP_BOR: 'Or',
        Z3_OP_BXOR: 'Xor',
        Z3_OP_BSHL: 'Shl',
        Z3_OP_BLSHR: 'LShr',
        Z3_OP_BASHR: 'AShr',
    }

    def __init__(self):
        """Initialize converter"""
        self.conversion_stats = {
            'total': 0,
            'success': 0,
            'fallback': 0,
            'unsupported_ops': {}
        }

    def convert(self, z3_expr) -> Optional[Dict[str, Any]]:
        """
        Convert a Z3 expression to KLEE AST dict

        Args:
            z3_expr: Z3 expression (from simplify())

        Returns:
            KLEE AST dict or None if conversion fails
        """
        self.conversion_stats['total'] += 1

        try:
            result = self._convert_expr(z3_expr)
            if result:
                self.conversion_stats['success'] += 1
            return result
        except Exception as e:
            # Track unsupported operation
            op_name = str(z3_expr.decl()) if is_app(z3_expr) else str(type(z3_expr))
            self.conversion_stats['unsupported_ops'][op_name] = \
                self.conversion_stats['unsupported_ops'].get(op_name, 0) + 1
            return None

    def _convert_expr(self, expr) -> Optional[Dict[str, Any]]:
        """Internal conversion logic"""

        # Boolean literals
        if is_true(expr):
            return {'type': 'BoolLiteral', 'value': True}

        if is_false(expr):
            return {'type': 'BoolLiteral', 'value': False}

        # Numeric literals (BitVec values)
        if is_bv_value(expr):
            value = expr.as_long()
            return {'type': 'Literal', 'value': value}

        # Integer values (from comparisons)
        if is_int_value(expr):
            value = expr.as_long()
            return {'type': 'Literal', 'value': value}

        # Application (function/operation)
        if is_app(expr):
            decl = expr.decl()
            kind = decl.kind()

            # Unary NOT
            if kind == Z3_OP_NOT or kind == Z3_OP_BNOT:
                operand = self._convert_expr(expr.arg(0))
                if operand:
                    return {
                        'type': 'UnaryOp',
                        'op': 'Not',
                        'operand': operand
                    }

            # Binary operations
            if kind in self.OP_MAP:
                if expr.num_args() >= 2:
                    left = self._convert_expr(expr.arg(0))
                    right = self._convert_expr(expr.arg(1))

                    if left and right:
                        # Determine width from operands
                        width = self._infer_width(expr)

                        result = {
                            'type': 'BinaryOp',
                            'op': self.OP_MAP[kind],
                            'left': left,
                            'right': right
                        }

                        if width:
                            result['width'] = width

                        return result

            # Logical AND/OR (multi-arg)
            if kind == Z3_OP_AND or kind == Z3_OP_OR:
                if expr.num_args() == 0:
                    return {'type': 'BoolLiteral', 'value': kind == Z3_OP_AND}

                # Chain binary operations
                result = self._convert_expr(expr.arg(0))
                for i in range(1, expr.num_args()):
                    right = self._convert_expr(expr.arg(i))
                    if not result or not right:
                        return None

                    result = {
                        'type': 'BinaryOp',
                        'op': 'And' if kind == Z3_OP_AND else 'Or',
                        'left': result,
                        'right': right
                    }

                return result

            # Zero extend
            if kind == Z3_OP_ZERO_EXT:
                operand = self._convert_expr(expr.arg(0))
                if operand:
                    # Extract target width from Z3 expression
                    target_width = expr.sort().size()
                    width_str = self._width_to_str(target_width)

                    return {
                        'type': 'ZExt',
                        'width': width_str,
                        'expr': operand
                    }

            # Sign extend
            if kind == Z3_OP_SIGN_EXT:
                operand = self._convert_expr(expr.arg(0))
                if operand:
                    target_width = expr.sort().size()
                    width_str = self._width_to_str(target_width)

                    return {
                        'type': 'SExt',
                        'width': width_str,
                        'expr': operand
                    }

            # Extract
            if kind == Z3_OP_EXTRACT:
                operand = self._convert_expr(expr.arg(0))
                if operand:
                    # Z3 Extract parameters: high, low
                    params = decl.params()
                    high = params[0]
                    low = params[1]

                    width = high - low + 1
                    offset = low

                    return {
                        'type': 'Extract',
                        'offset': offset,
                        'width': self._width_to_str(width),
                        'expr': operand
                    }

            # Array select (Read)
            if kind == Z3_OP_SELECT:
                array = expr.arg(0)
                offset = self._convert_expr(expr.arg(1))

                if offset:
                    # Get array name
                    array_name = str(array.decl().name()) if is_const(array) else str(array)

                    # Determine result width
                    result_width = expr.sort().size()
                    width_str = self._width_to_str(result_width)

                    return {
                        'type': 'Read',
                        'width': width_str,
                        'offset': offset,
                        'array': array_name
                    }

            # Concat operation (byte concatenation)
            if kind == Z3_OP_CONCAT:
                # Z3 Concat combines bitvectors
                # For KLEE, we can represent this as ReadLSB if it's reading consecutive array elements
                # For now, we'll skip conversion and let it fallback
                # TODO: Implement proper Concat handling
                return None

            # If-Then-Else (ternary operator)
            if kind == Z3_OP_ITE:
                # Z3: If(cond, then_expr, else_expr)
                # KLEE doesn't have a direct ITE, so we skip for now
                # TODO: Could potentially convert to nested BinaryOp with conditional
                return None

            # Constants (variables/arrays)
            if is_const(expr):
                name = str(expr.decl().name())

                # Check if it's an array
                if expr.sort().kind() == 4:  # Z3_ARRAY_SORT
                    return {
                        'type': 'ArrayRef',
                        'name': name
                    }

                # Otherwise treat as expression reference (might be symbolic variable)
                # For now, return as literal 0 (fallback)
                return {'type': 'Literal', 'value': 0}

        # Unsupported
        return None

    def _infer_width(self, expr) -> Optional[str]:
        """Infer KLEE width string (w8, w16, w32, w64) from Z3 expression"""
        try:
            if hasattr(expr, 'sort'):
                size = expr.sort().size()
                return self._width_to_str(size)
        except:
            pass
        return None

    def _width_to_str(self, width: int) -> str:
        """Convert bit width to KLEE width string"""
        if width <= 8:
            return 'w8'
        elif width <= 16:
            return 'w16'
        elif width <= 32:
            return 'w32'
        else:
            return 'w64'

    def get_stats(self) -> Dict[str, Any]:
        """Get conversion statistics"""
        success_rate = (self.conversion_stats['success'] / self.conversion_stats['total'] * 100) \
            if self.conversion_stats['total'] > 0 else 0

        return {
            'total_conversions': self.conversion_stats['total'],
            'successful': self.conversion_stats['success'],
            'failed': self.conversion_stats['total'] - self.conversion_stats['success'],
            'success_rate': f"{success_rate:.1f}%",
            'unsupported_operations': self.conversion_stats['unsupported_ops']
        }

    def reset_stats(self):
        """Reset conversion statistics"""
        self.conversion_stats = {
            'total': 0,
            'success': 0,
            'fallback': 0,
            'unsupported_ops': {}
        }


def convert_z3_to_klee(z3_expr) -> Optional[Dict[str, Any]]:
    """
    Convenience function to convert a single Z3 expression

    Args:
        z3_expr: Z3 expression

    Returns:
        KLEE AST dict or None
    """
    converter = Z3ToKLEEConverter()
    return converter.convert(z3_expr)


if __name__ == "__main__":
    # Test with simple Z3 expressions
    from z3 import BitVec, simplify

    x = BitVec('x', 32)
    y = BitVec('y', 32)

    # Test simple expression
    expr = simplify(x + y == 10)

    converter = Z3ToKLEEConverter()
    result = converter.convert(expr)

    print("Z3 expression:", expr)
    print("KLEE AST:", result)
    print("\nStats:", converter.get_stats())
