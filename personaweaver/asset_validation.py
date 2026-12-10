"""资产包白名单与纯格式校验；拒绝隐藏坏分区，不写数据库/配置。"""
import copy
from .config import DEFAULT, validate
from .persona import validate as persona_validate
from .prompts import DEFAULTS
from .storage import encode

GROUPS = (
    "model",
    "rotation",
    "recall",
    "execution",
    "media",
    "transport",
    "napcat",
    "bridge",
    "web",
)
FIELDS = {
    k: tuple(x for x in DEFAULT[k] if x not in ("bot_id", "auth", "enabled"))
    for k in GROUPS
}


def configuration(value):
    return {k: {f: value[k][f] for f in FIELDS[k]} for k in GROUPS}


def validate_package(package, sections, current_config):
    if (
        not isinstance(package, dict)
        or set(package)
        != {"format_version", "product_version", "exported_at", "sections"}
        or type(package["format_version"]) is not int
        or package["format_version"] != 1
    ):
        raise ValueError("asset_format_version_or_fields")
    if len(encode(package).encode()) > 900000:
        raise ValueError("asset_capacity")
    if not isinstance(package["product_version"], str) or not isinstance(
        package["exported_at"], str
    ):
        raise ValueError("asset_metadata_types")
    if (
        not isinstance(sections, list)
        or any(not isinstance(x, str) for x in sections)
        or len(set(sections)) != len(sections)
    ):
        raise ValueError("asset_selected_sections")
    parts = package["sections"]
    if (
        not isinstance(parts, dict)
        or set(parts) - {"config", "persona", "prompts"}
        or not sections
        or set(sections) - set(parts)
    ):
        raise ValueError("asset_sections")
    # 所有分区先校验，不能通过取消勾选来隐藏坏包。
    if "config" in parts:
        cfg = parts["config"]
        if not isinstance(cfg, dict) or set(cfg) != set(FIELDS):
            raise ValueError("asset_config_fields")
        for group, keys in FIELDS.items():
            if not isinstance(cfg[group], dict) or set(cfg[group]) != set(keys):
                raise ValueError("asset_config_fields:" + group)
        target = copy.deepcopy(current_config)
        for group, fields in cfg.items():
            target[group].update(fields)
        target["enabled"] = False
        target["napcat"]["enabled"] = False
        target["bridge"]["enabled"] = False
        validate(target)
    else:
        target = None
    if "persona" in parts:
        p = parts["persona"]
        if (
            not isinstance(p, dict)
            or not {"source_bot", "revision", "value"} <= set(p)
            or set(p)-{"source_bot","revision","value","structure","history","archives"}
            or not isinstance(p["source_bot"], str)
            or type(p["revision"]) is not int
        ):
            raise ValueError("asset_persona_fields")
        persona_validate(p["value"])
        from .persona_history import validate_structure
        if 'structure' in p:validate_structure(p['structure'],p['value'])
        if 'history' in p:
            if not isinstance(p['history'],list):raise ValueError('asset_persona_history')
            for entry in p['history']:validate_structure(__import__('json').loads(entry['structure_json']))
        if 'archives' in p and not isinstance(p['archives'],list):raise ValueError('asset_persona_archives')
    if "prompts" in parts:
        prompts = parts["prompts"]
        if not isinstance(prompts, list) or not prompts or len(prompts) > len(DEFAULTS):
            raise ValueError("asset_prompts")
        names = set()
        for p in prompts:
            if (
                not isinstance(p, dict)
                or set(p) != {"name", "revision", "text"}
                or p["name"] not in DEFAULTS
                or p["name"] in names
                or type(p["revision"]) is not int
            ):
                raise ValueError("asset_prompt_fields_or_duplicate")
            text = p["text"]
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 30000
                or any(x in text for x in ("{{", "${"))
            ):
                raise ValueError("asset_prompt_text")
            names.add(p["name"])
    return target
