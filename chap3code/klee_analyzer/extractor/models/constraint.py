"""
Constraint AST Data Models

Defines the Abstract Syntax Tree nodes for KLEE constraint expressions.
"""

from dataclasses import dataclass, field
from typing import List, Union, Optional, Dict
from enum import Enum


class WidthType(Enum):
    """Bit width types in KLEE"""
    W8 = 8
    W16 = 16
    W32 = 32
    W64 = 64


@dataclass
class ConstraintExpr:
    """Base class for constraint expressions"""

    def to_dict(self):
        """Convert to dictionary representation"""
        return {"type": self.__class__.__name__}


@dataclass
class Literal(ConstraintExpr):
    """Numeric literal"""
    value: int

    def to_dict(self):
        return {
            "type": "Literal",
            "value": self.value
        }

    def __str__(self):
        return str(self.value)


@dataclass
class BoolLiteral(ConstraintExpr):
    """Boolean literal (true/false)"""
    value: bool

    def to_dict(self):
        return {
            "type": "BoolLiteral",
            "value": self.value
        }

    def __str__(self):
        return "true" if self.value else "false"


@dataclass
class ArrayRef(ConstraintExpr):
    """Reference to a symbolic array"""
    name: str

    def to_dict(self):
        return {
            "type": "ArrayRef",
            "name": self.name
        }

    def __str__(self):
        return self.name


@dataclass
class ExprRef(ConstraintExpr):
    """Reference to a named sub-expression (e.g., N0, N1)"""
    ref_name: str

    def to_dict(self):
        return {
            "type": "ExprRef",
            "ref_name": self.ref_name
        }

    def __str__(self):
        return self.ref_name


@dataclass
class UnaryOp(ConstraintExpr):
    """Unary operation"""
    op: str  # Not, etc.
    operand: ConstraintExpr

    def to_dict(self):
        return {
            "type": "UnaryOp",
            "op": self.op,
            "operand": self.operand.to_dict()
        }

    def __str__(self):
        return f"({self.op} {self.operand})"


@dataclass
class BinaryOp(ConstraintExpr):
    """Binary operation"""
    op: str  # Eq, Slt, Sle, Add, Sub, Mul, And, Or, Xor, etc.
    left: ConstraintExpr
    right: ConstraintExpr
    width: Optional[str] = None  # e.g., "w32"

    def to_dict(self):
        result = {
            "type": "BinaryOp",
            "op": self.op,
            "left": self.left.to_dict(),
            "right": self.right.to_dict()
        }
        if self.width:
            result["width"] = self.width
        return result

    def __str__(self):
        if self.width:
            return f"({self.op} {self.width} {self.left} {self.right})"
        return f"({self.op} {self.left} {self.right})"


@dataclass
class Read(ConstraintExpr):
    """Read operation: Read w8 offset array"""
    width: str  # w8, w16, w32, w64
    offset: ConstraintExpr
    array: Union[str, ArrayRef]  # Array name or reference

    def to_dict(self):
        return {
            "type": "Read",
            "width": self.width,
            "offset": self.offset.to_dict(),
            "array": self.array if isinstance(self.array, str) else self.array.to_dict()
        }

    def __str__(self):
        return f"(Read {self.width} {self.offset} {self.array})"


@dataclass
class ReadLSB(ConstraintExpr):
    """ReadLSB operation: ReadLSB w32 offset array"""
    width: str  # w8, w16, w32, w64
    offset: ConstraintExpr
    array: Union[str, ArrayRef]  # Array name or reference

    def to_dict(self):
        return {
            "type": "ReadLSB",
            "width": self.width,
            "offset": self.offset.to_dict(),
            "array": self.array if isinstance(self.array, str) else self.array.to_dict()
        }

    def __str__(self):
        return f"(ReadLSB {self.width} {self.offset} {self.array})"


@dataclass
class Extract(ConstraintExpr):
    """Extract operation: Extract w32 offset expr"""
    width: str  # Target width
    offset: int  # Bit offset
    expr: ConstraintExpr

    def to_dict(self):
        return {
            "type": "Extract",
            "width": self.width,
            "offset": self.offset,
            "expr": self.expr.to_dict()
        }

    def __str__(self):
        return f"(Extract {self.width} {self.offset} {self.expr})"


@dataclass
class ZExt(ConstraintExpr):
    """Zero extension: ZExt w32 expr"""
    width: str  # Target width
    expr: ConstraintExpr

    def to_dict(self):
        return {
            "type": "ZExt",
            "width": self.width,
            "expr": self.expr.to_dict()
        }

    def __str__(self):
        return f"(ZExt {self.width} {self.expr})"


@dataclass
class SExt(ConstraintExpr):
    """Sign extension: SExt w32 expr"""
    width: str  # Target width
    expr: ConstraintExpr

    def to_dict(self):
        return {
            "type": "SExt",
            "width": self.width,
            "expr": self.expr.to_dict()
        }

    def __str__(self):
        return f"(SExt {self.width} {self.expr})"


@dataclass
class NamedExpr(ConstraintExpr):
    """Named sub-expression: N0:expr"""
    name: str
    expr: ConstraintExpr

    def to_dict(self):
        return {
            "type": "NamedExpr",
            "name": self.name,
            "expr": self.expr.to_dict()
        }

    def __str__(self):
        return f"{self.name}:{self.expr}"


@dataclass
class ArrayDecl:
    """Array declaration"""
    name: str
    size: int
    domain_type: str  # e.g., "w32"
    range_type: str   # e.g., "w8"
    is_symbolic: bool
    values: Optional[List[int]] = None  # For concrete arrays

    def to_dict(self):
        result = {
            "name": self.name,
            "size": self.size,
            "domain_type": self.domain_type,
            "range_type": self.range_type,
            "is_symbolic": self.is_symbolic
        }
        if self.values:
            result["values"] = self.values
        return result

    def __str__(self):
        if self.is_symbolic:
            return f"array {self.name}[{self.size}] : {self.domain_type} -> {self.range_type} = symbolic"
        else:
            values_str = " ".join(str(v) for v in self.values[:10])
            if len(self.values) > 10:
                values_str += "..."
            return f"array {self.name}[{self.size}] : {self.domain_type} -> {self.range_type} = [{values_str}]"


@dataclass
class Query:
    """Query expression: (query [constraints] result)"""
    constraints: List[ConstraintExpr]
    result: ConstraintExpr

    def to_dict(self):
        return {
            "constraints": [c.to_dict() for c in self.constraints],
            "result": self.result.to_dict()
        }


@dataclass
class KQuery:
    """Complete kquery file representation"""
    arrays: List[ArrayDecl] = field(default_factory=list)
    query: Optional[Query] = None
    named_exprs: Dict[str, ConstraintExpr] = field(default_factory=dict)  # N0 -> expr

    def to_dict(self):
        return {
            "arrays": [a.to_dict() for a in self.arrays],
            "query": self.query.to_dict() if self.query else None,
            "named_exprs": {k: v.to_dict() for k, v in self.named_exprs.items()}
        }
