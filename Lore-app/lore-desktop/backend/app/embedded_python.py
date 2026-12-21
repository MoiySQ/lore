"""Bounded Python fundamentals interpreter for lesson embeds.

Only the explicitly supported Python syntax is evaluated. No imports, host
processes, file access, reflection or arbitrary function calls are available.
"""
from __future__ import annotations

import ast
import operator


class RunnerError(ValueError):
    pass


def run(code: str) -> str:
    if len(code) > 4000:
        raise RunnerError("代码最多 4000 字符")
    tree = ast.parse(code)
    if sum(1 for _ in ast.walk(tree)) > 500:
        raise RunnerError("代码过于复杂")
    values = {}
    lines = []
    steps = 0
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
           ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
           ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, float, bool):
            return bounded(node.value)
        if isinstance(node, (ast.List, ast.Tuple)):
            values_list = [evaluate(item) for item in node.elts]
            if len(values_list) > 1000:
                raise RunnerError("集合元素过多")
            return values_list
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len":
            if node.keywords or len(node.args) != 1:
                raise RunnerError("len 只支持一个参数")
            value = evaluate(node.args[0])
            if not isinstance(value, (str, list)):
                raise RunnerError("len 只支持字符串或列表")
            return len(value)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "count" and not node.keywords and len(node.args) == 1):
            value = evaluate(node.func.value)
            if not isinstance(value, (str, list)):
                raise RunnerError("count 只支持字符串或列表")
            return value.count(evaluate(node.args[0]))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Not)):
            value = evaluate(node.operand)
            return bounded(not value if isinstance(node.op, ast.Not) else +value if isinstance(node.op, ast.UAdd) else -value)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Mult) and (isinstance(left, str) or isinstance(right, str)):
                raise RunnerError("此运行器支持数字乘法")
            return bounded(ops[type(node.op)](left, right))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in ops:
            return ops[type(node.ops[0])](evaluate(node.left), evaluate(node.comparators[0]))
        raise RunnerError("支持变量、数字、字符串、基本运算、比较、if、range 循环与 print")

    def bounded(value):
        if isinstance(value, str) and len(value) > 4000:
            raise RunnerError("字符串过长")
        if isinstance(value, (int, float)) and abs(value) > 1e12:
            raise RunnerError("数值超出运行器范围")
        return value

    def execute(statements):
        nonlocal steps
        for statement in statements:
            steps += 1
            if steps > 1000:
                raise RunnerError("达到运行步数限制")
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                values[statement.targets[0].id] = evaluate(statement.value)
            elif isinstance(statement, ast.If):
                execute(statement.body if evaluate(statement.test) else statement.orelse)
            elif isinstance(statement, ast.For) and isinstance(statement.target, ast.Name):
                call = statement.iter
                if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
                        or call.func.id != "range" or call.keywords or not 1 <= len(call.args) <= 3):
                    raise RunnerError("循环只支持 range")
                items = range(*(evaluate(arg) for arg in call.args))
                if len(items) > 1000:
                    raise RunnerError("循环次数过多")
                for item in items:
                    values[statement.target.id] = item
                    execute(statement.body)
            elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                call = statement.value
                if not isinstance(call.func, ast.Name) or call.func.id != "print" or call.keywords:
                    raise RunnerError("只允许调用 print")
                lines.append(" ".join(str(evaluate(arg)) for arg in call.args))
                if sum(map(len, lines)) > 20000:
                    raise RunnerError("输出超过限制")
            else:
                raise RunnerError("此语法不受课件运行器支持")

    execute(tree.body)
    return "\n".join(lines)
