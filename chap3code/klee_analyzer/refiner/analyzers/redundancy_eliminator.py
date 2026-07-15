"""
Redundancy Eliminator

Detects and removes redundant constraints using Z3:
- Tautologies (always true constraints)
- Contradictions (always false constraints)
- Implied constraints (logically redundant given other constraints)
"""

import sys
from pathlib import Path
from typing import List, Tuple, Optional
from dataclasses import dataclass
from z3 import Solver, sat, unsat, unknown, set_param

# Handle imports
try:
    from ..utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from ...extractor.models.constraint import ConstraintExpr, KQuery
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from refiner.utils.z3_helper import Z3Converter, convert_kquery_to_z3
    from extractor.models.constraint import ConstraintExpr, KQuery


@dataclass
class RedundancyAnalysisResult:
    """Result of redundancy analysis"""
    tautologies: List[int]  # Indices of tautology constraints
    contradictions: List[int]  # Indices of contradiction constraints
    implied: List[int]  # Indices of implied constraints
    simplified_indices: List[int]  # Indices of constraints to keep
    total_constraints: int
    analysis_time_ms: float


class RedundancyEliminator:
    """
    Eliminates redundant constraints using Z3

    Uses incremental solving with push/pop for efficiency.
    """

    def __init__(self, timeout_ms: int = 10000):
        """
        Initialize redundancy eliminator

        Args:
            timeout_ms: Z3 solver timeout in milliseconds (default: 10000 = 10s)
        """
        self.timeout_ms = timeout_ms
        set_param('timeout', timeout_ms)

    def is_tautology(self, constraint, solver: Solver) -> bool:
        """
        Check if a constraint is a tautology (always true)

        A constraint C is a tautology if ¬C is unsatisfiable.

        Args:
            constraint: Z3 constraint expression
            solver: Z3 solver with background context

        Returns:
            True if constraint is always true
        """
        solver.push()
        try:
            # Check if NOT(constraint) is unsatisfiable
            from z3 import Not
            solver.add(Not(constraint))
            result = solver.check()
            return result == unsat
        except Exception as e:
            # Timeout or error, assume not tautology
            print(f"Warning: Tautology check failed: {e}")
            return False
        finally:
            solver.pop()

    def is_contradiction(self, constraint, solver: Solver) -> bool:
        """
        Check if a constraint is a contradiction (always false)

        A constraint C is a contradiction if C is unsatisfiable.

        Args:
            constraint: Z3 constraint expression
            solver: Z3 solver with background context

        Returns:
            True if constraint is always false
        """
        solver.push()
        try:
            solver.add(constraint)
            result = solver.check()
            return result == unsat
        except Exception as e:
            # Timeout or error, assume not contradiction
            print(f"Warning: Contradiction check failed: {e}")
            return False
        finally:
            solver.pop()

    def is_implied(self, constraint, other_constraints: List, solver: Solver) -> bool:
        """
        Check if a constraint is implied by other constraints

        A constraint C is implied by others if:
        (other_constraints ∧ ¬C) is unsatisfiable

        Args:
            constraint: Z3 constraint to check
            other_constraints: List of other Z3 constraints
            solver: Z3 solver

        Returns:
            True if constraint is implied by others
        """
        if not other_constraints:
            return False

        solver.push()
        try:
            # Add all other constraints
            for other in other_constraints:
                solver.add(other)

            # Check if NOT(constraint) is unsatisfiable given others
            from z3 import Not
            solver.add(Not(constraint))
            result = solver.check()
            return result == unsat
        except Exception as e:
            # Timeout or error, assume not implied
            print(f"Warning: Implication check failed: {e}")
            return False
        finally:
            solver.pop()

    def analyze_kquery(self, kquery: KQuery) -> RedundancyAnalysisResult:
        """
        Analyze a KQuery for redundant constraints

        Args:
            kquery: Parsed KQuery object

        Returns:
            RedundancyAnalysisResult with analysis details
        """
        import time
        start_time = time.time()

        # Convert to Z3
        converter, z3_constraints, z3_result = convert_kquery_to_z3(kquery)

        if not z3_constraints:
            return RedundancyAnalysisResult(
                tautologies=[],
                contradictions=[],
                implied=[],
                simplified_indices=[],
                total_constraints=0,
                analysis_time_ms=0.0
            )

        total_constraints = len(z3_constraints)
        tautologies = []
        contradictions = []
        implied = []

        # Create solver with empty context
        solver = Solver()

        print(f"Analyzing {total_constraints} constraints...")

        # Step 1: Detect tautologies and contradictions
        for i, constraint in enumerate(z3_constraints):
            print(f"  [{i+1}/{total_constraints}] Checking constraint {i}...")

            # Check tautology
            if self.is_tautology(constraint, solver):
                tautologies.append(i)
                print(f"    ✓ Tautology detected")
                continue

            # Check contradiction
            if self.is_contradiction(constraint, solver):
                contradictions.append(i)
                print(f"    ✗ Contradiction detected")
                continue

        # Step 2: Detect implied constraints
        # Only check constraints that are not tautologies or contradictions
        active_indices = [i for i in range(total_constraints)
                          if i not in tautologies and i not in contradictions]

        for i in active_indices:
            # Check if constraint i is implied by other active constraints
            other_indices = [j for j in active_indices if j != i]
            other_constraints = [z3_constraints[j] for j in other_indices]

            if other_constraints and self.is_implied(z3_constraints[i], other_constraints, solver):
                implied.append(i)
                print(f"  [{i+1}/{total_constraints}] Constraint {i} is implied")

        # Simplified indices: exclude tautologies, contradictions, and implied
        redundant = set(tautologies + contradictions + implied)
        simplified_indices = [i for i in range(total_constraints) if i not in redundant]

        elapsed_ms = (time.time() - start_time) * 1000

        result = RedundancyAnalysisResult(
            tautologies=tautologies,
            contradictions=contradictions,
            implied=implied,
            simplified_indices=simplified_indices,
            total_constraints=total_constraints,
            analysis_time_ms=elapsed_ms
        )

        print(f"\n=== Redundancy Analysis Summary ===")
        print(f"Total constraints: {total_constraints}")
        print(f"Tautologies: {len(tautologies)}")
        print(f"Contradictions: {len(contradictions)}")
        print(f"Implied: {len(implied)}")
        print(f"Retained: {len(simplified_indices)}")
        print(f"Reduction: {len(redundant)}/{total_constraints} "
              f"({100*len(redundant)/total_constraints:.1f}%)")
        print(f"Analysis time: {elapsed_ms:.2f} ms")

        return result

    def eliminate_from_kquery(self, kquery: KQuery, analysis: RedundancyAnalysisResult) -> KQuery:
        """
        Create a new KQuery with redundant constraints removed

        Args:
            kquery: Original KQuery
            analysis: Redundancy analysis result

        Returns:
            New KQuery with only non-redundant constraints
        """
        if not kquery.query:
            return kquery

        # Create new query with filtered constraints
        from extractor.models.constraint import Query, KQuery as NewKQuery

        original_constraints = kquery.query.constraints
        filtered_constraints = [original_constraints[i] for i in analysis.simplified_indices]

        new_query = Query(
            constraints=filtered_constraints,
            result=kquery.query.result
        )

        new_kquery = NewKQuery(
            arrays=kquery.arrays.copy(),
            query=new_query,
            named_exprs=kquery.named_exprs.copy()
        )

        return new_kquery


if __name__ == "__main__":
    # Test with extracted_data.json
    import json

    if len(sys.argv) > 1:
        # Test with kquery file directly
        from extractor.parsers.kquery_parser import parse_kquery

        kquery_path = sys.argv[1]
        kquery = parse_kquery(kquery_path)

        eliminator = RedundancyEliminator(timeout_ms=10000)
        result = eliminator.analyze_kquery(kquery)

        print(f"\n=== Results ===")
        print(f"Tautologies: {result.tautologies}")
        print(f"Contradictions: {result.contradictions}")
        print(f"Implied: {result.implied}")
        print(f"Retained indices: {result.simplified_indices}")

    else:
        print("Usage: python3 redundancy_eliminator.py <kquery_file>")
        print("   or: python3 redundancy_eliminator.py <extracted_data.json>")
