"""Inverse-delta variable store and revertable containers for StoryVM rollback."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Self, SupportsIndex, overload

from eager.core.state import fast_clone

__all__ = [
    "RevertableDict",
    "RevertableList",
    "RevertableSet",
    "StoreDict",
]

_MISSING: Any = object()
_UndoOp = Callable[[], None]


def _wrap_value(
    val: Any,
    log: list[_UndoOp],
    on_mutate: Callable[[], None],
    is_undoing: Callable[[], bool],
) -> Any:
    """Wrap plain mutable containers (list, dict, set) in revertable proxies bound to *log*."""
    if isinstance(val, RevertableList):
        val._bind_store(log, on_mutate, is_undoing)
        return val
    if isinstance(val, RevertableDict):
        val._bind_store(log, on_mutate, is_undoing)
        return val
    if isinstance(val, RevertableSet):
        val._bind_store(log, on_mutate, is_undoing)
        return val
    if isinstance(val, list):
        return RevertableList(val, _log=log, _on_mutate=on_mutate, _is_undoing=is_undoing)
    if isinstance(val, dict):
        return RevertableDict(val, _log=log, _on_mutate=on_mutate, _is_undoing=is_undoing)
    if isinstance(val, set):
        return RevertableSet(val, _log=log, _on_mutate=on_mutate, _is_undoing=is_undoing)
    return val


class _RevertableMixin:
    """Shared undo-log binding for revertable mutable containers."""

    # Class-level defaults satisfy definite-assignment; every subclass
    # __init__ immediately replaces these via _init_tracking().
    _log: list[_UndoOp] = []  # noqa: RUF012 - replaced per-instance by _init_tracking()
    _on_mutate: Callable[[], None] | None = None
    _is_undoing: Callable[[], bool] | None = None
    _local_undoing: bool = False

    def _init_tracking(
        self,
        log: list[_UndoOp] | None,
        on_mutate: Callable[[], None] | None,
        is_undoing: Callable[[], bool] | None,
    ) -> None:
        self._log = log if log is not None else []
        self._on_mutate = on_mutate
        self._is_undoing = is_undoing
        self._local_undoing = False

    def _bind_store(
        self,
        log: list[_UndoOp],
        on_mutate: Callable[[], None],
        is_undoing: Callable[[], bool],
    ) -> None:
        self._log = log
        self._on_mutate = on_mutate
        self._is_undoing = is_undoing

    def _undoing(self) -> bool:
        return self._local_undoing or (self._is_undoing is not None and self._is_undoing())

    def _record(self, undo: _UndoOp) -> None:
        if self._undoing():
            return
        if self._on_mutate is not None:
            self._on_mutate()
        self._log.append(undo)

    def _wrap(self, val: Any) -> Any:
        return _wrap_value(
            val,
            self._log,
            self._on_mutate or (lambda: None),
            self._is_undoing or (lambda: self._local_undoing),
        )

    def checkpoint(self) -> int:
        """Return a rollback mark for standalone container usage."""
        return len(self._log)

    def rollback_to(self, mark: int) -> None:
        """Revert mutations recorded after *mark* in reverse chronological order."""
        target = max(0, mark)
        self._local_undoing = True
        try:
            while len(self._log) > target:
                self._log.pop()()
        finally:
            self._local_undoing = False


class RevertableList(list[Any], _RevertableMixin):
    """List subclass logging inverse operations for deterministic rollback."""

    def __init__(
        self,
        iterable: Iterable[Any] = (),
        *,
        _log: list[_UndoOp] | None = None,
        _on_mutate: Callable[[], None] | None = None,
        _is_undoing: Callable[[], bool] | None = None,
    ) -> None:
        self._init_tracking(_log, _on_mutate, _is_undoing)
        super().__init__(self._wrap(item) for item in iterable)

    def _bind_store(
        self,
        log: list[_UndoOp],
        on_mutate: Callable[[], None],
        is_undoing: Callable[[], bool],
    ) -> None:
        super()._bind_store(log, on_mutate, is_undoing)
        for i, item in enumerate(self):
            wrapped = self._wrap(item)
            if wrapped is not item:
                list.__setitem__(self, i, wrapped)

    @overload
    def __setitem__(self, index: SupportsIndex, value: Any) -> None: ...
    @overload
    def __setitem__(self, index: slice, value: Iterable[Any]) -> None: ...

    def __setitem__(self, index: SupportsIndex | slice, value: Any) -> None:
        if isinstance(index, slice):
            start, _stop, step = index.indices(len(self))
            new_items = [self._wrap(v) for v in value]
            if step == 1:
                old_slice = list.__getitem__(self, index)
                list.__setitem__(self, index, new_items)
                end_after = start + len(new_items)
                self._record(
                    lambda s=start, e=end_after, old=old_slice: list.__setitem__(
                        self, slice(s, e), old
                    )
                )
            else:
                old_all = list(self)
                list.__setitem__(self, index, new_items)
                self._record(lambda old=old_all: list.__setitem__(self, slice(None), old))
            return
        idx = index.__index__()
        norm = idx if idx >= 0 else len(self) + idx
        old_val = list.__getitem__(self, norm)
        list.__setitem__(self, norm, self._wrap(value))
        self._record(lambda i=norm, old=old_val: list.__setitem__(self, i, old))

    def __delitem__(self, index: SupportsIndex | slice) -> None:
        if isinstance(index, slice):
            old_all = list(self)
            list.__delitem__(self, index)
            self._record(lambda old=old_all: list.__setitem__(self, slice(None), old))
            return
        idx = index.__index__()
        norm = idx if idx >= 0 else len(self) + idx
        old_val = list.pop(self, norm)
        self._record(lambda i=norm, old=old_val: list.insert(self, i, old))

    def append(self, value: Any) -> None:
        wrapped = self._wrap(value)
        list.append(self, wrapped)
        self._record(lambda: list.pop(self))

    def extend(self, iterable: Iterable[Any]) -> None:
        items = [self._wrap(v) for v in iterable]
        if not items:
            return
        old_len = len(self)
        list.extend(self, items)
        self._record(lambda n=old_len: list.__delitem__(self, slice(n, None)))

    def insert(self, index: SupportsIndex, value: Any) -> None:
        idx = index.__index__()
        n = len(self)
        clamped = max(0, n + idx) if idx < 0 else min(idx, n)
        wrapped = self._wrap(value)
        list.insert(self, idx, wrapped)
        self._record(lambda i=clamped: list.pop(self, i))

    def pop(self, index: SupportsIndex = -1) -> Any:
        idx = index.__index__()
        norm = idx if idx >= 0 else len(self) + idx
        old_val = list.pop(self, norm)
        self._record(lambda i=norm, old=old_val: list.insert(self, i, old))
        return old_val

    def remove(self, value: Any) -> None:
        idx = self.index(value)
        old_val = list.pop(self, idx)
        self._record(lambda i=idx, old=old_val: list.insert(self, i, old))

    def clear(self) -> None:
        if not self:
            return
        old_all = list(self)
        list.clear(self)
        self._record(lambda old=old_all: list.extend(self, old))

    def sort(self, *, key: Any = None, reverse: bool = False) -> None:
        old_all = list(self)
        list.sort(self, key=key, reverse=reverse)
        self._record(lambda old=old_all: list.__setitem__(self, slice(None), old))

    def reverse(self) -> None:
        if len(self) <= 1:
            return
        list.reverse(self)
        self._record(lambda: list.reverse(self))

    def __iadd__(self, other: Iterable[Any]) -> Self:
        self.extend(other)
        return self

    def __imul__(self, count: SupportsIndex) -> Self:
        old_all = list(self)
        list.__imul__(self, count)
        self._record(lambda old=old_all: list.__setitem__(self, slice(None), old))
        return self


class RevertableDict(dict[Any, Any], _RevertableMixin):
    """Dict subclass logging inverse operations for deterministic rollback."""

    def __init__(
        self,
        mapping: Mapping[Any, Any] | Iterable[tuple[Any, Any]] = (),
        *,
        _log: list[_UndoOp] | None = None,
        _on_mutate: Callable[[], None] | None = None,
        _is_undoing: Callable[[], bool] | None = None,
        **kwargs: Any,
    ) -> None:
        self._init_tracking(_log, _on_mutate, _is_undoing)
        items = mapping.items() if isinstance(mapping, Mapping) else mapping
        super().__init__((k, self._wrap(v)) for k, v in items)
        for k, v in kwargs.items():
            dict.__setitem__(self, k, self._wrap(v))

    def _bind_store(
        self,
        log: list[_UndoOp],
        on_mutate: Callable[[], None],
        is_undoing: Callable[[], bool],
    ) -> None:
        super()._bind_store(log, on_mutate, is_undoing)
        for k, v in list(self.items()):
            wrapped = self._wrap(v)
            if wrapped is not v:
                dict.__setitem__(self, k, wrapped)

    def __setitem__(self, key: Any, value: Any) -> None:
        had = key in self
        old_val = dict.__getitem__(self, key) if had else _MISSING
        dict.__setitem__(self, key, self._wrap(value))
        if had:
            self._record(lambda k=key, old=old_val: dict.__setitem__(self, k, old))
        else:
            self._record(lambda k=key: dict.pop(self, k, None))

    def __delitem__(self, key: Any) -> None:
        old_val = dict.pop(self, key)
        self._record(lambda k=key, old=old_val: dict.__setitem__(self, k, old))

    def pop(self, key: Any, *args: Any) -> Any:
        if key in self:
            old_val = dict.pop(self, key)
            self._record(lambda k=key, old=old_val: dict.__setitem__(self, k, old))
            return old_val
        return dict.pop(self, key, *args)

    def popitem(self) -> tuple[Any, Any]:
        k, v = dict.popitem(self)
        self._record(lambda key=k, old=v: dict.__setitem__(self, key, old))
        return k, v

    def clear(self) -> None:
        if not self:
            return
        old_all = dict(self)
        dict.clear(self)
        self._record(lambda old=old_all: dict.update(self, old))

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return dict.__getitem__(self, key)
        self[key] = default
        return dict.__getitem__(self, key)

    def update(self, other: Any = (), /, **kwargs: Any) -> None:
        pairs = list(other.items()) if isinstance(other, Mapping) else list(other)
        pairs.extend(kwargs.items())
        for k, v in pairs:
            self[k] = v

    def __ior__(self, other: Any) -> Self:
        self.update(other)
        return self


class RevertableSet(set[Any], _RevertableMixin):
    """Set subclass logging inverse operations for deterministic rollback."""

    def __init__(
        self,
        iterable: Iterable[Any] = (),
        *,
        _log: list[_UndoOp] | None = None,
        _on_mutate: Callable[[], None] | None = None,
        _is_undoing: Callable[[], bool] | None = None,
    ) -> None:
        self._init_tracking(_log, _on_mutate, _is_undoing)
        super().__init__(iterable)

    def add(self, element: Any) -> None:
        if element not in self:
            set.add(self, element)
            self._record(lambda el=element: set.discard(self, el))

    def discard(self, element: Any) -> None:
        if element in self:
            set.discard(self, element)
            self._record(lambda el=element: set.add(self, el))

    def remove(self, element: Any) -> None:
        set.remove(self, element)
        self._record(lambda el=element: set.add(self, el))

    def pop(self) -> Any:
        val = set.pop(self)
        self._record(lambda el=val: set.add(self, el))
        return val

    def clear(self) -> None:
        if not self:
            return
        old_all = set(self)
        set.clear(self)
        self._record(lambda old=old_all: set.update(self, old))

    def _apply_snapshot_op(self, fn: Callable[[], None]) -> None:
        old_all = set(self)
        fn()
        if self != old_all:
            self._record(lambda old=old_all: (set.clear(self), set.update(self, old))[0])

    def update(self, *others: Iterable[Any]) -> None:
        self._apply_snapshot_op(lambda: set.update(self, *others))

    def intersection_update(self, *others: Iterable[Any]) -> None:
        self._apply_snapshot_op(lambda: set.intersection_update(self, *others))

    def difference_update(self, *others: Iterable[Any]) -> None:
        self._apply_snapshot_op(lambda: set.difference_update(self, *others))

    def symmetric_difference_update(self, other: Iterable[Any]) -> None:
        self._apply_snapshot_op(lambda: set.symmetric_difference_update(self, other))

    def __ior__(self, other: Any) -> Self:
        self.update(other)
        return self

    def __iand__(self, other: Any) -> Self:
        self.intersection_update(other)
        return self

    def __isub__(self, other: Any) -> Self:
        self.difference_update(other)
        return self

    def __ixor__(self, other: Any) -> Self:
        self.symmetric_difference_update(other)
        return self


class StoreDict(dict[str, Any]):
    """Inverse-delta variable store for StoryVM excluding static ``@default`` definitions from clones."""

    def __init__(self, initial: Mapping[str, Any] | None = None) -> None:
        self._log: list[_UndoOp] = []
        self._defaults: dict[str, Any] = {}
        self._dirty_keys: set[str] = set()
        self._deleted_defaults: set[str] = set()
        self._undoing: bool = False
        super().__init__()
        if initial:
            for k, v in initial.items():
                self[k] = v

    def _is_undoing(self) -> bool:
        return self._undoing

    def _make_mutate_cb(self, key: str) -> Callable[[], None]:
        def _on_mutate() -> None:
            if self._undoing:
                return
            if key not in self._dirty_keys:
                self._log.append(lambda k=key: self._dirty_keys.discard(k))
                self._dirty_keys.add(key)

        return _on_mutate

    def _wrap_for_key(self, key: str, value: Any) -> Any:
        return _wrap_value(value, self._log, self._make_mutate_cb(key), self._is_undoing)

    def __setitem__(self, key: str, value: Any) -> None:
        wrapped = self._wrap_for_key(key, value)
        if not self._undoing:
            had = dict.__contains__(self, key)
            old_val = dict.__getitem__(self, key) if had else _MISSING
            was_dirty = key in self._dirty_keys
            was_deleted = key in self._deleted_defaults

            def _undo(
                k: str = key,
                h: bool = had,
                ov: Any = old_val,
                wd: bool = was_dirty,
                wdel: bool = was_deleted,
            ) -> None:
                if h:
                    dict.__setitem__(self, k, ov)
                else:
                    dict.pop(self, k, None)
                if wd:
                    self._dirty_keys.add(k)
                else:
                    self._dirty_keys.discard(k)
                if wdel:
                    self._deleted_defaults.add(k)
                else:
                    self._deleted_defaults.discard(k)

            self._log.append(_undo)
        dict.__setitem__(self, key, wrapped)
        self._dirty_keys.add(key)
        self._deleted_defaults.discard(key)

    def __delitem__(self, key: str) -> None:
        old_val = dict.pop(self, key)
        if not self._undoing:
            was_dirty = key in self._dirty_keys
            was_deleted = key in self._deleted_defaults

            def _undo(
                k: str = key,
                ov: Any = old_val,
                wd: bool = was_dirty,
                wdel: bool = was_deleted,
            ) -> None:
                dict.__setitem__(self, k, ov)
                if wd:
                    self._dirty_keys.add(k)
                else:
                    self._dirty_keys.discard(k)
                if wdel:
                    self._deleted_defaults.add(k)
                else:
                    self._deleted_defaults.discard(k)

            self._log.append(_undo)
        if key in self._defaults:
            self._deleted_defaults.add(key)
        self._dirty_keys.discard(key)

    def pop(self, key: str, *args: Any) -> Any:
        if key in self:
            val = dict.__getitem__(self, key)
            del self[key]
            return val
        return dict.pop(self, key, *args)

    def popitem(self) -> tuple[str, Any]:
        if not self:
            raise KeyError("popitem(): dictionary is empty")
        key = next(reversed(self))
        val = dict.__getitem__(self, key)
        del self[key]
        return key, val

    def clear(self) -> None:
        for k in list(self.keys()):
            del self[k]

    def setdefault(self, key: str, default: Any = None) -> Any:
        if key in self:
            return dict.__getitem__(self, key)
        self[key] = default
        return dict.__getitem__(self, key)

    def update(self, other: Any = (), /, **kwargs: Any) -> None:
        pairs = list(other.items()) if isinstance(other, Mapping) else list(other)
        pairs.extend(kwargs.items())
        for k, v in pairs:
            self[k] = v

    def __ior__(self, other: Any) -> Self:
        self.update(other)
        return self

    def set_default(self, key: str, value: Any) -> None:
        """Define a static ``init`` / ``@default`` entry without marking it dirty."""
        if key in self._dirty_keys or key in self._deleted_defaults:
            return
        wrapped = self._wrap_for_key(key, value)
        dict.__setitem__(self, key, wrapped)
        self._defaults[key] = fast_clone(value)
        self._dirty_keys.discard(key)
        self._deleted_defaults.discard(key)

    def mark_defaults(self, keys: Iterable[str]) -> None:
        """Mark existing *keys* as static ``init`` / ``@default`` baseline definitions."""
        for k in keys:
            if k in self and k not in self._dirty_keys:
                self._defaults[k] = fast_clone(self[k])
                self._dirty_keys.discard(k)

    def checkpoint(self) -> int:
        """Return an integer rollback mark into the inverse-delta log."""
        return len(self._log)

    def rollback_to(self, mark: int) -> None:
        """Undo all mutations back to *mark* using inverse-delta records."""
        target = max(0, mark)
        self._undoing = True
        try:
            while len(self._log) > target:
                self._log.pop()()
        finally:
            self._undoing = False

    def reset_for_load(self) -> None:
        """Clear runtime state and delta log before re-applying defaults and loading a snapshot."""
        self._log.clear()
        self._defaults.clear()
        self._dirty_keys.clear()
        self._deleted_defaults.clear()
        dict.clear(self)

    def export_mutable(self) -> tuple[dict[str, Any], tuple[str, ...]]:
        """Return ``(mutable_variables, deleted_defaults)`` excluding untouched static defaults."""
        out: dict[str, Any] = {}
        for k, v in self.items():
            if k == "persistent" or k.startswith("persistent."):
                continue
            if k in self._defaults and k not in self._dirty_keys:
                continue
            out[k] = fast_clone(v)
        return out, tuple(sorted(self._deleted_defaults))

    @property
    def default_keys(self) -> frozenset[str]:
        return frozenset(self._defaults)

    @property
    def dirty_keys(self) -> frozenset[str]:
        return frozenset(self._dirty_keys)
