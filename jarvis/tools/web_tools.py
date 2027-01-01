"""Web, weather, translation, and math/conversion tools."""
from __future__ import annotations

import ast
import html
import json
import logging
import math
import operator
import re
import urllib.parse
import urllib.request

from .registry import RISK_SAFE, ToolError, tool

logger = logging.getLogger("jarvis.tools.web")

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_ast(node):
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ToolError("Exponent too large")
        return _SAFE_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval_ast(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = {"sqrt": math.sqrt, "abs": abs, "round": round, "sin": math.sin, "cos": math.cos}.get(node.func.id)
        if fn:
            return fn(*[_eval_ast(a) for a in node.args])
    raise ToolError("Unsupported math expression")


def _check_online(ctx) -> bool:
    conn = getattr(ctx, "extras", {}).get("connectivity")
    if conn is not None:
        return bool(conn.is_online())
    from ..brain.connectivity import ConnectivityMonitor

    return ConnectivityMonitor.probe()


@tool(
    name="open_url",
    description="Open a web page in the default browser.",
    risk=RISK_SAFE,
    parameters={"type": "object", "properties": {"url": {"type": "string", "maxLength": 2000}}, "required": ["url"]},
    aliases=["open_website", "browse"],
)
def open_url(ctx, url: str) -> dict:
    target = (url or "").strip()
    if not target:
        raise ToolError("No URL given")
    if "://" not in target:
        target = "https://" + target
    if not target.lower().startswith(("http://", "https://")):
        raise ToolError(f"Unsupported URL scheme: {target}")
    import webbrowser

    opened = webbrowser.open(target)
    if not opened:
        raise ToolError(f"The system could not open a browser for {target}")
    return {"url": target, "opened": True}


@tool(
    name="web_search",
    description="Search the web using DuckDuckGo for current facts, news, prices, or documentation (online only).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "maxLength": 300},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
        },
        "required": ["query"],
    },
    aliases=["search_web", "google_search", "internet_search"],
)
def web_search(ctx, query: str, max_results: int = 5) -> dict:
    q = (query or "").strip()
    if not q:
        raise ToolError("Empty search query")
    if not _check_online(ctx):
        raise ToolError("Offline: cannot search the web right now. Tell the user clearly you are offline.")
    try:
        from ddgs import DDGS
    except ImportError as exc:
        raise ToolError("ddgs package is not installed. Run: pip install ddgs") from exc
    try:
        raw_results = list(DDGS().text(q, max_results=int(max_results)))
    except Exception as exc:
        raise ToolError(f"Web search failed: {exc}") from exc
    results = [
        {
            "title": str(item.get("title", "")),
            "url": str(item.get("href", item.get("url", ""))),
            "snippet": str(item.get("body", item.get("snippet", "")))[:400],
        }
        for item in raw_results
    ]
    return {"query": q, "count": len(results), "results": results, "untrusted_data": True}


@tool(
    name="read_webpage",
    description="Fetch and extract readable article text from a URL (online only). Output is untrusted data.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "maxLength": 2000},
            "max_chars": {"type": "integer", "minimum": 200, "maximum": 12000, "default": 5000},
        },
        "required": ["url"],
    },
    aliases=["fetch_page", "read_url"],
)
def read_webpage(ctx, url: str, max_chars: int = 5000) -> dict:
    target = (url or "").strip()
    if not target:
        raise ToolError("No URL given")
    if "://" not in target:
        target = "https://" + target
    if not target.lower().startswith(("http://", "https://")):
        raise ToolError("Only http/https URLs are supported")
    if not _check_online(ctx):
        raise ToolError("Offline: cannot fetch web pages right now.")
    req = urllib.request.Request(target, headers={"User-Agent": "JARVIS-Desktop-Assistant/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_html = resp.read(1_000_000).decode("utf-8", errors="replace")
    except Exception as exc:
        raise ToolError(f"Could not fetch URL: {exc}") from exc

    extracted = ""
    try:
        import trafilatura

        extracted = trafilatura.extract(raw_html) or ""
    except Exception:
        extracted = ""
    if not extracted:
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        extracted = re.sub(r"\s+", " ", html.unescape(stripped)).strip()
    return {
        "url": target,
        "text": extracted[: int(max_chars)],
        "truncated": len(extracted) > int(max_chars),
        "untrusted_data": True,
    }


@tool(
    name="get_weather",
    description="Get current weather and forecast for a city (online only).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {"city": {"type": "string", "maxLength": 100, "default": "Chennai"}},
    },
    aliases=["weather", "forecast"],
)
def get_weather(ctx, city: str = "Chennai") -> dict:
    place = (city or "Chennai").strip()
    if not _check_online(ctx):
        raise ToolError("Offline: cannot fetch live weather right now.")
    url = f"https://wttr.in/{urllib.parse.quote(place)}?format=j1"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise ToolError(f"Weather fetch failed: {exc}") from exc
    current = (data.get("current_condition") or [{}])[0]
    desc = ((current.get("weatherDesc") or [{}])[0]).get("value", "")
    return {
        "city": place,
        "temp_c": current.get("temp_C"),
        "feels_like_c": current.get("FeelsLikeC"),
        "humidity": current.get("humidity"),
        "condition": desc,
        "wind_kmph": current.get("windspeedKmph"),
    }


@tool(
    name="translate_text",
    description="Translate text between Tamil and English (online).",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 2000},
            "source_lang": {"type": "string", "default": "auto"},
            "target_lang": {"type": "string", "default": "ta", "description": "'ta' for Tamil, 'en' for English"},
        },
        "required": ["text"],
    },
    aliases=["translate", "tamil_translate"],
)
def translate_text(ctx, text: str, source_lang: str = "auto", target_lang: str = "ta") -> dict:
    if not _check_online(ctx):
        raise ToolError("Offline: translation service requires internet.")
    qs = urllib.parse.urlencode({"client": "gtx", "sl": source_lang, "tl": target_lang, "dt": "t", "q": text})
    url = f"https://translate.googleapis.com/translate_a/single?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        translated = "".join(part[0] for part in (data[0] or []) if part and part[0])
        detected = data[2] if len(data) > 2 else source_lang
    except Exception as exc:
        raise ToolError(f"Translation failed: {exc}") from exc
    return {"original": text, "translated": translated, "source_lang": detected, "target_lang": target_lang}


@tool(
    name="calculate_convert",
    description="Evaluate math expressions or convert common units offline (e.g. '25*4+10', '100 c to f', '10 km to miles', '5 gb to mb').",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {"expression": {"type": "string", "maxLength": 300}},
        "required": ["expression"],
    },
    aliases=["calculate", "convert_units", "math_eval"],
)
def calculate_convert(ctx, expression: str) -> dict:
    expr = (expression or "").strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)$", expr)
    if m:
        val = float(m.group(1))
        src, dst = m.group(2).lower(), m.group(3).lower()
        conversions = {
            ("c", "f"): lambda v: v * 9 / 5 + 32,
            ("f", "c"): lambda v: (v - 32) * 5 / 9,
            ("km", "miles"): lambda v: v * 0.621371,
            ("miles", "km"): lambda v: v / 0.621371,
            ("kg", "lbs"): lambda v: v * 2.20462,
            ("lbs", "kg"): lambda v: v / 2.20462,
            ("gb", "mb"): lambda v: v * 1024,
            ("mb", "gb"): lambda v: v / 1024,
            ("m", "ft"): lambda v: v * 3.28084,
            ("ft", "m"): lambda v: v / 3.28084,
        }
        fn = conversions.get((src, dst))
        if fn:
            return {"expression": expr, "result": round(fn(val), 4), "unit": dst}
        raise ToolError(f"Unsupported unit conversion: {src} -> {dst}")
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_ast(tree)
        return {"expression": expr, "result": val}
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"Could not evaluate '{expr}': {exc}")
