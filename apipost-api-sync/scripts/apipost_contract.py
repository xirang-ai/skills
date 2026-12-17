#!/usr/bin/env python3
"""规范化、比较并审计 APIPost 接口详情。

用法：
  python3 apipost_contract.py canonicalize detail.json -o detail.contract.json
  python3 apipost_contract.py diff before.json after.json [--recreated] [--json]
  python3 apipost_contract.py audit detail.json [--json]

输入可以直接是 get_target_detail 的工具返回，也可以是其 data 或 target 对象。
canonicalize / diff 成功返回 0；audit 有错误时返回 1，仅有警告时返回 0。
diff 输出差异但返回 0，输入错误才返回非零。

脚本只使用 Python 标准库。它比较的是文档契约，不是 APIPost 内部版本记录：
忽略 version、sort、param_id、example_id 等元数据；把空白和键顺序不同但内容
相同的 JSON 示例视为相同；参数的排列顺序不影响比较。默认会比较 target_id；
在“新建新节点→核验→删除旧节点”的重建流程中，用 --recreated 只忽略这项预期
的 ID 变化，其余差异仍然报告。检查结果不能替代人工对语义、事实来源和接口
关系的复核。description 的用途/关系等关键词检查只作为警告提示，并同时支持
中文和英文描述；其他语言或更复杂语义仍需人工复核。
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any


def read_json(path: str) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"无法读取 {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 不是合法 JSON：{exc}") from exc


def _looks_like_detail(value: Any) -> bool:
    return isinstance(value, dict) and (
        "target_id" in value
        or "target_type" in value
        or ("request" in value and "response" in value)
    )


def unwrap_detail(payload: Any) -> dict[str, Any]:
    """从 MCP 的 code/msg/data 包装中取出接口详情。"""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 文本无法解码：{exc}") from exc

    stack = [payload]
    while stack:
        value = stack.pop()
        if _looks_like_detail(value):
            return value
        if isinstance(value, dict):
            # 限制在常见包装字段中查找，避免误取响应示例或请求对象。
            for key in ("data", "result", "target_detail", "detail", "target", "api"):
                if key in value:
                    stack.append(value[key])
        elif isinstance(value, list) and len(value) == 1:
            stack.append(value[0])

    raise ValueError("没有找到 APIPost target detail；请传入 get_target_detail 的结果")


def _canonical_value(value: Any) -> Any:
    """JSON 值规范化：对象键排序，数组保持顺序，去掉行尾空白。"""
    if isinstance(value, dict):
        return {str(k): _canonical_value(v) for k, v in sorted(value.items(), key=lambda x: str(x[0]))}
    if isinstance(value, list):
        return [_canonical_value(v) for v in value]
    if isinstance(value, str):
        return value.replace("\r\n", "\n").strip()
    return value


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").strip()


def _bool_flag(value: Any) -> bool:
    return value in (1, "1", True, "true", "True")


def _expect_is_default(expect: dict[str, Any]) -> bool:
    """schema 的默认值是 1；缺省或 null 按默认值处理。"""
    value = expect.get("is_default")
    return True if value is None else _bool_flag(value)


def _json_raw(raw: Any, json_mode: bool) -> Any:
    """解析示例为 JSON 值；无法解析时保留文本，避免把格式变化误当契约变化。"""
    text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    stripped = text.strip()
    if not json_mode:
        return stripped
    if not stripped:
        return ""
    try:
        return {"json": _canonical_value(json.loads(stripped))}
    except json.JSONDecodeError:
        return {"invalid_json_text": stripped}


def canonical_param(value: Any) -> dict[str, Any]:
    p = value if isinstance(value, dict) else {}
    result: dict[str, Any] = {
        "key": _text(p.get("key")),
        "value": _canonical_value(p.get("value")) if isinstance(p.get("value"), (dict, list)) else _text(p.get("value")),
        "description": _text(p.get("description")),
        "field_type": _text(p.get("field_type")),
        "not_null": p.get("not_null"),
        "is_checked": p.get("is_checked"),
        "schema": _canonical_value(p.get("schema")) if p.get("schema") not in (None, "") else None,
    }
    # 文件上传/Content-Type 等附加信息可能影响调用，不能丢失。
    handled = set(result)
    for key in ("content_type", "file_name", "file_base64"):
        handled.add(key)
        if p.get(key) not in (None, ""):
            result[key] = _canonical_value(p.get(key))
    # 只剔除读取侧的 param_id；未来 schema 新增的字段也要保留，避免漏比较。
    for key, item in p.items():
        if key not in handled and key != "param_id":
            result[key] = _canonical_value(item)
    return result


def canonical_params(values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    result = [canonical_param(v) for v in values if isinstance(v, dict)]
    # 字段顺序、参数顺序不是契约；保留重复 key 的条目。
    return sorted(result, key=lambda p: (p["key"], json.dumps(p, ensure_ascii=False, sort_keys=True)))


def _canonical_auth(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return _canonical_value(value)


def canonical_request(request: Any) -> dict[str, Any]:
    r = request if isinstance(request, dict) else {}
    body = r.get("body") if isinstance(r.get("body"), dict) else {}
    # 有些 APIPost 返回会省略空参数列表，统一为 []，避免产生无意义差异。
    query = r.get("query") if isinstance(r.get("query"), dict) else {}
    cookie = r.get("cookie") if isinstance(r.get("cookie"), dict) else {}
    header = r.get("header") if isinstance(r.get("header"), dict) else {}
    restful = r.get("restful") if isinstance(r.get("restful"), dict) else {}
    mode = _text(body.get("mode")).lower() or "none"
    body_result: dict[str, Any] = {
        "mode": mode,
        "parameter": canonical_params(body.get("parameter")),
        "raw_parameter": canonical_params(body.get("raw_parameter")),
        "raw": _json_raw(body.get("raw"), mode == "json"),
        "raw_schema": _canonical_value(body.get("raw_schema")) if body.get("raw_schema") not in (None, {}, "") else None,
    }
    if body.get("binary") not in (None, {}, ""):
        body_result["binary"] = _canonical_value(body.get("binary"))
    result: dict[str, Any] = {
        "auth": _canonical_auth(r.get("auth")),
        "header": canonical_params(header.get("parameter")),
        "query": {
            "query_add_equal": query.get("query_add_equal"),
            "parameter": canonical_params(query.get("parameter")),
        },
        "cookie": {
            "cookie_encode": cookie.get("cookie_encode"),
            "parameter": canonical_params(cookie.get("parameter")),
        },
        "restful": canonical_params(restful.get("parameter")),
        "body": body_result,
    }
    for key in ("pre_tasks", "post_tasks"):
        result[key] = _canonical_value(r.get(key) or [])
    # 未在 schema 快照里见过的新字段也保留，不能静默丢掉。
    for key, item in r.items():
        if key not in result:
            result[key] = _canonical_value(item)
    return result


def canonical_example(value: Any) -> dict[str, Any]:
    e = value if isinstance(value, dict) else {}
    expect = e.get("expect") if isinstance(e.get("expect"), dict) else {}
    content_type = _text(expect.get("content_type"))
    raw = e.get("raw")
    is_json = "json" in content_type.lower() or (
        not content_type and isinstance(raw, str) and raw.lstrip().startswith(("{", "["))
    )
    result: dict[str, Any] = {
        "name": _text(expect.get("name")),
        "code": _text(expect.get("code")),
        "content_type": content_type,
        "is_default": _expect_is_default(expect),
        "raw": _json_raw(raw, is_json),
        "raw_parameter": canonical_params(e.get("raw_parameter")),
        "headers": canonical_params(e.get("headers")),
    }
    for key in ("schema", "verify_type", "mock", "sleep"):
        if key in expect:
            result[key] = _canonical_value(expect[key])
    known_expect = {"name", "code", "content_type", "is_default", "schema", "verify_type", "mock", "sleep"}
    extra_expect = {key: _canonical_value(item) for key, item in expect.items() if key not in known_expect}
    if extra_expect:
        result["expect_extra"] = extra_expect
    known_example = {"expect", "raw", "raw_parameter", "headers", "example_id"}
    extra_example = {key: _canonical_value(item) for key, item in e.items() if key not in known_example}
    if extra_example:
        result["example_extra"] = extra_example
    return result


def canonical_response(response: Any) -> dict[str, Any]:
    r = response if isinstance(response, dict) else {}
    examples = r.get("example") if isinstance(r.get("example"), list) else []
    # APIPost 的顺序不是 API 契约；按场景名/码/默认标记排序，保留重复场景。
    examples = sorted(
        (canonical_example(e) for e in examples if isinstance(e, dict)),
        key=lambda e: (e["name"], e["code"], e["is_default"], json.dumps(e, ensure_ascii=False, sort_keys=True)),
    )
    result: dict[str, Any] = {"example": examples, "is_check_result": r.get("is_check_result")}
    for key, item in r.items():
        if key not in ("example", "is_check_result"):
            result[key] = _canonical_value(item)
    return result


def canonicalize(detail_payload: Any) -> dict[str, Any]:
    """输出一份只含文档契约、适合跨版本比较的节点表示。"""
    node = unwrap_detail(detail_payload)
    tags = node.get("tags") if isinstance(node.get("tags"), list) else []
    result: dict[str, Any] = {
        "target_id": _text(node.get("target_id")),
        "project_id": _text(node.get("project_id")),
        "parent_id": _text(node.get("parent_id")),
        "target_type": _text(node.get("target_type")),
        "name": _text(node.get("name")),
        "method": _text(node.get("method")).upper(),
        "url": _text(node.get("url")),
        "protocol": _text(node.get("protocol")),
        "description": _text(node.get("description")),
        "request": canonical_request(node.get("request")),
        "response": canonical_response(node.get("response")),
        "tags": sorted({_text(t) for t in tags if _text(t)}),
    }
    # 只剔除服务端只读元数据；未来新增的契约字段应原样进入比较。
    for key, item in node.items():
        if key in result or key in ("version", "sort", "mark_id"):
            continue
        result[key] = _canonical_value(item)
    return result


def _display(value: Any) -> str:
    if value is _MISSING:
        return "（不存在）"
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(text) > 500:
        text = text[:497] + "…"
    return text


_MISSING = object()


def _path(parent: str, key: Any) -> str:
    if isinstance(key, int):
        return f"{parent}[{key}]"
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", str(key)):
        return f"{parent}.{key}" if parent else str(key)
    return f"{parent}[{json.dumps(str(key), ensure_ascii=False)}]"


def _diff(before: Any, after: Any, path: str, changes: list[dict[str, Any]]) -> None:
    if before == after:
        return
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after), key=str):
            child = _path(path, key)
            old, new = before.get(key, _MISSING), after.get(key, _MISSING)
            if old is _MISSING:
                changes.append({"kind": "added", "path": child, "after": new})
            elif new is _MISSING:
                changes.append({"kind": "removed", "path": child, "before": old})
            else:
                _diff(old, new, child, changes)
        return
    if isinstance(before, list) and isinstance(after, list):
        # 参数列表按字段名对齐，能清楚区分“新增字段”和“已有字段被修改”。
        if all(isinstance(x, dict) and isinstance(x.get("key"), str) and x.get("key") for x in before + after):
            old_keys = [x["key"] for x in before]
            new_keys = [x["key"] for x in after]
            if len(set(old_keys)) == len(old_keys) and len(set(new_keys)) == len(new_keys):
                old_map = {x["key"]: x for x in before}
                new_map = {x["key"]: x for x in after}
                for key in sorted(set(old_map) | set(new_map)):
                    child = f"{path}[key={key}]"
                    if key not in old_map:
                        changes.append({"kind": "added", "path": child, "after": new_map[key]})
                    elif key not in new_map:
                        changes.append({"kind": "removed", "path": child, "before": old_map[key]})
                    else:
                        _diff(old_map[key], new_map[key], child, changes)
                return
        # 先按内容对齐，避免新增一个参数导致后面所有参数都被报成替换。
        old_s = [json.dumps(x, ensure_ascii=False, sort_keys=True) for x in before]
        new_s = [json.dumps(x, ensure_ascii=False, sort_keys=True) for x in after]
        matcher = difflib.SequenceMatcher(a=old_s, b=new_s, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            if tag == "replace" and i2 - i1 == j2 - j1:
                for offset in range(i2 - i1):
                    _diff(before[i1 + offset], after[j1 + offset], _path(path, j1 + offset), changes)
            else:
                for i in range(i1, i2):
                    changes.append({"kind": "removed", "path": _path(path, i), "before": before[i]})
                for j in range(j1, j2):
                    changes.append({"kind": "added", "path": _path(path, j), "after": after[j]})
        return
    changes.append({"kind": "changed", "path": path or "$", "before": before, "after": after})


def diff_canonical(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    _diff(before, after, "", changes)
    return changes


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def _field_issues(params: Any, base: str, errors: list[dict[str, str]], warnings: list[dict[str, str]]) -> None:
    if not isinstance(params, list):
        return
    for index, p in enumerate(params):
        if not isinstance(p, dict):
            errors.append(_issue(f"{base}[{index}]", "参数条目不是对象"))
            continue
        key = _text(p.get("key"))
        path = f"{base}[{key or index}]"
        if not key:
            errors.append(_issue(path, "缺少字段名 key"))
        if not _text(p.get("description")):
            errors.append(_issue(path, "缺少字段说明 description"))
        if not _text(p.get("field_type")):
            errors.append(_issue(path, "缺少字段类型 field_type"))
        if p.get("not_null") not in (1, -1):
            warnings.append(_issue(path, "未明确 not_null（1 必填 / -1 可选）"))
        if p.get("is_checked") not in (1, -1):
            warnings.append(_issue(path, "is_checked 未设置；确认该字段是否参与文档"))
        elif p.get("is_checked") != 1:
            warnings.append(_issue(path, "is_checked=-1，字段说明可能不会展示"))
        value = p.get("value")
        if value in (None, "", [], {}) and _text(p.get("field_type")).lower() not in ("file", "object", "array"):
            warnings.append(_issue(path, "示例 value 为空，请确认是否需要补充（文件字段除外）"))


def _json_leaf_paths(value: Any, prefix: str = "") -> list[str]:
    """把 JSON 示例展平为与 APIPost 点路径相近的字段路径。"""
    if isinstance(value, dict):
        if not value:
            return [prefix] if prefix else []
        result: list[str] = []
        for key, child in value.items():
            result.extend(_json_leaf_paths(child, f"{prefix}.{key}" if prefix else str(key)))
        return result
    if isinstance(value, list):
        if not value:
            return [prefix] if prefix else []
        # APIPost 的数组字段路径可能带 []、数字下标或不带下标。这里不把下标写入
        # 叶子路径，比较前再统一去掉下标，避免不同合法写法互相误报。
        result = []
        for child in value:
            result.extend(_json_leaf_paths(child, prefix))
        return result
    return [prefix] if prefix else []


def _normalize_field_path(path: str) -> str:
    path = re.sub(r"\[(?:\d+|\*)?\]", "", path)
    path = re.sub(r"(?:^|\.)\d+(?=\.|$)", "", path)
    return path.strip(".")


def _json_all_paths(value: Any, prefix: str = "") -> list[str]:
    """列出示例中所有非根节点路径，包含对象/数组容器本身。"""
    result = [prefix] if prefix else []
    if isinstance(value, dict):
        for key, child in value.items():
            result.extend(_json_all_paths(child, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list):
        for child in value:
            result.extend(_json_all_paths(child, prefix))
    return result


def _coverage_issues(
    raw_text: str,
    params: Any,
    base: str,
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    """对可解析的 JSON 示例做字段覆盖提示；不把可选字段缺省当成硬错误。"""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return
    try:
        raw_json = json.loads(raw_text)
    except json.JSONDecodeError:
        return
    if not isinstance(raw_json, (dict, list)) or not raw_json:
        return
    declared = [_normalize_field_path(_text(p.get("key"))) for p in params if isinstance(p, dict)] if isinstance(params, list) else []
    declared = [x for x in declared if x]
    leaves = sorted(set(_normalize_field_path(x) for x in _json_leaf_paths(raw_json)))
    all_paths = {_normalize_field_path(x) for x in _json_all_paths(raw_json) if x}
    if not declared:
        errors.append(_issue(base, "示例有字段，但没有 raw_parameter 字段说明"))
        return
    for leaf in leaves:
        if leaf not in declared:
            warnings.append(_issue(f"{base}.{leaf}", "示例中存在但字段说明中没有该路径"))
    for declared_path in declared:
        if declared_path not in all_paths:
            # 可选字段、不同分支字段不一定出现在默认示例；作为警告而非错误。
            warnings.append(_issue(f"{base}[{declared_path}]", "字段说明路径未在当前示例中出现，请确认是否为可选/分支字段"))


_SEMANTIC_PATTERNS: dict[str, dict[str, str]] = {
    "zh": {
        "purpose": r"用途|场景|何时|适用于|用于",
        "relation": r"前置|后续|关联接口|接口关系|相关接口|上下游|暂无已知关联",
        "steps": r"步骤|流程|先调用|再调用|如何调用",
        "notices": r"注意|限制|幂等|分页|限流|超时|重复|前提",
    },
    "en": {
        "purpose": r"\b(?:purpose|use\s?cases?|usage|used\s+(?:for|to)|when\s+to\s+(?:use|call)|applies\s+to|applicable|use\s+this)\b",
        "relation": r"\b(?:before|after|related|relationship|depends\s+on|prerequisites?|next\s+step|upstream|downstream|no\s+known\s+relations?)\b",
        "steps": r"\b(?:steps?|flow|workflow|how\s+to|first|then|sequence)\b",
        "notices": r"\b(?:note|notes|limitation|limitations|limits?|idempotent|pagination|rate[-\s]?limit|timeout|retry|caution|important|caveat)\b",
    },
}

_SEMANTIC_WARNING_TEXT = {
    "purpose": "未说明用途/使用场景（关键词提示，请人工确认）",
    "relation": "未说明与其他接口的关系（无关联时请写明“暂无已知关联”；关键词提示，请人工确认）",
    "steps": "未见调用步骤/流程说明（关键词提示，请人工确认）",
    "notices": "未见调用前提、限制或注意事项（关键词提示，请人工确认）",
}


def _description_language(text: str) -> str:
    """描述语言只用于选择关键词提示，不改变文档内容。"""
    if re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]{2}", text):
        return "zh"
    if re.search(r"[A-Za-z]", text):
        return "en"
    return "other"


def _semantic_warnings(description: str) -> list[str]:
    language = _description_language(description)
    patterns = _SEMANTIC_PATTERNS.get(language)
    if not patterns:
        return []
    return [
        message
        for key, message in _SEMANTIC_WARNING_TEXT.items()
        if not re.search(patterns[key], description, re.IGNORECASE)
    ]


def audit(detail_payload: Any) -> dict[str, Any]:
    """检查可程序化发现的文档缺项；返回 errors / warnings。"""
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    node = unwrap_detail(detail_payload)

    if _text(node.get("target_type")) != "api":
        errors.append(_issue("target_type", "审计只适用于 target_type=api 的接口节点"))
    for key, label in (("name", "接口名称"), ("method", "Method"), ("url", "URL")):
        if not _text(node.get(key)):
            errors.append(_issue(key, f"缺少{label}"))
    protocol = _text(node.get("protocol")).lower()
    if not protocol:
        warnings.append(_issue("protocol", "缺少协议，建议设置 http/1.1 或项目实际使用的协议"))

    description = _text(node.get("description"))
    if not description:
        errors.append(_issue("description", "缺少接口使用说明"))
    else:
        for message in _semantic_warnings(description):
            warnings.append(_issue("description", message))

    request = node.get("request") if isinstance(node.get("request"), dict) else {}
    auth = request.get("auth") if isinstance(request.get("auth"), dict) else {}
    auth_type = _text(auth.get("type")).lower()
    if not auth_type:
        warnings.append(_issue("request.auth", "未显式设置认证；请确认是否应由上级继承"))
    elif auth_type == "inherit":
        warnings.append(_issue("request.auth", "认证继承上级；请读取父目录/全局配置来确认最终认证要求"))
    elif auth_type == "bearer":
        bearer = auth.get("bearer") if isinstance(auth.get("bearer"), dict) else {}
        if not _text(bearer.get("key")):
            warnings.append(_issue("request.auth.bearer.key", "Bearer 认证未填写 token 示例/变量引用"))

    for section in ("header", "query", "cookie", "restful"):
        block = request.get(section) if isinstance(request.get(section), dict) else {}
        if section == "restful" and not isinstance(block.get("parameter"), list):
            # restful 本身是 requestParams；兼容直接 parameter。
            block = {"parameter": request.get("restful", []) if isinstance(request.get("restful"), list) else []}
        _field_issues(block.get("parameter"), f"request.{section}.parameter", errors, warnings)

    body = request.get("body") if isinstance(request.get("body"), dict) else {}
    mode = _text(body.get("mode")).lower() or "none"
    body_raw = body.get("raw")
    if mode != "none":
        _field_issues(body.get("parameter"), "request.body.parameter", errors, warnings)
        _field_issues(body.get("raw_parameter"), "request.body.raw_parameter", errors, warnings)
        if mode == "json":
            if not _text(body_raw):
                errors.append(_issue("request.body.raw", "JSON Body 缺少请求示例 raw"))
            else:
                try:
                    json.loads(body_raw if isinstance(body_raw, str) else json.dumps(body_raw))
                except (json.JSONDecodeError, TypeError) as exc:
                    errors.append(_issue("request.body.raw", f"JSON 请求示例不合法：{exc}"))
        elif not _text(body_raw) and not body.get("parameter"):
            warnings.append(_issue("request.body", f"Body 模式为 {mode}，但没有示例或字段"))

    response = node.get("response") if isinstance(node.get("response"), dict) else {}
    examples = response.get("example") if isinstance(response.get("example"), list) else []
    if not examples:
        errors.append(_issue("response.example", "至少需要一条响应示例（建议含成功与常见错误分支）"))
    default_count = 0
    for index, example in enumerate(examples):
        if not isinstance(example, dict):
            errors.append(_issue(f"response.example[{index}]", "响应示例不是对象"))
            continue
        expect = example.get("expect") if isinstance(example.get("expect"), dict) else {}
        base = f"response.example[{index}]"
        name = _text(expect.get("name"))
        if not name:
            errors.append(_issue(f"{base}.expect.name", "缺少响应场景名"))
        if not _text(expect.get("code")):
            errors.append(_issue(f"{base}.expect.code", "缺少 expect.code"))
        if not _text(expect.get("content_type")):
            warnings.append(_issue(f"{base}.expect.content_type", "缺少内容类型"))
        if _expect_is_default(expect):
            default_count += 1
        raw = example.get("raw")
        raw_text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False) if raw is not None else ""
        is_json = "json" in _text(expect.get("content_type")).lower()
        looks_json = is_json or raw_text.lstrip().startswith(("{", "["))
        if not raw_text.strip():
            warnings.append(_issue(f"{base}.raw", "响应示例为空；仅确认对无响应体的状态码是有意为之"))
        elif looks_json:
            try:
                json.loads(raw_text)
            except json.JSONDecodeError as exc:
                errors.append(_issue(f"{base}.raw", f"JSON 响应示例不合法：{exc}"))
        _field_issues(example.get("raw_parameter"), f"{base}.raw_parameter", errors, warnings)
        _field_issues(example.get("headers"), f"{base}.headers", errors, warnings)
        if raw_text.strip() and looks_json:
            _coverage_issues(raw_text, example.get("raw_parameter"), f"{base}.raw_parameter", errors, warnings)

    if examples:
        if default_count == 0:
            errors.append(_issue("response.example", "没有设置默认响应示例（expect.is_default=1）"))
        elif default_count > 1:
            warnings.append(_issue("response.example", f"有 {default_count} 条默认响应示例；确认是否只需要一个主分支"))

    return {
        "target_id": _text(node.get("target_id")),
        "name": _text(node.get("name")),
        "method": _text(node.get("method")),
        "url": _text(node.get("url")),
        "ok": not errors,
        "description_language": _description_language(description) if description else "",
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


def _print_diff(changes: list[dict[str, Any]]) -> None:
    if not changes:
        print("无变化：规范化后的接口文档一致。")
        return
    print(f"发现 {len(changes)} 处差异：")
    for change in changes:
        kind = change["kind"]
        symbol = {"added": "+", "removed": "-", "changed": "~"}.get(kind, "?")
        print(f"{symbol} [{kind}] {change['path']}")
        if kind == "added":
            print(f"    → {_display(change.get('after'))}")
        elif kind == "removed":
            print(f"    ← {_display(change.get('before'))}")
        else:
            print(f"    旧 {_display(change.get('before'))}")
            print(f"    新 {_display(change.get('after'))}")


def _print_audit(result: dict[str, Any]) -> None:
    print(f"接口：{result['method']} {result['url']}（{result['name']}）")
    for item in result["errors"]:
        print(f"ERROR {item['path']}: {item['message']}")
    for item in result["warnings"]:
        print(f"WARN  {item['path']}: {item['message']}")
    print(f"结论：{result['error_count']} 个错误，{result['warning_count']} 个警告。")
    print("提示：脚本只做机械检查；字段语义、来源可信度和接口关系仍需按文档标准复核。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="APIPost 接口文档契约规范化、差异比较与缺项审计")
    sub = parser.add_subparsers(dest="command", required=True)

    p_canon = sub.add_parser("canonicalize", help="把 get_target_detail 输出转为可比较的规范化 JSON")
    p_canon.add_argument("input", help="get_target_detail 的 JSON 文件")
    p_canon.add_argument("-o", "--output", help="写入文件；默认输出到 stdout")

    p_diff = sub.add_parser("diff", help="比较更新前后两份 APIPost 详情的文档契约")
    p_diff.add_argument("before")
    p_diff.add_argument("after")
    p_diff.add_argument(
        "--recreated",
        action="store_true",
        help="重建流程：只忽略预期变化的 target_id；其他字段仍严格比较",
    )
    p_diff.add_argument("--json", action="store_true", help="输出机器可读的差异 JSON")

    p_audit = sub.add_parser("audit", help="审计一份 APIPost 接口详情的文档缺项")
    p_audit.add_argument("input")
    p_audit.add_argument("--json", action="store_true", help="输出机器可读的审计 JSON")

    args = parser.parse_args(argv)
    try:
        if args.command == "canonicalize":
            result = canonicalize(read_json(args.input))
            text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"已写入 {args.output}")
            else:
                sys.stdout.write(text)
            return 0

        if args.command == "diff":
            before = canonicalize(read_json(args.before))
            after = canonicalize(read_json(args.after))
            changes = diff_canonical(before, after)
            if args.recreated:
                changes = [change for change in changes if change.get("path") != "target_id"]
            if args.json:
                payload = {
                    "same": not changes,
                    "recreated": args.recreated,
                    "target_id": {
                        "before": before.get("target_id", ""),
                        "after": after.get("target_id", ""),
                    },
                    "change_count": len(changes),
                    "changes": changes,
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                if args.recreated:
                    old_id = before.get("target_id", "")
                    new_id = after.get("target_id", "")
                    if old_id != new_id:
                        print(f"重建：target_id 由 {old_id or '（空）'} 变为 {new_id or '（空）'}（已忽略此预期变化）")
                    else:
                        print("提示：指定了 --recreated，但两份详情的 target_id 相同。")
                _print_diff(changes)
            return 0

        if args.command == "audit":
            result = audit(read_json(args.input))
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                _print_audit(result)
            return 0 if result["ok"] else 1
    except BrokenPipeError:
        return 0
    except (ValueError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
