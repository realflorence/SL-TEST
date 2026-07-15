"""
KLEE Analyzer Refiner CLI

Refines extracted KLEE data and generates structured LLM prompts for vulnerability detection.

Usage:
    python3 -m refiner.cli --input <extracted_data.json> --output-dir <output_dir>
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Dict

# Setup path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from refiner.ir_builder.prompt_builder import PromptBuilder
from refiner.analyzers.redundancy_eliminator import RedundancyEliminator
from refiner.analyzers.constraint_simplifier import ConstraintSimplifier


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class KLEERefiner:
    """
    Refines KLEE extraction results and generates LLM prompts

    Pipeline:
    1. Load extracted_data.json
    2. (Optional) Apply Z3 constraint analysis
    3. Build LLM prompt
    4. Save llm_prompt.json
    """

    def __init__(self, input_path: str, output_dir: str, analyze_constraints: bool = False):
        """
        Initialize refiner

        Args:
            input_path: Path to extracted_data.json
            output_dir: Output directory for llm_prompt.json
            analyze_constraints: Whether to run Z3 constraint analysis (slower)
        """
        self.input_path = Path(input_path)
        self.output_dir = Path(output_dir)
        self.analyze_constraints = analyze_constraints

        self.prompt_builder = PromptBuilder()
        if analyze_constraints:
            self.eliminator = RedundancyEliminator()
            self.simplifier = ConstraintSimplifier()

    def load_extracted_data(self) -> Dict:
        """Load extracted_data.json"""
        logger.info(f"Loading extracted data: {self.input_path}")

        if not self.input_path.exists():
            raise FileNotFoundError(f"Input file not found: {self.input_path}")

        with open(self.input_path, 'r') as f:
            data = json.load(f)

        logger.info(f"   ✅ Loaded {data.get('num_test_cases', 0)} test cases")
        return data

    def refine(self) -> str:
        """
        Run refinement pipeline

        Returns:
            Path to generated llm_prompt.json
        """
        logger.info("="*80)
        logger.info("KLEE ANALYZER REFINER")
        logger.info("="*80)

        # Load data
        extracted_data = self.load_extracted_data()

        # Optional: Z3 constraint analysis
        if self.analyze_constraints:
            logger.info("\n📊 Running Z3 constraint analysis...")
            # TODO: Implement constraint analysis integration
            # For MVP, we skip this and use basic prompt building
            logger.info("   ⚠️  Z3 analysis integration not yet implemented in MVP")

        # Build prompt
        logger.info("\n📝 Building LLM prompt...")
        prompt = self.prompt_builder.build_prompt(extracted_data)

        # Determine output filename
        input_stem = self.input_path.parent.name  # e.g., "klee_out_baseline"
        output_filename = f"{input_stem}_llm_prompt.json"
        output_path = self.output_dir / output_filename

        # Save prompt
        logger.info(f"\n💾 Saving LLM prompt...")
        output_file = self.prompt_builder.save_prompt(prompt, str(output_path))
        logger.info(f"   ✅ Saved to: {output_file}")

        # Summary
        logger.info("\n" + "="*80)
        logger.info("✅ REFINEMENT SUCCESSFUL")
        logger.info("="*80)
        logger.info(f"Input: {self.input_path}")
        logger.info(f"Output: {output_file}")
        logger.info(f"Test cases: {extracted_data.get('num_test_cases', 0)}")
        logger.info(f"Errors found: {sum(1 for tc in extracted_data.get('test_cases', []) if tc.get('error_info'))}")
        logger.info(f"Output size: {output_file.stat().st_size / 1024:.2f} KB")

        return str(output_file)


def main():
    """Main CLI entry point"""
    parser = argparse.ArgumentParser(
        description='KLEE Analyzer Refiner - Generate LLM prompts from extracted KLEE data',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic usage
  python3 -m refiner.cli --input intermediate/klee_out_baseline/extracted_data.json --output-dir output

  # With constraint analysis (slower)
  python3 -m refiner.cli --input intermediate/klee_out_baseline/extracted_data.json --output-dir output --analyze-constraints
        """
    )

    parser.add_argument(
        '--input',
        required=True,
        help='Path to extracted_data.json'
    )

    parser.add_argument(
        '--output-dir',
        required=True,
        help='Output directory for llm_prompt.json'
    )

    parser.add_argument(
        '--analyze-constraints',
        action='store_true',
        help='Run Z3 constraint analysis (slower, more detailed)'
    )

    args = parser.parse_args()

    try:
        refiner = KLEERefiner(
            input_path=args.input,
            output_dir=args.output_dir,
            analyze_constraints=args.analyze_constraints
        )
        refiner.refine()

    except Exception as e:
        logger.error(f"❌ Refinement failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
