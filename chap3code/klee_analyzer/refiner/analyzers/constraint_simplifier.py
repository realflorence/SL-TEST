"""
Constraint Simplifier

Uses Z3's simplify() to simplify constraint expressions.
"""

import sys
from pathlib import Path
from typing import List, Dict
from dataclasses import dataclass
from z3 import simplify, set_param

# Handle imports
try:
    from ..utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from ...extractor.models.constraint import ConstraintExpr, KQuery
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from refiner.utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from extractor.models.constraint import ConstraintExpr, KQuery


@dataclass
class SimplificationResult:
    """Result of constraint simplification"""
    original_count: int
    simplified_count: int
    original_complexity: int  # Total complexity before simplification
    simplified_complexity: int  # Total complexity after simplification
    size_reduction_percent: float
    simplification_time_ms: float
    simplified_constraints: List  # Z3 expressions


class ConstraintSimplifier:
    """
    Simplifies constraints using Z3

    Uses Z3's built-in simplify() with various tactics.
    """

    def __init__(self):
        """Initialize simplifier with default Z3 parameters"""
        # Configure Z3 simplification
        set_param('rewriter.expand_select_store', True)
        set_param('rewriter.hi_fp_unspecified', True)

    def simplify_constraint(self, z3_constraint):
        """
        Simplify a single Z3 constraint

        Args:
            z3_constraint: Z3 expression

        Returns:
            Simplified Z3 expression
        """
        try:
            # Use Z3's simplify with aggressive tactics
            simplified = simplify(z3_constraint)
            return simplified
        except Exception as e:
            print(f"Warning: Simplification failed: {e}")
            return z3_constraint

    def estimate_complexity(self, z3_expr) -> int:
        """
        Estimate complexity of a Z3 expression (rough heuristic)

        Args:
            z3_expr: Z3 expression

        Returns:
            Estimated complexity score (higher = more complex)
        """
        # Use sexpr() length as complexity metric
        sexpr = z3_expr.sexpr()
        return len(sexpr)

    def simplify_kquery(self, kquery: KQuery) -> SimplificationResult:
        """
        Simplify all constraints in a KQuery

        Args:
            kquery: Parsed KQuery object

        Returns:
            SimplificationResult with details
        """
        import time
        start_time = time.time()

        # Convert to Z3
        converter, z3_constraints, z3_result = convert_kquery_to_z3(kquery)

        if not z3_constraints:
            return SimplificationResult(
                original_count=0,
                simplified_count=0,
                size_reduction_percent=0.0,
                simplification_time_ms=0.0,
                simplified_constraints=[]
            )

        original_count = len(z3_constraints)
        original_size = sum(self.estimate_complexity(c) for c in z3_constraints)

        print(f"Simplifying {original_count} constraints...")
        print(f"Original total complexity: {original_size}")

        # Simplify each constraint
        simplified_constraints = []
        for i, constraint in enumerate(z3_constraints):
            print(f"  [{i+1}/{original_count}] Simplifying constraint {i}...")

            original_complexity = self.estimate_complexity(constraint)
            simplified = self.simplify_constraint(constraint)
            new_complexity = self.estimate_complexity(simplified)

            reduction = 100 * (original_complexity - new_complexity) / original_complexity
            if reduction > 0:
                print(f"    Reduced complexity by {reduction:.1f}% "
                      f"({original_complexity} → {new_complexity})")
            else:
                print(f"    No reduction (complexity: {original_complexity})")

            simplified_constraints.append(simplified)

        simplified_size = sum(self.estimate_complexity(c) for c in simplified_constraints)
        size_reduction = 100 * (original_size - simplified_size) / original_size if original_size > 0 else 0

        elapsed_ms = (time.time() - start_time) * 1000

        result = SimplificationResult(
            original_count=original_count,
            simplified_count=len(simplified_constraints),
            original_complexity=original_size,
            simplified_complexity=simplified_size,
            size_reduction_percent=size_reduction,
            simplification_time_ms=elapsed_ms,
            simplified_constraints=simplified_constraints
        )

        print(f"\n=== Simplification Summary ===")
        print(f"Constraints: {original_count}")
        print(f"Original complexity: {original_size}")
        print(f"Simplified complexity: {simplified_size}")
        print(f"Reduction: {size_reduction:.1f}%")
        print(f"Simplification time: {elapsed_ms:.2f} ms")

        return result

    def simplify_and_format(self, kquery: KQuery) -> Dict:
        """
        Simplify constraints and format as JSON-serializable dict

        Args:
            kquery: Parsed KQuery object

        Returns:
            Dict with simplified constraints in human-readable format
        """
        result = self.simplify_kquery(kquery)

        # Format simplified constraints as strings
        formatted = {
            'original_count': result.original_count,
            'size_reduction_percent': result.size_reduction_percent,
            'simplification_time_ms': result.simplification_time_ms,
            'simplified_constraints': [
                {
                    'index': i,
                    'sexpr': str(constraint),
                    'complexity': self.estimate_complexity(constraint)
                }
                for i, constraint in enumerate(result.simplified_constraints)
            ]
        }

        return formatted


if __name__ == "__main__":
    # Test with kquery file
    import json

    if len(sys.argv) > 1:
        from extractor.parsers.kquery_parser import parse_kquery

        kquery_path = sys.argv[1]
        kquery = parse_kquery(kquery_path)

        simplifier = ConstraintSimplifier()
        result = simplifier.simplify_and_format(kquery)

        print(f"\n=== Formatted Output ===")
        print(json.dumps(result, indent=2)[:1000] + "...")

    else:
        print("Usage: python3 constraint_simplifier.py <kquery_file>")
