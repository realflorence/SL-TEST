"""
Advanced Constraint Simplifier

Implements advanced constraint simplification techniques:
1. Logical merging: (x > 5) ∧ (x > 3) → x > 5
2. Set representation: (y == 10) ∨ (y == 20) ∨ (y == 30) → y ∈ {10, 20, 30}
3. Range merging: (x >= 0) ∧ (x < 100) → x ∈ [0, 100)
"""

import sys
from pathlib import Path
from typing import List, Dict, Set, Optional, Union, Tuple
from dataclasses import dataclass, field
from z3 import *

# Handle imports
try:
    from ..utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from ...extractor.models.constraint import ConstraintExpr, KQuery, BinaryOp, Literal
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from refiner.utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from extractor.models.constraint import ConstraintExpr, KQuery, BinaryOp, Literal


@dataclass
class ConstraintPattern:
    """Represents a detected constraint pattern"""
    pattern_type: str  # "range", "set", "redundant_comparison"
    variables: List[str]
    simplified_form: str
    original_indices: List[int]


@dataclass
class SimplificationResult:
    """Result of advanced simplification"""
    original_count: int
    simplified_count: int
    patterns_found: List[ConstraintPattern]
    simplified_constraints: List[str]
    reduction_percent: float


class AdvancedConstraintSimplifier:
    """
    Advanced constraint simplifier using pattern matching and Z3

    Implements:
    - Redundant comparison elimination: (x > 5) ∧ (x > 3) → x > 5
    - Disjunction to set: (y == 10) ∨ (y == 20) → y ∈ {10, 20}
    - Range detection: (x >= a) ∧ (x < b) → x ∈ [a, b)
    """

    def __init__(self, timeout_ms: int = 5000):
        """Initialize simplifier"""
        self.timeout_ms = timeout_ms
        set_param('timeout', timeout_ms)

    def detect_redundant_comparisons(self, z3_constraints: List) -> List[ConstraintPattern]:
        """
        Detect redundant comparison constraints

        Example: (x > 5) ∧ (x > 3) → x > 5 (stronger constraint subsumes weaker)
        """
        patterns = []

        # Group constraints by variable
        var_constraints = {}
        for i, constraint in enumerate(z3_constraints):
            # Extract variables from constraint
            vars_in_constraint = self._extract_variables(constraint)

            for var in vars_in_constraint:
                if var not in var_constraints:
                    var_constraints[var] = []
                var_constraints[var].append((i, constraint))

        # Check for redundancy in same-variable constraints
        for var, constraints in var_constraints.items():
            if len(constraints) < 2:
                continue

            # Try to find subsumption
            for i, (idx1, c1) in enumerate(constraints):
                for idx2, c2 in constraints[i+1:]:
                    if self._is_subsumed(c1, c2):
                        patterns.append(ConstraintPattern(
                            pattern_type="redundant_comparison",
                            variables=[var],
                            simplified_form=f"{var}: keep stronger constraint",
                            original_indices=[idx1, idx2]
                        ))

        return patterns

    def detect_set_patterns(self, z3_constraints: List) -> List[ConstraintPattern]:
        """
        Detect disjunctive equality patterns

        Example: (y == 10) ∨ (y == 20) ∨ (y == 30) → y ∈ {10, 20, 30}
        """
        patterns = []

        # Look for Or constraints with equality checks
        for i, constraint in enumerate(z3_constraints):
            if is_or(constraint):
                # Check if all disjuncts are equalities on same variable
                var, values = self._extract_or_equalities(constraint)

                if var and len(values) >= 2:
                    patterns.append(ConstraintPattern(
                        pattern_type="set",
                        variables=[var],
                        simplified_form=f"{var} ∈ {{{', '.join(map(str, sorted(values)))}}}",
                        original_indices=[i]
                    ))

        return patterns

    def detect_range_patterns(self, z3_constraints: List) -> List[ConstraintPattern]:
        """
        Detect range patterns

        Example: (x >= 0) ∧ (x < 100) → x ∈ [0, 100)
        """
        patterns = []

        # Group constraints by variable
        var_bounds = {}
        for i, constraint in enumerate(z3_constraints):
            var, bound_type, value = self._extract_bound(constraint)

            if var:
                if var not in var_bounds:
                    var_bounds[var] = {'lower': [], 'upper': [], 'indices': []}

                var_bounds[var]['indices'].append(i)

                if bound_type in ['>=', '>']:
                    var_bounds[var]['lower'].append((bound_type, value))
                elif bound_type in ['<=', '<']:
                    var_bounds[var]['upper'].append((bound_type, value))

        # Check for variables with both bounds
        for var, bounds in var_bounds.items():
            if bounds['lower'] and bounds['upper']:
                # Find strongest bounds
                lower = max(bounds['lower'], key=lambda x: x[1]) if bounds['lower'] else None
                upper = min(bounds['upper'], key=lambda x: x[1]) if bounds['upper'] else None

                if lower and upper:
                    lower_sym = '[' if lower[0] == '>=' else '('
                    upper_sym = ']' if upper[0] == '<=' else ')'

                    patterns.append(ConstraintPattern(
                        pattern_type="range",
                        variables=[var],
                        simplified_form=f"{var} ∈ {lower_sym}{lower[1]}, {upper[1]}{upper_sym}",
                        original_indices=bounds['indices']
                    ))

        return patterns

    def simplify_kquery(self, kquery: KQuery) -> SimplificationResult:
        """
        Apply advanced simplification to KQuery

        Args:
            kquery: Parsed KQuery object

        Returns:
            SimplificationResult with detected patterns
        """
        if not kquery.query or not kquery.query.constraints:
            return SimplificationResult(
                original_count=0,
                simplified_count=0,
                patterns_found=[],
                simplified_constraints=[],
                reduction_percent=0.0
            )

        # Convert to Z3
        converter, z3_constraints, _ = convert_kquery_to_z3(kquery)

        original_count = len(z3_constraints)

        # Detect patterns
        print(f"Analyzing {original_count} constraints for patterns...")

        redundant_patterns = self.detect_redundant_comparisons(z3_constraints)
        set_patterns = self.detect_set_patterns(z3_constraints)
        range_patterns = self.detect_range_patterns(z3_constraints)

        all_patterns = redundant_patterns + set_patterns + range_patterns

        print(f"  Found {len(redundant_patterns)} redundant comparisons")
        print(f"  Found {len(set_patterns)} set patterns")
        print(f"  Found {len(range_patterns)} range patterns")

        # Build simplified constraint list
        # (For now, just report patterns; actual replacement would need more work)
        simplified_constraints = []
        removed_indices = set()

        for pattern in all_patterns:
            if pattern.pattern_type in ['set', 'range']:
                simplified_constraints.append(pattern.simplified_form)
                removed_indices.update(pattern.original_indices)

        # Keep non-removed constraints
        for i, constraint in enumerate(z3_constraints):
            if i not in removed_indices:
                simplified_constraints.append(str(simplify(constraint)))

        simplified_count = len(simplified_constraints)
        reduction = 100.0 * (original_count - simplified_count) / original_count if original_count > 0 else 0

        return SimplificationResult(
            original_count=original_count,
            simplified_count=simplified_count,
            patterns_found=all_patterns,
            simplified_constraints=simplified_constraints,
            reduction_percent=reduction
        )

    def _extract_variables(self, constraint) -> Set[str]:
        """Extract variable names from Z3 constraint"""
        vars_set = set()

        def visit(expr):
            if is_const(expr) and expr.decl().kind() == Z3_OP_UNINTERPRETED:
                vars_set.add(str(expr))
            for child in expr.children():
                visit(child)

        visit(constraint)
        return vars_set

    def _is_subsumed(self, c1, c2) -> bool:
        """Check if c1 is subsumed by c2 (c2 → c1)"""
        try:
            solver = Solver()
            solver.set('timeout', self.timeout_ms)

            # c2 implies c1 if (c2 ∧ ¬c1) is unsat
            solver.add(c2)
            solver.add(Not(c1))

            return solver.check() == unsat
        except:
            return False

    def _extract_or_equalities(self, or_constraint) -> Tuple[Optional[str], List]:
        """Extract variable and values from Or(Eq(var, v1), Eq(var, v2), ...)"""
        if not is_or(or_constraint):
            return None, []

        var_name = None
        values = []

        for arg in or_constraint.children():
            if is_eq(arg):
                left, right = arg.children()

                # Check if one side is constant
                if is_const(left) and is_bv_value(right):
                    if var_name is None:
                        var_name = str(left)
                    elif str(left) != var_name:
                        return None, []  # Different variables

                    values.append(right.as_long())
                elif is_const(right) and is_bv_value(left):
                    if var_name is None:
                        var_name = str(right)
                    elif str(right) != var_name:
                        return None, []

                    values.append(left.as_long())

        return var_name, values

    def _extract_bound(self, constraint) -> Tuple[Optional[str], Optional[str], Optional[int]]:
        """Extract bound from constraint: (var >= value) → ('var', '>=', value)"""
        try:
            # Handle comparison operators
            if is_lt(constraint):  # <
                left, right = constraint.children()
                if is_const(left) and is_bv_value(right):
                    return str(left), '<', right.as_long()
            elif is_le(constraint):  # <=
                left, right = constraint.children()
                if is_const(left) and is_bv_value(right):
                    return str(left), '<=', right.as_long()
            elif is_gt(constraint):  # >
                left, right = constraint.children()
                if is_const(left) and is_bv_value(right):
                    return str(left), '>', right.as_long()
            elif is_ge(constraint):  # >=
                left, right = constraint.children()
                if is_const(left) and is_bv_value(right):
                    return str(left), '>=', right.as_long()

            return None, None, None
        except:
            return None, None, None


if __name__ == "__main__":
    # Test with kquery file
    import json

    if len(sys.argv) > 1:
        from extractor.parsers.kquery_parser import parse_kquery

        kquery_path = sys.argv[1]
        kquery = parse_kquery(kquery_path)

        simplifier = AdvancedConstraintSimplifier()
        result = simplifier.simplify_kquery(kquery)

        print(f"\n=== Advanced Simplification Summary ===")
        print(f"Original: {result.original_count} constraints")
        print(f"Simplified: {result.simplified_count} constraints")
        print(f"Reduction: {result.reduction_percent:.1f}%")

        print(f"\n=== Patterns Found ===")
        for pattern in result.patterns_found:
            print(f"  [{pattern.pattern_type}] {pattern.simplified_form}")

    else:
        print("Usage: python3 advanced_simplifier.py <kquery_file>")
