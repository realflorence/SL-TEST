"""
Extractor CLI - Main program for extracting KLEE output data

Usage:
    python3 -m extractor.cli --klee-output <dir> --output-dir intermediate/
"""

import sys
import logging
from pathlib import Path
from typing import List
import json

# Handle imports
try:
    from .parsers.ktest_parser import parse_ktest
    from .parsers.kquery_parser import parse_kquery
    from .parsers.err_parser import parse_err
    from .parsers.info_parser import parse_info
    from .extractors.control_flow_extractor import extract_control_flow
    from .models.test_case import TestCase, SymbolicObject, ErrorInfo, ExtractedData
except ImportError:
    # When running as script
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from extractor.parsers.ktest_parser import parse_ktest
    from extractor.parsers.kquery_parser import parse_kquery
    from extractor.parsers.err_parser import parse_err
    from extractor.parsers.info_parser import parse_info
    from extractor.extractors.control_flow_extractor import extract_control_flow
    from extractor.models.test_case import TestCase, SymbolicObject, ErrorInfo, ExtractedData


# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)


class KLEEExtractor:
    """Extracts and parses KLEE symbolic execution output"""

    def __init__(self, klee_output_dir: str):
        self.klee_output_dir = Path(klee_output_dir)
        if not self.klee_output_dir.exists():
            raise ValueError(f"KLEE output directory does not exist: {klee_output_dir}")

        logger.info(f"Initialized extractor for: {self.klee_output_dir}")

    def extract(self) -> ExtractedData:
        """
        Extract all data from KLEE output directory

        Returns:
            ExtractedData object containing all parsed information
        """
        logger.info("="*60)
        logger.info("Starting extraction...")
        logger.info("="*60)

        # 1. Parse info file (metadata)
        metadata = self._parse_metadata()

        # 2. Find and parse all test cases
        test_cases = self._parse_test_cases()

        # 3. Extract control flow (if run.istats exists)
        control_flow_path = self._extract_control_flow(test_cases)

        # 4. Create ExtractedData object
        extracted_data = ExtractedData(
            klee_output_dir=str(self.klee_output_dir),
            metadata=metadata,
            test_cases=test_cases,
            control_flow_path=control_flow_path
        )

        logger.info("="*60)
        logger.info(f"Extraction complete!")
        logger.info(f"  Total test cases: {len(test_cases)}")
        logger.info(f"  Test cases with errors: {sum(1 for tc in test_cases if tc.error_info)}")
        logger.info(f"  Test cases with constraints: {sum(1 for tc in test_cases if tc.constraints)}")
        if control_flow_path:
            logger.info(f"  Control flow nodes: {control_flow_path.get('num_nodes', 0)}")
        logger.info("="*60)

        return extracted_data

    def _parse_metadata(self) -> dict:
        """Parse info file for metadata"""
        info_file = self.klee_output_dir / "info"

        if not info_file.exists():
            logger.warning("No info file found")
            return {}

        logger.info(f"📄 Parsing metadata (info file)...")
        try:
            info = parse_info(str(info_file))
            metadata = info.to_dict()
            logger.info(f"   ✅ Command: {metadata['command'][:60]}...")
            logger.info(f"   ✅ Explored paths: {metadata['statistics']['explored_paths']}")
            logger.info(f"   ✅ Generated tests: {metadata['statistics']['generated_tests']}")
            return metadata
        except Exception as e:
            logger.error(f"   ❌ Failed to parse info file: {e}")
            return {}

    def _parse_test_cases(self) -> List[TestCase]:
        """Find and parse all test cases"""
        # Find all .ktest files
        ktest_files = sorted(self.klee_output_dir.glob("*.ktest"))

        if not ktest_files:
            logger.warning("No .ktest files found")
            return []

        logger.info(f"\n🧪 Found {len(ktest_files)} test case(s)")

        test_cases = []
        for ktest_file in ktest_files:
            test_id = ktest_file.stem  # e.g., "test000001"

            try:
                test_case = self._parse_single_test_case(test_id, ktest_file)
                test_cases.append(test_case)
            except Exception as e:
                logger.error(f"   ❌ Failed to parse {test_id}: {e}")
                continue

        return test_cases

    def _parse_single_test_case(self, test_id: str, ktest_file: Path) -> TestCase:
        """Parse a single test case"""
        logger.info(f"\n   Processing {test_id}...")

        # 1. Parse ktest file (required)
        ktest = parse_ktest(str(ktest_file))
        symbolic_objects = [SymbolicObject.from_ktest_object(obj) for obj in ktest.objects]
        logger.info(f"      ✅ ktest: {len(symbolic_objects)} symbolic object(s)")

        test_case = TestCase(
            test_id=test_id,
            ktest_path=str(ktest_file),
            symbolic_objects=symbolic_objects
        )

        # 2. Parse kquery file (optional)
        kquery_file = ktest_file.with_suffix('.kquery')
        if kquery_file.exists():
            try:
                kquery = parse_kquery(str(kquery_file))
                test_case.kquery_path = str(kquery_file)
                test_case.constraints = kquery

                num_constraints = len(kquery.query.constraints) if kquery.query else 0
                num_arrays = len(kquery.arrays)
                logger.info(f"      ✅ kquery: {num_arrays} array(s), {num_constraints} constraint(s)")
            except Exception as e:
                logger.warning(f"      ⚠️  kquery parse failed: {e}")

        # 3. Parse err file (optional)
        err_files = list(self.klee_output_dir.glob(f"{test_id}.*.err"))
        if err_files:
            err_file = err_files[0]  # Take first error file
            try:
                err = parse_err(str(err_file))
                test_case.err_path = str(err_file)
                test_case.error_info = ErrorInfo.from_err_parser(err)
                logger.info(f"      ⚠️  error: {err.error_type}")
            except Exception as e:
                logger.warning(f"      ⚠️  err parse failed: {e}")

        return test_case

    def _extract_control_flow(self, test_cases: List[TestCase]) -> dict:
        """
        Extract control flow from run.istats

        Args:
            test_cases: List of parsed test cases (for error line detection)

        Returns:
            Control flow path dictionary, or None if istats not available
        """
        istats_file = self.klee_output_dir / "run.istats"

        if not istats_file.exists():
            logger.info("\n📊 No run.istats file found, skipping control flow extraction")
            return None

        logger.info(f"\n📊 Extracting control flow from run.istats...")

        try:
            # Find error LLVM line if any
            error_llvm_line = None
            for tc in test_cases:
                if tc.error_info and tc.error_info.assembly_ll_line:
                    error_llvm_line = tc.error_info.assembly_ll_line
                    break

            # Extract control flow
            cf_path = extract_control_flow(str(istats_file), error_llvm_line)

            logger.info(f"   ✅ Extracted {len(cf_path.nodes)} control flow nodes")
            logger.info(f"   Path summary: {cf_path.to_summary()[:100]}...")

            return cf_path.to_dict()

        except Exception as e:
            logger.warning(f"   ⚠️  Control flow extraction failed: {e}")
            return None


def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(
        description='Extract and parse KLEE symbolic execution output',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  # Extract from a single KLEE output directory
  python3 -m extractor.cli --klee-output /path/to/klee_out_baseline --output-dir intermediate/

  # Extract with custom output filename
  python3 -m extractor.cli --klee-output /path/to/klee_out_baseline --output extracted_data.json
        '''
    )

    parser.add_argument(
        '--klee-output',
        required=True,
        help='Path to KLEE output directory (e.g., klee_out_baseline)'
    )

    parser.add_argument(
        '--output-dir',
        default='intermediate',
        help='Output directory for extracted data (default: intermediate/)'
    )

    parser.add_argument(
        '--output',
        help='Output JSON file path (overrides --output-dir)'
    )

    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='INFO',
        help='Logging level (default: INFO)'
    )

    args = parser.parse_args()

    # Set log level
    logger.setLevel(getattr(logging, args.log_level))

    try:
        # Extract data
        extractor = KLEEExtractor(args.klee_output)
        extracted_data = extractor.extract()

        # Determine output path
        if args.output:
            output_path = args.output
        else:
            # Use output_dir + directory name
            klee_dir_name = Path(args.klee_output).name
            output_path = f"{args.output_dir}/{klee_dir_name}/extracted_data.json"

        # Save to JSON
        output_file = extracted_data.save_json(output_path)
        logger.info(f"\n💾 Output saved to: {output_file}")
        logger.info(f"   File size: {output_file.stat().st_size / 1024:.2f} KB")

        # Print summary
        print("\n" + "="*60)
        print("✅ EXTRACTION SUCCESSFUL")
        print("="*60)
        print(f"Output: {output_file}")
        print(f"Test cases: {len(extracted_data.test_cases)}")
        print(f"Errors found: {sum(1 for tc in extracted_data.test_cases if tc.error_info)}")

    except Exception as e:
        logger.error(f"\n❌ Extraction failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
