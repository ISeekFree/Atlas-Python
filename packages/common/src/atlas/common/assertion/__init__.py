from atlas.common.exception import AtlasException
class AtlasAssert:
    @staticmethod
    def is_true(value, message='Assertion failed'):
        if not value: raise AtlasException(message)
        return value
    @staticmethod
    def is_false(value, message='Assertion failed'):
        if value: raise AtlasException(message)
        return value
    @staticmethod
    def not_null(value, message='Value must not be null'):
        if value is None: raise AtlasException(message)
        return value
    @staticmethod
    def not_blank(value, message='Value must not be blank'):
        if value is None or not str(value).strip(): raise AtlasException(message)
        return value
    @staticmethod
    def not_empty(value, message='Value must not be empty'):
        if value is None or len(value) == 0: raise AtlasException(message)
        return value
