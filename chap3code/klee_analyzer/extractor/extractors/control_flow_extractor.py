"""
Control Flow Extractor

Extracts control flow paths from KLEE execution traces using istats data.

Generates path summaries in the format:
[Entry -> Condition_Check(line_42) -> Loop_Body(lines_45-52) -> Vulnerable_Call(line_58) -> Exit]

With semantic tags:
[IF_BRANCH_TRUE, LOOP_ITERATION, FUNCTION_CALL, ERROR_PATH]
"""

import sys
from pathlib import Path
from typing import List, Dict, Optional, Set, Tuple
from dataclasses import dataclass, field
from enum import Enum

# Handle imports
try:
    from ..parsers.istats_parser import parse_istats, IStatsData, InstructionStats
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from extractor.parsers.istats_parser import parse_istats, IStatsData, InstructionStats


class NodeType(Enum):
    """Types of control flow nodes"""
    ENTRY = "Entry"
    EXIT = "Exit"
    FUNCTION_CALL = "Function_Call"
    CONDITION = "Condition_Check"
    LOOP = "Loop_Body"
    ERROR = "Error_Location"
    BASIC_BLOCK = "Basic_Block"


class SemanticTag(Enum):
    """Semantic tags for path understanding"""
    IF_BRANCH_TRUE = "IF_BRANCH_TRUE"
    IF_BRANCH_FALSE = "IF_BRANCH_FALSE"
    LOOP_ITERATION = "LOOP_ITERATION"
    FUNCTION_CALL = "FUNCTION_CALL"
    FUNCTION_RETURN = "FUNCTION_RETURN"
    ERROR_PATH = "ERROR_PATH"
    NORMAL_PATH = "NORMAL_PATH"


@dataclass
class ControlFlowNode:
    """Represents a node in the control flow graph"""
    node_type: NodeType
    function: str
    llvm_lines: List[int]
    source_lines: List[int]
    source_file: str

    # Instruction details
    exec_count: int = 0
    has_fork: bool = False
    has_query: bool = False

    # Semantic information
    tags: List[SemanticTag] = field(default_factory=list)
    description: str = ""

    def get_line_range(self) -> str:
        """Get formatted line range"""
        if not self.source_lines:
            return "unknown"
        if len(self.source_lines) == 1:
            return str(self.source_lines[0])
        return f"{min(self.source_lines)}-{max(self.source_lines)}"

    def to_summary_string(self) -> str:
        """Generate summary string for this node"""
        line_range = self.get_line_range()

        if self.node_type == NodeType.ENTRY:
            return f"Entry({self.function})"
        elif self.node_type == NodeType.EXIT:
            return f"Exit({self.function})"
        elif self.node_type == NodeType.FUNCTION_CALL:
            return f"{self.function}(line_{line_range})"
        elif self.node_type == NodeType.CONDITION:
            return f"Condition_Check(line_{line_range})"
        elif self.node_type == NodeType.LOOP:
            return f"Loop_Body(lines_{line_range})"
        elif self.node_type == NodeType.ERROR:
            return f"ERROR_LOCATION(line_{line_range})"
        else:
            return f"{self.function}(lines_{line_range})"


@dataclass
class ControlFlowPath:
    """Represents a complete execution path"""
    nodes: List[ControlFlowNode]
    tags: List[SemanticTag] = field(default_factory=list)
    error_occurred: bool = False

    def to_summary(self) -> str:
        """Generate path summary string"""
        node_summaries = [node.to_summary_string() for node in self.nodes]
        return " -> ".join(node_summaries)

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization"""
        return {
            'path_summary': self.to_summary(),
            'num_nodes': len(self.nodes),
            'tags': [tag.value for tag in self.tags],
            'error_occurred': self.error_occurred,
            'nodes': [
                {
                    'type': node.node_type.value,
                    'function': node.function,
                    'line_range': node.get_line_range(),
                    'source_file': node.source_file,
                    'exec_count': node.exec_count,
                    'has_fork': node.has_fork,
                    'tags': [tag.value for tag in node.tags]
                }
                for node in self.nodes
            ]
        }


class ControlFlowExtractor:
    """
    Extracts control flow paths from KLEE istats data

    Uses heuristics to identify control flow structures:
    - Function boundaries
    - Branch points (where forks occur)
    - Loop iterations (repeated instruction execution)
    - Error locations
    """

    def __init__(self, istats_data: IStatsData):
        """
        Initialize extractor

        Args:
            istats_data: Parsed istats data
        """
        self.istats = istats_data
        self.function_entries = self._identify_function_entries()

    def _identify_function_entries(self) -> Dict[str, int]:
        """Identify entry points for each function"""
        entries = {}
        for func in self.istats.functions:
            if func.instructions:
                # First covered instruction is the entry
                covered = [i for i in func.instructions if i.covered]
                if covered:
                    entries[func.name] = covered[0].llvm_line
        return entries

    def _group_consecutive_instructions(self, instructions: List[InstructionStats],
                                       max_gap: int = 5) -> List[List[InstructionStats]]:
        """
        Group consecutive instructions into basic blocks

        Args:
            instructions: List of instructions
            max_gap: Maximum gap between consecutive instructions

        Returns:
            List of instruction groups (basic blocks)
        """
        if not instructions:
            return []

        groups = []
        current_group = [instructions[0]]

        for i in range(1, len(instructions)):
            prev_line = instructions[i-1].llvm_line
            curr_line = instructions[i].llvm_line

            # Check if consecutive (within max_gap)
            if curr_line - prev_line <= max_gap:
                current_group.append(instructions[i])
            else:
                # Start new group
                groups.append(current_group)
                current_group = [instructions[i]]

        # Add last group
        if current_group:
            groups.append(current_group)

        return groups

    def _classify_node_type(self, instructions: List[InstructionStats]) -> NodeType:
        """
        Classify a group of instructions as a control flow node type

        Heuristics:
        - Has forks -> Condition
        - Exec count > 1 -> Loop
        - Function call in group -> Function Call
        - Otherwise -> Basic Block
        """
        if not instructions:
            return NodeType.BASIC_BLOCK

        # Check for forks (branch points)
        has_fork = any(instr.forks > 0 for instr in instructions)
        if has_fork:
            return NodeType.CONDITION

        # Check for loop (high execution count)
        max_exec = max(instr.exec_count for instr in instructions)
        if max_exec > 1:
            return NodeType.LOOP

        # Default
        return NodeType.BASIC_BLOCK

    def _add_semantic_tags(self, node: ControlFlowNode, prev_node: Optional[ControlFlowNode]):
        """Add semantic tags to a node based on context"""
        # Tag function calls
        if node.node_type == NodeType.FUNCTION_CALL:
            node.tags.append(SemanticTag.FUNCTION_CALL)

        # Tag branches
        if node.node_type == NodeType.CONDITION:
            if node.has_fork:
                # Could be either branch, mark as branch decision
                node.tags.append(SemanticTag.IF_BRANCH_TRUE)

        # Tag loops
        if node.node_type == NodeType.LOOP:
            node.tags.append(SemanticTag.LOOP_ITERATION)

        # Tag errors
        if node.node_type == NodeType.ERROR:
            node.tags.append(SemanticTag.ERROR_PATH)

    def extract_path(self, error_line: Optional[int] = None) -> ControlFlowPath:
        """
        Extract control flow path from istats data

        Args:
            error_line: LLVM line number where error occurred (if any)

        Returns:
            ControlFlowPath object
        """
        # Get covered instructions in execution order
        covered = self.istats.get_covered_instructions()

        if not covered:
            # No execution
            return ControlFlowPath(nodes=[], error_occurred=False)

        # Group into basic blocks
        instruction_groups = self._group_consecutive_instructions(covered)

        # Build control flow nodes
        nodes = []

        # Add entry node
        if covered:
            first_instr = covered[0]
            entry_node = ControlFlowNode(
                node_type=NodeType.ENTRY,
                function=first_instr.function,
                llvm_lines=[first_instr.llvm_line],
                source_lines=[first_instr.source_line],
                source_file=first_instr.source_file
            )
            nodes.append(entry_node)

        # Process instruction groups
        prev_node = None
        for group in instruction_groups:
            if not group:
                continue

            # Classify node type
            node_type = self._classify_node_type(group)

            # Check if this is error location
            if error_line and any(instr.llvm_line == error_line for instr in group):
                node_type = NodeType.ERROR

            # Create node
            node = ControlFlowNode(
                node_type=node_type,
                function=group[0].function,
                llvm_lines=[instr.llvm_line for instr in group],
                source_lines=[instr.source_line for instr in group if instr.source_line > 0],
                source_file=group[0].source_file,
                exec_count=sum(instr.exec_count for instr in group),
                has_fork=any(instr.forks > 0 for instr in group),
                has_query=any(instr.queries > 0 for instr in group)
            )

            # Add semantic tags
            self._add_semantic_tags(node, prev_node)

            nodes.append(node)
            prev_node = node

        # Add exit node
        if covered:
            last_instr = covered[-1]
            exit_node = ControlFlowNode(
                node_type=NodeType.EXIT,
                function=last_instr.function,
                llvm_lines=[last_instr.llvm_line],
                source_lines=[last_instr.source_line],
                source_file=last_instr.source_file
            )
            nodes.append(exit_node)

        # Build path
        path = ControlFlowPath(
            nodes=nodes,
            error_occurred=(error_line is not None)
        )

        # Add path-level tags
        if error_line:
            path.tags.append(SemanticTag.ERROR_PATH)
        else:
            path.tags.append(SemanticTag.NORMAL_PATH)

        return path


def extract_control_flow(istats_path: str, error_line: Optional[int] = None) -> ControlFlowPath:
    """
    Convenience function to extract control flow from istats file

    Args:
        istats_path: Path to run.istats file
        error_line: LLVM line number where error occurred

    Returns:
        ControlFlowPath object
    """
    istats_data = parse_istats(istats_path)
    extractor = ControlFlowExtractor(istats_data)
    return extractor.extract_path(error_line)


if __name__ == "__main__":
    # Test extractor
    import json

    if len(sys.argv) > 1:
        istats_path = sys.argv[1]
        error_line = int(sys.argv[2]) if len(sys.argv) > 2 else None

        print(f"=== Extracting Control Flow ===")
        print(f"IStats: {istats_path}")
        if error_line:
            print(f"Error Line: {error_line}")

        path = extract_control_flow(istats_path, error_line)

        print(f"\n=== Path Summary ===")
        print(path.to_summary())

        print(f"\n=== Path Details ===")
        print(f"Nodes: {len(path.nodes)}")
        print(f"Tags: {', '.join(tag.value for tag in path.tags)}")
        print(f"Error: {path.error_occurred}")

        print(f"\n=== Individual Nodes ===")
        for i, node in enumerate(path.nodes[:10]):
            print(f"{i+1}. {node.to_summary_string()}")
            if node.tags:
                print(f"   Tags: {', '.join(tag.value for tag in node.tags)}")

        # Output JSON
        print(f"\n=== JSON Output ===")
        print(json.dumps(path.to_dict(), indent=2)[:1000] + "...")

    else:
        print("Usage: python3 control_flow_extractor.py <run.istats> [error_llvm_line]")
