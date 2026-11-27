import json
class Jsons:
    @staticmethod
    def to_json(value): return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    @staticmethod
    def from_json(value, target=None):
        parsed = json.loads(value)
        if target is None: return parsed
        return target.model_validate(parsed) if hasattr(target, 'model_validate') else target(**parsed)
