"""Using only synthetic fixtures, verify the contract helper's generic behavior."""

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import apipost_contract as contract  # noqa: E402


def make_detail(description):
    """A minimal APIPost-shaped response whose audit has no errors."""
    return {
        "target_id": "101",
        "project_id": "202",
        "parent_id": "0",
        "target_type": "api",
        "name": "List widgets",
        "method": "get",
        "url": "https://example.test/widgets",
        "protocol": "http/1.1",
        "description": description,
        "request": {
            "auth": {"type": "noauth"},
            "header": {"parameter": []},
            "query": {
                "parameter": [
                    {
                        "key": "limit",
                        "value": "10",
                        "description": "Maximum number of widgets to return",
                        "field_type": "integer",
                        "not_null": -1,
                        "is_checked": 1,
                    }
                ]
            },
            "cookie": {"parameter": []},
            "restful": {"parameter": []},
            "body": {"mode": "none"},
            "pre_tasks": [],
            "post_tasks": [],
        },
        "response": {
            "check_result": True,
            "is_check_result": 1,
            "example": [
                {
                    "expect": {
                        "name": "Success",
                        "code": "200",
                        "content_type": "application/json",
                        "is_default": 1,
                        "schema": {"type": "object"},
                        "verify_type": "schema",
                        "mock": "",
                        "sleep": 0,
                    },
                    "raw": '{"items": []}',
                    "raw_parameter": [
                        {
                            "key": "items",
                            "value": "[]",
                            "description": "Widgets in this page",
                            "field_type": "array",
                            "not_null": 1,
                            "is_checked": 1,
                        }
                    ],
                    "headers": [],
                }
            ],
        },
    }


COMPLETE_EN = (
    "Purpose: list widgets for the dashboard. Usage: call this endpoint first, then call the "
    "detail endpoint after it. Note: pagination is rate limited."
)

COMPLETE_ZH = (
    "用途：供控制台查询组件列表。先调用本接口，再把游标传给关联接口查询详情。"
    "注意：分页接口有限流。"
)


class CanonicalizeTests(unittest.TestCase):
    def test_extra_and_runtime_fields_are_not_lost(self):
        detail = make_detail(COMPLETE_EN)
        detail["request"]["pre_tasks"] = [{"name": "seed", "script": "return 1"}]
        detail["request"]["post_tasks"] = [{"name": "assert", "script": "assert true"}]
        detail["request"]["retry"] = {"enabled": True}
        detail["request"]["query"]["parameter"][0]["max"] = 100
        detail["request"]["query"]["parameter"][0]["param_id"] = "server-only"
        detail["response"]["example"][0]["expect"]["schema"] = {
            "type": "object",
            "required": ["items"],
        }
        detail["response"]["example"][0]["expect"]["verify_type"] = "schema"
        detail["response"]["example"][0]["expect"]["mock"] = "demo"
        detail["response"]["example"][0]["expect"]["sleep"] = 250
        detail["response"]["example"][0]["expect"]["new_expect_field"] = "kept"
        detail["response"]["example"][0]["new_example_field"] = "kept"
        detail["response"]["is_check_result"] = -1
        detail["response"]["is_check_result_extra"] = "kept"
        detail["sort"] = 3
        detail["version"] = "7"
        detail["mark_id"] = "server-only"
        detail["new_top_level_field"] = {"enabled": True}

        result = contract.canonicalize(detail)

        self.assertEqual(result["request"]["pre_tasks"], detail["request"]["pre_tasks"])
        self.assertEqual(result["request"]["post_tasks"], detail["request"]["post_tasks"])
        self.assertEqual(result["request"]["retry"], {"enabled": True})
        param = result["request"]["query"]["parameter"][0]
        self.assertEqual(param["max"], 100)
        self.assertNotIn("param_id", param)
        example = result["response"]["example"][0]
        self.assertEqual(example["schema"]["required"], ["items"])
        self.assertEqual(example["verify_type"], "schema")
        self.assertEqual(example["mock"], "demo")
        self.assertEqual(example["sleep"], 250)
        self.assertEqual(example["expect_extra"], {"new_expect_field": "kept"})
        self.assertEqual(example["example_extra"], {"new_example_field": "kept"})
        self.assertEqual(result["response"]["is_check_result"], -1)
        self.assertEqual(result["response"]["is_check_result_extra"], "kept")
        self.assertEqual(result["new_top_level_field"], {"enabled": True})
        for key in ("version", "sort", "mark_id"):
            self.assertNotIn(key, result)

    def test_diff_detects_changes_in_previously_dropped_fields(self):
        before = make_detail(COMPLETE_EN)
        after = copy.deepcopy(before)
        after["request"]["pre_tasks"] = [{"name": "seed", "script": "return 2"}]
        after["response"]["is_check_result"] = -1
        after["response"]["example"][0]["expect"]["schema"] = {"type": "object", "required": ["items"]}
        after["response"]["example"][0]["expect"]["sleep"] = 50

        changes = contract.diff_canonical(
            contract.canonicalize(before), contract.canonicalize(after)
        )
        paths = {change["path"] for change in changes}

        self.assertIn("request.pre_tasks[0]", paths)
        self.assertIn("response.is_check_result", paths)
        self.assertIn("response.example[0].schema.required", paths)
        self.assertIn("response.example[0].sleep", paths)


class AuditTests(unittest.TestCase):
    def description_warnings(self, result):
        return [w for w in result["warnings"] if w["path"].startswith("description")]

    def test_fixture_is_error_free_in_both_languages(self):
        for description in (COMPLETE_EN, COMPLETE_ZH):
            with self.subTest(description=description[:7]):
                result = contract.audit(make_detail(description))
                self.assertEqual(result["error_count"], 0, result["errors"])
                self.assertEqual(self.description_warnings(result), [])

    def test_description_language_is_detected(self):
        self.assertEqual(contract.audit(make_detail(COMPLETE_EN))["description_language"], "en")
        self.assertEqual(contract.audit(make_detail(COMPLETE_ZH))["description_language"], "zh")

    def test_english_description_gets_english_guidance_warnings_not_errors(self):
        result = contract.audit(make_detail("List widgets."))
        self.assertTrue(result["ok"])
        self.assertEqual(result["description_language"], "en")
        warnings = self.description_warnings(result)
        self.assertTrue(any("用途" in warning["message"] for warning in warnings))

    def test_chinese_description_missing_semantics_is_a_warning(self):
        result = contract.audit(make_detail("查询组件列表。"))
        self.assertTrue(result["ok"])
        warnings = self.description_warnings(result)
        self.assertTrue(any("用途" in warning["message"] for warning in warnings))

    def test_missing_is_default_uses_schema_default(self):
        detail = make_detail(COMPLETE_EN)
        del detail["response"]["example"][0]["expect"]["is_default"]
        result = contract.audit(detail)
        self.assertTrue(result["ok"], result["errors"])
        self.assertFalse(
            any("没有设置默认响应示例" in error["message"] for error in result["errors"])
        )

    def test_explicit_non_default_still_fails(self):
        detail = make_detail(COMPLETE_EN)
        detail["response"]["example"][0]["expect"]["is_default"] = -1
        result = contract.audit(detail)
        self.assertTrue(
            any("没有设置默认响应示例" in error["message"] for error in result["errors"])
        )


if __name__ == "__main__":
    unittest.main()
