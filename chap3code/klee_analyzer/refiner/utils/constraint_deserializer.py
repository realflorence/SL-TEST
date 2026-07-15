
import sys
from pathlib import Path
from typing import Dict, Any, List

# Import constraint models
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from extractor.models.constraint import (
    ConstraintExpr, Literal, BoolLiteral, ArrayRef, ExprRef,
    UnaryOp, BinaryOp, Read, ReadLSB, Extract,
    ZExt, SExt, NamedExpr, ArrayDecl, Query, KQuery
)


def dict_to_constraint(data: Dict[str, Any]) -> ConstraintExpr:
    """
    将dict格式的约束转换为ConstraintExpr对象

    Args:
        data: 约束的dict表示（包含type字段）

    Returns:
        对应的ConstraintExpr对象
    """
    if not isinstance(data, dict) or 'type' not in data:
        raise ValueError(f"Invalid constraint dict: {data}")

    ctype = data['type']

    # Literals
    if ctype == 'Literal':
        return Literal(value=data['value'])

    elif ctype == 'BoolLiteral':
        return BoolLiteral(value=data['value'])

    # References
    elif ctype == 'ArrayRef':
        return ArrayRef(name=data['name'])

    elif ctype == 'ExprRef':
        return ExprRef(ref_name=data['ref_name'])

    # Unary operations
    elif ctype == 'UnaryOp':
        return UnaryOp(
            op=data['op'],
            operand=dict_to_constraint(data['operand'])
        )

    # Binary operations
    elif ctype == 'BinaryOp':
        return BinaryOp(
            op=data['op'],
            left=dict_to_constraint(data['left']),
            right=dict_to_constraint(data['right']),
            width=data.get('width')
        )

    # Read operations
    elif ctype == 'Read':
        array = data['array']
        if isinstance(array, dict):
            array = dict_to_constraint(array)
        return Read(
            width=data['width'],
            offset=dict_to_constraint(data['offset']),
            array=array
        )

    elif ctype == 'ReadLSB':
        array = data['array']
        if isinstance(array, dict):
            array = dict_to_constraint(array)
        return ReadLSB(
            width=data['width'],
            offset=dict_to_constraint(data['offset']),
            array=array
        )

    # Bit operations
    elif ctype == 'Extract':
        return Extract(
            offset=data['offset'],
            width=data['width'],
            expr=dict_to_constraint(data['expr'])
        )

    elif ctype == 'ZExt':
        return ZExt(
            width=data['width'],
            expr=dict_to_constraint(data['expr'])
        )

    elif ctype == 'SExt':
        return SExt(
            width=data['width'],
            expr=dict_to_constraint(data['expr'])
        )

    # Named expressions
    elif ctype == 'NamedExpr':
        return NamedExpr(
            name=data['name'],
            expr=dict_to_constraint(data['expr'])
        )

    else:
        raise ValueError(f"Unknown constraint type: {ctype}")


def dict_to_array_decl(data: Dict[str, Any]) -> ArrayDecl:
    """将dict转换为ArrayDecl对象"""
    return ArrayDecl(
        name=data['name'],
        size=data['size'],
        domain_type=data['domain_type'],
        range_type=data['range_type'],
        is_symbolic=data['is_symbolic'],
        values=data.get('values')
    )


def dict_to_query(data: Dict[str, Any]) -> Query:
    """将dict转换为Query对象"""
    return Query(
        constraints=[dict_to_constraint(c) for c in data['constraints']],
        result=dict_to_constraint(data['result'])
    )


def dict_to_kquery(data: Dict[str, Any]) -> KQuery:
    """
    将dict格式的KQuery转换为KQuery对象

    Args:
        data: KQuery的dict表示（包含arrays, query, named_exprs）

    Returns:
        KQuery对象
    """
    arrays = [dict_to_array_decl(a) for a in data.get('arrays', [])]

    query = None
    if 'query' in data and data['query']:
        query = dict_to_query(data['query'])

    named_exprs = {}
    for name, expr_dict in data.get('named_exprs', {}).items():
        named_exprs[name] = dict_to_constraint(expr_dict)

    return KQuery(
        arrays=arrays,
        query=query,
        named_exprs=named_exprs
    )


if __name__ == '__main__':
    # 测试代码
    import json

    # 测试简单约束
    test_constraint = {
        "type": "BinaryOp",
        "op": "Eq",
        "left": {"type": "Literal", "value": 42},
        "right": {"type": "Literal", "value": 0}
    }

    constraint = dict_to_constraint(test_constraint)
    print(f"反序列化约束: {constraint}")

    # 测试KQuery
    test_kquery = {
        "arrays": [
            {
                "name": "test_array",
                "size": 100,
                "domain_type": "w32",
                "range_type": "w8",
                "is_symbolic": True
            }
        ],
        "query": {
            "constraints": [test_constraint],
            "result": {"type": "BoolLiteral", "value": True}
        },
        "named_exprs": {}
    }

    kquery = dict_to_kquery(test_kquery)
    print(f"反序列化KQuery: {kquery.arrays[0].name}, {len(kquery.query.constraints)} constraints")
