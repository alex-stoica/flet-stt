import flet as ft


def _units(value):
    return len(value.encode("utf-16-le")) // 2


def _gap(left, right):
    if not left or not right or left[-1].isspace() or right[0].isspace():
        return ""
    return "" if right[0] in ".,!?;:…)]}" or left[-1] in "([{" else " "


class Dictation:
    def __init__(self, field, append):
        self.field = field
        self.original = self.last = field.value or ""
        self.selection = getattr(field, "selection", None)
        self.committed = ""
        self.left = self.original if append else ""
        self.right = ""
        if append and self.selection:
            start, end = sorted((self.selection.base_offset, self.selection.extent_offset))
            if 0 <= start <= end <= _units(self.original):
                raw = self.original.encode("utf-16-le")
                try:
                    left = raw[:start * 2].decode("utf-16-le")
                    right = raw[end * 2:].decode("utf-16-le")
                except UnicodeDecodeError:
                    return
                self.left, self.right = left, right

    def render(self, text, final):
        if (self.field.value or "") != self.last:
            return
        if final and text:
            self.committed = text
        if text:
            prefix = self.left + _gap(self.left, text) + text
            value = prefix + _gap(text, self.right) + self.right
            offset = _units(prefix)
            selection = ft.TextSelection(offset, offset) if hasattr(ft, "TextSelection") else None
        else:
            value, selection = self.original, self.selection
        if value == self.last:
            return
        self.field.value = self.last = value
        if hasattr(self.field, "selection"):
            self.field.selection = selection
        if self.field.parent is not None:
            self.field.update()

    def restore(self):
        self.render(self.committed, False)
