"""
Z3 Helper Module

Converts KLEE constraint AST to Z3 expressions for analysis and simplification.
"""

import sys
from pathlib import Path
from typing import Dict, Union, Optional
from z3 import (
    BitVec, BitVecVal, Array, BitVecSort, ArraySort, Store, Select,
    ZeroExt, SignExt, Extract as Z3Extract, Solver, sat, unsat, unknown,
    And, Or, Not as Z3Not, Xor, simplify,
    ULT, ULE, UGT, UGE, LShR, # Unsigned comparisons and shifts
)

# Handle imports for both package and script execution
try:
    from ...extractor.models.constraint import (
        ConstraintExpr, Literal, BoolLiteral, ArrayRef, ExprRef,
        UnaryOp, BinaryOp, Read, ReadLSB, Extract, ZExt, SExt, NamedExpr,
        ArrayDecl, Query, KQuery
    )
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from extractor.models.constraint import (
        ConstraintExpr, Literal, BoolLiteral, ArrayRef, ExprRef,
        UnaryOp, BinaryOp, Read, ReadLSB, Extract, ZExt, SExt, NamedExpr,
        ArrayDecl, Query, KQuery
    )


class Z3Converter:
    """
    Converts KLEE constraint AST to Z3 expressions

    Handles:
    - Type mapping (w8/w16/w32/w64 → BitVec)
    - Binary/Unary operations
    - Array operations (Read/ReadLSB → Select)
    - Bit operations (Extract, ZExt, SExt)
    - Named expression references
    """

    WIDTH_MAP = {
        'w8': 8,
        'w16': 16,
        'w32': 32,
        'w64': 64
    }

    def __init__(self):
        """Initialize converter with empty context"""
        self.arrays: Dict[str, Array] = {}  # Array name → Z3 Array
        self.named_exprs: Dict[str, any] = {}  # Named expr name → Z3 expr
        self.symbolic_vars: Dict[str, Array] = {}  # Symbolic variable name → Z3 Array

    def reset(self):
        """Reset converter state"""
        self.arrays.clear()
        self.named_exprs.clear()
        self.symbolic_vars.clear()

    def get_width(self, width_str: str) -> int:
        """Convert KLEE width string to bit count"""
        if width_str not in self.WIDTH_MAP:
            raise ValueError(f"Unknown width type: {width_str}")
        return self.WIDTH_MAP[width_str]

    def declare_array(self, array_decl: ArrayDecl):
        """
        Declare a Z3 array from ArrayDecl

        Args:
            array_decl: KLEE array declaration
        """
        domain_width = self.get_width(array_decl.domain_type)
        range_width = self.get_width(array_decl.range_type)

        # Create Z3 array: Array(BitVec(domain_width), BitVec(range_width))
        z3_array = Array(
            array_decl.name,
            BitVecSort(domain_width),
            BitVecSort(range_width)
        )

        # If not symbolic, initialize with concrete values
        if not array_decl.is_symbolic and array_decl.values:
            for i, value in enumerate(array_decl.values):
                z3_array = Store(
                    z3_array,
                    BitVecVal(i, domain_width),
                    BitVecVal(value, range_width)
                )

        self.arrays[array_decl.name] = z3_array

        # Track symbolic arrays separately
        if array_decl.is_symbolic:
            self.symbolic_vars[array_decl.name] = z3_array

    def convert(self, expr: ConstraintExpr):
        """
        Convert a KLEE constraint expression to Z3 expression

        Args:
            expr: KLEE constraint AST node

        Returns:
            Z3 expression
        """
        # Literal values
        if isinstance(expr, Literal):
            # Infer width from value magnitude
            value = expr.value
            if value < 0:
                # Signed value, need at least 32 bits for most KLEE constraints
                width = 32
            elif value < 256:
                width = 8
            elif value < 65536:
                width = 16
            else:
                width = 32
            return BitVecVal(value, width)

        if isinstance(expr, BoolLiteral):
            # Z3 booleans are represented as 1-bit bitvectors in constraint context
            return BitVecVal(1 if expr.value else 0, 1)

        # Array reference
        if isinstance(expr, ArrayRef):
            if expr.name not in self.arrays:
                # Auto-declare as symbolic array if not declared
                # Default to w32 → w8 (common for KLEE)
                z3_array = Array(expr.name, BitVecSort(32), BitVecSort(8))
                self.arrays[expr.name] = z3_array
            return self.arrays[expr.name]

        # Expression reference (N0, N1, etc.)
        if isinstance(expr, ExprRef):
            if expr.ref_name not in self.named_exprs:
                raise ValueError(f"Undefined named expression: {expr.ref_name}")
            return self.named_exprs[expr.ref_name]

        # Named expression (N0:expr)
        if isinstance(expr, NamedExpr):
            z3_expr = self.convert(expr.expr)
            self.named_exprs[expr.name] = z3_expr
            return z3_expr

        # Read operation: Read w8 offset array
        if isinstance(expr, Read):
            array_name = expr.array if isinstance(expr.array, str) else expr.array.name
            if array_name not in self.arrays:
                raise ValueError(f"Undefined array: {array_name}")

            z3_array = self.arrays[array_name]
            z3_offset = self.convert(expr.offset)

            # Convert BoolRef to 1-bit BitVec if needed
            from z3 import BoolRef, If as Z3If
            if isinstance(z3_offset, BoolRef):
                z3_offset = Z3If(z3_offset, BitVecVal(1, 1), BitVecVal(0, 1))

            # Normalize offset width to match array domain
            domain_sort = z3_array.sort().domain()
            expected_width = domain_sort.size()
            if z3_offset.size() != expected_width:
                if z3_offset.size() < expected_width:
                    z3_offset = ZeroExt(expected_width - z3_offset.size(), z3_offset)
                else:
                    z3_offset = Z3Extract(expected_width - 1, 0, z3_offset)

            # Select from array
            return Select(z3_array, z3_offset)

        # ReadLSB operation: ReadLSB w16 offset array
        # Reads multiple bytes in little-endian order
        if isinstance(expr, ReadLSB):
            array_name = expr.array if isinstance(expr.array, str) else expr.array.name
            if array_name not in self.arrays:
                raise ValueError(f"Undefined array: {array_name}")

            z3_array = self.arrays[array_name]
            z3_offset = self.convert(expr.offset)
            width = self.get_width(expr.width)

            # Convert BoolRef to 1-bit BitVec if needed
            from z3 import BoolRef, If as Z3If
            if isinstance(z3_offset, BoolRef):
                z3_offset = Z3If(z3_offset, BitVecVal(1, 1), BitVecVal(0, 1))

            # Normalize offset width to match array domain
            domain_sort = z3_array.sort().domain()
            expected_width = domain_sort.size()
            if z3_offset.size() != expected_width:
                if z3_offset.size() < expected_width:
                    z3_offset = ZeroExt(expected_width - z3_offset.size(), z3_offset)
                else:
                    z3_offset = Z3Extract(expected_width - 1, 0, z3_offset)

            # Read width/8 bytes in little-endian order
            num_bytes = width // 8
            result = Select(z3_array, z3_offset)

            for i in range(1, num_bytes):
                byte_offset = z3_offset + BitVecVal(i, expected_width)
                byte_val = Select(z3_array, byte_offset)
                # Concatenate bytes (little-endian)
                result = Concat(byte_val, result)

            return result

        # Extract: Extract w32 offset expr
        if isinstance(expr, Extract):
            z3_expr = self.convert(expr.expr)
            width = self.get_width(expr.width)
            offset = expr.offset

            # Z3 Extract: Extract(high, low, expr)
            high = offset + width - 1
            low = offset
            return Z3Extract(high, low, z3_expr)

        # ZExt: ZExt w32 expr
        if isinstance(expr, ZExt):
            z3_expr = self.convert(expr.expr)
            target_width = self.get_width(expr.width)
            current_width = z3_expr.size()

            if target_width <= current_width:
                # No extension needed, just extract
                return Z3Extract(target_width - 1, 0, z3_expr)

            extend_bits = target_width - current_width
            return ZeroExt(extend_bits, z3_expr)

        # SExt: SExt w32 expr
        if isinstance(expr, SExt):
            z3_expr = self.convert(expr.expr)
            target_width = self.get_width(expr.width)
            current_width = z3_expr.size()

            if target_width <= current_width:
                # No extension needed, just extract
                return Z3Extract(target_width - 1, 0, z3_expr)

            extend_bits = target_width - current_width
            return SignExt(extend_bits, z3_expr)

        # Unary operations
        if isinstance(expr, UnaryOp):
            z3_operand = self.convert(expr.operand)

            if expr.op == 'Not':
                return Z3Not(z3_operand)
            else:
                raise ValueError(f"Unknown unary op: {expr.op}")

        # Binary operations
        if isinstance(expr, BinaryOp):
            z3_left = self.convert(expr.left)
            z3_right = self.convert(expr.right)

            # Convert BoolRef to 1-bit BitVec if needed
            from z3 import BoolRef, If as Z3If
            if isinstance(z3_left, BoolRef):
                z3_left = Z3If(z3_left, BitVecVal(1, 1), BitVecVal(0, 1))
            if isinstance(z3_right, BoolRef):
                z3_right = Z3If(z3_right, BitVecVal(1, 1), BitVecVal(0, 1))

            # Normalize bit widths for binary operations
            if z3_left.size() != z3_right.size():
                max_width = max(z3_left.size(), z3_right.size())
                if z3_left.size() < max_width:
                    z3_left = ZeroExt(max_width - z3_left.size(), z3_left)
                if z3_right.size() < max_width:
                    z3_right = ZeroExt(max_width - z3_right.size(), z3_right)

            op = expr.op

            # Comparison operations
            if op == 'Eq':
                return z3_left == z3_right
            elif op == 'Slt':  # Signed less than
                return z3_left < z3_right
            elif op == 'Sle':  # Signed less than or equal
                return z3_left <= z3_right
            elif op == 'Sgt':  # Signed greater than
                return z3_left > z3_right
            elif op == 'Sge':  # Signed greater than or equal
                return z3_left >= z3_right
            elif op == 'Ult':  # Unsigned less than
                return ULT(z3_left, z3_right)
            elif op == 'Ule':  # Unsigned less than or equal
                return ULE(z3_left, z3_right)
            elif op == 'Ugt':  # Unsigned greater than
                return UGT(z3_left, z3_right)
            elif op == 'Uge':  # Unsigned greater than or equal
                return UGE(z3_left, z3_right)

            # Arithmetic operations
            elif op == 'Add':
                return z3_left + z3_right
            elif op == 'Sub':
                return z3_left - z3_right
            elif op == 'Mul':
                return z3_left * z3_right
            elif op == 'UDiv':  # Unsigned division
                return UDiv(z3_left, z3_right)
            elif op == 'SDiv':  # Signed division
                return z3_left / z3_right
            elif op == 'URem':  # Unsigned remainder
                return URem(z3_left, z3_right)
            elif op == 'SRem':  # Signed remainder
                return SRem(z3_left, z3_right)

            # Bitwise operations
            elif op == 'And':
                return z3_left & z3_right
            elif op == 'Or':
                return z3_left | z3_right
            elif op == 'Xor':
                return Xor(z3_left, z3_right)
            elif op == 'Shl':  # Shift left
                return z3_left << z3_right
            elif op == 'LShr':  # Logical shift right
                return LShR(z3_left, z3_right)
            elif op == 'AShr':  # Arithmetic shift right
                return z3_left >> z3_right

            else:
                raise ValueError(f"Unknown binary op: {op}")

        raise ValueError(f"Unknown expression type: {type(expr)}")


# Import missing Z3 functions
from z3 import Concat, UDiv, URem, SRem


def convert_kquery_to_z3(kquery: KQuery) -> tuple:
    """
    Convert a KQuery object to Z3 constraints

    Args:
        kquery: Parsed KQuery object

    Returns:
        Tuple of (converter, z3_constraints, z3_result)
        - converter: Z3Converter instance (contains array context)
        - z3_constraints: List of Z3 constraint expressions
        - z3_result: Z3 expression for query result
    """
    converter = Z3Converter()

    # Declare all arrays
    for array_decl in kquery.arrays:
        converter.declare_array(array_decl)

    # Convert named expressions FIRST (they may be referenced by constraints)
    if kquery.named_exprs:
        for name, expr in kquery.named_exprs.items():
            z3_expr = converter.convert(expr)
            converter.named_exprs[name] = z3_expr

    # Convert query constraints
    z3_constraints = []
    if kquery.query:
        for constraint in kquery.query.constraints:
            z3_expr = converter.convert(constraint)
            z3_constraints.append(z3_expr)

        z3_result = converter.convert(kquery.query.result)
    else:
        z3_result = None

    return converter, z3_constraints, z3_result


if __name__ == "__main__":
    # Simple test
    import json

    # Test with a simple constraint
    from extractor.parsers.kquery_parser import parse_kquery

    if len(sys.argv) > 1:
        kquery_path = sys.argv[1]
        kquery = parse_kquery(kquery_path)

        print(f"Converting KQuery with {len(kquery.arrays)} arrays and "
              f"{len(kquery.query.constraints) if kquery.query else 0} constraints")

        converter, z3_constraints, z3_result = convert_kquery_to_z3(kquery)

        print(f"\nZ3 Arrays declared: {len(converter.arrays)}")
        for name in list(converter.arrays.keys())[:5]:
            print(f"  - {name}")

        print(f"\nZ3 Constraints: {len(z3_constraints)}")
        for i, constraint in enumerate(z3_constraints[:3]):
            print(f"  Constraint {i}: {constraint}")

        if z3_result is not None:
            print(f"\nZ3 Result: {z3_result}")

        # Test satisfiability
        solver = Solver()
        solver.add(z3_constraints)
        result = solver.check()
        print(f"\nSatisfiability check: {result}")
    else:
        print("Usage: python3 z3_helper.py <kquery_file>")
