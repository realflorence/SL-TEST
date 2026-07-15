"""
KQuery Parser

Parses KLEE .kquery files which contain path constraints in S-expression format.

Format:
- array declarations: array name[size] : w32 -> w8 = symbolic | [values]
- query: (query [constraints] result)
- Supported operators: Eq, Slt, Sle, Add, Sub, Mul, And, Or, Xor, Not
                       Read, ReadLSB, Extract, ZExt, SExt, etc.
"""

import re
from dataclasses import dataclass
from typing import List, Optional, Union
from pathlib import Path
import sys

# Handle both package import and direct script execution
try:
    from ..models.constraint import (
        ConstraintExpr, Literal, BoolLiteral, ArrayRef, ExprRef,
        UnaryOp, BinaryOp, Read, ReadLSB, Extract, ZExt, SExt, NamedExpr,
        ArrayDecl, Query, KQuery
    )
except ImportError:
    # When running as script, adjust path
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from extractor.models.constraint import (
        ConstraintExpr, Literal, BoolLiteral, ArrayRef, ExprRef,
        UnaryOp, BinaryOp, Read, ReadLSB, Extract, ZExt, SExt, NamedExpr,
        ArrayDecl, Query, KQuery
    )


@dataclass
class Token:
    """Represents a token in kquery syntax"""
    type: str  # LPAREN, RPAREN, LBRACKET, RBRACKET, IDENT, NUMBER, etc.
    value: str
    pos: int


class KQueryTokenizer:
    """Tokenizer for kquery files"""

    TOKEN_PATTERNS = [
        ('LPAREN', r'\('),
        ('RPAREN', r'\)'),
        ('LBRACKET', r'\['),
        ('RBRACKET', r'\]'),
        ('COLON', r':'),
        ('EQUALS', r'='),
        ('ARROW', r'->'),
        ('BOOL', r'\b(true|false)\b'),
        ('WIDTH', r'\b(w8|w16|w32|w64)\b'),
        ('IDENT', r'[a-zA-Z_][a-zA-Z0-9_]*'),
        ('NUMBER', r'\d+'),
        ('WHITESPACE', r'\s+'),
        ('NEWLINE', r'\n'),
    ]

    def __init__(self):
        self.pattern = '|'.join(f'(?P<{name}>{pattern})' for name, pattern in self.TOKEN_PATTERNS)
        self.regex = re.compile(self.pattern)

    def tokenize(self, text: str) -> List[Token]:
        """Tokenize kquery text"""
        tokens = []
        for match in self.regex.finditer(text):
            token_type = match.lastgroup
            token_value = match.group()
            token_pos = match.start()

            # Skip whitespace and newlines
            if token_type in ('WHITESPACE', 'NEWLINE'):
                continue

            tokens.append(Token(token_type, token_value, token_pos))

        return tokens


class KQueryParser:
    """Recursive descent parser for kquery files"""

    def __init__(self):
        self.tokens: List[Token] = []
        self.pos = 0
        self.named_exprs = {}  # Track N0, N1, etc.

    def parse(self, file_path: str) -> KQuery:
        """
        Parse a .kquery file and return a KQuery object

        Args:
            file_path: Path to the .kquery file

        Returns:
            KQuery object containing parsed data
        """
        with open(file_path, 'r') as f:
            content = f.read()

        return self.parse_string(content)

    def parse_string(self, content: str) -> KQuery:
        """Parse kquery content from a string"""
        tokenizer = KQueryTokenizer()
        self.tokens = tokenizer.tokenize(content)
        self.pos = 0
        self.named_exprs = {}

        kquery = KQuery()

        # Parse array declarations and query
        while not self.is_at_end():
            if self.peek() and self.peek().value == 'array':
                array_decl = self.parse_array_decl()
                kquery.arrays.append(array_decl)
            elif self.peek() and self.peek().type == 'LPAREN':
                # Should be a query
                kquery.query = self.parse_query()
            else:
                # Unknown token, skip
                self.advance()

        kquery.named_exprs = self.named_exprs
        return kquery

    def peek(self, offset: int = 0) -> Optional[Token]:
        """Peek at token at current position + offset"""
        pos = self.pos + offset
        if pos < len(self.tokens):
            return self.tokens[pos]
        return None

    def advance(self) -> Optional[Token]:
        """Consume and return current token"""
        if self.is_at_end():
            return None
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def is_at_end(self) -> bool:
        """Check if we're at the end of tokens"""
        return self.pos >= len(self.tokens)

    def expect(self, token_type: str, value: Optional[str] = None) -> Token:
        """Expect a specific token type/value and consume it"""
        token = self.advance()
        if not token:
            raise ValueError(f"Expected {token_type} but reached end of input")
        if token.type != token_type:
            raise ValueError(f"Expected {token_type} but got {token.type} at position {token.pos}")
        if value and token.value != value:
            raise ValueError(f"Expected {value} but got {token.value} at position {token.pos}")
        return token

    def parse_array_decl(self) -> ArrayDecl:
        """
        Parse array declaration:
        array name[size] : w32 -> w8 = symbolic | [values]
        """
        self.expect('IDENT', 'array')
        name = self.expect('IDENT').value
        self.expect('LBRACKET')
        size = int(self.expect('NUMBER').value)
        self.expect('RBRACKET')
        self.expect('COLON')
        domain_type = self.expect('WIDTH').value
        self.expect('ARROW')
        range_type = self.expect('WIDTH').value
        self.expect('EQUALS')

        # Check if symbolic or has values
        next_token = self.peek()
        if next_token and next_token.value == 'symbolic':
            self.advance()
            return ArrayDecl(name, size, domain_type, range_type, is_symbolic=True)
        elif next_token and next_token.type == 'LBRACKET':
            # Parse array values
            self.advance()  # consume [
            values = []
            while self.peek() and self.peek().type != 'RBRACKET':
                values.append(int(self.expect('NUMBER').value))
            self.expect('RBRACKET')
            return ArrayDecl(name, size, domain_type, range_type, is_symbolic=False, values=values)
        else:
            raise ValueError(f"Expected 'symbolic' or '[' after array declaration")

    def parse_query(self) -> Query:
        """
        Parse query expression:
        (query [constraints] result)
        """
        self.expect('LPAREN')
        self.expect('IDENT', 'query')
        self.expect('LBRACKET')

        # Parse constraints list
        constraints = []
        while self.peek() and self.peek().type != 'RBRACKET':
            constraint = self.parse_expr()
            constraints.append(constraint)

        self.expect('RBRACKET')

        # Parse result expression
        result = self.parse_expr()

        self.expect('RPAREN')

        return Query(constraints, result)

    def parse_expr(self) -> ConstraintExpr:
        """Parse a constraint expression"""
        token = self.peek()

        if not token:
            raise ValueError("Unexpected end of input while parsing expression")

        # Check for named expression (N0:expr)
        if token.type == 'IDENT' and token.value.startswith('N') and self.peek(1) and self.peek(1).type == 'COLON':
            name = self.advance().value
            self.expect('COLON')
            expr = self.parse_expr()
            named = NamedExpr(name, expr)
            self.named_exprs[name] = expr  # Store for future reference
            return named

        # Literals
        if token.type == 'NUMBER':
            self.advance()
            return Literal(int(token.value))

        if token.type == 'BOOL':
            self.advance()
            return BoolLiteral(token.value == 'true')

        # Array reference or identifier
        if token.type == 'IDENT':
            value = token.value
            # Check if it's a named expression reference
            if value.startswith('N') and value in self.named_exprs:
                self.advance()
                return ExprRef(value)
            else:
                # Could be an array name or other identifier
                self.advance()
                return ArrayRef(value)

        # S-expression (operation)
        if token.type == 'LPAREN':
            return self.parse_op()

        raise ValueError(f"Unexpected token {token.type} at position {token.pos}")

    def parse_op(self) -> ConstraintExpr:
        """Parse an operation (s-expression)"""
        self.expect('LPAREN')
        op_token = self.expect('IDENT')
        op = op_token.value

        # Binary operations: Eq, Slt, Sle, Add, Sub, Mul, And, Or, Xor, etc.
        if op in ['Eq', 'Slt', 'Sle', 'Sgt', 'Sge', 'Ult', 'Ule', 'Ugt', 'Uge',
                  'Add', 'Sub', 'Mul', 'UDiv', 'SDiv', 'URem', 'SRem',
                  'And', 'Or', 'Xor', 'Shl', 'LShr', 'AShr']:
            # Check if there's a width specifier
            width = None
            if self.peek() and self.peek().type == 'WIDTH':
                width = self.advance().value

            left = self.parse_expr()
            right = self.parse_expr()
            self.expect('RPAREN')
            return BinaryOp(op, left, right, width)

        # Unary operations: Not
        elif op == 'Not':
            operand = self.parse_expr()
            self.expect('RPAREN')
            return UnaryOp(op, operand)

        # Read: Read w8 offset array
        elif op == 'Read':
            width = self.expect('WIDTH').value
            offset = self.parse_expr()
            array = self.expect('IDENT').value
            self.expect('RPAREN')
            return Read(width, offset, array)

        # ReadLSB: ReadLSB w32 offset array
        elif op == 'ReadLSB':
            width = self.expect('WIDTH').value
            offset = self.parse_expr()
            array = self.expect('IDENT').value
            self.expect('RPAREN')
            return ReadLSB(width, offset, array)

        # Extract: Extract w32 offset expr
        elif op == 'Extract':
            width = self.expect('WIDTH').value
            offset = int(self.expect('NUMBER').value)
            expr = self.parse_expr()
            self.expect('RPAREN')
            return Extract(width, offset, expr)

        # ZExt: ZExt w32 expr
        elif op == 'ZExt':
            width = self.expect('WIDTH').value
            expr = self.parse_expr()
            self.expect('RPAREN')
            return ZExt(width, expr)

        # SExt: SExt w32 expr
        elif op == 'SExt':
            width = self.expect('WIDTH').value
            expr = self.parse_expr()
            self.expect('RPAREN')
            return SExt(width, expr)

        else:
            raise ValueError(f"Unknown operation: {op} at position {op_token.pos}")


def parse_kquery(file_path: str) -> KQuery:
    """Convenience function to parse a kquery file"""
    parser = KQueryParser()
    return parser.parse(file_path)


if __name__ == "__main__":
    # Simple test
    import sys
    import json

    if len(sys.argv) > 1:
        kquery_path = sys.argv[1]
        parser = KQueryParser()
        kquery = parser.parse(kquery_path)

        print(f"Arrays: {len(kquery.arrays)}")
        for array in kquery.arrays:
            print(f"  {array}")

        if kquery.query:
            print(f"\nQuery constraints: {len(kquery.query.constraints)}")
            for i, constraint in enumerate(kquery.query.constraints[:3]):  # Show first 3
                print(f"  Constraint {i}: {constraint}")

        print(f"\nNamed expressions: {len(kquery.named_exprs)}")
        for name in list(kquery.named_exprs.keys())[:3]:
            print(f"  {name}")

        # Output as JSON
        print("\n" + "="*80)
        print("JSON Output:")
        print(json.dumps(kquery.to_dict(), indent=2)[:1000] + "...")
