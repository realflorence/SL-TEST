"""
Error File Parser

Parses KLEE .err files which contain error information from failed test cases.
"""

import re
from dataclasses import dataclass, field
from typing import Optional, List, Dict
from pathlib import Path


@dataclass
class StackFrame:
    """Represents a single frame in the call stack"""
    frame_id: str  # e.g., "000009048"
    llvm_line: Optional[int]  # LLVM IR line number
    function: str
    arguments: Optional[str]  # Function arguments if available
    file: Optional[str]  # Source file path
    line: Optional[int]  # Source line number

    def to_dict(self):
        return {
            "frame_id": self.frame_id,
            "llvm_line": self.llvm_line,
            "function": self.function,
            "arguments": self.arguments,
            "file": self.file,
            "line": self.line
        }


@dataclass
class ErrorInfo:
    """Represents parsed KLEE error data"""
    error_type: str  # e.g., "memory error: out of bound pointer"
    file: Optional[str]  # Source file where error occurred
    line: Optional[int]  # Source line number
    assembly_ll_line: Optional[int]  # LLVM IR line number
    state: Optional[int]  # State ID

    stack: List[StackFrame] = field(default_factory=list)
    info: Dict[str, str] = field(default_factory=dict)  # Additional error-specific info

    def to_dict(self):
        return {
            "error_type": self.error_type,
            "file": self.file,
            "line": self.line,
            "assembly_ll_line": self.assembly_ll_line,
            "state": self.state,
            "stack": [frame.to_dict() for frame in self.stack],
            "info": self.info
        }


class ErrParser:
    """Parser for KLEE .err files"""

    def __init__(self):
        self.file_path: Optional[Path] = None

    def parse(self, file_path: str) -> ErrorInfo:
        """
        Parse a KLEE .err file

        Args:
            file_path: Path to the .err file

        Returns:
            ErrorInfo object containing parsed data

        Raises:
            IOError: If file cannot be read
        """
        self.file_path = Path(file_path)

        with open(file_path, 'r') as f:
            content = f.read()

        # Extract error type (first line after "Error: ")
        error_match = re.search(r'Error:\s*(.+)', content)
        error_type = error_match.group(1).strip() if error_match else "Unknown"

        # Extract file
        file_match = re.search(r'File:\s*(.+)', content)
        error_file = file_match.group(1).strip() if file_match else None

        # Extract line number
        line_match = re.search(r'Line:\s*(\d+)', content)
        error_line = int(line_match.group(1)) if line_match else None

        # Extract assembly.ll line
        asm_line_match = re.search(r'assembly\.ll line:\s*(\d+)', content)
        asm_line = int(asm_line_match.group(1)) if asm_line_match else None

        # Extract state
        state_match = re.search(r'State:\s*(\d+)', content)
        state = int(state_match.group(1)) if state_match else None

        # Extract stack trace
        stack = self._parse_stack(content)

        # Extract info section
        info = self._parse_info(content)

        return ErrorInfo(
            error_type=error_type,
            file=error_file,
            line=error_line,
            assembly_ll_line=asm_line,
            state=state,
            stack=stack,
            info=info
        )

    def _parse_stack(self, content: str) -> List[StackFrame]:
        """Parse the Stack section"""
        stack = []

        # Find the Stack section
        stack_match = re.search(r'Stack:\s*\n(.*?)(?=\nInfo:|$)', content, re.DOTALL)
        if not stack_match:
            return stack

        stack_text = stack_match.group(1)

        # Parse each stack frame
        # Format: #<frame_id><llvm_line> in <function>(<args>) at <file>:<line>
        # Or: #<frame_id><llvm_line> in <function>(<args>)
        frame_pattern = r'#(\d+)(\d{5,})\s+in\s+([^(]+)\(([^)]*)\)(?:\s+at\s+([^:]+):(\d+))?'

        for match in re.finditer(frame_pattern, stack_text):
            frame_id = match.group(1) + match.group(2)
            llvm_line = int(match.group(2))
            function = match.group(3).strip()
            arguments = match.group(4).strip() if match.group(4) else None
            file = match.group(5) if match.group(5) else None
            line = int(match.group(6)) if match.group(6) else None

            frame = StackFrame(
                frame_id=frame_id,
                llvm_line=llvm_line,
                function=function,
                arguments=arguments,
                file=file,
                line=line
            )
            stack.append(frame)

        return stack

    def _parse_info(self, content: str) -> Dict[str, str]:
        """Parse the Info section"""
        info = {}

        # Find the Info section
        info_match = re.search(r'Info:\s*\n(.*)', content, re.DOTALL)
        if not info_match:
            return info

        info_text = info_match.group(1)

        # Extract key-value pairs (simple format: "key: value")
        # For more complex formats (like memory info), we'll store as text
        lines = info_text.strip().split('\n')

        for line in lines:
            line = line.strip()
            if ':' in line and not line.startswith('\t'):
                # Simple key-value
                key, value = line.split(':', 1)
                info[key.strip()] = value.strip()
            elif line:
                # Continuation or complex info, append to last key
                if info:
                    last_key = list(info.keys())[-1]
                    info[last_key] += '\n' + line

        return info

    def parse_to_dict(self, file_path: str) -> dict:
        """
        Parse an err file and return a dictionary

        Args:
            file_path: Path to the .err file

        Returns:
            Dictionary representation of the error data
        """
        error_info = self.parse(file_path)
        return error_info.to_dict()


def parse_err(file_path: str) -> ErrorInfo:
    """Convenience function to parse an err file"""
    parser = ErrParser()
    return parser.parse(file_path)


if __name__ == "__main__":
    # Simple test
    import sys
    if len(sys.argv) > 1:
        err_path = sys.argv[1]
        parser = ErrParser()
        error = parser.parse(err_path)

        print(f"Error Type: {error.error_type}")
        print(f"File: {error.file}")
        print(f"Line: {error.line}")
        print(f"Assembly Line: {error.assembly_ll_line}")
        print(f"State: {error.state}")

        print(f"\nStack Trace ({len(error.stack)} frames):")
        for i, frame in enumerate(error.stack):
            print(f"  Frame {i}:")
            print(f"    Function: {frame.function}")
            if frame.file and frame.line:
                print(f"    Location: {frame.file}:{frame.line}")
            print(f"    LLVM Line: {frame.llvm_line}")

        if error.info:
            print(f"\nAdditional Info:")
            for key, value in error.info.items():
                print(f"  {key}: {value[:100]}...")  # Truncate long values
