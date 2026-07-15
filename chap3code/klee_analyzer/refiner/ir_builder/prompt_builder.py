"""
Prompt Builder

Constructs structured LLM prompts for vulnerability detection from KLEE analysis results.

Output format:
{
  "task_description": "...",
  "code_context": {...},
  "execution_paths": [...],
  "constraint_summary": {...},
  "questions_for_analysis": [...]
}
"""

import sys
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, asdict
import json

# Handle imports
try:
    from ..utils.z3_helper import convert_kquery_to_z3
    from ..analyzers.redundancy_eliminator import RedundancyEliminator
    from ..analyzers.constraint_simplifier import ConstraintSimplifier
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from refiner.utils.z3_helper import convert_kquery_to_z3
    from refiner.analyzers.redundancy_eliminator import RedundancyEliminator
    from refiner.analyzers.constraint_simplifier import ConstraintSimplifier


@dataclass
class LLMPrompt:
    """Structured prompt for LLM vulnerability detection"""
    task_description: str
    code_context: Dict[str, Any]
    execution_paths: List[Dict[str, Any]]
    constraint_summary: Dict[str, Any]
    questions_for_analysis: List[str]


class PromptBuilder:
    """
    Builds structured LLM prompts from KLEE analysis results

    MVP version: Focus on basic structure with constraint analysis
    """

    def __init__(self):
        """Initialize prompt builder"""
        self.eliminator = RedundancyEliminator(timeout_ms=10000)
        self.simplifier = ConstraintSimplifier()

    def build_task_description(self, metadata: Dict) -> str:
        """
        Build task description for LLM

        Args:
            metadata: KLEE execution metadata

        Returns:
            Task description string
        """
        command = metadata.get('command', 'N/A')
        stats = metadata.get('statistics', {})
        explored_paths = stats.get('explored_paths', 0)
        errors = stats.get('completed_paths', 0) < explored_paths

        task = f"""# Symbolic Execution Vulnerability Analysis

## Task
Analyze the following symbolic execution results to identify potential security vulnerabilities.

## Context
- KLEE Command: {command}
- Explored Paths: {explored_paths}
- Test Cases Generated: {stats.get('generated_tests', 0)}
- Total Instructions: {stats.get('total_instructions', 0)}
- Errors Detected: {'Yes' if errors else 'No'}

## Your Goal
1. Examine the execution paths and constraints
2. Identify suspicious patterns or constraint violations
3. Determine if any paths lead to exploitable vulnerabilities
4. Provide concrete recommendations for fixing identified issues
"""
        return task

    def build_code_context(self, test_case: Dict) -> Dict[str, Any]:
        """
        Build code context from test case

        Args:
            test_case: Single test case data

        Returns:
            Code context dictionary
        """
        context = {
            "test_id": test_case.get('test_id'),
            "has_error": test_case.get('error_info') is not None,
        }

        # Error information
        if test_case.get('error_info'):
            error = test_case['error_info']
            context['error'] = {
                'type': error.get('error_type'),
                'file': error.get('file'),
                'line': error.get('line'),
                'stack_depth': len(error.get('stack', []))
            }

        # Symbolic variables
        symbolic_objs = test_case.get('symbolic_objects', [])
        context['symbolic_variables'] = [
            {
                'name': obj['name'],
                'size_bytes': obj['size'],
                'concrete_value_hex': obj['data_hex']
            }
            for obj in symbolic_objs
        ]

        return context

    def build_execution_path(self, test_case: Dict, z3_analysis: Dict = None) -> Dict[str, Any]:
        """
        Build execution path summary

        Args:
            test_case: Test case data
            z3_analysis: Optional Z3 analysis results

        Returns:
            Execution path dictionary
        """
        path = {
            'test_id': test_case.get('test_id'),
            'symbolic_inputs': [],
            'constraints': [],
            'outcome': 'error' if test_case.get('error_info') else 'success'
        }

        # Symbolic inputs
        for obj in test_case.get('symbolic_objects', []):
            path['symbolic_inputs'].append({
                'variable': obj['name'],
                'size': obj['size'],
                'value': obj['data_hex']
            })

        # Constraints (if available and analyzed)
        if z3_analysis:
            path['constraints'] = z3_analysis.get('simplified_constraints', [])
            path['constraint_analysis'] = {
                'total': z3_analysis.get('total_constraints', 0),
                'redundant': z3_analysis.get('redundant_count', 0),
                'complexity_reduction': f"{z3_analysis.get('complexity_reduction', 0):.1f}%"
            }

        # Error details
        if test_case.get('error_info'):
            error = test_case['error_info']
            path['error_details'] = {
                'type': error.get('error_type'),
                'location': f"{error.get('file', 'unknown')}:{error.get('line', 0)}",
                'call_stack': [
                    f"{frame.get('function', 'unknown')} at {frame.get('file', 'unknown')}:{frame.get('line', 0)}"
                    for frame in error.get('stack', [])[:5]  # Top 5 frames
                ]
            }

        return path

    def build_constraint_summary(self, all_test_cases: List[Dict]) -> Dict[str, Any]:
        """
        Build constraint summary across all test cases

        Args:
            all_test_cases: List of all test cases

        Returns:
            Constraint summary dictionary
        """
        summary = {
            'total_test_cases': len(all_test_cases),
            'error_count': sum(1 for tc in all_test_cases if tc.get('error_info')),
            'unique_symbolic_variables': set(),
            'common_patterns': []
        }

        # Collect unique symbolic variables
        for tc in all_test_cases:
            for obj in tc.get('symbolic_objects', []):
                summary['unique_symbolic_variables'].add(obj['name'])

        summary['unique_symbolic_variables'] = list(summary['unique_symbolic_variables'])

        # Identify common error patterns
        error_types = {}
        for tc in all_test_cases:
            if tc.get('error_info'):
                error_type = tc['error_info'].get('error_type', 'unknown')
                error_types[error_type] = error_types.get(error_type, 0) + 1

        summary['error_distribution'] = error_types

        return summary

    def build_analysis_questions(self, test_cases: List[Dict]) -> List[str]:
        """
        Build guiding questions for LLM analysis

        Args:
            test_cases: List of test cases

        Returns:
            List of analysis questions
        """
        has_errors = any(tc.get('error_info') for tc in test_cases)
        error_types = set(
            tc['error_info'].get('error_type', '')
            for tc in test_cases
            if tc.get('error_info')
        )

        questions = [
            "What security-relevant properties do the path constraints reveal?",
            "Are there any patterns suggesting input validation failures?",
            "Do any execution paths indicate potential buffer overflows, null pointer dereferences, or similar memory safety issues?",
        ]

        if has_errors:
            questions.extend([
                f"What are the root causes of the detected errors: {', '.join(error_types)}?",
                "Can these errors be triggered maliciously with crafted inputs?",
                "What are the security implications of each error type?"
            ])

        questions.extend([
            "Are there any constraints that suggest boundary condition vulnerabilities?",
            "What concrete attack vectors can be constructed from these execution traces?",
            "What are your recommended fixes for each identified vulnerability?"
        ])

        return questions

    def build_prompt(self, extracted_data: Dict) -> LLMPrompt:
        """
        Build complete LLM prompt from extracted data

        Args:
            extracted_data: Parsed extracted_data.json

        Returns:
            LLMPrompt object
        """
        metadata = extracted_data.get('metadata', {})
        test_cases = extracted_data.get('test_cases', [])

        # Build components
        task_desc = self.build_task_description(metadata)

        # Build code context and execution paths
        execution_paths = []
        for tc in test_cases:
            # For MVP, we don't run Z3 analysis on each test case
            # (would be slow and may not have constraints)
            path = self.build_execution_path(tc)
            execution_paths.append(path)

        # Build overall context from first test case (or most interesting one)
        code_context = {}
        if test_cases:
            # Prioritize test cases with errors
            interesting_tc = next((tc for tc in test_cases if tc.get('error_info')), test_cases[0])
            code_context = self.build_code_context(interesting_tc)

        constraint_summary = self.build_constraint_summary(test_cases)
        questions = self.build_analysis_questions(test_cases)

        prompt = LLMPrompt(
            task_description=task_desc,
            code_context=code_context,
            execution_paths=execution_paths,
            constraint_summary=constraint_summary,
            questions_for_analysis=questions
        )

        return prompt

    def save_prompt(self, prompt: LLMPrompt, output_path: str):
        """
        Save LLM prompt to JSON file

        Args:
            prompt: LLMPrompt object
            output_path: Output file path
        """
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, 'w') as f:
            json.dump(asdict(prompt), f, indent=2, ensure_ascii=False)

        return output_file


if __name__ == "__main__":
    # Test prompt builder
    if len(sys.argv) > 1:
        extracted_data_path = sys.argv[1]

        with open(extracted_data_path, 'r') as f:
            extracted_data = json.load(f)

        builder = PromptBuilder()
        prompt = builder.build_prompt(extracted_data)

        print("=== LLM Prompt Preview ===\n")
        print(prompt.task_description)
        print("\n=== Code Context ===")
        print(json.dumps(prompt.code_context, indent=2))
        print(f"\n=== Execution Paths ({len(prompt.execution_paths)}) ===")
        if prompt.execution_paths:
            print(json.dumps(prompt.execution_paths[0], indent=2)[:500] + "...")
        print("\n=== Constraint Summary ===")
        print(json.dumps(prompt.constraint_summary, indent=2))
        print("\n=== Analysis Questions ===")
        for i, q in enumerate(prompt.questions_for_analysis, 1):
            print(f"{i}. {q}")

        # Save to output directory
        output_path = "output/llm_prompt.json"
        output_file = builder.save_prompt(prompt, output_path)
        print(f"\n💾 Saved to: {output_file}")

    else:
        print("Usage: python3 prompt_builder.py <extracted_data.json>")
