"""Static route contract check for the production adapter (FastAPI isn't available on Android)."""
import ast
from pathlib import Path


def _route_inventory():
    source = Path(__file__).parents[1] / "app" / "routers" / "compat.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    routes = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if not isinstance(decorator.func.value, ast.Name) or decorator.func.value.id != "router":
                continue
            if decorator.func.attr not in {"get", "post", "patch", "delete"}:
                continue
            if decorator.args and isinstance(decorator.args[0], ast.Constant):
                routes.add((decorator.func.attr.upper(), decorator.args[0].value))
    return routes


def test_compat_routes_cover_current_frontend_calls():
    routes = _route_inventory()
    expected = {
        ("GET", "/config/public"),
        ("POST", "/auth/register"), ("POST", "/auth/login"), ("POST", "/auth/logout"),
        ("GET", "/auth/me"), ("PATCH", "/auth/me"),
        ("GET", "/documents"), ("POST", "/documents"),
        ("GET", "/documents/{doc_id}"), ("DELETE", "/documents/{doc_id}"),
        ("POST", "/documents/{doc_id}/extract"), ("POST", "/documents/{doc_id}/generate"),
        ("PATCH", "/questions/{question_id}"), ("POST", "/questions/{question_id}/regenerate"),
        ("POST", "/documents/{doc_id}/export"), ("GET", "/exports"), ("GET", "/exports/{export_id}"),
        ("GET", "/progress"), ("GET", "/subscription"), ("POST", "/subscription/redeem"),
        ("POST", "/payments/create-order"), ("POST", "/payments/sandbox/confirm"),
        ("POST", "/payments/verify"), ("GET", "/admin/overview"), ("GET", "/admin/users"),
        ("GET", "/admin/users/{user_id}"), ("PATCH", "/admin/users/{user_id}"),
        ("POST", "/admin/users/{user_id}/grant"), ("POST", "/admin/users/{user_id}/extend"),
        ("POST", "/admin/grants/bulk"), ("GET", "/admin/grants"), ("GET", "/admin/codes"),
        ("POST", "/admin/codes"), ("GET", "/admin/payments"),
        ("POST", "/admin/payments/{payment_id}/refund"), ("GET", "/admin/audit"),
        ("GET", "/admin/config"), ("PATCH", "/admin/config"),
        ("GET", "/admin/announcements"), ("POST", "/admin/announcements"),
    }
    assert expected <= routes
