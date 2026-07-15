"""
Info File Parser

Parses KLEE info file which contains execution metadata and statistics.
"""

import re
from dataclasses import dataclass
from typing import Optional, Dict
from pathlib import Path
from datetime import datetime


@dataclass
class KLEEInfo:
    """Represents parsed KLEE info data"""
    command: str
    pid: int
    started: str
    finished: str
    elapsed: str

    # Statistics
    explored_paths: int = 0
    completed_paths: int = 0
    partially_completed_paths: int = 0
    generated_tests: int = 0

    total_queries: int = 0
    valid_queries: int = 0
    invalid_queries: int = 0
    query_cex: int = 0

    total_instructions: int = 0

    searcher_description: Optional[str] = None

    def to_dict(self):
        return {
            "command": self.command,
            "pid": self.pid,
            "started": self.started,
            "finished": self.finished,
            "elapsed": self.elapsed,
            "statistics": {
                "explored_paths": self.explored_paths,
                "completed_paths": self.completed_paths,
                "partially_completed_paths": self.partially_completed_paths,
                "generated_tests": self.generated_tests,
                "total_queries": self.total_queries,
                "valid_queries": self.valid_queries,
                "invalid_queries": self.invalid_queries,
                "query_cex": self.query_cex,
                "total_instructions": self.total_instructions,
            },
            "searcher_description": self.searcher_description
        }


class InfoParser:
    """Parser for KLEE info files"""

    def __init__(self):
        self.file_path: Optional[Path] = None

    def parse(self, file_path: str) -> KLEEInfo:
        """
        Parse a KLEE info file

        Args:
            file_path: Path to the info file

        Returns:
            KLEEInfo object containing parsed data

        Raises:
            IOError: If file cannot be read
        """
        self.file_path = Path(file_path)

        with open(file_path, 'r') as f:
            content = f.read()

        # Extract command (first line)
        lines = content.strip().split('\n')
        command = lines[0] if lines else ""

        # Extract PID
        pid_match = re.search(r'PID:\s*(\d+)', content)
        pid = int(pid_match.group(1)) if pid_match else 0

        # Extract timestamps
        started_match = re.search(r'Started:\s*(.+)', content)
        started = started_match.group(1).strip() if started_match else ""

        finished_match = re.search(r'Finished:\s*(.+)', content)
        finished = finished_match.group(1).strip() if finished_match else ""

        elapsed_match = re.search(r'Elapsed:\s*(.+)', content)
        elapsed = elapsed_match.group(1).strip() if elapsed_match else ""

        # Extract searcher description
        searcher_match = re.search(
            r'BEGIN searcher description\n(.*?)\nEND searcher description',
            content,
            re.DOTALL
        )
        searcher_description = searcher_match.group(1).strip() if searcher_match else None

        # Extract statistics
        stats = self._extract_stats(content)

        info = KLEEInfo(
            command=command,
            pid=pid,
            started=started,
            finished=finished,
            elapsed=elapsed,
            searcher_description=searcher_description,
            **stats
        )

        return info

    def _extract_stats(self, content: str) -> Dict[str, int]:
        """Extract KLEE statistics from info content"""
        stats = {}

        # Define patterns for statistics
        patterns = {
            'explored_paths': r'explored paths\s*=\s*(\d+)',
            'completed_paths': r'completed paths\s*=\s*(\d+)',
            'partially_completed_paths': r'partially completed paths\s*=\s*(\d+)',
            'generated_tests': r'generated tests\s*=\s*(\d+)',
            'total_queries': r'total queries\s*=\s*(\d+)',
            'valid_queries': r'valid queries\s*=\s*(\d+)',
            'invalid_queries': r'invalid queries\s*=\s*(\d+)',
            'query_cex': r'query cex\s*=\s*(\d+)',
            'total_instructions': r'total instructions\s*=\s*(\d+)',
        }

        for key, pattern in patterns.items():
            match = re.search(pattern, content)
            stats[key] = int(match.group(1)) if match else 0

        return stats

    def parse_to_dict(self, file_path: str) -> dict:
        """
        Parse an info file and return a dictionary

        Args:
            file_path: Path to the info file

        Returns:
            Dictionary representation of the info data
        """
        info = self.parse(file_path)
        return info.to_dict()


def parse_info(file_path: str) -> KLEEInfo:
    """Convenience function to parse an info file"""
    parser = InfoParser()
    return parser.parse(file_path)


if __name__ == "__main__":
    # Simple test
    import sys
    if len(sys.argv) > 1:
        info_path = sys.argv[1]
        parser = InfoParser()
        info = parser.parse(info_path)

        print(f"Command: {info.command}")
        print(f"PID: {info.pid}")
        print(f"Started: {info.started}")
        print(f"Finished: {info.finished}")
        print(f"Elapsed: {info.elapsed}")
        print(f"\nStatistics:")
        print(f"  Explored paths: {info.explored_paths}")
        print(f"  Completed paths: {info.completed_paths}")
        print(f"  Partially completed: {info.partially_completed_paths}")
        print(f"  Generated tests: {info.generated_tests}")
        print(f"  Total instructions: {info.total_instructions}")
        print(f"  Total queries: {info.total_queries}")
        print(f"\nSearcher:")
        print(f"  {info.searcher_description}")
