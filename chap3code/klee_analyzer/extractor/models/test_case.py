"""
Test Case Data Model

Represents a single KLEE test case, integrating data from ktest, kquery, and err files.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict
from pathlib import Path

from .constraint import KQuery


@dataclass
class SymbolicObject:
    """Represents a symbolic object/variable in a test case"""
    name: str
    size: int
    data_hex: str
    data_bytes: List[int]

    @classmethod
    def from_ktest_object(cls, obj):
        """Create from a ktest parser object"""
        return cls(
            name=obj.name,
            size=obj.size,
            data_hex=obj.data.hex(),
            data_bytes=list(obj.data)
        )

    def to_dict(self):
        return {
            "name": self.name,
            "size": self.size,
            "data_hex": self.data_hex,
            "data_bytes": self.data_bytes
        }


@dataclass
class ErrorInfo:
    """Represents error information from .err file"""
    error_type: str
    file: Optional[str]
    line: Optional[int]
    assembly_ll_line: Optional[int]
    state: Optional[int]
    stack: List[Dict]  # Stack frames
    info: Dict[str, str]  # Additional error info

    @classmethod
    def from_err_parser(cls, err):
        """Create from err parser ErrorInfo object"""
        return cls(
            error_type=err.error_type,
            file=err.file,
            line=err.line,
            assembly_ll_line=err.assembly_ll_line,
            state=err.state,
            stack=[frame.to_dict() for frame in err.stack],
            info=err.info
        )

    def to_dict(self):
        return {
            "error_type": self.error_type,
            "file": self.file,
            "line": self.line,
            "assembly_ll_line": self.assembly_ll_line,
            "state": self.state,
            "stack": self.stack,
            "info": self.info
        }


@dataclass
class TestCase:
    """
    Represents a complete KLEE test case

    Integrates information from:
    - .ktest file (symbolic object values)
    - .kquery file (path constraints)
    - .err file (error information, if any)
    """
    test_id: str

    # File paths
    ktest_path: str
    kquery_path: Optional[str] = None
    err_path: Optional[str] = None

    # Parsed data
    symbolic_objects: List[SymbolicObject] = field(default_factory=list)
    constraints: Optional[KQuery] = None
    error_info: Optional[ErrorInfo] = None

    def to_dict(self):
        """Convert to dictionary for JSON serialization"""
        result = {
            "test_id": self.test_id,
            "ktest_path": self.ktest_path,
            "symbolic_objects": [obj.to_dict() for obj in self.symbolic_objects]
        }

        if self.kquery_path:
            result["kquery_path"] = self.kquery_path

        if self.constraints:
            result["constraints"] = self.constraints.to_dict()

        if self.err_path:
            result["err_path"] = self.err_path

        if self.error_info:
            result["error_info"] = self.error_info.to_dict()

        return result


@dataclass
class ExtractedData:
    """
    Represents the complete extracted data from a KLEE output directory

    This is the intermediate format (extracted_data.json) that will be
    further processed by the refiner.
    """
    klee_output_dir: str

    # Metadata from info file
    metadata: Dict

    # All test cases
    test_cases: List[TestCase] = field(default_factory=list)

    # Control flow path (global for the execution)
    control_flow_path: Optional[Dict] = None

    def to_dict(self):
        """Convert to dictionary for JSON serialization"""
        result = {
            "klee_output_dir": self.klee_output_dir,
            "metadata": self.metadata,
            "num_test_cases": len(self.test_cases),
            "test_cases": [tc.to_dict() for tc in self.test_cases]
        }

        if self.control_flow_path:
            result["control_flow_path"] = self.control_flow_path

        return result

    def save_json(self, output_path: str):
        """Save to JSON file"""
        import json
        from pathlib import Path

        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, 'w') as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)

        return output_file


if __name__ == "__main__":
    # Simple test
    test_case = TestCase(
        test_id="test000001",
        ktest_path="/path/to/test000001.ktest",
        symbolic_objects=[
            SymbolicObject("input_buf", 64, "0000", [0, 0])
        ]
    )

    print("TestCase example:")
    print(test_case.to_dict())
