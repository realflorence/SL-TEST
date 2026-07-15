"""
IStats Parser

Parses KLEE run.istats files which contain per-instruction execution statistics.

Format (KCachegrind-like):
  version: 1
  creator: klee
  positions: instr line
  event: Icov : CoveredInstructions
  event: I : Instructions
  ...
  ob=assembly.ll
  fl=source_file.c
  fn=function_name
  267 191 1 0 0 0 1 ...  # LLVM_line source_line event_values...
"""

import re
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from pathlib import Path


@dataclass
class InstructionStats:
    """Statistics for a single LLVM instruction"""
    llvm_line: int          # Line number in assembly.ll
    source_line: int        # Line number in source file
    covered: bool           # Whether instruction was covered (Icov)
    exec_count: int         # Number of times executed (I)
    forks: int             # Number of forks at this instruction
    queries: int           # Number of constraint queries

    # Context
    function: str = ""
    source_file: str = ""

    # Raw event values
    event_values: Dict[str, int] = field(default_factory=dict)


@dataclass
class FunctionStats:
    """Aggregated statistics for a function"""
    name: str
    source_file: str
    instructions: List[InstructionStats]

    @property
    def covered_count(self) -> int:
        return sum(1 for instr in self.instructions if instr.covered)

    @property
    def total_count(self) -> int:
        return len(self.instructions)

    @property
    def coverage_percent(self) -> float:
        if self.total_count == 0:
            return 0.0
        return 100.0 * self.covered_count / self.total_count


@dataclass
class IStatsData:
    """Complete istats file data"""
    version: int
    creator: str
    pid: Optional[int]
    cmd: str

    # Event definitions
    event_names: List[str]  # e.g., ['Icov', 'Forks', 'I', ...]
    event_descriptions: Dict[str, str]  # e.g., {'Icov': 'CoveredInstructions', ...}

    # Function statistics
    functions: List[FunctionStats]

    def get_covered_instructions(self) -> List[InstructionStats]:
        """Get all covered instructions across all functions"""
        covered = []
        for func in self.functions:
            covered.extend([instr for instr in func.instructions if instr.covered])
        return covered

    def get_execution_sequence(self) -> List[InstructionStats]:
        """Get instructions in execution order (by exec_count > 0)"""
        executed = []
        for func in self.functions:
            executed.extend([instr for instr in func.instructions if instr.exec_count > 0])
        # Sort by LLVM line number as proxy for execution order
        executed.sort(key=lambda x: x.llvm_line)
        return executed


class IStatsParser:
    """Parser for KLEE run.istats files"""

    def __init__(self):
        self.event_names = []
        self.event_descriptions = {}
        self.event_indices = {}  # event_name -> index in data row

    def parse(self, istats_path: str) -> IStatsData:
        """
        Parse a run.istats file

        Args:
            istats_path: Path to run.istats file

        Returns:
            IStatsData object
        """
        with open(istats_path, 'r') as f:
            lines = f.readlines()

        # Parse header
        version = 1
        creator = "klee"
        pid = None
        cmd = ""

        line_idx = 0

        # Parse metadata
        while line_idx < len(lines):
            line = lines[line_idx].strip()

            if line.startswith('version:'):
                version = int(line.split(':')[1].strip())
            elif line.startswith('creator:'):
                creator = line.split(':')[1].strip()
            elif line.startswith('pid:'):
                pid = int(line.split(':')[1].strip())
            elif line.startswith('cmd:'):
                cmd = line.split(':')[1].strip()
            elif line.startswith('event:'):
                # event: Icov : CoveredInstructions
                match = re.match(r'event:\s+(\w+)\s*:\s*(.+)', line)
                if match:
                    event_name = match.group(1)
                    event_desc = match.group(2)
                    self.event_descriptions[event_name] = event_desc
            elif line.startswith('events:'):
                # events: Icov Forks Ireal Itime I UCdist Rtime States Iuncov Q Qiv Qv Qtime
                event_line = line.split(':')[1].strip()
                self.event_names = event_line.split()
                # Build index mapping
                for i, name in enumerate(self.event_names):
                    self.event_indices[name] = i
                line_idx += 1
                break

            line_idx += 1

        # Parse function data
        functions = []
        current_file = ""
        current_function = ""
        current_instructions = []

        while line_idx < len(lines):
            line = lines[line_idx].strip()

            if not line:
                line_idx += 1
                continue

            if line.startswith('ob='):
                # Object file (usually assembly.ll)
                pass
            elif line.startswith('fl='):
                # Source file
                current_file = line.split('=')[1]
            elif line.startswith('fn='):
                # Function name - save previous function if exists
                if current_function and current_instructions:
                    functions.append(FunctionStats(
                        name=current_function,
                        source_file=current_file,
                        instructions=current_instructions
                    ))

                current_function = line.split('=')[1]
                current_instructions = []
            else:
                # Instruction data line
                # Format: llvm_line source_line event1 event2 ...
                parts = line.split()
                if len(parts) >= 2 + len(self.event_names):
                    llvm_line = int(parts[0])
                    source_line = int(parts[1])

                    # Extract event values
                    event_values = {}
                    for i, event_name in enumerate(self.event_names):
                        value = int(parts[2 + i])
                        event_values[event_name] = value

                    # Create instruction stats
                    instr = InstructionStats(
                        llvm_line=llvm_line,
                        source_line=source_line,
                        covered=event_values.get('Icov', 0) > 0,
                        exec_count=event_values.get('I', 0),
                        forks=event_values.get('Forks', 0),
                        queries=event_values.get('Q', 0),
                        function=current_function,
                        source_file=current_file,
                        event_values=event_values
                    )
                    current_instructions.append(instr)

            line_idx += 1

        # Save last function
        if current_function and current_instructions:
            functions.append(FunctionStats(
                name=current_function,
                source_file=current_file,
                instructions=current_instructions
            ))

        return IStatsData(
            version=version,
            creator=creator,
            pid=pid,
            cmd=cmd,
            event_names=self.event_names,
            event_descriptions=self.event_descriptions,
            functions=functions
        )


def parse_istats(istats_path: str) -> IStatsData:
    """Convenience function to parse istats file"""
    parser = IStatsParser()
    return parser.parse(istats_path)


if __name__ == "__main__":
    # Test parser
    import sys
    import json

    if len(sys.argv) > 1:
        istats_path = sys.argv[1]
        istats = parse_istats(istats_path)

        print(f"=== IStats Summary ===")
        print(f"Version: {istats.version}")
        print(f"Creator: {istats.creator}")
        print(f"PID: {istats.pid}")
        print(f"Command: {istats.cmd}")
        print(f"\nEvent types: {', '.join(istats.event_names)}")
        print(f"\nFunctions: {len(istats.functions)}")

        for func in istats.functions[:5]:
            print(f"\n  {func.name}")
            print(f"    File: {func.source_file}")
            print(f"    Instructions: {func.total_count}")
            print(f"    Covered: {func.covered_count} ({func.coverage_percent:.1f}%)")

        print(f"\n=== Covered Instructions ===")
        covered = istats.get_covered_instructions()
        print(f"Total covered: {len(covered)}")
        for instr in covered[:10]:
            print(f"  {instr.function}:{instr.llvm_line} (source: {instr.source_file}:{instr.source_line})")
    else:
        print("Usage: python3 istats_parser.py <run.istats>")
