import ast
from pathlib import Path

from automation.safety import PROPOSAL_ROOT


def test_python_file(path):
    """Check Python syntax without executing the file."""

    path = Path(path)

    if not path.is_file():
        return {
            "passed": False,
            "error": "File does not exist.",
        }

    if path.suffix != ".py":
        return {
            "passed": False,
            "error": "Only Python files are supported.",
        }

    try:
        source = path.read_text(encoding="utf-8")

        if not source.strip():
            return {
                "passed": False,
                "error": "Python proposal is empty.",
            }

        ast.parse(source, filename=str(path))

        return {
            "passed": True,
            "error": None,
        }

    except SyntaxError as error:
        return {
            "passed": False,
            "error": (
                f"Syntax error at line {error.lineno}: "
                f"{error.msg}"
            ),
        }

    except (OSError, UnicodeError) as error:
        return {
            "passed": False,
            "error": str(error),
        }


def test_all_proposals():
    """Check all Python proposals."""

    PROPOSAL_ROOT.mkdir(parents=True, exist_ok=True)

    results = []

    for path in sorted(PROPOSAL_ROOT.rglob("*.py")):
        if path.is_symlink():
            continue

        result = test_python_file(path)

        results.append({
            "file": str(path.relative_to(PROPOSAL_ROOT)),
            **result,
        })

    return results


def print_report():
    results = test_all_proposals()

    passed = sum(item["passed"] for item in results)
    failed = len(results) - passed

    print("\n========== ASH TEST ENGINE ==========")

    for item in results:
        status = "PASS" if item["passed"] else "FAIL"

        print(f"{status}: {item['file']}")

        if item["error"]:
            print(f"  {item['error']}")

    print("------------------------------------")
    print(f"Total:  {len(results)}")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print("====================================")

    return {
        "total": len(results),
        "passed": passed,
        "failed": failed,
    }
