"""
KTest Binary File Parser

Parses KLEE .ktest files which contain concrete test input values.

File format:
- Header: magic (5 bytes "KTEST") + version (4 bytes)
- Arguments: num_args + (arg_length + arg_string) * num_args
- Objects: num_objects + (name_length + name + size + data) * num_objects
"""

import struct
from dataclasses import dataclass
from typing import List, Optional
from pathlib import Path


@dataclass
class SymbolicObject:
    """Represents a symbolic object (variable) in a test case"""
    name: str
    size: int  # Size in bytes
    data: bytes  # Concrete values

    def to_dict(self):
        return {
            "name": self.name,
            "size": self.size,
            "data_hex": self.data.hex(),
            "data_bytes": list(self.data)
        }


@dataclass
class KTest:
    """Represents a parsed ktest file"""
    version: int
    args: List[str]
    objects: List[SymbolicObject]

    def to_dict(self):
        return {
            "version": self.version,
            "args": self.args,
            "num_objects": len(self.objects),
            "objects": [obj.to_dict() for obj in self.objects]
        }


class KTestParser:
    """Parser for KLEE .ktest binary files"""

    MAGIC = b'KTEST'

    def __init__(self):
        self.file_path: Optional[Path] = None

    def parse(self, file_path: str) -> KTest:
        """
        Parse a .ktest file and return a KTest object

        Args:
            file_path: Path to the .ktest file

        Returns:
            KTest object containing parsed data

        Raises:
            ValueError: If file format is invalid
            IOError: If file cannot be read
        """
        self.file_path = Path(file_path)

        with open(file_path, 'rb') as f:
            # Read and verify magic number (5 bytes)
            magic = f.read(5)
            if magic != self.MAGIC:
                raise ValueError(
                    f"Invalid ktest file: magic mismatch. "
                    f"Expected {self.MAGIC}, got {magic}"
                )

            # Read version (4 bytes, big-endian)
            version = struct.unpack('>i', f.read(4))[0]

            # Read arguments
            num_args = struct.unpack('>i', f.read(4))[0]
            args = []
            for _ in range(num_args):
                # Each arg: 4-byte size + data
                arg_size = struct.unpack('>i', f.read(4))[0]
                arg_data = f.read(arg_size)
                arg = arg_data.decode('ascii')
                args.append(arg)

            # Read symArgvs and symArgvLen for version >= 2
            if version >= 2:
                symArgvs = struct.unpack('>i', f.read(4))[0]
                symArgvLen = struct.unpack('>i', f.read(4))[0]
            else:
                symArgvs = 0
                symArgvLen = 0

            # Read symbolic objects
            num_objects = struct.unpack('>i', f.read(4))[0]
            objects = []

            for _ in range(num_objects):
                # Read object name
                name_size = struct.unpack('>i', f.read(4))[0]
                name = f.read(name_size).decode('utf-8')

                # Read object data
                data_size = struct.unpack('>i', f.read(4))[0]
                data = f.read(data_size)

                objects.append(SymbolicObject(name, data_size, data))

            return KTest(version, args, objects)

    def parse_to_dict(self, file_path: str) -> dict:
        """
        Parse a .ktest file and return a dictionary

        Args:
            file_path: Path to the .ktest file

        Returns:
            Dictionary representation of the ktest data
        """
        ktest = self.parse(file_path)
        return ktest.to_dict()


def parse_ktest(file_path: str) -> KTest:
    """Convenience function to parse a ktest file"""
    parser = KTestParser()
    return parser.parse(file_path)


if __name__ == "__main__":
    # Simple test
    import sys
    if len(sys.argv) > 1:
        ktest_path = sys.argv[1]
        parser = KTestParser()
        ktest = parser.parse(ktest_path)

        print(f"Version: {ktest.version}")
        print(f"Args: {ktest.args}")
        print(f"Number of objects: {len(ktest.objects)}")

        for i, obj in enumerate(ktest.objects):
            print(f"\nObject {i}:")
            print(f"  Name: {obj.name}")
            print(f"  Size: {obj.size} bytes")
            print(f"  Data (hex): {obj.data.hex()[:64]}...")
